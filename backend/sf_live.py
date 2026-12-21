"""Separate San Francisco pilot. Store citywide hourly counts only."""
import json
import logging
import time

import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge

from hourly import ROOT, fetch, save

STORE = ROOT / "sf"
ZONE = "America/Los_Angeles"
URL = "https://data.sf.gov/resource/{}.json"
LIVE = "gnap-fj3t"
CLOSED = "2zdj-bwza"
REPORTS = "wg3w-h783"
H = pd.Timedelta(hours=1)


def hourly_counts(dataset, start):
    stamp, key = ("incident_datetime", "incident_number") if dataset == REPORTS else (
        "dispatch_datetime", "cad_number")
    group = f"date_trunc_ymd({stamp}),date_extract_hh({stamp})"
    rows = json.loads(fetch(URL.format(dataset), {
        "$select": f"date_trunc_ymd({stamp}) as day,date_extract_hh({stamp}) as hr,"
                   f"count(distinct {key}) as n,max({stamp}) as latest",
        "$where": f"{stamp} >= '{start.date()}'", "$group": group, "$limit": 10000}))
    if not rows or len(rows) >= 10000:
        raise ValueError("Empty or truncated DataSF response")
    series = pd.Series({pd.Timestamp(r["day"]) + int(r["hr"]) * H: int(r["n"]) for r in rows})
    return series.sort_index(), max(pd.Timestamp(r["latest"]) for r in rows)


def _cached_history(cache, today):
    try:
        if cache["day"] != str(today.date()) or len(cache["values"]) != 2:
            return None
        start = today - 84 * 24 * H
        results = []
        for data in cache["values"]:
            if not isinstance(data, dict) or not 1 <= len(data) <= 84 * 24:
                return None
            if not all(type(v) is int and v >= 0 for v in data.values()):
                return None
            series = pd.Series({pd.Timestamp(k): v for k, v in data.items()}).sort_index()
            if (series.index[0] != start or series.index[-1] < today - 5 * 24 * H
                    or series.index[-1] >= today or
                    not series.index.equals(pd.date_range(start, series.index[-1], freq="h"))
                    or (series.resample("D").sum() == 0).any()):
                return None
            results.append(series)
        return results
    except (KeyError, ValueError, TypeError, OverflowError):
        return None


def history(today, source_cache=None, cache_saved=None):
    STORE.mkdir(parents=True, exist_ok=True)
    path = STORE / "history.json"
    if source_cache and source_cache.get("kind") == "sf-aggregates-v1":
        remote = source_cache.get("history", {})
        values = _cached_history(remote, today)
        if values is not None:
            save(path, remote)
            return values
    if path.exists():
        cache = json.loads(path.read_text())
        values = _cached_history(cache, today)
        if values is not None:
            if cache_saved is not None:
                cache_saved(dict(kind="sf-aggregates-v1", history=cache))
            return values
    start = today - 84 * 24 * H
    values = []
    for dataset in (REPORTS, CLOSED):
        counts, latest = hourly_counts(dataset, start)
        if latest < today - 4 * 24 * H or counts.index.min() >= start + 24 * H:
            raise ValueError("DataSF history is stale or incomplete")
        index = pd.date_range(start, latest.normalize(), freq="h", inclusive="left")
        totals = counts.reindex(index, fill_value=0)
        if (totals.resample("D").sum() == 0).any():
            raise ValueError("Missing day in DataSF history")
        values.append(totals)
    value = dict(day=str(today.date()), values=[
        {k.isoformat(): int(v) for k, v in s.items()} for s in values])
    save(path, value)
    if cache_saved is not None:
        cache_saved(dict(kind="sf-aggregates-v1", history=value))
    return values


def estimate(reports, closed, live, target):
    # At issue time allow one full extra hour for the delayed feed.
    slot = target - 3 * H
    past = reports[reports.index < target - 7 * 24 * H]
    calls = closed.reindex(past.index - 3 * H)
    valid = calls.notna().to_numpy()
    idx = past.index[valid].append(pd.DatetimeIndex([target]))
    x = np.eye(168)[idx.weekday * 24 + idx.hour]
    activity = np.append(calls.dropna().to_numpy(), live.loc[slot]) / 50
    results = {}
    for name, matrix in [("calendar", x), ("with_dispatch", np.column_stack([x, activity]))]:
        fit = Ridge(alpha=1).fit(matrix[:-1], past.to_numpy()[valid])
        results[name] = round(max(0., float(fit.predict(matrix[-1:])[0])), 3)
    return results


def score(archive, reports, now):
    completed = []
    for item in archive:
        target = pd.Timestamp(item["target"])
        if pd.Timestamp(item["issued"]) >= target:
            raise ValueError("Forecast was issued too late")
        if now < target + 169 * H or target not in reports.index:
            continue
        actual = int(reports.loc[target])
        completed.append(dict(target=item["target"], observed=actual, **item["estimates"]))
    errors = {name: round(float(np.mean([abs(r[name] - r["observed"]) for r in completed])), 3)
              for name in ("calendar", "with_dispatch")} if completed else None
    return dict(hours=len(completed), mean_absolute_error=errors, comparisons=completed)


def local_now():
    return pd.Timestamp.now(ZONE).tz_localize(None)


def calibrate(predictions, records, reports, now):
    from calibration import fit
    mature = [old for old in records if pd.Timestamp(old["target"]) + 169 * H <= now
              and pd.Timestamp(old["target"]) in reports.index]
    results = {}
    for name in predictions:
        pairs = [(pd.Timestamp(old["target"]), old.get("raw_estimates", old["estimates"])[name],
                  int(reports.loc[pd.Timestamp(old["target"])])) for old in mature]
        results[name] = fit(pairs)
    return {name: round(value * results[name]["factor"], 3) for name, value in predictions.items()}, results


def refresh(source_cache=None, cache_saved=None):
    now = local_now()
    reports, closed = history(now.normalize(), source_cache, cache_saved)
    live, latest = hourly_counts(LIVE, now.normalize() - 48 * H)
    now = local_now()
    if not now - 45 * H / 60 <= latest <= now:
        raise ValueError("Live dispatch timestamp outside freshness limits")
    target = now.floor("h") + H
    slots = pd.date_range(target - 3 * H, target, freq="h")
    if slots.tz_localize(ZONE, ambiguous="NaT", nonexistent="NaT").isna().any():
        raise ValueError("Skipping daylight saving transition")
    archive = STORE / "issued"
    archive.mkdir(exist_ok=True)
    path = archive / target.strftime("%Y%m%d-%H.json")
    records = [json.loads(p.read_text()) for p in sorted(archive.glob("*.json"))]
    if not path.exists():
        raw_predictions = estimate(reports, closed, live, target)
        predictions, correction = calibrate(raw_predictions, records, reports, now)
        issued = local_now()
        if issued >= target:
            raise ValueError("Target hour started")
        save(path, dict(target=target.isoformat(), issued=issued.isoformat(),
                        estimates=predictions, raw_estimates=raw_predictions, calibration=correction, input_hour=slots[0].isoformat(),
                        input_dispatches=int(live.loc[slots[0]]), latest_dispatch=latest.isoformat()))
    records = [json.loads(p.read_text()) for p in sorted(archive.glob("*.json"))]
    last = latest.floor("h") - H
    data = dict(city="San Francisco", timezone=ZONE, fetched_at=now.isoformat(),
                latest_dispatch=latest.isoformat(), recent_hour=last.isoformat(),
                recent_dispatches=int(live.loc[last]), forecast=json.loads(path.read_text()),
                prospective=score(records, reports, now))
    save(STORE / "latest.json", data)
    print(json.dumps(data), flush=True)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--watch", action="store_true")
    if parser.parse_args().watch:
        while True:
            try:
                refresh()
            except Exception:
                logging.exception("DataSF refresh failed")
            time.sleep(600)
    else:
        refresh()
