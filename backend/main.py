import os, sys, io, json, time, secrets, threading, hashlib, hmac
sys.path.insert(0, os.path.dirname(__file__))

from fastapi import FastAPI, UploadFile, File, Form, Query, Body, Request, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel
from typing import Literal
import pandas as pd
from datetime import datetime, timezone, timedelta

import db
import data_store as ds
import scheduler
import forecaster as fc
import news as nw
import taxonomy
import rarity
import time_features
import quality
import backfill as bf
from ingest import registry

app = FastAPI(title="Crime Incident Forecast & Verification Engine")

from d1_storage import REGIONAL_VIEWS

PUBLIC_API_READS = {"/api/health", "/api/world-coverage", "/api/hourly/refresh-status",
    *("/api/hourly/" + view for view in REGIONAL_VIEWS),
    *("/api/hourly/" + name for name in ("latest", "sf", "verified", "backtest", "issued", "headlines", "regions", "observed", "global", "national-homicide", "national-violent", "national-property", "national-corruption", "national-trafficking", "national-environment", "national-rate", "national-index", "global-hourly"))}

@app.middleware("http")
async def protect_workspace(request: Request, call_next):
    # New API reads default to private. Only the reviewed public aggregate
    # endpoints are anonymous; uploaded records and derived analytics never are.
    path = request.url.path.rstrip("/")
    if path in {"/api/incidents/upload", "/api/incidents/add", "/api/incidents/clear"} and request.method not in {"GET", "HEAD", "OPTIONS"}:
        return JSONResponse({"detail": "Manual incident input and deletion are disabled"}, status_code=405, headers={"Cache-Control":"no-store"})
    private = path.startswith("/api/") and path not in PUBLIC_API_READS
    protected = request.method not in {"GET", "HEAD", "OPTIONS"} or (private and request.method != "OPTIONS")
    if protected:
        # The scheduler has one narrow, signed capability. It does not grant
        # administrator access, storage access, or access to uploaded data.
        if request.method == "POST" and request.url.path == "/api/internal/forecast-refresh":
            token = os.environ.get("FORECAST_STORAGE_TOKEN", "")
            if len(token) < 32:
                return JSONResponse({"detail": "Scheduled refresh is not configured"}, status_code=503)
            at = request.headers.get("x-forecast-scheduled-at", "")
            scope = request.query_params.get("scope", "cities")
            supplied = request.headers.get("authorization", "")
            if not at.isascii() or not at.isdigit() or len(at) != 10 or scope not in ("cities", "all"):
                return JSONResponse({"detail": "Invalid scheduled refresh"}, status_code=401)
            if abs(time.time() - int(at)) > 900:
                return JSONResponse({"detail": "Expired scheduled refresh"}, status_code=401)
            signature = hmac.new(token.encode(), f"forecast-cron-v1\n{at}\n{scope}".encode(), hashlib.sha256).hexdigest()
            if not secrets.compare_digest(supplied.encode(), ("Forecast-Schedule " + signature).encode()):
                return JSONResponse({"detail": "Scheduled authorization required"}, status_code=401)
            response = await call_next(request)
            response.headers["Cache-Control"] = "no-store"
            return response
        token = os.environ.get("FORECAST_ADMIN_TOKEN", "")
        if len(token) < 32:
            return JSONResponse({"detail": "Admin access is disabled until a server token is configured"}, status_code=503, headers={"Cache-Control": "no-store"})
        supplied = request.headers.get("authorization", "")
        if not secrets.compare_digest(supplied.encode(), ("Bearer " + token).encode()):
            return JSONResponse({"detail": "Admin authorization required"}, status_code=401,
                                headers={"WWW-Authenticate": "Bearer", "Cache-Control": "no-store"})
    response = await call_next(request)
    if protected:
        response.headers["Cache-Control"] = "no-store"
    return response


# Same-origin is the default; explicitly configure trusted cross-origin clients.
origins = [o.strip() for o in os.environ.get("FORECAST_ALLOWED_ORIGINS", "").split(",")
           if o.strip() and o.strip() != "*"]
app.add_middleware(CORSMiddleware, allow_origins=origins, allow_credentials=False,
                   allow_methods=["GET", "POST", "OPTIONS"], allow_headers=["Authorization", "Content-Type"],
                   expose_headers=["X-Total-Count", "X-Truncated", "X-Next-Offset", "X-Page-Count"])


class ForecastReq(BaseModel):
    horizon_days: int = 7
    max_context: int = 512
    group_by: str = "area"  # area | area_type
    filter_type: str = None
    min_total: int = 0  # skip areas with fewer than this many incidents
    model: str = "baseline"  # baseline | timesfm
    use_timesfm: bool = False
    window_days: int = 365  # use the most recent N days of history (0 = all history)
    max_areas: int = 250  # top N areas by volume


class BackfillReq(BaseModel):
    kind: str = "all"  # all | gdelt | uk_police | open_crime | stats
    rows_per_unit: int = 4000
    start_year: int = 1979
    end_year: int = 2026
    include_old: bool = True
    max_units: int = None
    start_month: str = "2010-12"
    end_month: str = None
    limit_per_month: int = 600
    unodc_report_limit: int = 2000
    unodc_pages: int = 1
    eurostat_limit: int = 30000
    cities: str = None
    limit_per_city: int = 30000
    since: str = "2025-01-01"


def _add_risk(preds):
    # Risk is relative to the busiest areas on the same day, so every day keeps
    # a meaningful high/medium/low spread.
    day_max = {}
    for p in preds:
        d = p.get("date")
        day_max[d] = max(day_max.get(d, 0.0), p.get("predicted_count", 0.0))
    for p in preds:
        mx = day_max.get(p.get("date"), 0.0) or 1.0
        r = p.get("predicted_count", 0.0) / (mx + 1e-9)
        p["risk"] = "high" if r > 0.66 else ("medium" if r > 0.33 else "low")
    return preds


def _run_forecast_core(req: ForecastReq, kind: str = "forecast"):
    origin = datetime.now(timezone.utc).date()
    used_window = req.window_days
    rows = db.forecast_source_rows(window_days=used_window, end_date=origin - timedelta(days=1))
    if not rows:
        return {"error": "No daily incidents in the requested history window"}
    preds, future_dates = fc.forecast_areas(
        rows, horizon_days=req.horizon_days, max_context=req.max_context,
        group_by=req.group_by, filter_type=req.filter_type, min_total=req.min_total,
        model=req.model, use_timesfm=req.use_timesfm,
        window_days=used_window, max_areas=req.max_areas, origin=origin)
    if not preds:
        return {"error": "No area has recent contiguous observed daily history; missing days are not zero counts"}
    preds = _add_risk(preds)
    run_id = str(__import__("uuid").uuid4())
    model_name = "timesfm-2.5" if (req.use_timesfm or req.model == "timesfm") else "baseline-recent-weekday"
    try:
        db.insert_forecast(run_id, model_name, preds)
        db.insert_model_run(run_id, model_name, len(rows), len({p["area"] for p in preds}),
                            used_window, req.horizon_days,
                            {"kind": kind, "max_areas": req.max_areas, "min_total": req.min_total,
                             "group_by": req.group_by, "predictions": len(preds)})
    except Exception:
        pass
    return {
        "predictions": preds,
        "future_dates": [d.strftime("%Y-%m-%d") for d in future_dates],
        "run_id": run_id,
        "model": model_name,
        "rows_trained": len(rows),
        "areas": len({p["area"] for p in preds}),
        "window_days": used_window,
    }


def _get_latest_predictions():
    rows, rid = db.latest_forecast_rows(limit=5000)
    return rows, rid


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/admin/session")
def admin_session():
    return {"authorized": True}


# Bounds also apply to authenticated reads on the free Render instance.
MAX_PAGE = 5000
MAX_EXPORT = 5000
MAX_OFFSET = 10_000_000
DEFAULT_EXPORT = 1000
EXPORT_COLS = ["id", "datetime", "lat", "lon", "area", "incident_type", "crime_category", "cause_primary", "severity", "rarity_tier", "source"]


def incident_page(limit, offset, columns=None, **filters):
    try:
        rows, total = db.query_incident_page(limit=limit, offset=offset, columns=columns, **filters)
    except db.IncidentPageTooLarge as exc:
        raise HTTPException(413, str(exc)) from None
    next_offset = offset + len(rows)
    truncated = next_offset < total
    return {"incidents": rows, "total": total, "offset": offset, "truncated": truncated,
            "next_offset": next_offset if truncated else None}


@app.get("/api/incidents")
def get_incidents(limit: int = Query(500, ge=1, le=MAX_PAGE), offset: int = Query(0, ge=0, le=MAX_OFFSET),
                  area: str = None, category: str = None, source: str = None,
                  event_type: str = None, rarity: str = None):
    return incident_page(limit, offset, area=area, crime_category=category,
                         source=source, event_type=event_type, rarity_tier=rarity)


@app.post("/api/incidents/upload")
async def upload_csv(file: UploadFile = File(...)):
    from ingest.csv_connector import CsvConnector
    content = await file.read(5_000_001)
    if len(content) > 5_000_000:
        raise HTTPException(413, "CSV uploads are limited to 5 MB per file")
    res = CsvConnector().run(content=content)
    try:
        rarity.apply_rarity_to_db("area")
    except Exception:
        pass
    ds._sync_cache()
    return {"loaded": res["inserted"], "job_id": res["job_id"]}


@app.post("/api/incidents/clear")
def clear_incidents():
    db.clear_incidents()
    ds.INCIDENTS = []
    return {"cleared": True}


@app.post("/api/incidents/add")
def add_incident(body: dict = Body(...)):
    from ingest.base import make_incident
    if "crime_category" not in body:
        inc = make_incident(
            source=body.get("source", "manual"),
            datetime=body.get("datetime"),
            lat=body.get("lat"),
            lon=body.get("lon"),
            area=body.get("area"),
            country=body.get("country"),
            admin1=body.get("admin1"),
            admin2=body.get("admin2"),
            region=body.get("region"),
            incident_type=body.get("incident_type", "unknown"),
            deaths=body.get("deaths", 0),
            injured=body.get("injured", 0),
            severity=body.get("severity"),
            datetime_end=body.get("datetime_end"),
            occurrence_dates=body.get("occurrence_dates"),
            text=body.get("description", ""),
            raw=body,
        )
    else:
        inc = body
    db.insert_incident(inc)
    try:
        rarity.apply_rarity_to_db("area")
    except Exception:
        pass
    ds._sync_cache()
    return {"id": inc["id"]}


@app.post("/api/ingest/schedule")
def run_scheduled():
    scheduler._run_once()
    return {"status": "ok", "sources": [s[0] for s in scheduler.FREE_SOURCES]}


@app.get("/api/connectors")
def list_connectors():
    return {"connectors": list(registry.REGISTRY.keys())}


@app.post("/api/ingest/{connector}")
def ingest(connector: str, body: dict = Body(default={})):
    c = registry.get(connector)
    res = c.run(**(body or {}))
    try:
        rarity.apply_rarity_to_db("area")
    except Exception:
        pass
    ds._sync_cache()
    return res


@app.get("/api/jobs")
def jobs(limit: int = Query(50, ge=1, le=500)):
    return {"jobs": db.get_jobs(limit=limit)}


@app.get("/api/sources")
def sources():
    return {"sources": db.get_sources()}


@app.get("/api/statistics")
def statistics(source: str = None, limit: int = Query(1000, ge=1, le=MAX_PAGE)):
    return {"statistics": db.get_statistics(source=source, limit=limit)}


@app.get("/api/taxonomy")
def taxonomy_endpoint():
    return {
        "iccs": [{"code": c, "label": l} for c, l in taxonomy.ICCS_LEVEL1],
        "event_types": taxonomy.EVENT_TYPES,
        "causes": taxonomy.CAUSE_PRIMARY,
        "context_tags": taxonomy.CONTEXT_TAGS,
        "motives": taxonomy.MOTIVES,
        "severity": [{"code": s, "label": taxonomy.SEVERITY_LABEL[s], "score": taxonomy.SEVERITY_SCORE[s]} for s in taxonomy.SEVERITY_LEVELS],
        "rarity_tiers": taxonomy.RARITY_TIERS,
    }


@app.post("/api/rarity/recompute")
def recompute_rarity(baseline: str = "area"):
    n = rarity.apply_rarity_to_db(baseline)
    ds._sync_cache()
    return {"updated": n, "baseline": baseline}


_summary_cache = {"ts": 0.0, "data": None}


@app.get("/api/analytics/summary")
def analytics_summary():
    now = time.time()
    if _summary_cache["data"] is not None and now - _summary_cache["ts"] < 20:
        return _summary_cache["data"]
    data = db.summary_aggregates()
    data["generated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    _summary_cache["ts"] = now
    _summary_cache["data"] = data
    return data


@app.get("/api/analytics/trends")
def trends(area: str = None, freq: str = "M", start: str = None, end: str = None):
    return {"series": db.trend_series(freq=freq, area=area, start=start, end=end)}


@app.post("/api/forecast")
def run_forecast(req: ForecastReq):
    res = _run_forecast_core(req, kind="forecast")
    if "error" in res:
        return res
    return res


@app.post("/api/model/retrain")
def retrain_model(req: ForecastReq = Body(default_factory=ForecastReq)):
    res = _run_forecast_core(req, kind="retrain")
    if "error" in res:
        return res
    return {
        "status": "retrained",
        "run_id": res["run_id"],
        "model": res["model"],
        "rows_trained": res["rows_trained"],
        "areas": res["areas"],
        "window_days": res["window_days"],
        "horizon_days": req.horizon_days,
        "predictions": len(res["predictions"]),
        "future_dates": res["future_dates"],
    }


@app.get("/api/forecasts")
def get_forecasts(run_id: str = None, limit: int = Query(2000, ge=1, le=MAX_PAGE)):
    return {"forecasts": db.get_forecasts(run_id=run_id, limit=limit), "latest_run": db.latest_run_id()}


@app.get("/api/forecasts/latest")
def forecasts_latest(limit: int = Query(5000, ge=1, le=MAX_PAGE)):
    rows, rid = db.latest_forecast_rows(limit=limit)
    dates = sorted({r["date"] for r in rows})
    return {"predictions": rows, "future_dates": dates, "run_id": rid, "info": db.latest_run_info()}


@app.get("/api/alerts")
def alerts(threshold: float = 1.0):
    rows, rid = _get_latest_predictions()
    out = [p for p in rows if (p.get("predicted_count") or 0) >= threshold]
    return {"alerts": out}


@app.post("/api/alerts/generate")
def generate_alerts(threshold: float = 1.0):
    rows, rid = _get_latest_predictions()
    if not rows:
        res = _run_forecast_core(ForecastReq(horizon_days=7), kind="forecast")
        if "error" in res:
            return {"error": "no incidents"}
        rows = res["predictions"]
    out = []
    for p in rows:
        if (p.get("predicted_count") or 0) >= threshold:
            out.append({"area": p["area"], "date": p["date"], "level": p.get("risk", "medium"),
                        "message": f"Predicted {p['predicted_count']} incidents in {p['area']} on {p['date']}"})
    if out:
        db.insert_alerts([{**a, "forecast_id": rid} for a in out])
    return {"generated": len(out), "alerts": out}


@app.post("/api/news/verify")
def verify(city: str = Form(""), incident_type: str = Form(""), use_latest: bool = Form(True)):
    rows, rid = _get_latest_predictions()
    if not rows:
        res = _run_forecast_core(ForecastReq(horizon_days=7), kind="forecast")
        if "error" in res:
            return {"error": "no incidents"}
        rows = res["predictions"]
    res = nw.verify_predictions(rows, city=city, incident_type=incident_type)
    for k, v in res.items():
        db.insert_news_verification(v["area"], v["query"], v["article_count"], v["verified"], v["articles"])
    return {"verification": res}


@app.get("/api/news/latest")
def latest_news(city: str = "", limit: int = Query(10, ge=1, le=50)):
    q = f"crime {city}".strip()
    arts = nw.fetch_news(q, limit=limit)
    return {"query": q, "articles": arts}


@app.get("/api/news/verifications")
def news_verifications(limit: int = Query(100, ge=1, le=1000)):
    # Historical "verified" flags meant articles were found, not that
    # official incidents confirmed a prediction.
    return {"verifications": [
        {**row, "related_articles_found": bool(row.get("article_count")), "verified": False}
        for row in db.get_news_verifications(limit=limit)
    ]}


# ---------------- live map data ----------------

@app.get("/api/map/incidents")
def map_incidents(limit: int = Query(400, ge=1, le=MAX_PAGE), days: int = Query(None, ge=1, le=36500), source: str = None):
    rows = db.map_incidents(limit=limit, days=days, source=source)
    return {"incidents": rows, "count": len(rows)}


# ---------------- data quality / recovery / engine status ----------------

_report_cache = {"ts": 0.0, "data": None}
_report_lock = threading.Lock()


@app.get("/api/quality/report")
def quality_report(force: bool = False):
    # The force flag remains accepted for compatibility but cannot bypass
    # the cooldown; concurrent callers share one calculation.
    with _report_lock:
        now = time.time()
        if _report_cache["data"] is not None and now - _report_cache["ts"] < 20:
            return _report_cache["data"]
        data = quality.run_checks()
        _report_cache["ts"] = time.time()
        _report_cache["data"] = data
        return data


@app.post("/api/quality/repair")
def quality_repair():
    res = quality.repair()
    ds._sync_cache()
    _summary_cache["ts"] = 0
    _report_cache["ts"] = 0
    db._coverage_cache["ts"] = 0
    return res


@app.get("/api/quality/status")
def quality_status():
    data = quality.engine_status()
    data["backfills"] = bf.get_status()
    data["live"] = bf.live_status()
    return data


# ---------------- historical backfill ----------------

@app.post("/api/backfill/start")
def backfill_start(req: BackfillReq = Body(default_factory=BackfillReq)):
    opts = req.model_dump()
    kind = opts.pop("kind", "all")
    res = bf.start(kind, **opts)
    return res


@app.post("/api/backfill/stop")
def backfill_stop(kind: str = Query(None)):
    return bf.stop(kind)


@app.get("/api/backfill/status")
def backfill_status():
    return {"backfills": bf.get_status(), "live": bf.live_status()}


@app.get("/api/export/csv")
def export_csv(limit: int = Query(DEFAULT_EXPORT, ge=1, le=MAX_EXPORT), offset: int = Query(0, ge=0, le=MAX_OFFSET)):
    import csv, io
    page = incident_page(limit, offset, columns=EXPORT_COLS)
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=EXPORT_COLS)
    w.writeheader()
    # Avoid evaluating uploaded strings as spreadsheet formulas. Numeric
    # fields (including negative coordinates) remain numeric.
    def cell(value):
        if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + value
        if isinstance(value, str) and value.startswith(("\t", "\r", "\n")):
            return "'" + value
        return value
    for r in page["incidents"]:
        w.writerow({c: cell(r.get(c, "")) for c in EXPORT_COLS})
    from fastapi.responses import Response
    return Response(content=buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=incidents.csv",
                             "X-Total-Count": str(page["total"]), "X-Truncated": str(page["truncated"]).lower(),
                             "X-Page-Count": str(len(page["incidents"])),
                             "X-Next-Offset": str(page["next_offset"]) if page["next_offset"] is not None else ""})


@app.get("/api/export/json")
def export_json(limit: int = Query(DEFAULT_EXPORT, ge=1, le=MAX_EXPORT), offset: int = Query(0, ge=0, le=MAX_OFFSET)):
    return incident_page(limit, offset)


@app.get("/world.svg")
def world_map():
    return FileResponse(os.path.join(os.path.dirname(__file__), "world.svg"))


@app.get("/hourly")
def hourly_dashboard():
    return RedirectResponse("https://forecast-crime.mr-v2k.workers.dev/#live-map", status_code=307)


@app.post("/api/hourly/refresh", status_code=202)
def manual_hourly_refresh(scope: Literal["cities", "all"] = "cities"):
    """Explicit admin request only; no cron or startup task."""
    import d1_storage
    try:
        if not d1_storage.start_job(include_atlas=scope == "all"):
            return JSONResponse({"error": "Refresh already running"}, status_code=409)
    except d1_storage.StorageError:
        return JSONResponse({"error": "Durable storage is not configured"}, status_code=503)
    return {"state": "accepted"}


@app.post("/api/internal/forecast-refresh", status_code=202)
def scheduled_hourly_refresh(request: Request, scope: Literal["cities", "all"] = "cities"):
    """Only the signed Worker cron can call this exact route."""
    import d1_storage
    slot = int(request.headers["x-forecast-scheduled-at"]) // 3600
    try:
        if not d1_storage.start_scheduled_job(slot, include_atlas=scope == "all"):
            return JSONResponse({"state": "already_running_or_accepted"}, status_code=409)
    except d1_storage.StorageError:
        return JSONResponse({"error": "Durable storage is not configured"}, status_code=503)
    return {"state": "accepted"}


@app.post("/api/hourly/storage-check")
def storage_check():
    """Authenticated connectivity check; initializes schema idempotently."""
    import d1_storage
    try:
        client = d1_storage.Storage()
        client.init()
        return client.check()
    except d1_storage.StorageError as exc:
        return JSONResponse({"error": str(exc)}, status_code=503)


@app.post("/api/hourly/coverage-backfill")
def coverage_backfill(view: str = Query(..., max_length=64)):
    """Admin-only update of the derived coverage index, never a forecast mutation."""
    import d1_storage
    if view not in ("regions", "observed", "global", "global-hourly", *d1_storage.NATIONAL_VIEWS, *REGIONAL_VIEWS):
        raise HTTPException(status_code=400, detail="Unknown coverage view")
    if d1_storage.job_status().get("state") == "running":
        return JSONResponse({"error":"Wait for the refresh to finish"},status_code=409)
    try:
        client=d1_storage.Storage()
        client.init()
        return client.request("POST","/api/storage/coverage-backfill",{"view":view})
    except d1_storage.StorageError as exc:
        return JSONResponse({"error":str(exc)},status_code=503)


@app.post("/api/hourly/maintenance")
def storage_maintenance():
    """Explicit admin maintenance, one expired derived snapshot per call."""
    import d1_storage
    if d1_storage.job_status().get("state") == "running":
        return JSONResponse({"error": "Wait for the public refresh to finish"}, status_code=409)
    try:
        return d1_storage.Storage().maintain()
    except d1_storage.StorageError as exc:
        return JSONResponse({"error": str(exc)}, status_code=503)


@app.get("/api/hourly/refresh-status")
def manual_hourly_status():
    import d1_storage
    # A sleeping instance loses its process state; recover the last public
    # receipt from the authenticated storage API without starting a job.
    status = d1_storage.job_status()
    if status.get("state") == "idle":
        try:
            saved = d1_storage.Storage().job_status()
            if saved:
                if (saved.get("state") == "running" and
                        datetime.now(timezone.utc) - datetime.fromisoformat(saved["started_at"])
                        > timedelta(minutes=20)):
                    saved["state"] = "interrupted"
                return saved
        except (d1_storage.StorageError, KeyError, ValueError, TypeError):
            pass
    return status


@app.get("/api/world-coverage")
def world_coverage_catalog(country: str | None = Query(None, min_length=2, max_length=2),
                           q: str = Query("", max_length=100),
                           offset: int = Query(0, ge=0, le=100000),
                           limit: int = Query(100, ge=1, le=200)):
    """Read-only geographic inventory; coordinates are places, not incident points."""
    from world_coverage import catalog
    try:
        return catalog(country=country,q=q,offset=offset,limit=limit)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@app.get("/api/hourly/{view}")
def hourly_results(view: str):
    from hourly import ROOT
    import d1_storage
    if view not in d1_storage.PATHS:
        return JSONResponse({"error": "Unknown hourly view"}, status_code=404)
    # The public Worker normally serves D1 itself. Direct Render reads also
    # use verified D1 snapshots so a cold filesystem is never a reason to
    # recalculate. No new public endpoint or storage credential is exposed.
    try:
        data = d1_storage.Storage().snapshot(view)
    except d1_storage.StorageError:
        data = None
    if data is None:
        path = ROOT / d1_storage.PATHS[view]
        if not path.exists():
            return JSONResponse({"error": "No saved forecast available"}, status_code=503)
        data = json.loads(path.read_text())
    if view == "sf":
        now = pd.Timestamp.now(data["timezone"]).tz_localize(None)
        data["stale"] = now - pd.Timestamp(data["latest_dispatch"]) > pd.Timedelta(minutes=45)
        data["expired"] = now >= pd.Timestamp(data["forecast"]["target"])
    elif view == "latest":
        data["expired"] = pd.Timestamp.now("America/Chicago").tz_localize(None) >= pd.Timestamp(data["target_hour"])
    return data


# serve frontend build if present
FRONTEND_DIST = os.path.join(os.path.dirname(os.path.dirname(__file__)), "frontend", "dist")
if os.path.exists(FRONTEND_DIST):
    app.mount("/assets", StaticFiles(directory=os.path.join(FRONTEND_DIST, "assets")), name="assets")

    @app.get("/")
    def index():
        return FileResponse(os.path.join(FRONTEND_DIST, "index.html"))

    @app.get("/{full_path:path}")
    def spa(full_path: str):
        f = os.path.realpath(os.path.join(FRONTEND_DIST, full_path))
        if os.path.commonpath((os.path.realpath(FRONTEND_DIST), f)) != os.path.realpath(FRONTEND_DIST):
            raise HTTPException(404, "Not found")
        if os.path.exists(f) and os.path.isfile(f):
            return FileResponse(f)
        return FileResponse(os.path.join(FRONTEND_DIST, "index.html"))
