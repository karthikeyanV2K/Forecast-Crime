"""Street-level crime data from open city portals outside the UK.

Each city has its own field names. This module maps them to the common incident
schema. Rows without a usable map location or date are skipped.
"""
import csv, hashlib, json, os, sys, time
from datetime import datetime, timezone
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from ingest.base import Connector, make_incident, request_with_retry
import time_features

_MISSING = {"", "-", "(null)", "N/A", None}

CITY_SOURCES = {
    "chicago": {
        "source": "chicago_crime", "label": "Chicago", "country": "United States",
        "admin1": "Illinois", "admin2": "Chicago", "kind": "socrata",
        "domain": "data.cityofchicago.org", "dataset_id": "ijzp-q8t2",
        "where": "date >= '{since}T00:00:00' AND latitude IS NOT NULL",
        "order": "date DESC",
        "id": ["id"], "datetime": ["date"], "lat": ["latitude"], "lon": ["longitude"],
        "type": ["primary_type"], "area": ["district", "ward", "community_area"],
        "text": ["description"], "area_prefix": "District ",
    },
    "newyork": {
        "source": "nyc_crime", "label": "New York", "country": "United States",
        "admin1": "New York", "admin2": "New York City", "kind": "socrata",
        "domain": "data.cityofnewyork.us", "dataset_id": "5uac-w243",
        "where": "cmplnt_fr_dt >= '{since}T00:00:00' AND latitude > 0",
        "order": "cmplnt_fr_dt DESC",
        "id": ["cmplnt_num", "ky_cd", "pd_cd"], "datetime": ["cmplnt_fr_dt"],
        "time_field": "cmplnt_fr_tm",
        "lat": ["latitude"], "lon": ["longitude"],
        "type": ["ofns_desc"], "area": ["boro_nm"], "text": ["pd_desc"],
    },
    "sanfrancisco": {
        "source": "sf_crime", "label": "San Francisco", "country": "United States",
        "admin1": "California", "admin2": "San Francisco", "kind": "socrata",
        "domain": "data.sf.gov", "dataset_id": "wg3w-h783",
        "where": "incident_datetime >= '{since}T00:00:00' AND latitude IS NOT NULL",
        "order": "incident_datetime DESC",
        "id": ["row_id"], "datetime": ["incident_datetime"],
        "lat": ["latitude"], "lon": ["longitude"],
        "type": ["incident_category"], "area": ["analysis_neighborhood", "police_district"],
        "text": ["incident_description", "incident_subcategory"],
    },
    "seattle": {
        "source": "seattle_crime", "label": "Seattle", "country": "United States",
        "admin1": "Washington", "admin2": "Seattle", "kind": "socrata",
        "domain": "data.seattle.gov", "dataset_id": "tazs-3rd5",
        "where": "offense_date >= '{since}T00:00:00' AND latitude IS NOT NULL",
        "order": "offense_date DESC",
        "id": ["offense_id", "report_number"], "datetime": ["offense_date"],
        "lat": ["latitude"], "lon": ["longitude"],
        "type": ["nibrs_offense_code_description", "offense_sub_category"],
        "area": ["neighborhood", "precinct"], "text": ["offense_category"],
    },
    "boston": {
        "source": "boston_crime", "label": "Boston", "country": "United States",
        "admin1": "Massachusetts", "admin2": "Boston", "kind": "ckan",
        "base_url": "https://data.boston.gov",
        "resource_id": "b973d8cb-eeb2-4e7e-99da-c92938efc9c0",
        "sql_where": "\"Lat\" IS NOT NULL AND \"OCCURRED_ON_DATE\" >= '{since}'",
        "sql_order": "\"OCCURRED_ON_DATE\" DESC",
        "id": ["INCIDENT_NUMBER", "OFFENSE_CODE"], "datetime": ["OCCURRED_ON_DATE"],
        "lat": ["Lat"], "lon": ["Long"],
        "type": ["OFFENSE_DESCRIPTION", "OFFENSE_CODE_GROUP"],
        "area": ["DISTRICT"], "text": ["STREET"],
    },
    "dallas": {
        "source": "dallas_crime", "label": "Dallas", "country": "United States",
        "admin1": "Texas", "admin2": "Dallas", "kind": "socrata",
        "domain": "www.dallasopendata.com", "dataset_id": "qv6i-rri7",
        "where": "date1 >= '{since}T00:00:00' AND geocoded_column IS NOT NULL",
        "order": "date1 DESC",
        "id": ["servnumid", "incidentnum"], "datetime": ["date1"],
        "lat": [("geocoded_column", "latitude")], "lon": [("geocoded_column", "longitude")],
        "type": ["offincident", "ucr_offense"], "area": ["division", "district"],
        "text": ["incident_address", "premise"],
    },
    "toronto": {
        "source": "toronto_crime", "label": "Toronto", "country": "Canada",
        "admin1": "Ontario", "admin2": "Toronto", "kind": "csv_tail",
        "url": "https://ckan0.cf.opendata.inter.prod-toronto.ca/dataset/major-crime-indicators/"
               "resource/8084057c-b2da-486c-b517-38f4e314b820/download/major-crime-indicators.csv",
        "id": ["EVENT_UNIQUE_ID"], "datetime": ["OCC_DATE"],
        "lat": ["LAT_WGS84"], "lon": ["LONG_WGS84"],
        "type": ["MCI_CATEGORY", "OFFENCE"], "area": ["NEIGHBOURHOOD_158", "DIVISION"],
        "text": ["PREMISES_TYPE", "LOCATION_TYPE"],
    },
}


def _get_path(raw, path):
    if isinstance(path, (tuple, list)):
        cur = raw
        for p in path:
            if not isinstance(cur, dict):
                return None
            cur = cur.get(p)
        return cur
    return raw.get(path) if isinstance(raw, dict) else None


def _first(raw, paths):
    for p in paths or ():
        v = _get_path(raw, p)
        if v not in _MISSING:
            return v
    return None


def _clean_area(cfg, raw):
    val = _first(raw, cfg.get("area"))
    label = cfg["label"]
    if val is None:
        return label
    s = str(val).strip()
    if cfg.get("area_prefix"):
        try:
            s = cfg["area_prefix"] + str(int(float(s)))
        except (ValueError, TypeError):
            s = cfg["area_prefix"] + s
    return f"{label} - {s}" if s else label


def normalize_row(city_key, raw):
    cfg = CITY_SOURCES[city_key]
    if not isinstance(raw, dict):
        return None
    dt = time_features.parse_dt(_first(raw, cfg.get("datetime")))
    if dt is None:
        return None
    t = raw.get(cfg.get("time_field")) if cfg.get("time_field") else None
    if t:
        try:
            hh, mm, ss = (int(x) for x in str(t).split(":")[:3])
            dt = dt.replace(hour=hh, minute=mm, second=ss)
        except (ValueError, TypeError):
            pass
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if dt > now:
        return None
    try:
        lat = float(_first(raw, cfg.get("lat")))
        lon = float(_first(raw, cfg.get("lon")))
    except (TypeError, ValueError):
        return None
    if abs(lat) > 90 or abs(lon) > 180 or (lat == 0 and lon == 0):
        return None
    itype = _first(raw, cfg.get("type"))
    itype = str(itype).strip().lower() if itype is not None else "unknown"
    if not itype:
        itype = "unknown"
    sid_parts = []
    for p in cfg.get("id", []):
        v = _get_path(raw, p)
        if v not in (None, ""):
            sid_parts.append(str(v))
    source_id = "-".join(sid_parts) if sid_parts else hashlib.md5(
        json.dumps(raw, sort_keys=True, default=str).encode()).hexdigest()
    text = " ".join(str(_get_path(raw, p)) for p in cfg.get("text", [])
                    if _get_path(raw, p) not in _MISSING)
    return make_incident(
        source=cfg["source"], source_id=source_id,
        datetime=dt.strftime("%Y-%m-%d %H:%M:%S"),
        lat=lat, lon=lon, area=_clean_area(cfg, raw),
        country=cfg["country"], admin1=cfg.get("admin1"), admin2=cfg.get("admin2"),
        incident_type=itype, raw=raw, text=text,
    )


def _fetch_socrata(cfg, since, limit, page_size=10000):
    url = f"https://{cfg['domain']}/resource/{cfg['dataset_id']}.json"
    where = cfg.get("where", "").format(since=since) if cfg.get("where") else None
    out, offset = [], 0
    while len(out) < limit:
        n = min(page_size, limit - len(out))
        params = {"$limit": n, "$offset": offset}
        if where:
            params["$where"] = where
        if cfg.get("order"):
            params["$order"] = cfg["order"]
        r = request_with_retry("GET", url, params=params, timeout=120, retries=3, backoff=2.0)
        batch = r.json()
        if not isinstance(batch, list) or not batch:
            break
        out.extend(batch)
        if len(batch) < n:
            break
        offset += len(batch)
        time.sleep(0.3)
    return out[:limit]


def _fetch_ckan(cfg, since, limit, page_size=10000):
    url = cfg["base_url"].rstrip("/") + "/api/3/action/datastore_search_sql"
    where = cfg["sql_where"].format(since=since)
    order = cfg.get("sql_order") or ""
    out, offset = [], 0
    while len(out) < limit:
        n = min(page_size, limit - len(out))
        sql = (f'SELECT * FROM "{cfg["resource_id"]}" WHERE {where} '
               f'{("ORDER BY " + order) if order else ""} LIMIT {n} OFFSET {offset}')
        r = request_with_retry("GET", url, params={"sql": sql}, timeout=120, retries=3, backoff=2.0)
        rows = ((r.json() or {}).get("result") or {}).get("records") or []
        if not rows:
            break
        out.extend(rows)
        if len(rows) < n:
            break
        offset += len(rows)
        time.sleep(0.3)
    return out[:limit]


def _fetch_csv_tail(cfg, since, limit):
    since_dt = time_features.parse_dt(since)
    rows = []
    for tail_bytes in (25_000_000, None):
        rows = []
        try:
            headers = {"Range": f"bytes=-{tail_bytes}"} if tail_bytes else {}
            r = request_with_retry("GET", cfg["url"], headers=headers, timeout=180, retries=2, backoff=2.0, stream=True)
            r.encoding = "utf-8"
            header = None
            first = True
            for line in r.iter_lines(decode_unicode=True):
                if not line:
                    continue
                if first:
                    first = False
                    if tail_bytes and not line.startswith("_id,"):
                        continue
                    header = next(csv.reader([line]))
                    continue
                try:
                    vals = next(csv.reader([line]))
                except Exception:
                    continue
                if not header or len(vals) < len(header):
                    continue
                rec = dict(zip(header, vals))
                dt = time_features.parse_dt(rec.get("OCC_DATE"))
                if dt is None or (since_dt and dt < since_dt):
                    continue
                rows.append(rec)
                if len(rows) >= limit:
                    break
            r.close()
            if rows:
                break
        except Exception:
            if tail_bytes is None:
                raise
    return rows[:limit]


_FETCHERS = {"socrata": _fetch_socrata, "ckan": _fetch_ckan, "csv_tail": _fetch_csv_tail}


def fetch_city(city_key, since="2025-01-01", limit=30000):
    cfg = CITY_SOURCES[city_key]
    return _FETCHERS[cfg["kind"]](cfg, since, limit)


class OpenCrimeConnector(Connector):
    name = "open_crime"

    def fetch(self, city="chicago", since="2025-01-01", limit=5000, **kwargs):
        if city not in CITY_SOURCES:
            raise ValueError(f"unknown city: {city}; choose from {', '.join(CITY_SOURCES)}")
        return fetch_city(city, since=since, limit=int(limit))

    def run(self, city="chicago", since="2025-01-01", limit=5000, **kwargs):
        import db
        cfg = CITY_SOURCES[city]
        job_id = db.add_job(f"ingest:{self.name}", details={"city": city, "since": since, "limit": limit})
        try:
            raws = self.fetch(city=city, since=since, limit=limit)
            incs = [normalize_row(city, r) for r in raws]
            incs = [x for x in incs if x]
            n = db.insert_incidents_bulk(incs) if incs else 0
            try:
                import rarity
                rarity.apply_rarity_to_db("area")
            except Exception:
                pass
            db.finish_job(job_id, "done", {"inserted": n, "fetched": len(raws)})
            db.upsert_source(cfg["source"], self.name, {"city": city, "since": since}, "ok")
            return {"inserted": n, "fetched": len(raws), "job_id": job_id, "city": city}
        except Exception as e:
            db.finish_job(job_id, "error", {"error": str(e)})
            db.upsert_source(cfg["source"], self.name, {"city": city}, f"error: {e}")
            raise
