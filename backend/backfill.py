"""Background historical backfill: GDELT (1979+), UK police (2010+), UNODC/Eurostat statistics."""
import os, sys, time, threading, traceback
from datetime import date, datetime, timezone, timedelta
sys.path.insert(0, os.path.dirname(__file__))
import db
from ingest.gdelt_history import BASE, fetch_archive_rows, row_to_incident
from ingest.unodc import numeric_value
from ingest.base import request_with_retry
from ingest import registry

_live = {}
_stop = {}
_worker = None
_lock = threading.Lock()


def _update(kind, **kw):
    st = _live.setdefault(kind, {"source": kind})
    st.update(kw)
    st["updated_at"] = datetime.now(timezone.utc).isoformat()
    try:
        db.save_backfill(
            source=st.get("source", kind),
            status=st.get("status", "running"),
            done_units=st.get("done_units", 0),
            total_units=st.get("total_units", 0),
            rows_added=st.get("rows_added", 0),
            cursor=st.get("cursor"),
            message=st.get("message"),
            started_at=st.get("started_at"),
            details=st.get("details"),
            bid=kind,
        )
    except Exception:
        pass


def live_status():
    return {k: dict(v) for k, v in _live.items()}


# ----------------------------- GDELT -----------------------------

def gdelt_plan(start_year=1979, end_year=2026, include_old=True):
    """Build archive unit list: yearly (1979-2005), monthly (2006-2012), daily (2013+)."""
    units = []
    if include_old:
        old_years = [y for y in (1979, 1984, 1989, 1994, 1999, 2005) if start_year <= y <= end_year]
        for y in old_years:
            units.append({"archive": f"{y}.zip", "label": f"year {y}", "kind": "yearly"})
        for y in range(max(start_year, 2006), min(end_year, 2012) + 1):
            for m in (1, 7):
                units.append({"archive": f"{y}{m:02d}.zip", "label": f"month {y}-{m:02d}", "kind": "monthly"})
    # daily files exist from 2013-04-01
    d = date(max(start_year, 2013), 4 if start_year <= 2013 else 1, 15 if start_year <= 2013 else 1)
    if d < date(2013, 4, 1):
        d = date(2013, 4, 15)
    today = date.today()
    cur = date(d.year, d.month, 15)
    if cur < date(2013, 4, 1):
        cur = date(2013, 4, 15)
    while cur.year <= end_year:
        if cur > today:
            break
        units.append({"archive": cur.strftime("%Y%m%d") + ".export.CSV.zip",
                      "label": f"day {cur.isoformat()}", "kind": "daily"})
        # next month
        y, m = cur.year, cur.month + 1
        if m > 12:
            y, m = y + 1, 1
        cur = date(y, m, 15)
    return units


def _run_gdelt(kind="gdelt", rows_per_unit=4000, start_year=1979, end_year=2026,
               include_old=True, max_units=None):
    started = datetime.now(timezone.utc).isoformat()
    units = gdelt_plan(start_year=start_year, end_year=end_year, include_old=include_old)
    if max_units:
        units = units[: int(max_units)]
    total = len(units)
    rows_added = 0
    unit_skips = 0
    _update(kind, source="gdelt", status="running", done_units=0, total_units=total,
            rows_added=0, cursor=None, message=f"Planning {total} GDELT archives (1979-{end_year})",
            started_at=started, details={"rows_per_unit": rows_per_unit})
    job_id = db.add_job("backfill:gdelt", details={"units": total, "rows_per_unit": rows_per_unit})
    try:
        for i, u in enumerate(units):
            if _stop.get(kind):
                _update(kind, status="stopped", message="Stopped by user")
                db.finish_job(job_id, "stopped", {"rows_added": rows_added, "units_done": i})
                return
            now_iso = db.now_iso()
            raw_rows, stats = fetch_archive_rows(BASE + u["archive"], limit=int(rows_per_unit), seed=1000 + i)
            if stats.get("missing"):
                unit_skips += 1
            incs = []
            for r in raw_rows:
                inc = row_to_incident(r, now_iso=now_iso)
                if inc:
                    incs.append(inc)
            n = 0
            if incs:
                n = db.insert_incidents_bulk(incs)
            rows_added += n
            _update(kind, source="gdelt", status="running", done_units=i + 1, total_units=total,
                    rows_added=rows_added, cursor=u["archive"],
                    message=f"{u['label']}: +{n} rows ({stats.get('selected', 0)} sampled from {stats.get('matched_rows', 0)} matching)",
                    started_at=started,
                    details={"rows_per_unit": rows_per_unit, "skipped_units": unit_skips,
                             "last_stats": stats})
        try:
            import rarity
            rarity.apply_rarity_to_db("area")
        except Exception:
            pass
        db.upsert_source("gdelt_history", "gdelt_history", {
            "start_year": start_year, "end_year": end_year, "rows_per_unit": rows_per_unit}, "ok")
        _update(kind, source="gdelt", status="done", done_units=total, total_units=total,
                rows_added=rows_added, cursor=None,
                message=f"GDELT history done: {rows_added} rows from {total} archives (1979-{end_year})",
                started_at=started)
        db.finish_job(job_id, "done", {"rows_added": rows_added, "units_done": total})
    except Exception as e:
        _update(kind, source="gdelt", status="error", done_units=0, total_units=total,
                rows_added=rows_added, message=f"GDELT backfill error: {e}", started_at=started)
        db.finish_job(job_id, "error", {"error": str(e), "rows_added": rows_added})
        raise


# ----------------------------- UK police -----------------------------

def _month_list(start_month="2010-12", end_month=None):
    if end_month is None:
        end_month = date.today().strftime("%Y-%m")
    sy, sm = [int(x) for x in start_month.split("-")]
    ey, em = [int(x) for x in end_month.split("-")]
    out = []
    y, m = sy, sm
    while (y, m) <= (ey, em) and len(out) < 400:
        out.append(f"{y:04d}-{m:02d}")
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return out


def _run_uk_police(kind="uk_police", start_month="2010-12", end_month=None,
                   lat=51.5074, lon=-0.1278, limit_per_month=600):
    started = datetime.now(timezone.utc).isoformat()
    months = _month_list(start_month, end_month)
    total = len(months)
    conn = registry.get("uk_police")
    rows_added = 0
    _update(kind, source="uk_police", status="running", done_units=0, total_units=total,
            rows_added=0, cursor=months[0] if months else None,
            message=f"UK police street-level backfill: {total} months",
            started_at=started, details={"lat": lat, "lon": lon, "limit_per_month": limit_per_month})
    job_id = db.add_job("backfill:uk_police", details={"months": total})
    try:
        for i, mon in enumerate(months):
            if _stop.get(kind):
                _update(kind, status="stopped", message="Stopped by user")
                db.finish_job(job_id, "stopped", {"rows_added": rows_added, "units_done": i})
                return
            n = 0
            note = ""
            try:
                url = "https://data.police.uk/api/crimes-street/all-crime"
                r = request_with_retry("GET", url, params={"lat": lat, "lng": lon, "date": mon},
                                       timeout=90, retries=3, backoff=2.0)
                data = r.json()
                if isinstance(data, list):
                    incs = []
                    for raw in data[: int(limit_per_month)]:
                        try:
                            inc = conn.normalize(raw)
                            if inc:
                                inc["source_id"] = inc.get("source_id") or None
                                incs.append(inc)
                        except Exception:
                            continue
                    if incs:
                        n = db.insert_incidents_bulk(incs)
            except Exception as e:
                status_code = getattr(getattr(e, "response", None), "status_code", None)
                if status_code == 404:
                    note = " (not published)"
                else:
                    note = f" ({str(e)[:70]})"
                n = 0
            rows_added += n
            _update(kind, source="uk_police", status="running", done_units=i + 1, total_units=total,
                    rows_added=rows_added, cursor=mon,
                    message=f"UK police {mon}: +{n} rows{note}", started_at=started,
                    details={"lat": lat, "lon": lon, "limit_per_month": limit_per_month})
            # data.police.uk rate-limits bursts; keep a polite gap between months
            time.sleep(2.5)
        try:
            import rarity
            rarity.apply_rarity_to_db("area")
        except Exception:
            pass
        db.upsert_source("uk_police_history", "uk_police", {
            "start_month": start_month, "end_month": end_month, "lat": lat, "lon": lon}, "ok")
        _update(kind, source="uk_police", status="done", done_units=total, total_units=total,
                rows_added=rows_added, cursor=None,
                message=f"UK police history done: {rows_added} rows across {total} months",
                started_at=started)
        db.finish_job(job_id, "done", {"rows_added": rows_added, "units_done": total})
    except Exception as e:
        _update(kind, source="uk_police", status="error", total_units=total,
                rows_added=rows_added, message=f"UK police backfill error: {e}", started_at=started)
        db.finish_job(job_id, "error", {"error": str(e), "rows_added": rows_added})
        raise


# ----------------------------- open city crime data -----------------------------

def _run_open_crime(kind="open_crime", cities=None, limit_per_city=30000, since="2025-01-01"):
    """Street-level crime records from open city portals outside the UK."""
    from ingest.open_crime import CITY_SOURCES, fetch_city, normalize_row
    started = datetime.now(timezone.utc).isoformat()
    if isinstance(cities, str):
        keys = [c.strip() for c in cities.split(",")]
    else:
        keys = list(cities or [])
    keys = [k for k in keys if k in CITY_SOURCES] or list(CITY_SOURCES)
    total = len(keys)
    total_rows = 0
    _update(kind, source="open_crime", status="running", done_units=0, total_units=total,
            rows_added=0, cursor=None,
            message=f"Open city crime data: {total} cities since {since}",
            started_at=started, details={"cities": keys, "limit_per_city": limit_per_city, "since": since})
    job_id = db.add_job("backfill:open_crime", details={"cities": keys, "since": since})
    try:
        for i, key in enumerate(keys):
            if _stop.get(kind):
                _update(kind, source="open_crime", status="stopped", done_units=i, total_units=total,
                        rows_added=total_rows, message="Stopped by user", started_at=started)
                db.finish_job(job_id, "stopped", {"rows_added": total_rows, "cities_done": i})
                return
            cfg = CITY_SOURCES[key]
            n, note = 0, ""
            try:
                raws = fetch_city(key, since=since, limit=int(limit_per_city))
                incs = [x for x in (normalize_row(key, r) for r in raws) if x]
                if incs:
                    n = db.insert_incidents_bulk(incs)
                db.upsert_source(cfg["source"], "open_crime",
                                 {"city": key, "since": since, "limit": limit_per_city}, "ok")
                note = f" ({len(raws)} fetched, {len(incs)} valid)"
            except Exception as e:
                note = f" (error: {str(e)[:90]})"
                try:
                    db.upsert_source(cfg["source"], "open_crime", {"city": key}, f"error: {e}")
                except Exception:
                    pass
            total_rows += n
            _update(kind, source="open_crime", status="running", done_units=i + 1, total_units=total,
                    rows_added=total_rows, cursor=key,
                    message=f"{cfg['label']}: +{n} rows{note}", started_at=started,
                    details={"cities": keys, "limit_per_city": limit_per_city, "since": since})
        try:
            import rarity
            rarity.apply_rarity_to_db("area")
        except Exception:
            pass
        _update(kind, source="open_crime", status="done", done_units=total, total_units=total,
                rows_added=total_rows, cursor=None,
                message=f"Open city crime data done: {total_rows} rows from {total} cities",
                started_at=started)
        db.finish_job(job_id, "done", {"rows_added": total_rows, "cities_done": total})
    except Exception as e:
        _update(kind, source="open_crime", status="error", done_units=0, total_units=total,
                rows_added=total_rows, message=f"Open city crime backfill error: {e}", started_at=started)
        db.finish_job(job_id, "error", {"error": str(e), "rows_added": total_rows})
        raise


# ----------------------------- statistics -----------------------------

def _run_stats(kind="stats", unodc_report_limit=2000, unodc_pages=1, eurostat_limit=30000):
    started = datetime.now(timezone.utc).isoformat()
    _update(kind, source="statistics", status="running", done_units=0, total_units=0,
            rows_added=0, cursor=None, message="Starting UNODC + Eurostat statistics backfill",
            started_at=started)
    job_id = db.add_job("backfill:stats")
    rows_added = 0
    try:
        # dedupe old aggregate rows first
        conn = db.get_conn()
        try:
            conn.execute(
                "DELETE FROM statistics WHERE rowid NOT IN (SELECT MAX(rowid) FROM statistics "
                "GROUP BY source, region, country, admin1, period, metric)"
            )
            conn.commit()
        except Exception:
            pass
        conn.close()

        # UNODC: all reports
        try:
            u = registry.get("unodc")
            reports = u.list_reports()
        except Exception:
            reports = [{"id": "hom-victim"}]
        if not reports:
            reports = [{"id": "hom-victim"}]
        total_units = len(reports) + 1
        _update(kind, source="statistics", status="running", done_units=0, total_units=total_units,
                rows_added=0, cursor="unodc", message=f"UNODC: {len(reports)} reports",
                started_at=started)
        for i, rep in enumerate(reports):
            if _stop.get(kind):
                _update(kind, status="stopped", message="Stopped by user")
                db.finish_job(job_id, "stopped", {"rows_added": rows_added})
                return
            rid = rep.get("id") if isinstance(rep, dict) else str(rep)
            if not rid:
                continue
            src = f"unodc:{rid}"
            batch_rows = []
            offset = 0
            for page in range(int(unodc_pages)):
                try:
                    batch, meta = u.fetch(report=rid, limit=int(unodc_report_limit), offset=offset)
                except Exception:
                    break
                if not batch:
                    break
                for r in batch:
                    if not isinstance(r, dict):
                        continue
                    period = r.get("year") or r.get("Year") or r.get("period")
                    metric = r.get("indicator") or r.get("category") or r.get("Indicator") or rid
                    value = numeric_value(r)
                    if value is None:
                        # UNODC suppresses small counts (<5) and leaves value empty
                        continue
                    batch_rows.append({
                        "source": src,
                        "region": r.get("region") or r.get("Region"),
                        "country": r.get("country") or r.get("Country"),
                        "admin1": r.get("subregion"),
                        "period": str(period) if period is not None else None,
                        "metric": f"{metric}" + (f" | {r.get('category')}" if r.get("category") else ""),
                        "value": value,
                        "unit": r.get("unitofmeasurement"),
                        "raw": r,
                    })
                offset += len(batch)
                if len(batch) < int(unodc_report_limit):
                    break
            if batch_rows:
                rows_added += db.insert_statistics_bulk(batch_rows)
            try:
                db.upsert_source(src, "unodc", {"report": rid}, "ok")
            except Exception:
                pass
            _update(kind, source="statistics", status="running", done_units=i + 1, total_units=total_units,
                    rows_added=rows_added, cursor=rid,
                    message=f"UNODC {rid}: total {rows_added} statistics rows", started_at=started)

        # Eurostat full dataset
        if not _stop.get(kind):
            try:
                e = registry.get("eurostat")
                text = e.fetch(dataset="crim_off_cat")
                lines = text.splitlines()
                if lines:
                    header = lines[0].split("\t")
                    dim_names = [d.strip() for d in header[0].split(",")]
                    periods = [h.strip() for h in header[1:]]
                    erows = []
                    for line in lines[1:]:
                        if not line.strip():
                            continue
                        cells = line.split("\t")
                        if len(cells) < 2:
                            continue
                        dims = [d.strip() for d in cells[0].split(",")]
                        rec = dict(zip(dim_names, dims))
                        for j, val in enumerate(cells[1:]):
                            if j >= len(periods):
                                break
                            val = val.strip()
                            if val in ("", ":", "NA", None):
                                continue
                            try:
                                fval = float(val)
                            except Exception:
                                continue
                            erows.append({
                                "source": "eurostat:crim_off_cat",
                                "region": rec.get("geo") or rec.get("GEO"),
                                "country": rec.get("geo") or rec.get("GEO"),
                                "admin1": None,
                                "period": periods[j],
                                "metric": rec.get("iccs") or rec.get("ICCS") or "crim_off_cat",
                                "value": fval,
                                "unit": rec.get("unit"),
                                "raw": rec,
                            })
                            if len(erows) >= int(eurostat_limit):
                                break
                        if len(erows) >= int(eurostat_limit):
                            break
                    if erows:
                        rows_added += db.insert_statistics_bulk(erows)
                    db.upsert_source("eurostat:crim_off_cat", "eurostat", {"dataset": "crim_off_cat"}, "ok")
            except Exception as e:
                pass
            _update(kind, source="statistics", status="running", done_units=total_units, total_units=total_units,
                    rows_added=rows_added, cursor="eurostat", message="Eurostat done", started_at=started)
        _update(kind, source="statistics", status="done", done_units=total_units, total_units=total_units,
                rows_added=rows_added, cursor=None,
                message=f"Statistics backfill done: {rows_added} rows", started_at=started)
        db.finish_job(job_id, "done", {"rows_added": rows_added})
    except Exception as e:
        _update(kind, source="statistics", status="error", rows_added=rows_added,
                message=f"Statistics backfill error: {e}", started_at=started)
        db.finish_job(job_id, "error", {"error": str(e), "rows_added": rows_added})
        raise


def _pick(opts, keys):
    return {k: v for k, v in opts.items() if k in keys and v is not None}


def _run_kind(kind, opts):
    if kind == "gdelt":
        _run_gdelt(**_pick(opts, ("rows_per_unit", "start_year", "end_year", "include_old", "max_units")))
    elif kind == "uk_police":
        _run_uk_police(**_pick(opts, ("start_month", "end_month", "lat", "lon", "limit_per_month")))
    elif kind == "open_crime":
        _run_open_crime(**_pick(opts, ("cities", "limit_per_city", "since")))
    elif kind == "stats":
        _run_stats(**_pick(opts, ("unodc_report_limit", "unodc_pages", "eurostat_limit")))
    elif kind == "all":
        _run_stats("stats", **_pick(opts, ("unodc_report_limit", "unodc_pages", "eurostat_limit")))
        _run_uk_police("uk_police", **_pick(opts, ("start_month", "end_month", "lat", "lon", "limit_per_month")))
        _run_open_crime("open_crime", **_pick(opts, ("cities", "limit_per_city", "since")))
        _run_gdelt("gdelt", **_pick(opts, ("rows_per_unit", "start_year", "end_year", "include_old", "max_units")))
    else:
        raise ValueError(f"unknown backfill kind: {kind}")


def start(kind="all", **opts):
    global _worker
    with _lock:
        if _worker is not None and _worker.is_alive():
            return {"started": False, "error": "A backfill is already running", "live": live_status()}
        # Also detect a backfill run by the command line worker (DB state).
        try:
            for st in db.get_backfills():
                if st.get("status") == "running" and st.get("updated_at"):
                    age = (datetime.now(timezone.utc) - datetime.fromisoformat(st["updated_at"])).total_seconds()
                    if age < 120:
                        return {"started": False, "error": f"Backfill '{st['id']}' is already running", "live": live_status()}
        except Exception:
            pass
        _stop.pop(kind, None)
        for k in (["gdelt", "uk_police", "open_crime", "stats"] if kind == "all" else [kind]):
            _stop.pop(k, None)

        def target():
            try:
                _run_kind(kind, opts)
            except Exception:
                traceback.print_exc()

        _worker = threading.Thread(target=target, name=f"backfill-{kind}", daemon=True)
        _worker.start()
        return {"started": True, "kind": kind}


def stop(kind=None):
    if kind:
        _stop[kind] = True
    else:
        for k in ("gdelt", "uk_police", "open_crime", "stats", "all"):
            _stop[k] = True
    return {"stopping": True, "kinds": list(_stop.keys())}


def get_status():
    rows = db.get_backfills()
    by_id = {r["id"]: r for r in rows}
    for k, v in live_status().items():
        base = by_id.get(k, {})
        merged = {**base, **v}
        if merged.get("status") == "running" and base.get("status") not in ("done", "error"):
            merged["status"] = "running"
        by_id[k] = merged
    out = sorted(by_id.values(), key=lambda r: str(r.get("updated_at") or ""), reverse=True)
    return out
