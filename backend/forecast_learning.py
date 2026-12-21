"""Prospective scoring for immutable issued forecasts; no retrospective substitution."""
from math import isfinite, log, sqrt
from statistics import mean

def count(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value) and value >= 0

def scores(issued, daily=False, minimum_days=14):
    """Count only matched provider observations, including explicit zero.

    Legacy forecasts may lack a frozen baseline. Compare only on paired
    periods; never retroactively reconstruct a baseline for an old forecast.
    """
    pairs, baseline_pairs, days = [], [], set()
    pending = 0
    interval_matched = interval_covered = interval_days = interval_days_covered = 0
    seen = set()
    for row in issued:
        day = row.get("target" if daily else "day")
        if not isinstance(day, str) or day in seen:
            continue
        seen.add(day)
        expected, observed = row.get("expected"), row.get("observed")
        base = row.get("raw_expected" if daily else "baseline")
        if daily:
            expected, observed, base = [expected], [observed], [base]
        if not isinstance(expected, list) or len(expected) != (1 if daily else 24):
            continue
        if not isinstance(observed, list) or len(observed) != len(expected):
            pending += len(expected)
            continue
        interval = row.get("interval")
        radius = interval.get("radius") if isinstance(interval, dict) and interval.get("nominal_coverage") == .9 else None
        covered = matched = 0
        for i, (p, a) in enumerate(zip(expected, observed)):
            if not count(p) or not count(a):
                pending += 1
                continue
            days.add(day)
            pairs.append((p, a))
            if count(radius):
                matched += 1
                covered += int(max(0, p-radius) <= a <= p+radius)
            if isinstance(base, list) and len(base) == len(expected) and count(base[i]):
                baseline_pairs.append((p, a, base[i]))
        interval_matched += matched
        interval_covered += covered
        if matched == len(expected):
            interval_days += 1
            interval_days_covered += int(covered == matched)
    result = {"state": "insufficient_evidence", "matched_periods": len(pairs),
              "matched_days": len(days), "pending_periods": pending,
              "paired_baseline_periods": len(baseline_pairs),
              "comparison_kind": "prospective issued forecasts vs later provider records; counts may be revised"}
    if interval_matched:
        result.update(interval_matched_periods=interval_matched, interval_covered_periods=interval_covered,
                      interval_coverage=round(interval_covered/interval_matched,4),
                      interval_matched_days=interval_days, interval_covered_days=interval_days_covered,
                      interval_day_coverage=round(interval_days_covered/interval_days,4) if interval_days else None)
    if pairs:
        errors = [a-p for p,a in pairs]
        # A zero expectation has infinite Poisson deviance for positive actuals.
        # Do not silently clip it to a small positive number.
        result.update(mae=round(mean(abs(e) for e in errors), 4),
                      rmse=round(sqrt(mean(e*e for e in errors)), 4),
                      mean_signed_error=round(mean(errors), 4),
                      poisson_deviance=None if any(p == 0 and a > 0 for p,a in pairs) else
                      round(mean(2*(p-a+(a*log(a/p) if a else 0)) for p,a in pairs), 4))
    if baseline_pairs:
        baseline_mae = mean(abs(a-b) for p,a,b in baseline_pairs)
        model_mae = mean(abs(a-p) for p,a,b in baseline_pairs)
        result.update(paired_baseline_mae=round(baseline_mae,4),
                      paired_model_mae=round(model_mae,4),
                      paired_improvement_pct=round(100*(baseline_mae-model_mae)/baseline_mae,2) if baseline_mae else None)
    # Even 24 correlated hourly observations from one day aren't 24 independent days.
    if len(days) >= minimum_days:
        result["state"] = "scored"
    return result
