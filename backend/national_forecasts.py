"""UNODC annual national/territory series. No incident locations inferred.

Each report, jurisdiction, category and counting unit stays distinct.
The source API exposes counts; suppression/missing values stay unknown.
"""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from statistics import mean
from urllib.parse import urlencode
from urllib.request import urlopen, Request
import json
import math
import hashlib
from national_codes import ISO3_TO_2
import singapore_annual

BASE = "https://data.unodc.org/api/dataset/v1/reports/"
REPORTS = {
    "national-homicide": ("hom-victim","Victims of intentional homicide",{"indicator":"Victims of intentional homicide","dimension":"Total","category":"Total"}),
    "national-violent": ("violent-offences","Recorded violent offences",{}),
    "national-property": ("other-crime","Recorded property and other offences",{}),
    "national-corruption": ("econ-corruption","Recorded corruption offences",{}),
    "national-trafficking": ("tip-offences","Recorded trafficking offences",{"dimension":"Total","category":"Total"}),
    "national-environment": ("econ-environ","Recorded environmental offences",{}),
}
MIN_TRAIN = 5
MIN_TEST = 3
MAX_HORIZON = 4
MAX_ROWS = 25000
RATE_VIEW = "national-rate"
PAGE = 10000

def fetch_report(view, year):
    report, _, extra = REPORTS[view]
    params = {"unitofmeasurement":"Counts","age":"Total","sex":"Total","year_start":1990,"year_end":year-1,"limit":PAGE,**extra}
    rows=[]; total=None
    while True:
        url=BASE+report+"/data?"+urlencode({**params,"offset":len(rows)})
        with urlopen(Request(url,headers={"Accept":"application/json","User-Agent":"Forecast-Crime/1.0"}),timeout=45) as source:
            raw=source.read(8_000_001)
        if len(raw)>8_000_000: raise ValueError("response cap")
        data=json.loads(raw)
        meta=data["meta"]; page=data["data"]
        if meta["offset"]!=len(rows) or meta["count"]!=len(page) or not isinstance(meta["total"],int):
            raise ValueError("incorrect pagination")
        if total is None: total=meta["total"]
        if total!=meta["total"] or total>MAX_ROWS: raise ValueError("unstable or oversized report")
        rows.extend(page)
        if len(rows)==total: break
        if not page or len(rows)>total or not meta.get("next"): raise ValueError("incomplete report")
    return rows

def normalized(view, rows, year):
    report, _, extra = REPORTS[view]
    grouped=defaultdict(dict); metadata={}; conflicts=defaultdict(set); suppressed=defaultdict(set)
    for row in rows:
        if row.get("unitofmeasurement")!="Counts" or row.get("sex")!="Total" or row.get("age")!="Total":
            continue
        if any(row.get(k)!=v for k,v in extra.items()): continue
        iso3=row.get("iso3_code")
        if iso3 not in ISO3_TO_2: continue # no regional aggregates or unsupported codes
        name=row.get("country"); category=row.get("category"); indicator=row.get("indicator")
        if not all(isinstance(x,str) and x for x in (name,category,indicator)): continue
        y=row.get("year")
        if not isinstance(y,int) or isinstance(y,bool) or not 1990<=y<year: continue
        # Provider can report two subdivisions under one ISO code. Never merge.
        key=hashlib.sha256(json.dumps([report,iso3,name,indicator,row.get("dimension"),category],ensure_ascii=False).encode()).hexdigest()[:24]
        meta={"country":name,"country_code":ISO3_TO_2[iso3],"category":category if category!="Total" else indicator,
              "indicator":indicator,"frequency":"annual","count_unit":"reported victim counts" if view=="national-homicide" else "reported offence counts",
              "source_url":"https://data.unodc.org/api/dataset/reports/"+report, "publisher":"UNODC"}
        metadata[key]=meta
        value=row.get("value")
        if not isinstance(value,(int,float)) or isinstance(value,bool) or not math.isfinite(value) or value<0 or int(value)!=value:
            suppressed[key].add(y);continue
        n=int(value)
        if y in grouped[key] and grouped[key][y]!=n:
            conflicts[key].add(y)
        grouped[key][y]=n
    out={}
    for key,meta in metadata.items():
        for y in conflicts[key]|suppressed[key]: grouped[key].pop(y,None)
        out[key]=(meta,grouped[key],sorted(conflicts[key]|suppressed[key]))
    return out

def tail(counts):
    if not counts:return []
    last=max(counts); result=[]
    while last in counts:
        result.append((last,counts[last]));last-=1
    return list(reversed(result))

def model(series,target):
    horizon=target-series[-1][0] if series else 999
    if not 1<=horizon<=MAX_HORIZON or len(series)<MIN_TRAIN+horizon+MIN_TEST-1:
        return None
    estimates=[]
    for i in range(MIN_TRAIN+horizon-1,len(series)):
        # For a target at i, fit only data available h years before it.
        train=series[:i-horizon+1]
        year,value=series[i]
        persistence=train[-1][1]
        average=mean(n for _,n in train[-5:])
        estimates.append({"target":str(year),"observed":value,"persistence":persistence,"mean5":average})
    estimates=estimates[-6:]
    def mae(k):return mean(abs(x["observed"]-x[k]) for x in estimates)
    baseline=mae("persistence");candidate=mae("mean5")
    method="mean5" if candidate<=baseline else "persistence"
    value=mean(v for _,v in series[-5:]) if method=="mean5" else series[-1][1]
    raw=series[-1][1]
    return {"model":"annual-persistence-or-trailing-mean-v1","horizon_years":horizon,"training_years":len(series),
            "backtest_periods":len(estimates),"baseline_mae":round(baseline,2),"candidate_mae":round(candidate,2),
            "raw_expected":raw,"correction":round(value-raw,2),"expected":round(value,2),"selected":method,
            "recent_backtest":[{"target":r["target"],"expected":round(r[method],2),"observed":r["observed"],"error":round(r["observed"]-r[method],2)} for r in estimates],
            "comparison_kind":"retrospective horizon-matched; historical publication vintages unverified"}

def fetch_rates(year):
    """World Bank/UNODC intentional homicide rates, not counts."""
    url="https://api.worldbank.org/v2/country/all/indicator/VC.IHR.PSRC.P5?"+urlencode(
        {"format":"json","date":f"1990:{year-1}","per_page":20000})
    with urlopen(url,timeout=40) as source:
        raw=source.read(8_000_001)
    if len(raw)>8_000_000:raise ValueError("response cap")
    meta,rows=json.loads(raw)
    if meta["pages"]!=1 or meta["total"]!=len(rows):raise ValueError("incomplete World Bank data")
    groups={}
    for row in rows:
        iso3=row.get("countryiso3code")
        if iso3 not in ISO3_TO_2:continue
        code=ISO3_TO_2[iso3]
        name=row["country"]["value"]
        y=int(row["date"]);n=row.get("value")
        if not isinstance(n,(int,float)) or isinstance(n,bool) or not math.isfinite(n) or n<0:continue
        key="rate-"+code
        if key not in groups:
            groups[key]=({"country":name,"country_code":code,"category":"Intentional homicide rate","indicator":"VC.IHR.PSRC.P5",
                          "frequency":"annual","count_unit":"victims per 100,000 population",
                          "source_url":"https://data.worldbank.org/indicator/VC.IHR.PSRC.P5"}, {}, [])
        groups[key][1][y]=round(n,5)
    return len(rows),groups

def refresh(view, prior=None, now=None, fetch=fetch_report, fetch_singapore=None):
    now=now or datetime.now(timezone.utc)
    year=now.year; target=year+1
    if view==RATE_VIEW:
        row_count,groups=fetch_rates(year)
    else:
        rows=fetch(view,year)
        row_count=len(rows)
        groups=normalized(view,rows,year)
    if not groups: raise ValueError("no usable official country series")
    supplements = {}
    # Tests/offline callers injecting a primary feed should not implicitly
    # reach a second remote service. Production uses the real default.
    if view in singapore_annual.VIEW_CATEGORIES and (fetch is fetch_report or fetch_singapore is not None):
        getter = fetch_singapore or singapore_annual.fetch_dataset
        for dataset in singapore_annual.DATASETS:
            try:
                n, additional = singapore_annual.normalize(view, dataset, year, getter(dataset))
                if set(groups).intersection(additional):
                    raise ValueError("supplemental series collision")
                groups.update(additional)
                row_count += n
                supplements[dataset] = {"state": "validated", "rows": n, "series": len(additional),
                                        "publisher": singapore_annual.PUBLISHER}
            except (ValueError, KeyError, TypeError, OSError, TimeoutError):
                # Supplemental outage must not block UNODC. The old immutable
                # series is retained below, explicitly stale; do not reforecast.
                supplements[dataset] = {"state": "unavailable", "publisher": singapore_annual.PUBLISHER}
    fingerprint=hashlib.sha256(json.dumps([groups,supplements],sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()
    if prior and prior.get("source_hash")==fingerprint and prior.get("target_year")==target:
        return prior
    old=(prior or {}).get("locations",{})
    result={}
    for key,(meta,counts,unknown) in groups.items():
        # Historical data retained in published snapshots; preserve all available
        # actual yearly counts in the new snapshot (not silently zero-filled).
        history=[[y,n] for y,n in sorted(counts.items())]
        previous=old.get(key,{})
        issued=[dict(r) for r in previous.get("issued",[])]
        for item in issued:
            y=int(item["target"])
            if y in counts: item.update(observed=counts[y],error=round(counts[y]-item["expected"],2))
        contiguous=tail(counts); fit=model(contiguous,target)
        state="forecast_available" if fit else "historical_only"
        if fit and not any(r["target"]==str(target) for r in issued):
            issued.append({"target":str(target),"expected":fit["expected"],"raw_expected":fit["raw_expected"],"correction":fit["correction"],"issued_at":now.isoformat(),"observed":None,"error":None})
        forecast=next((r for r in issued if r["target"]==str(target)),None)
        if forecast and not fit:state="retained_after_error"
        result[key]={**meta,"state":state,"through":str(max(counts)) if counts else None,
                     "history":history,"unknown_years":unknown,"issued":issued[-10:],
                     **({"forecast":forecast} if forecast else {}),
                     **({"metrics":fit,"trained_at":now.isoformat()} if fit else {"reason":"Incomplete or stale annual history; no new forecast issued"})}
    for key,value in old.items():
        if key not in result:
            unavailable = supplements.get(value.get("source_dataset"), {}).get("state") == "unavailable"
            result[key]={**value,"state":"retained_after_error","reason":"Supplemental source unavailable; no new forecast issued" if unavailable else "Series absent in current provider report"}

    snapshot = {"fetched_at":now.isoformat(),"source_hash":fingerprint,"target_year":target,"report":"VC.IHR.PSRC.P5" if view==RATE_VIEW else REPORTS[view][0],"publisher":"World Bank / UNODC" if view==RATE_VIEW else "UNODC","frequency":"annual","locations":result,
                "source_rows":row_count,"disclaimer":"Official annual counts or rates, not all crime. Provider coverage and definitions vary; estimates are not live local forecasts."}
    if supplements:
        snapshot.update(publisher="UNODC and Singapore Police Force / SINGSTAT",source_status=supplements)
        snapshot["disclaimer"] += " Singapore national, police division and NPC counts are separate, overlapping series; do not add them together. No hourly or H3 data."
        # The Worker limits a decompressed snapshot to 1.5 MB. Never silently
        # truncate a dataset to fit; the previous good snapshot stays readable.
        if len(json.dumps(snapshot, ensure_ascii=True, separators=(",",":" )).encode()) > 1_500_000:
            raise ValueError("annual supplement snapshot exceeds storage cap")
    return snapshot
