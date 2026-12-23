#!/usr/bin/env python3
"""Local/offline only. Import validated aggregate captures and replay known vintages."""
import argparse
from datetime import datetime, timezone, timedelta, date
import hashlib
import json
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.event_replay import (Series, append_observation, append_context, connect,
                                 instant, timeline, replay, context_for, historical_profile)

CITY_MAP = {"chicago":("chicago","US-CHI"), "sanfrancisco":("datasf","US-SF"),
            "seattle":("seattle","US-SEA"),"dallas":("dallas","US-DAL"),
            "boston":("boston","US-BOS"),"austin":("austin","US-AUS"),
            "newyork":("nyc","US-NYC"),"toronto":("toronto","CA-TOR")}
UTC = timezone.utc

def import_capture(conn, path, retrieved_at):
    """Bridge current validated global-hourly archive; never backdate publication.
    The capture contains provider-defined totals, not all crimes or all categories.
    Require actual capture time supplied by the operator. Use capture bytes hash.
    Source's own trained time is insufficient proof of older publication vintages.
    """
    raw=Path(path).read_bytes(); data=json.loads(raw)
    captured=instant(retrieved_at); fetched=instant(data["fetched_at"])
    if captured<fetched:
        raise ValueError("retrieval cannot predate snapshot")
    artifact=hashlib.sha256(raw).hexdigest()
    result=[]
    for key, (provider,area) in CITY_MAP.items():
        item=data.get("locations",{}).get(key,{})
        status=item.get("history_archive_status",{})
        if item.get("state")!="forecast_available" or status.get("partition_state")!="verified":
            result.append({"city":key,"state":"unavailable_or_unverified_archive","hour_rows":0})
            continue
        series=Series(provider,area,"city","provider_reported_total","hour","global-hourly-archive-v1","provider-total")
        zone=ZoneInfo(item["timezone"]); count=0
        for label,vector in sorted(item.get("history_archive",{}).items()):
            if not isinstance(vector,list) or len(vector)!=24 or any(type(x)!=int or x<0 for x in vector) or not sum(vector):
                continue
            d=date.fromisoformat(label)
            start=datetime.combine(d,datetime.min.time(),zone)
            following=datetime.combine(d+timedelta(days=1),datetime.min.time(),zone)
            t=start.astimezone(UTC)
            if following.astimezone(UTC)-t != timedelta(days=1) or t.minute!=0:
                continue
            if t+timedelta(days=1)>fetched:
                continue
            for hour,value in enumerate(vector):
                append_observation(conn,series,start=t+timedelta(hours=hour),
                                   published_at=captured,collected_at=captured,state="complete",count=value,
                                   artifact_sha256=artifact)
                count+=1
        result.append({"city":key,"state":"imported" if count else "no_valid_vectors","hour_rows":count,
                       "series":series.__dict__})
    return {"snapshot_sha256":artifact,"capture_time":captured.isoformat(),"sources":result,
            "notice":"Captured revised archive; not available to replay before capture. No claims of exhaustive crime coverage."}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",required=True,help="local ledger database; separate from production")
    sub=p.add_subparsers(dest="command",required=True)
    ingest=sub.add_parser("import-jsonl");ingest.add_argument("path")
    capture=sub.add_parser("import-hourly-capture");capture.add_argument("path");capture.add_argument("--retrieved-at",required=True)
    context=sub.add_parser("import-context-jsonl");context.add_argument("path")
    f=sub.add_parser("timeline");f.add_argument("--series",required=True,help="JSON series definition");f.add_argument("--origin",required=True);f.add_argument("--horizon",type=int,default=1)
    r=sub.add_parser("replay");r.add_argument("--series",required=True);r.add_argument("--origins",required=True,help="JSON array of aligned UTC origins");r.add_argument("--evaluate-at",required=True);r.add_argument("--horizon",type=int,default=1)
    q=sub.add_parser("profile");q.add_argument("--series",required=True);q.add_argument("--origin",required=True)
    b=sub.add_parser("benchmark-timesfm");b.add_argument("--series",required=True);b.add_argument("--origins",required=True);b.add_argument("--evaluate-at",required=True);b.add_argument("--horizon",type=int,default=1);b.add_argument("--checkpoint",required=True)
    args=p.parse_args(); conn=connect(args.db)
    try:
        if args.command=="import-hourly-capture":
            value=import_capture(conn,args.path,args.retrieved_at)
        elif args.command in {"import-jsonl","import-context-jsonl"}:
            n=0
            with open(args.path,encoding="utf-8") as f:
                for line in f:
                    if not line.strip():continue
                    row=json.loads(line)
                    if args.command=="import-jsonl":
                        append_observation(conn,Series(**row.pop("series")),**row)
                    else:append_context(conn,**row)
                    n+=1
            value={"rows_processed":n,"note":"Local import only; source authenticity must be established upstream."}
        else:
            series=Series(**json.loads(args.series))
            if args.command=="timeline":
                value={"series":series.__dict__,"windows":[dict(forecast=x,context=context_for(conn,series,x["target"],args.origin)) for x in timeline(conn,series,args.origin,args.horizon)]}
            elif args.command=="profile":
                value=historical_profile(conn,series,args.origin)
            elif args.command=="benchmark-timesfm":
                from backend.event_timesfm import load_local,benchmark
                value=benchmark(conn,series,json.loads(args.origins),args.evaluate_at,args.horizon,load_local(args.checkpoint))
            else:value=replay(conn,series,json.loads(args.origins),args.evaluate_at,args.horizon)
        print(json.dumps(value,indent=2,allow_nan=False))
    finally:conn.close()

if __name__=="__main__":
    main()
