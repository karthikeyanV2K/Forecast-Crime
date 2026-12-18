"""Manually collect and evaluate bounded, official geocoded archive windows.

Only aggregate metrics are saved; no incident-level coordinate data is exported.
Count reconciliation is against each provider's published geocoded records,
not a certification of all crime or all reports in a jurisdiction.
"""
import argparse
import csv
import io
import json
import time
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlencode
from urllib.request import urlopen

from backend import micro_history as micro

SOURCES = {
    "chicago": ("Chicago, USA", "data.cityofchicago.org", "ijzp-q8t2", "id", "date", "latitude", "longitude"),
    "newyork": ("New York City, USA", "data.cityofnewyork.us", "qgea-i56i", "cmplnt_num", "cmplnt_fr_dt", "latitude", "longitude"),
    "sanfrancisco": ("San Francisco, USA", "data.sf.gov", "wg3w-h783", "row_id", "incident_datetime", "latitude", "longitude"),
}


def fetch(domain, dataset, params, fmt="json"):
    url = f"https://{domain}/resource/{dataset}.{fmt}?" + urlencode(params)
    for attempt in range(3):
        try:
            with urlopen(url, timeout=90) as response:
                body = response.read().decode("utf-8")
            return json.loads(body) if fmt == "json" else list(csv.DictReader(io.StringIO(body)))
        except (OSError, ValueError):
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def collect(source, start, end, requester=fetch):
    label, domain, dataset, key, stamp, lat, lon = SOURCES[source]
    if end < start or end >= datetime.now(timezone.utc).date() - timedelta(days=30):
        raise ValueError("use an ordered historical window ending at least 31 days ago")
    all_days = Counter()
    rows = []
    cursor = start
    while cursor <= end:
        stop = min(end + timedelta(days=1), cursor + timedelta(days=14))
        base = f"{stamp} >= '{cursor}T00:00:00' AND {stamp} < '{stop}T00:00:00'"
        where = f"{base} AND {lat} IS NOT NULL AND {lon} IS NOT NULL"
        day = f"date_trunc_ymd({stamp})"
        def day_counts(condition):
            items = requester(domain, dataset, {"$select": f"{day} as day,count(*) as n",
                "$where": condition, "$group": "day", "$order": "day", "$limit": 100})
            return Counter({str(x["day"])[:10]: int(x["n"]) for x in items})
        expected = day_counts(where)
        published = day_counts(base)
        # Require evidence every day, even if geocoded coverage is incomplete.
        for d in micro.iter_days(cursor, stop - timedelta(days=1)):
            if expected[d.isoformat()] <= 0 or published[d.isoformat()] <= 0:
                raise ValueError(f"unverified or empty reporting day: {d}")
        batch = []
        for offset in range(0, sum(expected.values()), 20000):
            batch.extend(requester(domain, dataset, {"$select": f"{key} as source_id,{day} as day,{lat} as lat,{lon} as lon",
                "$where": where, "$order": key, "$limit": 20000, "$offset": offset}, "csv"))
        actual = Counter(str(r["day"])[:10] for r in batch)
        if actual != expected or day_counts(where) != expected:
            raise ValueError(f"provider count mismatch or data changed: {cursor} to {stop}")
        for r in batch:
            rows.append({"source_id": r["source_id"], "date": r["day"][:10], "lat": r["lat"], "lon": r["lon"]})
        all_days.update(published)
        cursor = stop
    coverage = micro.Coverage(source, label, f"https://{domain}/d/{dataset}", start, end, True)
    return rows, coverage, sum(all_days.values())


def benchmark(source, start, end, horizon=7, folds=4):
    rows, coverage, published = collect(source, start, end)
    report = micro.report(rows, coverage, horizon, folds)
    if report["quality"]["duplicate_rows"]:
        raise ValueError("provider duplicate identifiers; investigate record unit before evaluation")
    report["snapshot_scope"] = "published geocoded rows only; historical revised snapshot, not prospective"
    report["published_rows_including_unlocated"] = published
    report["geocoded_fraction"] = len(rows) / published
    report["fetched_utc"] = datetime.now(timezone.utc).isoformat()
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", choices=SOURCES)
    parser.add_argument("--start", required=True, type=date.fromisoformat)
    parser.add_argument("--end", required=True, type=date.fromisoformat)
    parser.add_argument("--output", required=True)
    parser.add_argument("--folds", type=int, default=4)
    args = parser.parse_args()
    result = benchmark(args.source, args.start, args.end, folds=args.folds)
    with open(args.output, "x", encoding="utf-8") as f:
        json.dump(result, f, indent=2, allow_nan=False)
        f.write("\n")


if __name__ == "__main__":
    main()
