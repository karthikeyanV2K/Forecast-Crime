"""Bounded city-hour and resolution-8 daily H3 counts from official portals.

Raw coordinates and row IDs are used transiently, never stored or served.
No coverage is inferred from country-level data or from a missing feed.
"""
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, date, timedelta, timezone
from statistics import mean
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo
import json
import math
import h3
from forecast_learning import scores, cell_scores, count
from forecast_intervals import issued_hourly_band

LAG = 14
DAYS = 84
TRAIN = 42
TEST = 14
CAP = 100_000
PAGE = 5000
MIN_CELL_RECORDS = 30
MAX_CELLS = 100
MAX_HOURLY_CELLS = 12
MIN_HOURLY_RECORDS = 120
CITY_LEDGER_DAYS = 64
CELL_LEDGER_DAYS = 32
MODEL = "lagged-weekday-hour-count-v2"
# Local floating occurrence timestamps; source-specific record units.
SOURCES = {
    "chicago": ("Chicago","United States","America/Chicago","data.cityofchicago.org","ijzp-q8t2","id","date",None,"latitude","longitude"),
    "sanfrancisco": ("San Francisco","United States","America/Los_Angeles","data.sf.gov","wg3w-h783","row_id","incident_datetime",None,"latitude","longitude"),
    "seattle": ("Seattle","United States","America/Los_Angeles","data.seattle.gov","tazs-3rd5","offense_id","offense_date",None,"latitude","longitude"),
    "dallas": ("Dallas","United States","America/Chicago","www.dallasopendata.com","qv6i-rri7","servnumid","date1","time1",None,None),
    "boston": ("Boston","United States","America/New_York","data.boston.gov","b973d8cb-eeb2-4e7e-99da-c92938efc9c0","_id","OCCURRED_ON_DATE",None,"Lat","Long"),
    "austin": ("Austin","United States","America/Chicago","data.austintexas.gov","fdj4-gpfu","incident_report_number","occ_date","occ_time",None,None),
    "newyork": ("New York","United States","America/New_York","data.cityofnewyork.us","5uac-w243","cmplnt_num","cmplnt_fr_dt","cmplnt_fr_tm","latitude","longitude"),
}
BOUNDS={"dallas":(32.5,33.1,-97.1,-96.5),"boston":(42.2,42.5,-71.3,-70.8),"chicago":(41.5,42.1,-88.0,-87.4),"sanfrancisco":(37.6,38.0,-123.0,-122.2),"seattle":(47.4,47.8,-122.5,-122.1),"newyork":(40.45,41.0,-74.3,-73.65)}
UNSUPPORTED = {"uk":"Public police incident data is monthly; no occurrence hour"}
def request(url, params):
    with urlopen(Request(url+"?"+urlencode(params),headers={"Accept":"application/json","User-Agent":"Forecast-Crime/1.0"}), timeout=40) as res:
        raw=res.read(4_000_001)
    if len(raw)>4_000_000: raise ValueError("response cap")
    return json.loads(raw)

def download(key,start,end):
    _,_,_,host,dataset,ident,stamp,clock,lat,lon=SOURCES[key]
    if key=="boston":
        return download_boston(start,end)
    url=f"https://{host}/resource/{dataset}.json"
    where=f"{stamp} >= '{start}' AND {stamp} < '{end}'"
    def total():
        rows=request(url,{"$select":"count(*) AS n","$where":where})
        return int(rows[0]["n"])
    expected=total()
    if not 0<expected<=CAP: raise ValueError("empty or over-budget source")
    fields=[ident,stamp]+([lat,lon] if lat and lon else [])+([clock] if clock else [])
    rows=[]; seen=set()
    for offset in range(0,expected,PAGE):
        page=request(url,{"$select":",".join(fields),"$where":where,"$order":ident,"$limit":PAGE,"$offset":offset})
        if not isinstance(page,list) or len(page)!=min(PAGE,expected-offset): raise ValueError("incomplete page")
        for row in page:
            identity=row.get(ident)
            if identity is None or identity in seen: raise ValueError("duplicate/missing row identifier")
            seen.add(identity)
            rows.append(row)
    if total()!=expected or len(rows)!=expected: raise ValueError("source changed during paging")
    return rows

def download_boston(start,end):
    _,_,_,host,dataset,ident,stamp,_,lat,lon=SOURCES["boston"]
    url=f"https://{host}/api/3/action/datastore_search_sql"
    where=f""" "{stamp}" >= '{start}' AND "{stamp}" < '{end}' """
    def sql(q):
        result=request(url,{"sql":q})
        if result.get("success") is not True:raise ValueError("CKAN query failed")
        return result["result"]["records"]
    def count():return int(sql(f'SELECT COUNT(*) AS n FROM "{dataset}" WHERE {where}')[0]["n"])
    n=count()
    if not 0<n<=CAP:raise ValueError("empty or over-budget source")
    rows=[];seen=set()
    for offset in range(0,n,PAGE):
        page=sql(f'SELECT "{ident}","{stamp}","{lat}","{lon}" FROM "{dataset}" WHERE {where} ORDER BY "{ident}" LIMIT {PAGE} OFFSET {offset}')
        if len(page)!=min(PAGE,n-offset):raise ValueError("incomplete page")
        for r in page:
            if r.get(ident) is None or r[ident] in seen:raise ValueError("missing or duplicated ID")
            seen.add(r[ident]);rows.append(r)
    if count()!=n:raise ValueError("source changed during paging")
    return rows

def regular_day(day, zone):
    a=datetime.combine(day,datetime.min.time(),zone)
    b=datetime.combine(day+timedelta(days=1),datetime.min.time(),zone)
    return b.astimezone(timezone.utc)-a.astimezone(timezone.utc)==timedelta(days=1)

def aggregate(key,rows,start,end):
    _,_,zone,_,_,_,stamp,clock,lat,lon=SOURCES[key]
    z=ZoneInfo(zone)
    hours=defaultdict(Counter); cells=defaultdict(Counter); cell_hours=defaultdict(Counter); valid=0; geocoded=0
    incomplete_time_days=set(); unknown_time_day=False
    for row in rows:
        raw=None
        try:
            raw=row[stamp]
            if clock:
                clock_value=row[clock]
                if key=="austin":
                    if not str(clock_value).isdigit() or len(str(clock_value))>4:raise ValueError("invalid HHMM")
                    hhmm=str(clock_value).zfill(4);clock_value=hhmm[:2]+":"+hhmm[2:]+":00"
                elif "T" in clock_value:clock_value=clock_value.split("T",1)[1]
                t=datetime.fromisoformat(raw[:10]+"T"+clock_value)
            else:
                if len(raw)<16: raise ValueError("date-only")
                t=datetime.fromisoformat(raw)
            if t.tzinfo is not None: raise ValueError("unexpected timezone")
            if not start<=t.date()<end: raise ValueError("out of window")
        except (ValueError,TypeError,KeyError):
            # A known occurrence day with a missing/invalid hour is incomplete;
            # an invalid date cannot be localized, so no day can be reconciled.
            try:
                candidate=date.fromisoformat(raw[:10])
                if not start<=candidate<end: raise ValueError("out of window")
                incomplete_time_days.add(candidate)
            except (ValueError,TypeError):
                unknown_time_day=True
            continue
        valid+=1; hours[t.date()][t.hour]+=1
        try:
            y,x=float(row[lat]),float(row[lon])
            if not math.isfinite(y+x) or not -90<y<90 or not -180<x<180 or y==0 or x==0: continue
            south,north,west,east=BOUNDS[key]
            if not south<=y<=north or not west<=x<=east:continue
            cell=h3.latlng_to_cell(y,x,8)
        except (ValueError,TypeError,KeyError):
            continue
        geocoded+=1; cells[t.date()][cell]+=1; cell_hours[t.date()][(cell,t.hour)]+=1
    days=[start+timedelta(days=i) for i in range((end-start).days)]
    # An all-missing day is unknown, not zero. Require every day and 99% valid time.
    if not rows or valid/len(rows)<.99 or sum(hours[d][0] for d in days)/valid>.95 or any(not hours[d] for d in days): raise ValueError("incomplete timestamps or days")
    regular=[d for d in days if regular_day(d,z)]
    reconciled=set() if unknown_time_day else set(regular)-incomplete_time_days
    return regular,hours,cells,cell_hours,valid,geocoded,reconciled

def predict(train,target,vector):
    same=[d for d in train if d.weekday()==target.weekday()]
    return [mean(v) for v in zip(*(vector(d) for d in same))]

def fit(days,target,vector,lag=LAG):
    # Benchmark same weekday hourly versus all-day mean hourly, matched lag.
    candidate=[]; baseline=[]; replay=[]
    for t in days[-TEST:]:
        available=[d for d in days if d<t-timedelta(days=lag+1)][-TRAIN:]
        if len(available)<TRAIN: raise ValueError("insufficient training")
        p=predict(available,t,vector); b=[mean(v) for v in zip(*(vector(d) for d in available))]
        actual=vector(t)
        candidate.extend(abs(a-e) for a,e in zip(actual,p))
        baseline.extend(abs(a-e) for a,e in zip(actual,b))
        replay.append((t,p,b,actual))
    train=days[-TRAIN:]
    a=mean(candidate); b=mean(baseline)
    selected=a<=b
    expected=predict(train,target,vector) if selected else [mean(v) for v in zip(*(vector(d) for d in train))]
    return [round(n,3) for n in expected],round(b,4),round(a,4),selected,replay

def source(key,prior,now,fetch=download):
    name,country,zone,host,dataset,*_=SOURCES[key]
    z=ZoneInfo(zone); today=now.astimezone(z).date()
    target=today+timedelta(days=1); end=today-timedelta(days=LAG); start=end-timedelta(days=DAYS)
    base={"name":name,"country":country,"country_code":"US","timezone":zone,"source_url":f"https://{host}/d/{dataset}" if key!="boston" else f"https://{host}/dataset/crime-incident-reports-august-2015-to-date-source-new-system",
          "count_unit":"provider records by local occurrence time","frequency":"hourly","assumed_reporting_lag_days":LAG}
    try:
        if not regular_day(target,z): raise ValueError("DST transition target")
        rows=fetch(key,start,end)
        days,hours,cells,cell_hours,valid,geo,reconciled=aggregate(key,rows,start,end)
        v=lambda d:[hours[d][h] for h in range(24)]
        schedule,b,c,selected,replay=fit(days,target,v)
        # One immutable 24-hour issuance per target day. Prior target values are
        # retained, only matching published outcomes may be added or revised.
        issued=[dict(item) for item in prior.get("issued_days",[])]
        for item in issued:
            d=date.fromisoformat(item["day"])
            if d in reconciled: item.update(observed=v(d),observed_complete=True)
        if not any(i["day"]==target.isoformat() for i in issued):
            interval=issued_hourly_band(issued,MODEL,end-timedelta(days=1),z)
            issued.append({"day":target.isoformat(),"expected":schedule,"issued_at":now.isoformat(),
                           "baseline":[round(mean(n),3) for n in zip(*(v(d) for d in days[-TRAIN:]))],
                           "model":MODEL,"selected":"weekday" if selected else "mean",
                           **({"interval":interval} if interval else {})})
        current=next(i for i in issued if i["day"]==target.isoformat())
        ref=current.get("baseline")
        baseline_metadata={}
        if isinstance(ref,list) and len(ref)==24 and count(ref[0]):
            baseline_metadata={"raw_expected":ref[0],
                               "correction":round(current["expected"][0]-ref[0],3)}
        # H3 selected only on data before holdout and publication lag.
        selection_days=days[:-TEST-LAG-1]; totals=Counter()
        for d in selection_days:totals.update(cells[d])
        # Location coverage is explicit. Do not infer exact incident positions.
        hexes={}
        if geo/valid>=.80 and all(sum(cells[d].values())/sum(hours[d].values())>=.80 for d in days):
            for cell,n in sorted(totals.items(),key=lambda p:(-p[1],p[0]))[:MAX_CELLS]:
                if n<MIN_CELL_RECORDS:continue
                vector=lambda d:[cells[d][cell]]
                p,hb,hc,chosen,_=fit(days,target,vector)
                hexes[cell]={"expected":p[0],"baseline_mae":hb,"candidate_mae":hc,"training_records":n,
                             "selected":"weekday" if chosen else "mean",
                             "baseline":round(mean(cells[d][cell] for d in days[-TRAIN:]),3)}
        previous_hex=[dict(i) for i in prior.get("h3_issued",[])]
        for item in previous_hex:
            d=date.fromisoformat(item["day"])
            if d in reconciled and sum(cells[d].values()) == sum(hours[d].values()):
                item["observed"]={cell:cells[d][cell] for cell in item["expected"]}
        if hexes and not any(i["day"]==target.isoformat() for i in previous_hex):
            previous_hex.append({"day":target.isoformat(),"expected":{cell:m["expected"] for cell,m in hexes.items()},
                                 "baseline":{cell:m["baseline"] for cell,m in hexes.items()},
                                 "issued_at":now.isoformat()})
        previous_hex=previous_hex[-CELL_LEDGER_DAYS:]
        current_hex=next((i for i in previous_hex if i["day"]==target.isoformat()),None)
        # Only current, trained cells; old issued values never change.
        if current_hex:
            prior_cells=prior.get("h3",{}).get("cells",{}) if prior.get("h3",{}).get("target")==target.isoformat() else {}
            if current_hex["issued_at"] != now.isoformat():
                # Metadata must describe the frozen forecast, not a retrain on a retry.
                hexes={cell:prior_cells.get(cell,{}) for cell in current_hex["expected"]}
            hexes={cell:{**hexes.get(cell,{}),"expected":p,"boundary":h3.cell_to_boundary(cell),"center":h3.cell_to_latlng(cell)} for cell,p in current_hex["expected"].items()}
        else:hexes={}
        # Separately benchmark aggregate cell/hour counts; daily cell totals
        # are not divided by 24 or substituted for missing hourly evidence.
        cell_schedules={}
        for cell,n in sorted(totals.items(),key=lambda p:(-p[1],p[0]))[:MAX_HOURLY_CELLS]:
            if cell not in hexes or n<MIN_HOURLY_RECORDS or sum(cells[d][cell]>0 for d in selection_days)<12:
                continue
            cv=lambda d:[cell_hours[d][(cell,h)] for h in range(24)]
            p,hb,hc,chosen,_=fit(days,target,cv)
            cell_schedules[cell]={"expected":p,"baseline_mae":hb,"candidate_mae":hc,"selected":"weekday" if chosen else "mean",
                                  "baseline":[round(mean(n),3) for n in zip(*(cv(d) for d in days[-TRAIN:]))]}
        hourly_hex=[dict(i) for i in prior.get("h3_hourly_issued",[])]
        for item in hourly_hex:
            d=date.fromisoformat(item["day"])
            if d in reconciled and sum(cells[d].values()) == sum(hours[d].values()):
                item["observed"]={cell:[cell_hours[d][(cell,h)] for h in range(24)] for cell in item["expected"]}
        if cell_schedules and not any(i["day"]==target.isoformat() for i in hourly_hex):
            hourly_hex.append({"day":target.isoformat(),"expected":{cell:m["expected"] for cell,m in cell_schedules.items()},
                               "baseline":{cell:m["baseline"] for cell,m in cell_schedules.items()},"issued_at":now.isoformat()})
        hourly_hex=hourly_hex[-CELL_LEDGER_DAYS:]
        current_hourly=next((i for i in hourly_hex if i["day"]==target.isoformat()),None)
        if current_hourly:
            for cell,values in current_hourly["expected"].items():
                if cell in hexes:
                    hexes[cell]["hourly_expected"]=values
                    if cell in cell_schedules and current_hourly["issued_at"] == now.isoformat():
                        hexes[cell]["hourly_metrics"]={k:v for k,v in cell_schedules[cell].items() if k!="expected"}
        history=[]
        for item in issued:
            if "observed" in item:
                history.extend({"target":f'{item["day"]}T{h:02d}:00:00',"expected":p,"observed":item["observed"][h]} for h,p in enumerate(item["expected"]))
        backtest=[]
        for t,p,bp,a in replay:
            backtest.extend({"target":f'{t.isoformat()}T{h:02d}:00:00',"expected":round((p if selected else bp)[h],3),"observed":a[h]} for h in range(24))
        return {**base,"state":"forecast_available","trained_at":now.isoformat(),"through":days[-1].isoformat(),
                "source_rows":len(rows),"valid_time_rows":valid,"geocoded_rows":geo,"reconciled_time_days":len(reconciled),"forecast_day":current,
                "forecast":{"target":target.isoformat()+"T00:00:00","expected":current["expected"][0],"observed":None,
                            **({"interval":current["interval"]} if "interval" in current else {})},
                "issued_days":issued[-CITY_LEDGER_DAYS:],"issued":history[-48:],
                "metrics":{"model":MODEL,"training_days":TRAIN,"backtest_days":TEST,"baseline_mae":b,"candidate_mae":c,
                           "recent_backtest":backtest[-24:],**baseline_metadata,
                           "expected":current["expected"][0],"comparison_kind":"lag-matched retrospective model selection; independent prospective scoring reported separately; publication vintages unavailable"},
                "h3":{"resolution":8,"frequency":"day","target":target.isoformat(),"state":"forecast_available" if hexes else "insufficient_geocoded_history",
                      "cells":hexes,"coverage":"selected geocoded provider records only; scoring requires all records geocoded on the target day; no individual or exact-location forecast"},
                "h3_issued":previous_hex,"h3_hourly_issued":hourly_hex,
                "prospective":scores(issued[-CITY_LEDGER_DAYS:]),
                "h3_prospective":cell_scores(previous_hex),
                "h3_hourly_prospective":cell_scores(hourly_hex,hourly=True)}
    except (ValueError,KeyError,TypeError,OSError,TimeoutError):
        return {**base,**prior,"state":"retained_after_error" if prior.get("forecast") else "insufficient_or_unavailable",
                "reason":"Official source incomplete, stale, over budget, or unavailable; no new issue"}

def refresh(prior=None,now=None,fetch=download,toronto_fetch=None):
    now=now or datetime.now(timezone.utc); old=(prior or {}).get("locations",{})
    with ThreadPoolExecutor(max_workers=2) as pool:
        values=list(pool.map(lambda k:source(k,old.get(k,{}),now,fetch),SOURCES))
    from toronto_hourly import source as toronto_source
    locations=dict(zip(SOURCES,values))
    locations["toronto"]=toronto_source(old.get("toronto",{}),now,**({"fetch":toronto_fetch} if toronto_fetch is not None else {}))
    return {"fetched_at":now.isoformat(),"model":MODEL,"locations":locations,
            "unsupported":UNSUPPORTED,"disclaimer":"Reported records only. H3 daily and eligible hourly aggregate counts are approximate, selected cells only. Unknown elsewhere."}
