"""Citywide hourly CSI row counts, no geospatial forecasting."""
from collections import defaultdict
from datetime import date,datetime,timedelta
from statistics import mean
from zoneinfo import ZoneInfo
import json
import toronto_daily as td
from forecast_learning import scores
from forecast_intervals import band,CALIBRATION_DAYS

LAG=td.LAG
MODEL="toronto-lagged-hour-count-v1"
ZONE=ZoneInfo("America/Toronto")

def fetch_hours(start,end,request=td.query):
    # Each bounded query contains <= 28*24 groups, below the ArcGIS limit.
    # Compare with independently reconciled daily totals, never extrapolate.
    daily=td.fetch_counts(start,end,request)
    dates=[start+timedelta(days=i) for i in range((end-start).days)]
    if any(d not in daily for d in dates):raise ValueError("missing Toronto days")
    vectors={d:[0]*24 for d in dates}; seen=set()
    for i in range(0,len(dates),28):
        days=dates[i:i+28]; years=defaultdict(list)
        for d in days:years[d.year].append(str(d.timetuple().tm_yday))
        where=" OR ".join("(OCC_YEAR='"+str(y)+"' AND OCC_DOY IN ("+",".join("'"+n+"'" for n in ds)+"))" for y,ds in years.items())
        result=request({"where":where,"groupByFieldsForStatistics":"OCC_YEAR,OCC_DOY,OCC_HOUR",
          "outStatistics":json.dumps([{"statisticType":"count","onStatisticField":"OBJECTID","outStatisticFieldName":"n"}]),"returnGeometry":"false"})
        if result.get("error") or result.get("exceededTransferLimit"):raise ValueError("truncated Toronto hours")
        rows=result["features"]
        if not isinstance(rows,list) or len(rows)>len(days)*24:raise ValueError("invalid hourly groups")
        for r in rows:
            a=r["attributes"];y=td.integer(a["OCC_YEAR"]);doy=td.integer(a["OCC_DOY"]);hour=td.integer(a["OCC_HOUR"]);n=td.integer(a["n"])
            d=date(y,1,1)+timedelta(days=doy-1)
            if doy<1 or d.year!=y or d not in days or not 0<=hour<24 or (d,hour) in seen:raise ValueError("invalid or duplicate hour")
            vectors[d][hour]=n;seen.add((d,hour))
    if any(sum(vectors[d])!=daily[d] or daily[d]<=0 for d in dates):raise ValueError("hour total mismatch")
    total=sum(daily.values())
    if sum(v[0] for v in vectors.values())/total>.95:raise ValueError("timestamps concentrated at midnight")
    return vectors

def source(prior,now,fetch=fetch_hours):
    from global_hourly import fit,predict,regular_day,TRAIN,TEST,issued_before_day,reconcile
    from hourly_archive import merge_history
    today=now.astimezone(ZONE).date();target=today+timedelta(days=1)
    end=today-timedelta(days=LAG);start=end-timedelta(days=TRAIN+2*(LAG+1)+TEST+CALIBRATION_DAYS+7)
    base={"name":"Toronto","country":"Canada","country_code":"CA","timezone":"America/Toronto","source_url":td.LAYER,
          "source_release_frequency":"historical batch; cadence unverified","category":"Selected community safety indicators",
          "count_unit":"reported offence or victim rows by local occurrence hour","frequency":"hourly","assumed_reporting_lag_days":LAG}
    try:
        if not regular_day(target,ZONE):raise ValueError("DST target")
        vectors=fetch(start,end)
        dates=[start+timedelta(days=i) for i in range((end-start).days)]
        if any(d not in vectors or len(vectors[d])!=24 or any(type(n)!=int or n<0 for n in vectors[d]) or not sum(vectors[d]) for d in dates):
            raise ValueError("missing or invalid Toronto count vector")
        days=[d for d in dates if regular_day(d,ZONE)]
        v=lambda d:vectors[d]
        # Choose model on an earlier replay, then calibrate on later days.
        selected_days=[d for d in days if d<days[-CALIBRATION_DAYS]-timedelta(days=LAG+1)]
        _,b,c,selected,replay=fit(selected_days,target,v,lag=LAG)
        def estimate(train,t):
            return predict(train,t,v) if selected else [mean(x) for x in zip(*(v(d) for d in train))]
        calibration=[]
        for t in days[-CALIBRATION_DAYS:]:
            train=[d for d in days if d<t-timedelta(days=LAG+1)][-TRAIN:]
            if len(train)<TRAIN:raise ValueError("short calibration history")
            p=estimate(train,t)
            calibration.append(max(abs(a-e) for a,e in zip(v(t),p)))
        interval=band(calibration,"hourly_daily_max_abs_residual")
        expected=[round(n,3) for n in estimate(days[-TRAIN:],target)]
        baseline=[round(mean(n),3) for n in zip(*(v(d) for d in days[-TRAIN:]))]
        issued=[dict(i) for i in prior.get("issued_days",[])]
        for item in issued:
            d=date.fromisoformat(item["day"])
            if d in days and issued_before_day(item,d,ZONE):reconcile(item,v(d),now)
        if not any(i["day"]==target.isoformat() for i in issued):
            issued.append({"day":target.isoformat(),"expected":expected,"baseline":baseline,"issued_at":now.isoformat(),"model":MODEL,
                           "selected":"weekday" if selected else "mean",**({"interval":interval} if interval else {})})
        current=next(i for i in issued if i["day"]==target.isoformat());issued=issued[-(LAG+60):]
        history=[{"target":f'{item["day"]}T{h:02d}:00:00',"expected":p,"observed":item["observed"][h]}
                 for item in issued if "observed" in item for h,p in enumerate(item["expected"])]
        backtest=[{"target":f'{d.isoformat()}T{h:02d}:00:00',"expected":round((p if selected else bp)[h],3),"observed":a[h]}
                  for d,p,bp,a in replay for h in range(24)]
        archive=merge_history(prior.get("history_archive",{}),{d.isoformat():v(d) for d in days},end,str(ZONE))
        return {**base,"history_archive":archive,"archive_months":dict(prior.get("archive_months",{})),
                "history_archive_status":{"state":"recent_validated","days":len(archive),"first":min(archive,default=None),
                    "last":max(archive,default=None),"retention_days":365},"state":"forecast_available","trained_at":now.isoformat(),"through":days[-1].isoformat(),
                "source_rows":sum(sum(vectors[d]) for d in dates),"valid_time_rows":sum(sum(vectors[d]) for d in dates),"geocoded_rows":0,
                "forecast_day":current,"forecast":{"target":target.isoformat()+"T00:00:00","expected":current["expected"][0],"observed":None,
                **({"interval":current["interval"]} if "interval" in current else {})},"issued_days":issued,"issued":history[-48:],
                "metrics":{"model":MODEL,"training_days":TRAIN,"backtest_days":TEST,"baseline_mae":b,"candidate_mae":c,"recent_backtest":backtest[-24:],
                           "raw_expected":current["baseline"][0],"correction":round(current["expected"][0]-current["baseline"][0],3),
                           "expected":current["expected"][0],"comparison_kind":"lag-matched retrospective model selection; prospective accuracy not yet established"},
                "prospective":scores(issued),"h3":{"resolution":8,"frequency":"day","target":target.isoformat(),"state":"not_supported","cells":{},"coverage":"No geographic forecast; public occurrence locations are deliberately offset."}}
    except (ValueError,KeyError,TypeError,OSError,TimeoutError):
        return {**prior,**base,"state":"retained_after_error" if prior.get("forecast") else "insufficient_or_unavailable","reason":"Official hourly source incomplete, stale, or unavailable; no new issuance"}
