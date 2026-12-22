"""Bounded validated city-count archive. No raw identifiers or coordinates."""
from datetime import date, timedelta
from zoneinfo import ZoneInfo

ARCHIVE_DAYS = 365
BACKFILL_DAYS = 28
PARTITION_DAYS = 28


def partitions(start,end,days=PARTITION_DAYS):
    if not start<end or days<1:raise ValueError("invalid archive bounds")
    while start<end:
        stop=min(end,start+timedelta(days=days))
        yield start,stop
        start=stop


def valid_vector(v):
    return isinstance(v,list) and len(v)==24 and all(type(n)==int and n>=0 for n in v) and sum(v)>0


def merge_history(prior, fresh, end, zone, older=None):
    """Accept only reconciled whole-day vectors; latest verified revision wins."""
    earliest=end-timedelta(days=ARCHIVE_DAYS)
    z=ZoneInfo(zone)
    from global_hourly import regular_day
    result={}
    for source in (prior or {},older or {},fresh):
        for label,v in source.items():
            try:
                d=date.fromisoformat(label)
                if earliest<=d<end and regular_day(d,z) and valid_vector(v):result[label]=v
            except (TypeError,ValueError):continue
    return dict(sorted(result.items()))


def backfill_window(history, recent_start, end):
    earliest=end-timedelta(days=ARCHIVE_DAYS)
    # Backfill oldest not-yet-collected contiguous region, bounded to 28 days.
    oldest=min([recent_start]+[date.fromisoformat(k) for k in history])
    start=max(earliest,oldest-timedelta(days=BACKFILL_DAYS))
    return (start,oldest) if start<oldest else None


# Independent month keys are append-only D1 snapshots; private storage API only.
import re
import hashlib
import json
from datetime import datetime, timezone

ARCHIVE_KEY = re.compile(r"hourly-history:(chicago|sanfrancisco|seattle|dallas|boston|austin|newyork|toronto):(\d{4}-(?:0[1-9]|1[0-2]))\Z")


def month_payload(source, month, vectors, now):
    key=f"hourly-history:{source}:{month}"
    if not ARCHIVE_KEY.fullmatch(key):raise ValueError("invalid monthly partition")
    days={k:v for k,v in sorted(vectors.items()) if k.startswith(month+"-") and valid_vector(v)}
    if not days:raise ValueError("empty monthly partition")
    return key,{"source":source,"month":month,"fetched_at":now.isoformat(),
                "schema":"city-hour-count-v1","days":days}


def fingerprint(vectors):
    return hashlib.sha256(json.dumps(vectors,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def archive_plan(snapshot, now):
    """At most one changed older month per available city per refresh.
    Newest active month is excluded; revisions use a new immutable snapshot.
    Manifest is only updated after verified private D1 readback.
    """
    planned={}
    for key,location in snapshot.get("locations",{}).items():
        if location.get("state")!="forecast_available":continue
        history=location.get("history_archive",{})
        if not history:continue
        local_now=now.astimezone(ZoneInfo(location["timezone"]))
        latest_month=local_now.strftime("%Y-%m")
        manifest=location.setdefault("archive_months",{})
        months=sorted({d[:7] for d in history if d[:7]<latest_month})
        for month in months:
            view, payload=month_payload(key,month,history,now)
            # A rolling edge month changes every day as its oldest vector expires.
            # Archive only complete regular-day months so it cannot starve newer
            # partitions. Explicitly missing days remain unarchived/pending.
            from global_hourly import regular_day
            first=date.fromisoformat(month+"-01")
            following=date(first.year+(first.month==12),first.month%12+1,1)
            z=ZoneInfo(location["timezone"])
            required={(first+timedelta(days=i)).isoformat() for i in range((following-first).days)
                      if regular_day(first+timedelta(days=i),z)}
            if set(payload["days"])!=required:continue
            digest=fingerprint(payload["days"])
            if manifest.get(month)==digest:continue
            planned[view]=(key, month, digest, payload)
            break
    return planned
