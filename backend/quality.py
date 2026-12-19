"""Data-quality checks, mismatch reporting and automatic recovery."""
import json, os, sys, time
from datetime import datetime, date, timedelta, timezone
sys.path.insert(0, os.path.dirname(__file__))
import db
import taxonomy
import time_features


def _scalar(conn, sql, params=()):
    try:
        return conn.execute(sql, params).fetchone()[0] or 0
    except Exception:
        return 0


def _samples(conn, where, params=(), n=3):
    try:
        rows = conn.execute(
            "SELECT id, source, datetime, area, country, lat, lon, incident_type, severity "
            f"FROM incidents WHERE {where} LIMIT ?",
            (*params, n),
        ).fetchall()
        return [dict(r) for r in rows]
    except Exception:
        return []


def _check(cid, label, desc, count, repairable, sample=None, severity="warning"):
    # SQL SUM returns NULL when there are no rows, not an observed error.
    count = int(count or 0)
    return {
        "id": cid,
        "label": label,
        "description": desc,
        "count": int(count),
        "status": "ok" if int(count) == 0 else "mismatch",
        "repairable": bool(repairable),
        "severity": "ok" if int(count) == 0 else severity,
        "sample": sample or [],
    }


def run_checks():
    conn = db.get_conn()
    today_end = datetime.now(timezone.utc).strftime("%Y-%m-%d") + " 23:59:59"
    bad_coord_where = (
        "lat IS NOT NULL AND lon IS NOT NULL AND (lat < -90 OR lat > 90 OR "
        "lon < -180 OR lon > 180 OR (lat = 0 AND lon = 0))"
    )
    bad_dt_where = (
        "datetime IS NOT NULL AND datetime != '' AND "
        "datetime NOT GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]*'"
    )
    # One full scan computes all incident-level mismatch counts.
    row = conn.execute(
        "SELECT COUNT(*) AS total, "
        "SUM(CASE WHEN lat IS NULL OR lon IS NULL THEN 1 ELSE 0 END) AS c_missing_coords, "
        "SUM(CASE WHEN " + bad_coord_where + " THEN 1 ELSE 0 END) AS c_invalid_coords, "
        "SUM(CASE WHEN datetime IS NULL OR datetime = '' OR datetime_precision = 'unknown' THEN 1 ELSE 0 END) AS c_missing_dt, "
        "SUM(CASE WHEN " + bad_dt_where + " THEN 1 ELSE 0 END) AS c_bad_dt, "
        "SUM(CASE WHEN datetime > ? THEN 1 ELSE 0 END) AS c_future, "
        "SUM(CASE WHEN area IS NULL OR area = '' THEN 1 ELSE 0 END) AS c_missing_area, "
        "SUM(CASE WHEN country IS NULL OR country = '' THEN 1 ELSE 0 END) AS c_missing_country, "
        "SUM(CASE WHEN incident_type IS NULL OR incident_type = '' THEN 1 ELSE 0 END) AS c_missing_type, "
        "SUM(CASE WHEN crime_category IS NULL OR crime_category = '' THEN 1 ELSE 0 END) AS c_missing_cat, "
        "SUM(CASE WHEN cause_primary IS NULL OR cause_primary = '' THEN 1 ELSE 0 END) AS c_missing_cause, "
        "COUNT(DISTINCT area) AS areas_all, "
        "COUNT(DISTINCT CASE WHEN lat BETWEEN -90 AND 90 AND lon BETWEEN -180 AND 180 "
        "AND NOT (lat = 0 AND lon = 0) THEN area END) AS areas_pinned "
        "FROM incidents",
        (today_end,),
    ).fetchone()
    total = row["total"] or 0
    checks = []

    recoverable_missing = 0
    if row["c_missing_coords"]:
        recoverable_missing = _scalar(
            conn,
            "SELECT COUNT(*) FROM incidents i WHERE (i.lat IS NULL OR i.lon IS NULL) "
            "AND i.area IS NOT NULL AND i.area != '' AND EXISTS (SELECT 1 FROM incidents j "
            "WHERE j.area = i.area AND j.lat BETWEEN -90 AND 90 AND j.lon BETWEEN -180 AND 180 "
            "AND NOT (j.lat = 0 AND j.lon = 0))",
        )
    checks.append(_check(
        "missing_coords", "Missing coordinates", "Incidents without a map pinpoint. Recovery fills them from the area average when another incident in the same area has a pin, and removes rows that have no location at all.",
        row["c_missing_coords"], recoverable_missing > 0,
        _samples(conn, "lat IS NULL OR lon IS NULL") if row["c_missing_coords"] else []))
    checks.append(_check(
        "invalid_coords", "Invalid coordinates", "Coordinates outside the world or at 0,0.",
        row["c_invalid_coords"], True,
        _samples(conn, bad_coord_where) if row["c_invalid_coords"] else []))
    checks.append(_check(
        "missing_datetime", "Missing date", "Incidents without a usable date. Cannot be invented, so they are excluded from trends.",
        row["c_missing_dt"], False,
        _samples(conn, "datetime IS NULL OR datetime = '' OR datetime_precision = 'unknown'") if row["c_missing_dt"] else [],
        "critical"))
    checks.append(_check(
        "bad_datetime", "Unreadable date format", "Dates that do not use the standard ISO format.",
        row["c_bad_dt"], True,
        _samples(conn, bad_dt_where) if row["c_bad_dt"] else []))
    checks.append(_check(
        "future_datetime", "Future-dated incident", "Incidents dated after today. The engine clamps them to today.",
        row["c_future"], True,
        _samples(conn, "datetime > ?", (today_end,)) if row["c_future"] else []))
    checks.append(_check(
        "missing_area", "Missing area", "Incidents with no area name for grouping and mapping.",
        row["c_missing_area"], True,
        _samples(conn, "area IS NULL OR area = ''") if row["c_missing_area"] else []))
    checks.append(_check(
        "missing_country", "Missing country", "Incidents with no country label.",
        row["c_missing_country"], True,
        _samples(conn, "country IS NULL OR country = ''") if row["c_missing_country"] else []))
    checks.append(_check(
        "missing_type", "Missing incident type", "Incidents without a type label.",
        row["c_missing_type"], True,
        _samples(conn, "incident_type IS NULL OR incident_type = ''") if row["c_missing_type"] else []))
    checks.append(_check(
        "missing_category", "Missing crime category", "Incidents without an ICCS category.",
        row["c_missing_cat"], True,
        _samples(conn, "crime_category IS NULL OR crime_category = ''") if row["c_missing_cat"] else []))
    checks.append(_check(
        "missing_cause", "Missing likely cause", "Incidents without a likely cause label.",
        row["c_missing_cause"], True,
        _samples(conn, "cause_primary IS NULL OR cause_primary = ''") if row["c_missing_cause"] else []))

    dup_count = _scalar(
        conn,
        "SELECT COALESCE(SUM(n), 0) FROM (SELECT COUNT(*) n FROM incidents "
        "WHERE source_id IS NOT NULL AND source_id != '' GROUP BY source, source_id HAVING COUNT(*) > 1)",
    )
    checks.append(_check(
        "duplicate_ids", "Duplicate source records", "The same source record stored more than once.",
        dup_count, True, []))
    checks.append(_check(
        "areas_without_pin", "Areas without any pinpoint", "Areas that have no valid coordinates at all, so they cannot appear on the map.",
        max(0, (row["areas_all"] or 0) - (row["areas_pinned"] or 0)), False, [], "warning"))

    stats_missing_value = _scalar(conn, "SELECT COUNT(*) FROM statistics WHERE value IS NULL")
    checks.append(_check(
        "stats_missing_value", "Statistics without a value", "Aggregate rows with no numeric value. Recovery reads the value from the raw record when it is a number, and removes rows whose value is suppressed or empty.",
        stats_missing_value, True, [], "warning"))
    stats_missing_period = _scalar(conn, "SELECT COUNT(*) FROM statistics WHERE period IS NULL OR period = ''")
    checks.append(_check(
        "stats_missing_period", "Statistics without a period", "Aggregate rows with no year or month.",
        stats_missing_period, False, [], "warning"))

    conn.close()
    mismatched = [x for x in checks if x["count"] > 0]
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total": int(total),
        "checks": checks,
        "check_count": len(checks),
        "mismatch_checks": len(mismatched),
        "mismatch_total": int(sum(x["count"] for x in mismatched)),
        "repairable_total": int(sum(x["count"] for x in mismatched if x["repairable"])),
        "status": ("no_incident_data" if not total else "ok") if not mismatched else ("attention" if not any(x["repairable"] for x in mismatched) else "recoverable"),
    }


def _sum_by_id(report):
    return {c["id"]: c["count"] for c in report["checks"]}


def repair():
    """Run all automatic recovery steps and return before/after reports."""
    t0 = time.time()
    before = run_checks()
    before_counts = _sum_by_id(before)
    will_fix_coords = (before_counts.get("invalid_coords", 0) > 0) or (before_counts.get("missing_coords", 0) > 0)
    conn = db.get_conn()
    fixed = {}
    notes = []

    # 1. duplicate source records
    try:
        cur = None
        if before_counts.get("duplicate_ids", 0) > 0:
            cur = conn.execute(
                "DELETE FROM incidents WHERE source_id IS NOT NULL AND source_id != '' AND rowid NOT IN ("
                "SELECT MAX(rowid) FROM incidents WHERE source_id IS NOT NULL AND source_id != '' "
                "GROUP BY source, source_id)"
            )
        fixed["duplicate_ids"] = cur.rowcount if cur is not None and cur.rowcount and cur.rowcount > 0 else 0
    except Exception as e:
        notes.append(f"duplicate cleanup: {e}")
    conn.commit()

    # 2. unreadable date formats -> parse to standard
    try:
        rows = []
        if before_counts.get("bad_datetime", 0) > 0:
            rows = conn.execute(
                "SELECT id, datetime FROM incidents WHERE datetime IS NOT NULL AND datetime != '' "
                "AND datetime NOT GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]*'"
            ).fetchall()
        n = 0
        for r in rows:
            dt = time_features.parse_dt(r["datetime"])
            if dt is not None:
                conn.execute("UPDATE incidents SET datetime=? WHERE id=?", (dt.strftime("%Y-%m-%d %H:%M:%S"), r["id"]))
                n += 1
        fixed["bad_datetime"] = n
    except Exception as e:
        notes.append(f"bad datetime: {e}")
    conn.commit()

    # 3. future-dated rows -> clamp to today (keep the time of day)
    try:
        today = date.today()
        today_end = today.strftime("%Y-%m-%d") + " 23:59:59"
        rows = []
        if before_counts.get("future_datetime", 0) > 0:
            rows = conn.execute("SELECT id, datetime FROM incidents WHERE datetime > ?", (today_end,)).fetchall()
        n = 0
        for r in rows:
            dt = time_features.parse_dt(r["datetime"])
            if dt is None:
                new_dt = datetime.combine(today, datetime.min.time())
            else:
                new_dt = datetime.combine(today, dt.time())
            tf = time_features.derive(new_dt.strftime("%Y-%m-%d %H:%M:%S"))
            conn.execute(
                "UPDATE incidents SET datetime=?, time_hour=?, day_of_week=?, is_weekend=?, month=?, season=? WHERE id=?",
                (tf["datetime"], tf["time_hour"], tf["day_of_week"], tf["is_weekend"], tf["month"], tf["season"], r["id"]),
            )
            n += 1
        fixed["future_datetime"] = n
    except Exception as e:
        notes.append(f"future dates: {e}")
    conn.commit()

    # 4. invalid or missing coordinates -> recover from area centroid, else clear invalid
    try:
        need_coords = will_fix_coords
        centroids = db.area_centroids() if need_coords else {}
        bad_where = (
            "lat IS NOT NULL AND lon IS NOT NULL AND (lat < -90 OR lat > 90 OR "
            "lon < -180 OR lon > 180 OR (lat = 0 AND lon = 0))"
        )
        if before_counts.get("invalid_coords", 0) > 0:
            conn.execute(f"UPDATE incidents SET lat=NULL, lon=NULL WHERE {bad_where}")
            conn.commit()
        missing_areas = []
        if before_counts.get("missing_coords", 0) > 0:
            missing_areas = conn.execute(
                "SELECT DISTINCT area FROM incidents WHERE (lat IS NULL OR lon IS NULL) AND area IS NOT NULL AND area != ''"
            ).fetchall()
        n = 0
        for r in missing_areas:
            area = r["area"]
            pt = centroids.get(area)
            if not pt:
                continue
            cur = conn.execute(
                "UPDATE incidents SET lat=?, lon=? WHERE area IS ? AND (lat IS NULL OR lon IS NULL)",
                (pt[0], pt[1], area),
            )
            n += cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
        conn.commit()
        fixed["missing_coords"] = n
        fixed["invalid_coords"] = 0
        # Rows with no location at all cannot be mapped; remove them instead of guessing.
        cur = conn.execute(
            "DELETE FROM incidents WHERE lat IS NULL OR lon IS NULL OR lat < -90 OR lat > 90 "
            "OR lon < -180 OR lon > 180 OR (lat = 0 AND lon = 0)"
        )
        fixed["dropped_unlocatable"] = max(0, cur.rowcount or 0)
    except Exception as e:
        notes.append(f"coords: {e}")
    conn.commit()

    # 4b. statistics rows with no numeric value
    try:
        fixed["stats_missing_value"] = 0
        if before_counts.get("stats_missing_value", 0) > 0:
            from ingest.unodc import numeric_value
            rows = conn.execute("SELECT id, raw FROM statistics WHERE value IS NULL").fetchall()
            recovered = 0
            for r in rows:
                try:
                    raw = json.loads(r["raw"] or "{}")
                except Exception:
                    raw = {}
                val = numeric_value(raw) if isinstance(raw, dict) else None
                if val is not None:
                    conn.execute("UPDATE statistics SET value=? WHERE id=?", (val, r["id"]))
                    recovered += 1
            cur = conn.execute("DELETE FROM statistics WHERE value IS NULL")
            removed = max(0, cur.rowcount or 0)
            fixed["stats_missing_value"] = recovered + removed
            fixed["stats_value_recovered"] = recovered
            fixed["stats_value_removed"] = removed
        conn.commit()
    except Exception as e:
        notes.append(f"statistics: {e}")
        conn.rollback()
    conn.commit()

    # 5. missing area / country / type labels
    try:
        fixed["missing_area"] = 0
        fixed["missing_country"] = 0
        fixed["missing_type"] = 0
        if before_counts.get("missing_area", 0) > 0:
            cur = conn.execute(
                "UPDATE incidents SET area = COALESCE(NULLIF(admin2,''), NULLIF(admin1,''), "
                "NULLIF(country,''), 'Unknown area') WHERE area IS NULL OR area = ''"
            )
            fixed["missing_area"] = max(0, cur.rowcount or 0)
        if before_counts.get("missing_country", 0) > 0:
            cur = conn.execute(
                "UPDATE incidents SET country = COALESCE(NULLIF(region,''), NULLIF(admin1,''), 'Unspecified') "
                "WHERE country IS NULL OR country = ''"
            )
            fixed["missing_country"] = max(0, cur.rowcount or 0)
        if before_counts.get("missing_type", 0) > 0:
            cur = conn.execute("UPDATE incidents SET incident_type = 'unspecified' WHERE incident_type IS NULL OR incident_type = ''")
            fixed["missing_type"] = max(0, cur.rowcount or 0)
    except Exception as e:
        notes.append(f"labels: {e}")
    conn.commit()

    # 6. missing ICCS category / cause -> taxonomy fill (grouped by type, fast)
    try:
        types = []
        if before_counts.get("missing_category", 0) > 0 or before_counts.get("missing_cause", 0) > 0:
            types = conn.execute(
                "SELECT DISTINCT incident_type FROM incidents WHERE incident_type IS NOT NULL AND "
                "(crime_category IS NULL OR crime_category = '' OR cause_primary IS NULL OR cause_primary = '')"
            ).fetchall()
        n_cat = 0
        for r in types:
            t = r["incident_type"]
            cat = taxonomy.classify_iccs(t, "")
            tags = taxonomy.infer_context_tags(t, "")
            cause = taxonomy.infer_cause(t, tags)
            motif = taxonomy.infer_motive(t, "")
            cur = conn.execute(
                "UPDATE incidents SET crime_category=?, cause_primary=?, motive=? "
                "WHERE incident_type IS ? AND (crime_category IS NULL OR crime_category = '' "
                "OR cause_primary IS NULL OR cause_primary = '')",
                (cat, cause, motif, t),
            )
            n_cat += max(0, cur.rowcount or 0)
        fixed["missing_category"] = n_cat
        fixed["missing_cause"] = n_cat
    except Exception as e:
        notes.append(f"taxonomy: {e}")
    conn.commit()

    # 7. rebuild area table from current incidents (for lookups) only after fixes
    try:
        incident_keys = ("duplicate_ids", "bad_datetime", "future_datetime",
                         "missing_area", "missing_country", "missing_type",
                         "missing_category", "missing_cause")
        if will_fix_coords or any(before_counts.get(k, 0) > 0 for k in incident_keys):
            conn.execute("DELETE FROM areas")
            conn.execute(
                "INSERT INTO areas (id, name, country, admin1, lat, lon) "
                "SELECT area, area, MAX(country), MAX(admin1), AVG(lat), AVG(lon) FROM incidents "
                "WHERE area IS NOT NULL AND area != '' GROUP BY area"
            )
            fixed["areas_rebuilt"] = 1
        else:
            fixed["areas_rebuilt"] = 0
    except Exception as e:
        notes.append(f"areas: {e}")
    conn.commit()
    conn.close()

    # 8. rarity recompute (set-based SQL) only when labels changed or tiers are missing
    try:
        touched = sum(int(fixed.get(k, 0) or 0) for k in (
            "missing_coords", "missing_area", "missing_type", "duplicate_ids"))
        if touched > 0 or db.count_missing_rarity() > 0:
            import rarity as rar
            fixed["rarity_rows"] = rar.apply_rarity_to_db("area")
        else:
            fixed["rarity_rows"] = 0
    except Exception as e:
        notes.append(f"rarity: {e}")

    after = run_checks()
    after_map = _sum_by_id(after)
    before_map = _sum_by_id(before)
    recovered = {k: max(0, v - after_map.get(k, 0)) for k, v in before_map.items()}
    fixed_report = {
        "recovered": recovered,
        "steps": fixed,
        "resolved_total": max(0, before["mismatch_total"] - after["mismatch_total"]),
        "remaining_total": after["mismatch_total"],
        "notes": notes,
        "duration_ms": int((time.time() - t0) * 1000),
    }
    status = "recovered" if after["mismatch_total"] < before["mismatch_total"] else "no_change"
    if after["mismatch_total"] == 0:
        status = "clean"
    log_id = db.add_repair_log(status, {
        "total": before["mismatch_total"], "checks": before_map,
    }, fixed_report, {
        "total": after["mismatch_total"], "checks": after_map,
    })
    return {"status": status, "log_id": log_id, "before": before, "after": after, "fixed": fixed_report}


def engine_status():
    cov = db.data_coverage()
    runs = db.get_model_runs(5)
    latest_model = runs[0] if runs else None
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "db": cov,
        "sources": db.get_sources(),
        "jobs": db.get_jobs(15),
        "model": latest_model,
        "model_runs": runs,
        "forecast": db.latest_run_info(),
        "repairs": db.get_repair_logs(8),
    }
