"""Bounded official daily-record forecasts, separate from hourly models.
Missing bins are unknown, never zero. Provider record counts are not a census
of actual crime. No raw incident records or exact locations are collected.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from statistics import mean
from urllib.parse import urlencode
from urllib.request import urlopen
from zoneinfo import ZoneInfo
import json

MODEL = "weekday-mean-with-rolling-bias-v1"
LAG = 14
TRAIN = 84
HOLDOUT = 28
# Match tomorrow-target lead and conservative report cutoff in replay.
GAP = LAG + 1
WINDOW = 150
# Explicit provider record counting units, never mix with calls or news.
SOURCES = {
    "chicago": ("Chicago", "United States", "America/Chicago", "data.cityofchicago.org", "ijzp-q8t2", "date"),
    "sanfrancisco": ("San Francisco", "United States", "America/Los_Angeles", "data.sf.gov", "wg3w-h783", "incident_datetime"),
    "newyork": ("New York", "United States", "America/New_York", "data.cityofnewyork.us", "5uac-w243", "cmplnt_fr_dt"),
    "seattle": ("Seattle", "United States", "America/Los_Angeles", "data.seattle.gov", "tazs-3rd5", "offense_date"),
    "dallas": ("Dallas", "United States", "America/Chicago", "www.dallasopendata.com", "qv6i-rri7", "date1"),
    "boston": ("Boston", "United States", "America/New_York", "data.boston.gov", "b973d8cb-eeb2-4e7e-99da-c92938efc9c0", "OCCURRED_ON_DATE"),
}
CATALOG_ONLY = {"toronto": {"name":"Toronto", "country":"Canada", "state":"unsupported_daily_feed", "reason":"No bounded official daily count connector configured"},
                "other": {"name":"Other locations", "country":"World", "state":"not_covered", "reason":"No verified official count series connected"}}

def fetch_counts(key, start, end):
    _, _, _, host, dataset, field = SOURCES[key]
    if key == "boston":
        url = "https://data.boston.gov/api/3/action/datastore_search_sql"
        sql = (f'SELECT CAST("{field}" AS date) AS day, COUNT(*) AS n FROM "{dataset}" '
               f'WHERE "{field}" >= \'{start}\' AND "{field}" < \'{end}\' GROUP BY day ORDER BY day LIMIT 501')
        params = {"sql": sql}
    else:
        url = f"https://{host}/resource/{dataset}.json"
        # Dallas stores its occurrence date as ISO-like text, not a timestamp.
        field_expr = field if key == "dallas" else f"date_trunc_ymd({field})"
        params = {"$select": f"{field_expr} AS day,count(*) AS n",
                  "$where": f"{field} >= '{start}' AND {field} < '{end}'",
                  "$group": "day", "$order": "day", "$limit": 501}
    with urlopen(url + "?" + urlencode(params), timeout=20) as response:
        raw = response.read(300_001)
        if len(raw) > 300_000:
            raise ValueError("count response cap")
        payload = json.loads(raw)
    if key == "boston":
        if payload.get("success") is not True:
            raise ValueError("official query failed")
        payload = payload["result"]["records"]
    if not isinstance(payload, list) or len(payload) >= 501:
        raise ValueError("incomplete count response")
    counts = {}
    for row in payload:
        day = date.fromisoformat(row["day"][:10])
        count = int(row["n"])
        if not start <= day < end or count < 0:
            raise ValueError("invalid count")
        if day in counts and key != "dallas":
            raise ValueError("duplicate period")
        counts[day] = counts.get(day, 0) + count
    return counts

def weekday_mean(rows, day):
    matching = [n for d, n in rows if d.weekday() == day.weekday()]
    return mean(matching) if matching else mean(n for _, n in rows)

def fit(rows, target):
    if len(rows) < TRAIN + GAP + HOLDOUT:
        raise ValueError("insufficient contiguous history")
    errors, baseline_errors, comparisons = [], [], []
    for i in range(TRAIN + GAP, len(rows)):
        day, observed = rows[i]
        raw = weekday_mean(rows[i-GAP-TRAIN:i-GAP], day)
        # Each correction uses past residuals only (no target leakage).
        available_errors = errors[:-GAP] if len(errors) > GAP else []
        bias = mean(available_errors[-28:]) if available_errors else 0
        corrected = max(0, raw + bias)
        errors.append(observed - raw)
        baseline_errors.append(abs(observed - raw))
        comparisons.append({"target":day.isoformat(),"expected":round(corrected,2),
                            "observed":observed,"error":round(observed-corrected,2)})
    bias = mean(errors[-28:])
    raw = weekday_mean(rows[-TRAIN:], target)
    baseline_mae = mean(baseline_errors[-HOLDOUT:])
    candidate_mae = mean(abs(r["error"]) for r in comparisons[-HOLDOUT:])
    # Use calibrated variant only when it improved this rolling evaluation.
    correction = bias if candidate_mae <= baseline_mae else 0
    expected = max(0, raw+correction)
    return {"model": MODEL, "raw_expected":round(raw,2),"correction":round(correction,2),
            "expected":round(expected,2),"training_days":TRAIN,"backtest_days":HOLDOUT,
            "baseline_mae":round(baseline_mae,2),"candidate_mae":round(candidate_mae,2),
            "recent_backtest":comparisons[-HOLDOUT:], "comparison_kind":"rolling retrospective with assumed publication lag; actual revision vintages not verified"}

def update_source(key, previous, now, fetch=fetch_counts):
    name,country,zone,host,dataset,_ = SOURCES[key]
    today = now.astimezone(ZoneInfo(zone)).date()
    # Leave a conservative reporting lag; source counts can still be revised.
    end = today - timedelta(days=LAG)
    start = end - timedelta(days=WINDOW)
    target = today + timedelta(days=1)
    base = {"name":name,"country":country,"frequency":"day","timezone":zone,
            "source_url":f"https://{host}", "dataset":dataset,
            "count_unit":"provider records by occurrence date","assumed_reporting_lag_days":LAG}
    try:
        counts = fetch(key,start,end)
        required = [end-timedelta(days=n) for n in range(TRAIN+GAP+HOLDOUT,0,-1)]
        if any(d not in counts for d in required):
            raise ValueError("missing daily periods")
        rows = [(d,counts[d]) for d in required]
        result = fit(rows,target)
        # Retain every previous issuance in immutable D1 snapshots; carry the
        # recent ledger for prospective comparison across free-instance restarts.
        issued = [dict(i) for i in previous.get("issued", [])]
        for item in issued:
            day = date.fromisoformat(item["target"])
            if day in counts:
                item["observed"] = counts[day]
                item["error"] = round(counts[day]-item["expected"],2)
        if not any(i["target"]==target.isoformat() for i in issued):
            issued.append({"target":target.isoformat(),"expected":result["expected"],
                           "raw_expected":result["raw_expected"],"correction":result["correction"],
                           "issued_at":now.isoformat(),"observed":None,"error":None})
        current = next(i for i in issued if i["target"]==target.isoformat())
        return {**base,"state":"forecast_available","through":required[-1].isoformat(),
                "trained_at":now.isoformat(),"target":target.isoformat(),"forecast":current,
                "metrics":result,"issued":issued[-90:]}
    except (ValueError, KeyError, TypeError, OSError, TimeoutError):
        return {**base, **{k:v for k,v in previous.items() if k in ("through","trained_at","target","forecast","metrics","issued")},
                "state":"retained_after_error" if previous.get("forecast") else "insufficient_or_unavailable",
                "reason":"Official feed unavailable or recent series is incomplete; no new forecast issued"}

def refresh(prior=None, now=None, fetch=fetch_counts):
    now = now or datetime.now(timezone.utc)
    old = (prior or {}).get("locations", {})
    with ThreadPoolExecutor(max_workers=3) as pool:
        rows = list(pool.map(lambda k: update_source(k,old.get(k,{}),now,fetch), SOURCES))
    return {"fetched_at":now.isoformat(),"model":MODEL,"locations":{**dict(zip(SOURCES,rows)),**CATALOG_ONLY},
            "disclaimer":"Daily provider records; not all crimes, not street-level predictions. Unsupported places are unknown."}
