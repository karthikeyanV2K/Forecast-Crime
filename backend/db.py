import os, json, sqlite3, uuid
from datetime import datetime, timezone, timedelta

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data")
DB_PATH = os.path.join(DATA_DIR, "crime_engine.db")
os.makedirs(DATA_DIR, exist_ok=True)

SCHEMA = """
CREATE TABLE IF NOT EXISTS incidents (
  id TEXT PRIMARY KEY,
  source TEXT,
  source_id TEXT,
  event_type TEXT DEFAULT 'crime',
  datetime TEXT,
  datetime_precision TEXT,
  tz_offset TEXT,
  lat REAL,
  lon REAL,
  area TEXT,
  country TEXT,
  admin1 TEXT,
  admin2 TEXT,
  region TEXT,
  incident_type TEXT,
  crime_category TEXT,
  iccs_codes TEXT,
  cause_primary TEXT,
  cause_secondary TEXT,
  cause_evidence TEXT,
  cause_confidence REAL,
  context_tags TEXT,
  motive TEXT,
  time_hour INTEGER,
  day_of_week INTEGER,
  is_weekend INTEGER,
  month INTEGER,
  season TEXT,
  is_holiday INTEGER,
  duration_minutes INTEGER,
  datetime_end TEXT,
  occurrence_dates TEXT,
  severity TEXT,
  severity_score INTEGER,
  deaths INTEGER,
  injured INTEGER,
  victims_count INTEGER,
  property_loss REAL,
  attempted INTEGER,
  rarity_tier TEXT,
  rarity_baseline TEXT,
  verified INTEGER DEFAULT 0,
  raw TEXT,
  ingested_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_inc_datetime ON incidents(datetime);
CREATE INDEX IF NOT EXISTS idx_inc_area ON incidents(area);
CREATE INDEX IF NOT EXISTS idx_inc_cat ON incidents(crime_category);
CREATE INDEX IF NOT EXISTS idx_inc_source ON incidents(source);
CREATE INDEX IF NOT EXISTS idx_inc_area_type ON incidents(area, incident_type);

CREATE TABLE IF NOT EXISTS areas (
  id TEXT PRIMARY KEY,
  name TEXT,
  country TEXT,
  admin1 TEXT,
  lat REAL,
  lon REAL,
  population REAL,
  notes TEXT
);

CREATE TABLE IF NOT EXISTS forecasts (
  id TEXT PRIMARY KEY,
  run_id TEXT,
  model TEXT,
  area TEXT,
  date TEXT,
  predicted_count REAL,
  low REAL,
  high REAL,
  risk TEXT,
  lat REAL,
  lon REAL,
  created_at TEXT
);

CREATE TABLE IF NOT EXISTS alerts (
  id TEXT PRIMARY KEY,
  forecast_id TEXT,
  area TEXT,
  date TEXT,
  level TEXT,
  message TEXT,
  created_at TEXT,
  acknowledged INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS news_verifications (
  id TEXT PRIMARY KEY,
  area TEXT,
  query TEXT,
  article_count INTEGER,
  verified INTEGER,
  articles TEXT,
  created_at TEXT
);

CREATE TABLE IF NOT EXISTS sources (
  id TEXT PRIMARY KEY,
  name TEXT,
  connector TEXT,
  config TEXT,
  last_run TEXT,
  status TEXT
);

CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY,
  type TEXT,
  status TEXT,
  started_at TEXT,
  finished_at TEXT,
  details TEXT
);

CREATE TABLE IF NOT EXISTS statistics (
  id TEXT PRIMARY KEY,
  source TEXT,
  region TEXT,
  country TEXT,
  admin1 TEXT,
  period TEXT,
  metric TEXT,
  value REAL,
  unit TEXT,
  raw TEXT,
  ingested_at TEXT
);

CREATE TABLE IF NOT EXISTS backfill_state (
  id TEXT PRIMARY KEY,
  source TEXT,
  status TEXT,
  done_units INTEGER DEFAULT 0,
  total_units INTEGER DEFAULT 0,
  rows_added INTEGER DEFAULT 0,
  cursor TEXT,
  message TEXT,
  started_at TEXT,
  updated_at TEXT,
  details TEXT
);

CREATE TABLE IF NOT EXISTS repair_log (
  id TEXT PRIMARY KEY,
  status TEXT,
  before_json TEXT,
  fixed_json TEXT,
  after_json TEXT,
  created_at TEXT
);

CREATE TABLE IF NOT EXISTS model_runs (
  id TEXT PRIMARY KEY,
  run_id TEXT,
  model TEXT,
  rows_trained INTEGER,
  areas INTEGER,
  window_days INTEGER,
  horizon_days INTEGER,
  details TEXT,
  created_at TEXT
);
"""

INCIDENT_COLS = [
    "id", "source", "source_id", "event_type", "datetime", "datetime_precision",
    "tz_offset", "lat", "lon", "area", "country", "admin1", "admin2", "region",
    "incident_type", "crime_category", "iccs_codes", "cause_primary",
    "cause_secondary", "cause_evidence", "cause_confidence", "context_tags",
    "motive", "time_hour", "day_of_week", "is_weekend", "month", "season",
    "is_holiday", "duration_minutes", "datetime_end", "occurrence_dates",
    "severity", "severity_score", "deaths", "injured", "victims_count",
    "property_loss", "attempted", "rarity_tier", "rarity_baseline", "verified",
    "raw", "ingested_at",
]
JSON_COLS = ("iccs_codes", "cause_secondary", "context_tags", "raw", "occurrence_dates")

STAT_COLS = ["id", "source", "region", "country", "admin1", "period", "metric",
             "value", "unit", "raw", "ingested_at"]


def get_conn():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA busy_timeout=60000")
        conn.execute("PRAGMA synchronous=NORMAL")
    except Exception:
        pass
    return conn


def _migrate(conn):
    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(incidents)").fetchall()}
    except Exception:
        cols = set()
    additions = [
        ("datetime_end", "TEXT"),
        ("occurrence_dates", "TEXT"),
    ]
    for col, typ in additions:
        if col not in cols:
            try:
                conn.execute(f"ALTER TABLE incidents ADD COLUMN {col} {typ}")
            except Exception:
                pass
    try:
        fcols = {r[1] for r in conn.execute("PRAGMA table_info(forecasts)").fetchall()}
        for col in ("lat", "lon"):
            if col not in fcols:
                conn.execute(f"ALTER TABLE forecasts ADD COLUMN {col} REAL")
    except Exception:
        pass
    # Remove duplicate source records (same source + source_id), keep the newest row.
    try:
        conn.execute(
            "DELETE FROM incidents WHERE source_id IS NOT NULL AND source_id != '' AND rowid NOT IN ("
            "SELECT MAX(rowid) FROM incidents WHERE source_id IS NOT NULL AND source_id != '' "
            "GROUP BY source, source_id)"
        )
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_inc_source_sid ON incidents(source, source_id) "
            "WHERE source_id IS NOT NULL AND source_id != ''"
        )
    except Exception:
        pass
    for idx_sql in (
        "CREATE INDEX IF NOT EXISTS idx_inc_country_type ON incidents(country, incident_type)",
        "CREATE INDEX IF NOT EXISTS idx_inc_type ON incidents(incident_type)",
        "CREATE INDEX IF NOT EXISTS idx_inc_dt_area ON incidents(datetime, area)",
        "CREATE INDEX IF NOT EXISTS idx_stats_source ON statistics(source)",
    ):
        try:
            conn.execute(idx_sql)
        except Exception:
            pass


def init_db():
    conn = get_conn()
    try:
        conn.execute("PRAGMA journal_mode=WAL")
    except Exception:
        pass
    conn.executescript(SCHEMA)
    _migrate(conn)
    conn.commit()
    conn.close()


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def row_to_dict(row):
    if row is None:
        return None
    d = dict(row)
    for k in ("iccs_codes", "cause_secondary", "context_tags", "raw", "occurrence_dates"):
        if d.get(k):
            try:
                d[k] = json.loads(d[k])
            except Exception:
                pass
    return d


def _incident_values(inc):
    d = dict(inc)
    if not d.get("id"):
        d["id"] = str(uuid.uuid4())
    if not d.get("ingested_at"):
        d["ingested_at"] = now_iso()
    for k in JSON_COLS:
        v = d.get(k)
        if isinstance(v, (list, dict)):
            d[k] = json.dumps(v, separators=(",", ":"), ensure_ascii=False)
    return [d.get(c) for c in INCIDENT_COLS]


def insert_incident(inc):
    conn = get_conn()
    vals = _incident_values(inc)
    placeholders = ",".join("?" for _ in INCIDENT_COLS)
    conn.execute(
        f"INSERT OR REPLACE INTO incidents ({','.join(INCIDENT_COLS)}) VALUES ({placeholders})",
        vals,
    )
    conn.commit()
    conn.close()
    return vals[0]


def insert_incidents_bulk(rows, chunk=5000):
    """Fast bulk insert for large historical ingestion. Returns inserted count."""
    conn = get_conn()
    try:
        conn.execute("PRAGMA synchronous=OFF")
    except Exception:
        pass
    sql = (
        f"INSERT OR REPLACE INTO incidents ({','.join(INCIDENT_COLS)}) "
        f"VALUES ({','.join('?' for _ in INCIDENT_COLS)})"
    )
    n = 0
    buf = []
    for inc in rows:
        buf.append(_incident_values(inc))
        if len(buf) >= chunk:
            conn.executemany(sql, buf)
            conn.commit()
            n += len(buf)
            buf = []
    if buf:
        conn.executemany(sql, buf)
        conn.commit()
        n += len(buf)
    conn.close()
    return n


def all_incidents(limit=None, offset=0):
    conn = get_conn()
    q = "SELECT * FROM incidents ORDER BY datetime, id"
    if limit:
        q += f" LIMIT {int(limit)} OFFSET {int(offset)}"
    rows = conn.execute(q).fetchall()
    conn.close()
    return [row_to_dict(r) for r in rows]


_INCIDENT_FILTERS = ("area", "crime_category", "source", "event_type", "rarity_tier")


class IncidentPageTooLarge(ValueError):
    pass


def query_incident_page(limit=500, offset=0, columns=None, byte_budget=1_000_000, **filters):
    """A bounded, consistently ordered page and its matching total.

    Count and rows share a SQLite read transaction. Do not fetch the entire
    page into memory before enforcing a UTF-8 response budget.
    """
    where, params = [], []
    for col in _INCIDENT_FILTERS:
        if filters.get(col):
            where.append(f"{col} = ?")
            params.append(filters[col])
    where_sql = " WHERE " + " AND ".join(where) if where else ""
    if columns is not None and not all(c in INCIDENT_COLS for c in columns):
        raise ValueError("Invalid export columns")
    projection = ", ".join(columns) if columns else "*"
    q = f"SELECT {projection} FROM incidents{where_sql} ORDER BY datetime, id LIMIT ? OFFSET ?"
    conn = get_conn()
    try:
        conn.execute("BEGIN")
        total = conn.execute("SELECT COUNT(*) FROM incidents" + where_sql, params).fetchone()[0]
        rows, used = [], 0
        for raw in conn.execute(q, (*params, int(limit), int(offset))):
            row = row_to_dict(raw)
            size = len(json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) + 1
            if used + size > byte_budget:
                if not rows:
                    raise IncidentPageTooLarge("A record exceeds the page byte budget; use CSV for selected fields")
                break
            rows.append(row)
            used += size
    finally:
        conn.close()
    return rows, total


def query_incidents(limit=500, offset=0, **filters):
    return query_incident_page(limit=limit, offset=offset, **filters)[0]


def count_incidents():
    conn = get_conn()
    n = conn.execute("SELECT COUNT(*) FROM incidents").fetchone()[0]
    conn.close()
    return n


def clear_incidents():
    conn = get_conn()
    conn.execute("DELETE FROM incidents")
    conn.commit()
    conn.close()


def incidents_by_area():
    conn = get_conn()
    rows = conn.execute("SELECT area, COUNT(*) as n FROM incidents GROUP BY area").fetchall()
    conn.close()
    return {r["area"]: r["n"] for r in rows}


def distinct_values(col):
    allowed = {"area", "country", "source", "incident_type", "crime_category", "rarity_tier", "event_type"}
    if col not in allowed:
        raise ValueError("column not allowed")
    conn = get_conn()
    rows = conn.execute(f"SELECT DISTINCT {col} FROM incidents WHERE {col} IS NOT NULL").fetchall()
    conn.close()
    return [r[0] for r in rows]


_coverage_cache = {"ts": 0.0, "data": None}


def data_coverage(force=False):
    import time as _time
    now = _time.time()
    if not force and _coverage_cache["data"] is not None and now - _coverage_cache["ts"] < 25:
        return dict(_coverage_cache["data"])
    conn = get_conn()
    r = conn.execute(
        "SELECT COUNT(*) total, MIN(datetime) min_dt, MAX(datetime) max_dt, "
        "COUNT(DISTINCT country) countries, COUNT(DISTINCT area) areas, "
        "COUNT(DISTINCT source) sources FROM incidents"
    ).fetchone()
    stats = conn.execute("SELECT COUNT(*) FROM statistics").fetchone()[0]
    conn.close()
    data = {
        "total": r["total"], "statistics": stats,
        "min_datetime": r["min_dt"], "max_datetime": r["max_dt"],
        "countries": r["countries"], "areas": r["areas"], "sources": r["sources"],
    }
    _coverage_cache["ts"] = now
    _coverage_cache["data"] = data
    return dict(data)


_SUMMARY_COLS = [
    ("by_type", "incident_type", 30),
    ("by_cause", "cause_primary", 20),
    ("by_category", "crime_category", 20),
    ("by_severity", "severity", 10),
    ("by_event_type", "event_type", 15),
    ("by_source", "source", 25),
    ("by_country", "country", 30),
]


def summary_aggregates():
    """Aggregate counts with SQL (fast for large tables)."""
    conn = get_conn()
    out = data_coverage()
    for key, col, lim in _SUMMARY_COLS:
        rows = conn.execute(
            f"SELECT {col} AS k, COUNT(*) c FROM incidents GROUP BY {col} ORDER BY c DESC LIMIT ?",
            (lim,),
        ).fetchall()
        out[key] = {(str(r["k"]) if r["k"] is not None else "null"): int(r["c"]) for r in rows}
    out["top_areas"] = []
    out["by_area"] = {}
    out["by_rarity"] = {}
    out["by_month"] = {}
    out["by_hour"] = {}
    conn.close()
    return out


def trend_series(freq="M", area=None, start=None, end=None):
    conn = get_conn()
    f = (freq or "D").upper()[:1]
    if f == "Y":
        expr = "substr(datetime,1,4)"
    elif f == "M":
        expr = "substr(datetime,1,7)"
    elif f == "W":
        expr = "strftime('%Y-W%W', datetime)"
    else:
        expr = "substr(datetime,1,10)"
    where = ["datetime IS NOT NULL", "datetime != ''"]
    params = []
    if area:
        where.append("area = ?")
        params.append(area)
    if start:
        where.append("datetime >= ?")
        params.append(start)
    if end:
        where.append("datetime <= ?")
        params.append(end)
    q = (f"SELECT {expr} AS d, COUNT(*) AS c FROM incidents WHERE {' AND '.join(where)} "
         "GROUP BY d ORDER BY d")
    rows = conn.execute(q, params).fetchall()
    conn.close()
    return [{"date": r["d"], "count": int(r["c"])} for r in rows if r["d"]]


def map_incidents(limit=400, days=None, source=None):
    conn = get_conn()
    where = [
        "lat IS NOT NULL", "lon IS NOT NULL",
        "lat BETWEEN -90 AND 90", "lon BETWEEN -180 AND 180",
        "NOT (lat = 0 AND lon = 0)",
        "area IS NOT NULL", "area != ''",
    ]
    params = []
    if days:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=int(days))).strftime("%Y-%m-%d")
        where.append("datetime >= ?")
        params.append(cutoff)
    if source:
        where.append("source = ?")
        params.append(source)
    q = (
        "SELECT id, datetime, lat, lon, area, country, incident_type, source, "
        "severity, crime_category, rarity_tier FROM incidents "
        f"WHERE {' AND '.join(where)} ORDER BY datetime DESC LIMIT ?"
    )
    params.append(int(limit))
    rows = conn.execute(q, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def forecast_source_rows(window_days=365, end_date=None):
    """Rows needed for forecasting, restricted to a recent window."""
    conn = get_conn()
    where = ["area IS NOT NULL", "area != ''", "datetime IS NOT NULL", "datetime != ''"]
    params = []
    end = datetime.fromisoformat(str(end_date)).date() if end_date else datetime.now(timezone.utc).date()
    where.extend(["datetime < ?", "COALESCE(source, '') != 'uk_police'",
                  "COALESCE(datetime_precision, '') NOT IN ('month','year','month_only','year_only')",
                  "length(datetime) >= 10"])
    params.append((end + timedelta(days=1)).isoformat())
    if window_days and int(window_days) > 0:
        where.append("datetime >= ?")
        params.append((end - timedelta(days=int(window_days)-1)).isoformat())
    q = (
        "SELECT area, incident_type, datetime, lat, lon FROM incidents "
        f"WHERE {' AND '.join(where)}"
    )
    rows = conn.execute(q, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def insert_forecast(run_id, model, rows):
    conn = get_conn()
    ts = now_iso()
    data = [
        (
            str(uuid.uuid4()), run_id, model, r["area"], r["date"],
            r["predicted_count"], r["low"], r["high"], r["risk"],
            r.get("lat"), r.get("lon"), ts,
        )
        for r in rows
    ]
    conn.executemany(
        "INSERT INTO forecasts (id,run_id,model,area,date,predicted_count,low,high,risk,lat,lon,created_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        data,
    )
    conn.commit()
    conn.close()


def get_forecasts(run_id=None, limit=1000):
    conn = get_conn()
    if run_id:
        rows = conn.execute("SELECT * FROM forecasts WHERE run_id=? ORDER BY area,date", (run_id,)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM forecasts ORDER BY created_at DESC, area, date LIMIT ?", (limit,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def latest_forecast_rows(limit=3000):
    rid = latest_run_id()
    if not rid:
        return [], None
    conn = get_conn()
    rows = conn.execute(
        "SELECT area, date, predicted_count, low, high, risk, lat, lon FROM forecasts "
        "WHERE run_id=? ORDER BY predicted_count DESC LIMIT ?",
        (rid, int(limit)),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows], rid


def latest_run_id():
    conn = get_conn()
    r = conn.execute("SELECT run_id FROM forecasts ORDER BY created_at DESC LIMIT 1").fetchone()
    conn.close()
    return r["run_id"] if r else None


def latest_run_info():
    conn = get_conn()
    r = conn.execute(
        "SELECT run_id, model, COUNT(*) rows, MIN(created_at) created_at, MAX(date) last_date "
        "FROM forecasts GROUP BY run_id ORDER BY created_at DESC LIMIT 1"
    ).fetchone()
    conn.close()
    return dict(r) if r else None


def insert_alerts(rows):
    conn = get_conn()
    for r in rows:
        conn.execute(
            "INSERT INTO alerts (id,forecast_id,area,date,level,message,created_at) VALUES (?,?,?,?,?,?,?)",
            (str(uuid.uuid4()), r.get("forecast_id"), r["area"], r["date"], r.get("level", "medium"), r.get("message", ""), now_iso()),
        )
    conn.commit()
    conn.close()


def get_alerts(limit=500):
    conn = get_conn()
    rows = conn.execute("SELECT * FROM alerts ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def insert_news_verification(area, query, article_count, verified, articles):
    conn = get_conn()
    conn.execute(
        "INSERT INTO news_verifications (id,area,query,article_count,verified,articles,created_at) VALUES (?,?,?,?,?,?,?)",
        (str(uuid.uuid4()), area, query, article_count, 1 if verified else 0, json.dumps(articles), now_iso()),
    )
    conn.commit()
    conn.close()


def get_news_verifications(limit=100):
    conn = get_conn()
    rows = conn.execute("SELECT * FROM news_verifications ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
    conn.close()
    out = []
    for r in rows:
        d = dict(r)
        if d.get("articles"):
            try:
                d["articles"] = json.loads(d["articles"])
            except Exception:
                pass
        out.append(d)
    return out


def upsert_source(name, connector, config, status="ok"):
    conn = get_conn()
    sid = name
    conn.execute(
        "INSERT INTO sources (id,name,connector,config,last_run,status) VALUES (?,?,?,?,?,?) "
        "ON CONFLICT(id) DO UPDATE SET config=excluded.config,last_run=excluded.last_run,status=excluded.status",
        (sid, name, connector, json.dumps(config), now_iso(), status),
    )
    conn.commit()
    conn.close()


def get_sources():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM sources").fetchall()
    conn.close()
    out = []
    for r in rows:
        d = dict(r)
        if d.get("config"):
            try:
                d["config"] = json.loads(d["config"])
            except Exception:
                pass
        out.append(d)
    return out


def add_job(jtype, status="running", details=None):
    jid = str(uuid.uuid4())
    conn = get_conn()
    conn.execute(
        "INSERT INTO jobs (id,type,status,started_at,details) VALUES (?,?,?,?,?)",
        (jid, jtype, status, now_iso(), json.dumps(details) if details else None),
    )
    conn.commit()
    conn.close()
    return jid


def finish_job(jid, status="done", details=None):
    conn = get_conn()
    conn.execute(
        "UPDATE jobs SET status=?, finished_at=?, details=COALESCE(?,details) WHERE id=?",
        (status, now_iso(), json.dumps(details) if details else None, jid),
    )
    conn.commit()
    conn.close()


def get_jobs(limit=50):
    conn = get_conn()
    rows = conn.execute("SELECT * FROM jobs ORDER BY started_at DESC LIMIT ?", (limit,)).fetchall()
    conn.close()
    out = []
    for r in rows:
        d = dict(r)
        if d.get("details"):
            try:
                d["details"] = json.loads(d["details"])
            except Exception:
                pass
        out.append(d)
    return out


def insert_statistic(source, region=None, country=None, admin1=None, period=None, metric=None, value=None, unit=None, raw=None):
    conn = get_conn()
    conn.execute(
        "INSERT INTO statistics (id,source,region,country,admin1,period,metric,value,unit,raw,ingested_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (str(uuid.uuid4()), source, region, country, admin1, period, metric, value, unit, json.dumps(raw) if raw else None, now_iso()),
    )
    conn.commit()
    conn.close()


def insert_statistics_bulk(rows, chunk=5000):
    conn = get_conn()
    try:
        conn.execute("PRAGMA synchronous=OFF")
    except Exception:
        pass
    sql = f"INSERT INTO statistics ({','.join(STAT_COLS)}) VALUES ({','.join('?' for _ in STAT_COLS)})"
    ts = now_iso()
    buf = []
    n = 0

    def flush():
        nonlocal n, buf
        if buf:
            conn.executemany(sql, buf)
            conn.commit()
            n += len(buf)
            buf = []

    for r in rows:
        raw = r.get("raw")
        buf.append([
            str(uuid.uuid4()), r.get("source"), r.get("region"), r.get("country"),
            r.get("admin1"), r.get("period"), r.get("metric"), r.get("value"),
            r.get("unit"), json.dumps(raw, separators=(",", ":")) if raw else None, ts,
        ])
        if len(buf) >= chunk:
            flush()
    flush()
    conn.close()
    return n


def get_statistics(source=None, limit=1000):
    conn = get_conn()
    if source:
        rows = conn.execute("SELECT * FROM statistics WHERE source=? ORDER BY ingested_at DESC LIMIT ?", (source, limit)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM statistics ORDER BY ingested_at DESC LIMIT ?", (limit,)).fetchall()
    conn.close()
    out = []
    for r in rows:
        d = dict(r)
        if d.get("raw"):
            try:
                d["raw"] = json.loads(d["raw"])
            except Exception:
                pass
        out.append(d)
    return out


# ---------------- backfill / recovery / model tracking ----------------

def save_backfill(source, status, done_units=0, total_units=0, rows_added=0,
                  cursor=None, message=None, started_at=None, details=None, bid=None):
    bid = bid or source
    conn = get_conn()
    conn.execute(
        "INSERT INTO backfill_state (id,source,status,done_units,total_units,rows_added,cursor,message,started_at,updated_at,details) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(id) DO UPDATE SET status=excluded.status, done_units=excluded.done_units, "
        "total_units=excluded.total_units, rows_added=excluded.rows_added, cursor=excluded.cursor, "
        "message=excluded.message, started_at=COALESCE(backfill_state.started_at, excluded.started_at), "
        "updated_at=excluded.updated_at, details=excluded.details",
        (bid, source, status, int(done_units), int(total_units), int(rows_added), cursor,
         message, started_at or now_iso(), now_iso(), json.dumps(details) if details is not None else None),
    )
    conn.commit()
    conn.close()


def get_backfills():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM backfill_state ORDER BY updated_at DESC").fetchall()
    conn.close()
    out = []
    for r in rows:
        d = dict(r)
        if d.get("details"):
            try:
                d["details"] = json.loads(d["details"])
            except Exception:
                pass
        out.append(d)
    return out


def add_repair_log(status, before, fixed, after):
    rid = str(uuid.uuid4())
    conn = get_conn()
    conn.execute(
        "INSERT INTO repair_log (id,status,before_json,fixed_json,after_json,created_at) VALUES (?,?,?,?,?,?)",
        (rid, status, json.dumps(before), json.dumps(fixed), json.dumps(after), now_iso()),
    )
    conn.commit()
    conn.close()
    return rid


def get_repair_logs(limit=15):
    conn = get_conn()
    rows = conn.execute("SELECT * FROM repair_log ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
    conn.close()
    out = []
    for r in rows:
        d = dict(r)
        for k, src in (("before", "before_json"), ("fixed", "fixed_json"), ("after", "after_json")):
            try:
                d[k] = json.loads(d.pop(src)) if d.get(src) else None
            except Exception:
                d[k] = None
                d.pop(src, None)
        out.append(d)
    return out


def insert_model_run(run_id, model, rows_trained, areas, window_days, horizon_days, details=None):
    mid = str(uuid.uuid4())
    conn = get_conn()
    conn.execute(
        "INSERT INTO model_runs (id,run_id,model,rows_trained,areas,window_days,horizon_days,details,created_at) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (mid, run_id, model, rows_trained, areas, window_days, horizon_days,
         json.dumps(details) if details is not None else None, now_iso()),
    )
    conn.commit()
    conn.close()
    return mid


def get_model_runs(limit=10):
    conn = get_conn()
    rows = conn.execute("SELECT * FROM model_runs ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
    conn.close()
    out = []
    for r in rows:
        d = dict(r)
        if d.get("details"):
            try:
                d["details"] = json.loads(d["details"])
            except Exception:
                pass
        out.append(d)
    return out


def area_centroids():
    """Average valid coordinates per area (for recovery of missing pins)."""
    conn = get_conn()
    rows = conn.execute(
        "SELECT area, AVG(lat) lat, AVG(lon) lon FROM incidents "
        "WHERE area IS NOT NULL AND area != '' AND lat BETWEEN -90 AND 90 "
        "AND lon BETWEEN -180 AND 180 AND NOT (lat = 0 AND lon = 0) GROUP BY area"
    ).fetchall()
    conn.close()
    return {r["area"]: (r["lat"], r["lon"]) for r in rows}


def count_missing_rarity():
    conn = get_conn()
    try:
        n = conn.execute("SELECT COUNT(*) FROM incidents WHERE rarity_tier IS NULL").fetchone()[0]
    except Exception:
        n = 0
    conn.close()
    return n


init_db()
