"""Derive time features from occurrence timestamps (global, hemisphere-aware)."""
import json
from datetime import datetime, timezone, timedelta

SEASONS_NORTH = {
    12: "winter", 1: "winter", 2: "winter",
    3: "spring", 4: "spring", 5: "spring",
    6: "summer", 7: "summer", 8: "summer",
    9: "autumn", 10: "autumn", 11: "autumn",
}
SEASONS_SOUTH = {m: ("summer" if v == "winter" else "winter" if v == "summer" else "autumn" if v == "spring" else "spring") for m, v in SEASONS_NORTH.items()}


def parse_dt(s):
    if not s:
        return None
    s = str(s).strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M",
                "%Y-%m-%d", "%d/%m/%Y %H:%M:%S", "%m/%d/%Y %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        try:
            from email.utils import parsedate_to_datetime
            dt = parsedate_to_datetime(s)
        except Exception:
            return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def derive(dt_str, lat=None, precision="exact"):
    dt = parse_dt(dt_str)
    if dt is None:
        return {
            "datetime": dt_str, "datetime_precision": "unknown", "time_hour": None,
            "day_of_week": None, "is_weekend": None, "month": None, "season": None,
        }
    hour = dt.hour if precision != "date_only" else None
    dow = dt.weekday()  # 0 Monday
    month = dt.month
    if lat is not None and lat < 0:
        season = SEASONS_SOUTH.get(month)
    else:
        season = SEASONS_NORTH.get(month)
    return {
        "datetime": dt.strftime("%Y-%m-%d %H:%M:%S") if precision != "date_only" else dt.strftime("%Y-%m-%d"),
        "datetime_precision": precision,
        "time_hour": hour,
        "day_of_week": dow,
        "is_weekend": 1 if dow >= 5 else 0,
        "month": month,
        "season": season,
    }


def _to_list(v):
    if v is None:
        return []
    if isinstance(v, list):
        return v
    if isinstance(v, str):
        try:
            parsed = json.loads(v)
            if isinstance(parsed, list):
                return parsed
        except Exception:
            pass
        return [x.strip() for x in v.split(",") if x.strip()]
    return [v]


def incident_datetimes(inc):
    """Return list of datetime objects for an incident, supporting multiple times/ranges."""
    inc = inc or {}
    raw = inc.get("raw") if isinstance(inc.get("raw"), dict) else {}
    out = []
    # explicit occurrence dates list
    od = inc.get("occurrence_dates")
    if od is None:
        od = raw.get("occurrence_dates") if isinstance(raw, dict) else None
    for s in _to_list(od):
        dt = parse_dt(s)
        if dt:
            out.append(dt)
    if not out:
        dt = parse_dt(inc.get("datetime"))
        if dt:
            out.append(dt)
            # date range expansion
            end = inc.get("datetime_end")
            if end is None and isinstance(raw, dict):
                end = raw.get("datetime_end")
            enddt = parse_dt(end)
            if enddt and enddt > dt:
                cur = dt
                days = 0
                while cur.date() < enddt.date() and days < 365:
                    cur = cur + timedelta(days=1)
                    out.append(cur)
                    days += 1
    # dedup preserving order
    seen = set()
    uniq = []
    for d in out:
        key = d.isoformat()
        if key not in seen:
            seen.add(key)
            uniq.append(d)
    return uniq
