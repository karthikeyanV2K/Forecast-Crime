"""Bounded public crime-report samples for an H3 observation map.

This is NOT a worldwide census, a live emergency feed, or a forecasting model.
Only official police incident portals are queried. No individual positions,
identifiers, free text, or raw records are persisted in the public snapshot.
"""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import re
import math

import h3
import requests

from ingest.open_crime import CITY_SOURCES, normalize_row

RESOLUTION = 8
WINDOW_DAYS = 30
ROW_LIMIT = 2500
CELL_LIMIT = 200
MIN_CELL_COUNT = 3
# Toronto's connector needs a potentially large CSV download; don't use it on
# the free web instance. Other sources can be added after a bounded API check.
CITIES = ("chicago", "sanfrancisco", "newyork", "seattle", "boston", "dallas")

CRIME = re.compile(
    r"\b(?:homicide|murder|manslaughter|assault|battery|robbery|burglary|theft|larceny|"
    r"shoplift\w*|stolen|arson|fraud|forgery|embezzl\w*|extortion|kidnap\w*|"
    r"sexual assault|sex\s+offen[cs]e\w*|rape|narcotic\w*|drug\w*|"
    r"weapons?\s+(?:offen[cs]e\w*|violation\w*|possession)|criminal\s+damage|"
    r"criminal\s+trespass|vandalism|motor vehicle theft)\b", re.I)
EXCLUDE = re.compile(r"\b(?:non[-\s]?criminal|non[-\s]?crime|lost property|found property|"
                     r"missing person|suspicious|civil matter|unfounded)\b", re.I)


def utc_now():
    return datetime.now(timezone.utc)


def source_url(cfg):
    if cfg["kind"] == "socrata":
        return f"https://{cfg['domain']}/resource/{cfg['dataset_id']}.json"
    return cfg["base_url"].rstrip("/") + "/api/3/action/datastore_search_sql"


def fetch_sample(city, since):
    """One bounded page per official source; never download full archives."""
    cfg = CITY_SOURCES[city]
    url = source_url(cfg)
    if cfg["kind"] == "socrata":
        params = {"$limit": ROW_LIMIT, "$where": cfg["where"].format(since=since),
                  "$order": cfg["order"]}
    elif cfg["kind"] == "ckan":
        params = {"sql": f'SELECT * FROM "{cfg["resource_id"]}" WHERE '
                         f'{cfg["sql_where"].format(since=since)} '
                         f'ORDER BY {cfg["sql_order"]} LIMIT {ROW_LIMIT}'}
    else:
        raise ValueError("Unbounded source is not supported")
    # Source URLs are fixed in the reviewed connector registry; no user URL,
    # credential, redirect, or raw payload is forwarded or retained.
    response = requests.get(url, params=params, timeout=(8, 35), allow_redirects=False)
    if response.status_code != 200:
        raise ValueError("Source did not return a successful response")
    raw = response.json()
    if cfg["kind"] == "ckan":
        raw = raw.get("result", {}).get("records") if isinstance(raw, dict) and raw.get("success") else None
    if not isinstance(raw, list) or len(raw) > ROW_LIMIT:
        raise ValueError("Invalid response or source cap exceeded")
    return raw


def aggregate(city, rows, since, now):
    cfg = CITY_SOURCES[city]
    counts, seen = Counter(), set()
    last = None
    for raw in rows:
        try:
            row = normalize_row(city, raw)
        except (TypeError, ValueError, OverflowError):
            continue
        if not row:
            continue
        if not math.isfinite(row["lat"]) or not math.isfinite(row["lon"]):
            continue
        kind = row.get("incident_type", "")
        if not CRIME.search(kind) or EXCLUDE.search(kind):
            continue
        day = row["datetime"][:10]
        if day < since or day > now.date().isoformat():
            continue
        key = row["source_id"]
        if key in seen:
            continue
        seen.add(key)
        cell = h3.latlng_to_cell(row["lat"], row["lon"], RESOLUTION)
        counts[cell] += 1
        last = max(last or day, day)
    eligible = [(cell, n) for cell, n in counts.most_common() if n >= MIN_CELL_COUNT]
    cells = []
    for cell, count in eligible[:CELL_LIMIT]:
        lat, lon = h3.cell_to_latlng(cell)
        cells.append({"h3": cell, "count": count, "lat": round(lat, 6), "lon": round(lon, 6),
                      "boundary": [[round(y, 6), round(x, 6)] for y, x in h3.cell_to_boundary(cell)]})
    return {"city": cfg["label"], "country": cfg["country"], "source": cfg["source"],
            "source_url": source_url(cfg), "state": "sampled" if seen else "no_usable_reports",
            "fetched_at": now.isoformat(), "since": since, "latest_report_date": last,
            "sample_rows": len(rows), "crime_reports": len(seen), "capped": len(rows) == ROW_LIMIT,
            "displayed_cells": len(cells), "withheld_cells": len(counts) - len(cells), "cells": cells}


def refresh(previous=None, *, fetch=fetch_sample, now=None):
    now = now or utc_now()
    since = (now.date() - timedelta(days=WINDOW_DAYS)).isoformat()
    prior = (previous or {}).get("sources", {})

    def read(city):
        try:
            return city, aggregate(city, fetch(city, since), since, now)
        except Exception:
            # Retain the earlier snapshot on source failure. Its original dates
            # and coverage remain visible, and it is never relabeled as fresh.
            old = prior.get(city)
            if isinstance(old, dict) and old.get("latest_report_date", "") and old["latest_report_date"] >= since:
                return city, {**old, "state": "retained_after_error", "last_attempt": now.isoformat()}
            cfg = CITY_SOURCES[city]
            return city, {"city": cfg["label"], "country": cfg["country"], "source": cfg["source"],
                          "source_url": source_url(cfg), "state": "unavailable", "last_attempt": now.isoformat(),
                          "cells": []}

    with ThreadPoolExecutor(max_workers=2) as pool:
        sources = dict(pool.map(read, CITIES))
    return {"fetched_at": now.isoformat(), "resolution": RESOLUTION, "window_days": WINDOW_DAYS,
            "row_limit": ROW_LIMIT, "min_cell_count": MIN_CELL_COUNT, "sources": sources}
