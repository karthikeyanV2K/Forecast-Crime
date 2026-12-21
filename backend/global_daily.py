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
from forecast_learning import scores
from forecast_intervals import band, CALIBRATION_DAYS
import colombia_daily
import toronto_daily
import nsw_daily
import france_monthly

MODEL = "weekday-count-adaptive-v3"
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
SOURCES.update({key:(name,"Colombia","America/Bogota",colombia_daily.HOST,colombia_daily.dataset_for(key),"fecha_hecho")
                for key,(name,_) in colombia_daily.MUNICIPALITIES.items()})
SOURCES["toronto"]=("Toronto","Canada","America/Toronto",toronto_daily.HOST,"CSI_OPEN_DATA","OCC_DOY")
SOURCES.update({key:("New South Wales", "Australia", "Australia/Sydney", nsw_daily.HOST,
                     "NSW_criminal_incidents_daily.xlsx", "Date") for key in nsw_daily.SERIES})
CATALOG_ONLY = {"other": {"name":"Other locations", "country":"World", "state":"not_covered", "reason":"No verified official count series connected"}}

def fetch_counts(key, start, end):
    if key=="toronto":
        return toronto_daily.fetch_counts(start,end)
    if key in nsw_daily.SERIES:
        return nsw_daily.select(nsw_daily.fetch(),key,start,end)
    if key in colombia_daily.MUNICIPALITIES:
        return colombia_daily.fetch_counts(key,start,end)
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

def recent_weekday_mean(rows, day):
    matching = [(d,n) for d,n in rows if d.weekday() == day.weekday()]
    if not matching:
        return weekday_mean(rows, day)
    weights = [0.5 ** ((rows[-1][0]-d).days/28) for d,_ in matching]
    return sum(w*n for w,(_,n) in zip(weights,matching))/sum(weights)

def fit(rows, target, lag=LAG):
    gap=lag+1
    if len(rows) < TRAIN + gap + HOLDOUT:
        raise ValueError("insufficient contiguous history")
    # All candidates use only observations available at the simulated issue.
    # Choose on the first half of the holdout, then require improvement on
    # the second half before promoting. This is a promotion gate, not an
    # independent accuracy claim; prospective scores supply that evidence.
    errors, replay = [], []
    for i in range(TRAIN + gap, len(rows)):
        day, observed = rows[i]
        train = rows[i-gap-TRAIN:i-gap]
        raw = weekday_mean(train, day)
        available_errors = errors[:-gap] if len(errors) > gap else []
        bias = mean(available_errors[-28:]) if available_errors else 0
        replay.append((day, observed, {"weekday":raw,
                      "bias":max(0,raw+bias),
                      "recent_weekday":recent_weekday_mean(train,day)}))
        errors.append(observed-raw)
    calibration = replay[-CALIBRATION_DAYS:] if len(replay)>=HOLDOUT+CALIBRATION_DAYS+gap else []
    holdout = replay[-HOLDOUT-CALIBRATION_DAYS-gap:-CALIBRATION_DAYS-gap] if calibration else replay[-HOLDOUT:]
    selection, gate = holdout[:HOLDOUT//2], holdout[HOLDOUT//2:]
    def mae(records, model):
        return mean(abs(a-p[model]) for _,a,p in records)
    candidate = min(("weekday","bias","recent_weekday"), key=lambda m:mae(selection,m))
    baseline_mae = mae(gate,"weekday")
    candidate_mae = mae(gate,candidate)
    chosen = candidate if candidate_mae < baseline_mae else "weekday"
    train = rows[-TRAIN:]
    raw = weekday_mean(train,target)
    expected = {"weekday":raw,"bias":max(0,raw+mean(errors[-28:])),
                "recent_weekday":recent_weekday_mean(train,target)}[chosen]
    comparisons = [{"target":day.isoformat(),"expected":round(p[chosen],2),
                    "observed":a,"error":round(a-p[chosen],2)} for day,a,p in gate]
    interval=band([abs(a-p[chosen]) for _,a,p in calibration],"daily_abs_residual")
    return {"model":MODEL,"selected_model":chosen,"candidate_model":candidate,
            "raw_expected":round(raw,2),"correction":round(expected-raw,2),
            "expected":round(expected,2),"training_days":TRAIN,
            "backtest_days":len(gate),"selection_days":len(selection),
            "baseline_mae":round(baseline_mae,2),"candidate_mae":round(candidate_mae,2),
            "recent_backtest":comparisons,
            **({"interval":interval} if interval else {}),
            "comparison_kind":"lag-matched retrospective selection and promotion gate; actual revision vintages not verified; prospective scoring separate"}

def update_source(key, previous, now, fetch=fetch_counts):
    name,country,zone,host,dataset,_ = SOURCES[key]
    today = now.astimezone(ZoneInfo(zone)).date()
    # Leave a conservative reporting lag; source counts can still be revised.
    colombian=key in colombia_daily.MUNICIPALITIES
    nsw=key in nsw_daily.SERIES
    lag=colombia_daily.LAG if colombian else toronto_daily.LAG if key=="toronto" else nsw_daily.LAG if nsw else LAG
    gap=lag+1
    window=max(WINDOW,TRAIN+2*gap+HOLDOUT+CALIBRATION_DAYS+14)
    ledger_size=lag+90 if lag>LAG else 90
    end = today - timedelta(days=lag)
    start = end - timedelta(days=window)
    target = today + timedelta(days=1)
    base = {"name":name,"country":country,"country_code":"CO" if colombian else "CA" if key=="toronto" else "US","frequency":"day","timezone":zone,
            "source_url":f"https://{host}", "dataset":dataset,
            "count_unit":"provider records by occurrence date","assumed_reporting_lag_days":lag}
    if colombian:
        base.update(country_code="CO", category=colombia_daily.category_for(key), count_unit="reported victims by occurrence date",
                    source_url=f"https://{host}/d/{dataset}", source_release_frequency="monthly",
                    region_code="CO-"+colombia_daily.MUNICIPALITIES[key][1])
    elif key=="toronto":
        base.update(country_code="CA",category="Selected community safety indicators",count_unit="reported offence or victim rows by occurrence date",
                    source_url=toronto_daily.LAYER,source_release_frequency="historical batch; cadence unverified")
    elif nsw:
        base.update(country_code="AU",region_code="AU-NSW",category=nsw_daily.SERIES[key][0],
                    count_unit="police-recorded criminal incidents",source_release_frequency="quarterly workbook",
                    source_url=nsw_daily.PAGE,source_note=nsw_daily.ATTRIBUTION+". Statewide daily counts, not live reports or location-level data.")
    try:
        counts = fetch(key,start,end)
        required = [end-timedelta(days=n) for n in range(TRAIN+gap+HOLDOUT,0,-1)]
        if any(d not in counts for d in required):
            raise ValueError("missing daily periods")
        extra=[required[0]-timedelta(days=n) for n in range(CALIBRATION_DAYS+gap,0,-1)]
        # If older calibration data is absent, keep the previous point model;
        # do not fabricate a band or withhold an otherwise eligible forecast.
        if all(d in counts for d in extra):required=extra+required
        rows = [(d,counts[d]) for d in required]
        result = fit(rows,target,lag=lag)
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
                           "issued_at":now.isoformat(),"model":MODEL,"selected_model":result["selected_model"],"observed":None,"error":None,
                           **({"interval":result["interval"]} if "interval" in result else {})})
        current = next(i for i in issued if i["target"]==target.isoformat())
        return {**base,"state":"forecast_available","through":required[-1].isoformat(),
                "trained_at":now.isoformat(),"target":target.isoformat(),"forecast":current,
                "metrics":result,"issued":issued[-ledger_size:],
                "prospective":scores(issued[-ledger_size:],daily=True,minimum_days=28)}
    except (ValueError, KeyError, TypeError, OSError, TimeoutError):
        return {**base, **{k:v for k,v in previous.items() if k in ("through","trained_at","target","forecast","metrics","issued","prospective","source_history_start","source_history_end","source_observations")},
                "state":"retained_after_error" if previous.get("forecast") else "insufficient_or_unavailable",
                "reason":"Official feed unavailable or recent series is incomplete; no new forecast issued"}

def refresh(prior=None, now=None, fetch=fetch_counts, monthly_fetch=None, nsw_fetch=None):
    now = now or datetime.now(timezone.utc)
    old = (prior or {}).get("locations", {})
    # Share one immutable, fully validated NSW workbook per scheduled run,
    # instead of downloading separately for every offence series.
    # Run the distinct native-monthly source in parallel with daily sources.
    # Explicit test fetch injection never performs unsolicited live reads.
    with ThreadPoolExecutor(max_workers=3) as pool:
        au_task=pool.submit(nsw_fetch or nsw_daily.fetch) if fetch is fetch_counts or nsw_fetch is not None else None
        fr_task=pool.submit(france_monthly.refresh,old,now,monthly_fetch or france_monthly.fetch) if fetch is fetch_counts or monthly_fetch is not None else None
        def routed(key,start,end):
            if key in nsw_daily.SERIES and au_task is not None:
                return nsw_daily.select(au_task.result(),key,start,end)
            return fetch(key,start,end)
        rows = list(pool.map(lambda k: update_source(k,old.get(k,{}),now,routed), SOURCES))
        if au_task is not None:
            try:
                au_rows=au_task.result()
                for key,row in zip(SOURCES,rows):
                    if key in au_rows and key in nsw_daily.SERIES and au_rows[key]:
                        d=au_rows[key]
                        row.update(source_history_start=min(d).isoformat(),source_history_end=max(d).isoformat(),source_observations=len(d))
            except (ValueError,KeyError,TypeError,OSError,TimeoutError):
                pass # Per-series failure retains last issuance and history.
        monthly=fr_task.result() if fr_task is not None else {k:old[k] for k in france_monthly.SERIES if k in old}
    return {"fetched_at":now.isoformat(),"model":MODEL,"locations":{**dict(zip(SOURCES,rows)),**monthly,**CATALOG_ONLY},
            "disclaimer":"Source-specific daily or native monthly estimates of published records and indicators, not all crime or real-time events. Monthly statistics are never converted into daily or hourly values. Unsupported places are unknown."}
