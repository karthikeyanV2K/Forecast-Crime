"""Offline, source-scoped daily incident backtesting on an H3 grid.

Only use a single official incident series with documented complete local dates.
No changes to live forecasts, scheduling or the incident database.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import h3

RESOLUTION = 8
BASELINE_DAYS = 56
HALF_LIFE_DAYS = 365
MIN_TRAIN_DAYS = 90
MIN_CELL_INCIDENTS = 20
PRIOR_DAYS = 28
ONE_DAY = timedelta(days=1)


@dataclass(frozen=True)
class Coverage:
    dataset: str
    jurisdiction: str
    provenance_url: str
    start: date
    end: date
    # Caller must explicitly certify the contiguous, finalized reporting period.
    complete: bool

    def __post_init__(self):
        if not self.dataset.strip() or not self.jurisdiction.strip():
            raise ValueError("dataset and jurisdiction are required")
        if not self.provenance_url.startswith(("https://", "http://")):
            raise ValueError("official provenance URL required")
        if self.complete is not True or self.end < self.start:
            raise ValueError("a certified, contiguous complete period is required")

    @classmethod
    def load(cls, path):
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return cls(data["dataset"], data["jurisdiction"], data["provenance_url"],
                   date.fromisoformat(data["start"]), date.fromisoformat(data["end"]),
                   data["complete"])


def days_between(start, end):
    return (end - start).days + 1


def iter_days(start, end):
    for i in range(days_between(start, end)):
        yield start + timedelta(days=i)


def csv_rows(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        required = {"source_id", "date", "lat", "lon"}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError("CSV must have source_id,date,lat,lon columns")
        yield from reader


def database_rows(path, source, coverage):
    """Read one explicit source; require a complete local-date incident series."""
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    with sqlite3.connect(uri, uri=True) as db:
        db.row_factory = sqlite3.Row
        # Known official daily connectors only. Monthly police maps, news,
        # statistics, conflict datasets and mixed sources do not belong here.
        allowed = {"chicago_crime", "nyc_crime", "sf_crime", "seattle_crime",
                   "boston_crime", "dallas_crime", "toronto_crime"}
        if source not in allowed or source != coverage.dataset:
            raise ValueError("unsupported daily source or dataset mismatch")
        yield from db.execute(
            """SELECT source_id, substr(datetime,1,10) AS date, lat, lon
               FROM incidents WHERE source=? AND event_type='crime'
               AND datetime>=? AND datetime<?""",
            (source, coverage.start.isoformat(),
             (coverage.end + ONE_DAY).isoformat()))


def aggregate(rows, coverage):
    """Return sparse daily counts, rejecting ambiguous/malformed records."""
    counts = defaultdict(Counter)
    seen = {}
    duplicates = 0
    for row in rows:
        key = str(row["source_id"] or "").strip()
        if not key:
            raise ValueError("missing source_id")
        # Input contract requires an ISO LOCAL day, never an implicit UTC day.
        day = date.fromisoformat(row["date"])
        if not coverage.start <= day <= coverage.end:
            raise ValueError("record outside certified coverage")
        lat, lon = float(row["lat"]), float(row["lon"])
        if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == lon == 0):
            raise ValueError("invalid or placeholder coordinate")
        cell = h3.latlng_to_cell(lat, lon, RESOLUTION)
        record = (day, lat, lon)
        if key in seen:
            if seen[key] != record:
                raise ValueError("conflicting duplicate source_id")
            duplicates += 1
            continue
        seen[key] = record
        counts[day][cell] += 1
    return dict(counts), {"unique_records": len(seen), "duplicate_rows": duplicates}


def fit(counts, coverage, origin):
    """Train only on dates strictly before origin; return eligible cell rates.

    Gamma-Poisson-style regularization towards a pooled weekday rate, with
    exponentially declining age weights. Baseline: trailing 56-day mean.
    """
    last = origin - ONE_DAY
    if last > coverage.end or days_between(coverage.start, last) < MIN_TRAIN_DAYS:
        raise ValueError("insufficient complete training days")
    recent = Counter()
    weekday_counts = [Counter() for _ in range(7)]
    exposures = [0.0] * 7
    baseline_days = min(BASELINE_DAYS, days_between(coverage.start, last))
    for day in iter_days(coverage.start, last):
        age = (last - day).days
        weight = 2 ** (-age / HALF_LIFE_DAYS)
        weekday = day.weekday()
        exposures[weekday] += weight
        for cell, n in counts.get(day, {}).items():
            weekday_counts[weekday][cell] += weight * n
            if age < baseline_days:
                recent[cell] += n
    eligible = sorted(c for c, n in recent.items() if n >= MIN_CELL_INCIDENTS)
    # The threshold is applied only to the trailing training window. Do not
    # choose cells from test data or presume never-observed cells are crime-free.
    if not eligible:
        return {}, {}
    model, baseline = {}, {}
    prior_exposure = PRIOR_DAYS / 7
    means = [sum(w[c] for c in eligible) / (len(eligible) * e)
             for w, e in zip(weekday_counts, exposures)]
    for cell in eligible:
        model[cell] = [(w[cell] + prior_exposure * mean) / (e + prior_exposure)
                       for w, e, mean in zip(weekday_counts, exposures, means)]
        baseline[cell] = recent[cell] / baseline_days
    return model, baseline


def poisson_deviance(actual, expected):
    expected = max(expected, 1e-12)
    return 2 * (expected - actual + (actual * math.log(actual / expected) if actual else 0))


def evaluate(counts, coverage, horizon=7, folds=8):
    if horizon < 1 or folds < 1:
        raise ValueError("positive horizon and fold count required")
    earliest = coverage.start + timedelta(days=MIN_TRAIN_DAYS)
    latest = coverage.end - timedelta(days=horizon - 1)
    origins = [latest - timedelta(days=horizon * i) for i in reversed(range(folds))]
    origins = [o for o in origins if o >= earliest]
    if not origins:
        raise ValueError("not enough finalized dates for rolling backtest")
    results = []
    totals = Counter()
    for origin in origins:
        model, baseline = fit(counts, coverage, origin)
        fold = Counter()
        for day in iter_days(origin, origin + timedelta(days=horizon - 1)):
            actuals = counts.get(day, {})
            fold["all_incidents"] += sum(actuals.values())
            for cell, rates in model.items():
                actual = actuals.get(cell, 0)
                fold["scored_incidents"] += actual
                fold["cell_days"] += 1
                for name, prediction in (("model", rates[day.weekday()]),
                                         ("baseline", baseline[cell])):
                    fold[name + "_absolute_error"] += abs(actual - prediction)
                    fold[name + "_deviance"] += poisson_deviance(actual, prediction)
        totals.update(fold)
        results.append({"origin": origin.isoformat(), "eligible_cells": len(model),
                        **metrics(fold)})
    return {"requested_folds": folds, "completed_folds": len(results),
            "horizon_days": horizon, "folds": results, "overall": metrics(totals)}


def metrics(sums):
    n = sums["cell_days"]
    actual = sums["all_incidents"]
    return {
        "scored_cell_days": n,
        "all_incidents": actual,
        "scored_incidents": sums["scored_incidents"],
        "incident_coverage": sums["scored_incidents"] / actual if actual else None,
        "model_mae": sums["model_absolute_error"] / n if n else None,
        "baseline_mae": sums["baseline_absolute_error"] / n if n else None,
        "model_mean_poisson_deviance": sums["model_deviance"] / n if n else None,
        "baseline_mean_poisson_deviance": sums["baseline_deviance"] / n if n else None,
    }


def candidate_rates(counts, coverage, horizon):
    """Research-only expected counts after the last certified complete date."""
    if horizon < 1:
        raise ValueError("positive horizon required")
    origin = coverage.end + ONE_DAY
    model, baseline = fit(counts, coverage, origin)
    return {
        "as_of_complete_date": coverage.end.isoformat(),
        "status": "unvalidated_research_estimates",
        "rates": [
            {"cell": cell, "date": day.isoformat(),
             "model_expected_count": rates[day.weekday()],
             "baseline_expected_count": baseline[cell]}
            for day in iter_days(origin, origin + timedelta(days=horizon - 1))
            for cell, rates in model.items()
        ],
    }


def report(rows, coverage, horizon, folds, include_candidates=False):
    counts, quality = aggregate(rows, coverage)
    result = {
        "dataset": coverage.dataset, "jurisdiction": coverage.jurisdiction,
        "provenance_url": coverage.provenance_url,
        "complete_start": coverage.start.isoformat(), "complete_end": coverage.end.isoformat(),
        "complete_days": days_between(coverage.start, coverage.end),
        "resolution": RESOLUTION,
        "model": "recency_weighted_weekday_poisson_shrinkage",
        "half_life_days": HALF_LIFE_DAYS, "baseline_days": BASELINE_DAYS,
        "min_recent_cell_incidents": MIN_CELL_INCIDENTS,
        "quality": quality, "evaluation": evaluate(counts, coverage, horizon, folds),
    }
    if include_candidates:
        result["candidate_rates"] = candidate_rates(counts, coverage, horizon)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--csv")
    inputs.add_argument("--db")
    parser.add_argument("--source", help="explicit official connector ID for --db")
    parser.add_argument("--coverage", required=True)
    parser.add_argument("--output", required=True, help="new report JSON; never overwritten")
    parser.add_argument("--horizon", type=int, default=7)
    parser.add_argument("--folds", type=int, default=8)
    parser.add_argument("--include-candidates", action="store_true",
                        help="include unvalidated cell-level expected counts in local report")
    args = parser.parse_args(argv)
    if bool(args.db) != bool(args.source):
        parser.error("--source is required with --db and not allowed with --csv")
    coverage = Coverage.load(args.coverage)
    rows = csv_rows(args.csv) if args.csv else database_rows(args.db, args.source, coverage)
    result = report(rows, coverage, args.horizon, args.folds, args.include_candidates)
    with open(args.output, "x", encoding="utf-8") as f:
        json.dump(result, f, indent=2, allow_nan=False)
        f.write("\n")


if __name__ == "__main__":
    main()
