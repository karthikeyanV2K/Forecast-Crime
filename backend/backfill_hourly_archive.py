"""Owner-only resumable historical aggregate backfill into existing D1.

Run on a trusted server with FORECAST_STORAGE_URL and FORECAST_STORAGE_TOKEN
already configured; no secrets on command line. No forecast issuance changes.
"""
import argparse
from datetime import date,datetime,timedelta,timezone
from zoneinfo import ZoneInfo
import global_hourly as hourly
from hourly_archive import month_payload, fingerprint
from d1_storage import Storage


def next_month(d):
    return date(d.year+(d.month==12),d.month%12+1,1)


def backfill(client,source,start,end,limit,now,fetch=None):
    if source not in hourly.SOURCES and source!="toronto":raise ValueError("unsupported source")
    zone=ZoneInfo("America/Toronto" if source=="toronto" else hourly.SOURCES[source][2])
    if source=="toronto":
        from toronto_hourly import fetch_hours,LAG
    else:LAG=hourly.LAG
    if start.day!=1 or end.day!=1 or not start<end or end>now.astimezone(zone).date()-timedelta(days=LAG):
        raise ValueError("use whole completed months older than provider lag")
    if not 1<=limit<=12:raise ValueError("bounded work: 1–12 months per invocation")
    summary={"verified_existing":0,"published":0,"pending":0,"processed":0}
    while start<end and summary["processed"]<limit:
        stop=next_month(start)
        month=start.strftime("%Y-%m")
        view=f"hourly-history:{source}:{month}"
        prior=client.snapshot(view)
        dates={start+timedelta(days=i) for i in range((stop-start).days)}
        regular={d for d in dates if hourly.regular_day(d,zone)}
        stored=(prior or {}).get("days",{})
        if set(stored)=={d.isoformat() for d in regular}:
            summary["verified_existing"]+=1
        else:
            if source=="toronto":
                vectors=(fetch or fetch_hours)(start,stop)
                from hourly_archive import valid_vector
                complete={d for d in regular if valid_vector(vectors.get(d))}
                counts={d.isoformat():vectors[d] for d in complete}
            else:
                _,hours,_,_,_,_,complete,_=hourly.aggregate_partitions(source,start,stop,fetch or hourly.download,keep_cells=False)
                counts={d.isoformat():[hours[d][h] for h in range(24)] for d in complete}
            if complete!=regular:
                summary["pending"]+=1
                break # No advance over missing evidence; restart from same month.
            _,payload=month_payload(source,month,counts,now)
            if fingerprint(stored)!=fingerprint(payload["days"]):client.publish([],{view:payload})
            summary["published"]+=1
        summary["processed"]+=1
        start=stop
    summary["next_month"]=start.isoformat() if start<end else None
    return summary


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source",choices=[*hourly.SOURCES,"toronto"])
    parser.add_argument("--start",type=date.fromisoformat,required=True)
    parser.add_argument("--end",type=date.fromisoformat,required=True)
    parser.add_argument("--max-months",type=int,default=1)
    args=parser.parse_args()
    import json
    print(json.dumps(backfill(Storage(),args.source,args.start,args.end,args.max_months,datetime.now(timezone.utc))))
if __name__=="__main__":main()
