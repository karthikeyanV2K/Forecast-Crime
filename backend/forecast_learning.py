"""Prospective scoring of immutable issued counts; never substitute replay observations."""
from math import isfinite, log, sqrt
from statistics import mean


def count(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value) and value >= 0


def _summarize(groups, minimum_days, comparison_kind):
    pairs, baseline_pairs = [], []
    matched_days = complete_days = baseline_days = 0
    pending = interval_matched = interval_covered = interval_days = interval_days_covered = 0
    for expected, observed, baseline, radius in groups:
        matched = covered = compared = paired = 0
        for p, a, b in zip(expected, observed, baseline):
            if not count(p) or not count(a):
                pending += 1
                continue
            compared += 1
            pairs.append((p, a))
            if count(radius):
                matched += 1
                covered += int(max(0, p-radius) <= a <= p+radius)
            if count(b):
                paired += 1
                baseline_pairs.append((p, a, b))
        if compared:
            matched_days += 1
        if compared == len(expected):
            complete_days += 1
        if paired == len(expected):
            baseline_days += 1
        interval_matched += matched
        interval_covered += covered
        if matched == len(expected):
            interval_days += 1
            interval_days_covered += int(covered == matched)
    result = {
        "state": "scored" if complete_days >= minimum_days else "insufficient_evidence",
        "skill_state": "scored" if baseline_days >= minimum_days else "insufficient_evidence",
        "matched_periods": len(pairs), "matched_days": matched_days,
        "complete_days": complete_days, "partial_days": matched_days-complete_days,
        "minimum_complete_days": minimum_days, "pending_periods": pending,
        "paired_baseline_periods": len(baseline_pairs),
        "paired_baseline_complete_days": baseline_days,
        "comparison_kind": comparison_kind,
    }
    if interval_matched:
        result.update(interval_matched_periods=interval_matched, interval_covered_periods=interval_covered,
                      interval_coverage=round(interval_covered/interval_matched,4),
                      interval_matched_days=interval_days, interval_covered_days=interval_days_covered,
                      interval_day_coverage=round(interval_days_covered/interval_days,4) if interval_days else None,
                      interval_state="scored" if interval_days >= minimum_days else "insufficient_evidence")
    if pairs:
        errors = [a-p for p,a in pairs]
        # A positive actual against a zero expectation has infinite Poisson deviance.
        result.update(mae=round(mean(abs(e) for e in errors), 4),
                      rmse=round(sqrt(mean(e*e for e in errors)), 4),
                      mean_signed_error=round(mean(errors), 4),
                      poisson_deviance=None if any(p == 0 and a > 0 for p,a in pairs) else
                      round(mean(max(0, 2*(p-a+(a*(log(a)-log(p)) if a else 0))) for p,a in pairs), 4))
    if baseline_pairs:
        baseline_mae = mean(abs(a-b) for p,a,b in baseline_pairs)
        model_mae = mean(abs(a-p) for p,a,b in baseline_pairs)
        result.update(paired_baseline_mae=round(baseline_mae,4),
                      paired_model_mae=round(model_mae,4),
                      paired_improvement_pct=round(100*(baseline_mae-model_mae)/baseline_mae,2) if baseline_mae else None)
    return result


def _vector(value, size):
    if size == 1:
        return [value]
    return value if isinstance(value, list) and len(value) == size else [None]*size


def scores(issued, daily=False, minimum_days=14):
    """Partial observations are provisional metrics, not complete evidence.

    Legacy forecasts may lack a frozen baseline. Compare only on paired
    periods; never retroactively reconstruct a baseline for an old forecast.
    """
    groups = []
    seen = set()
    size = 1 if daily else 24
    for row in issued:
        day = row.get("target" if daily else "day")
        if not isinstance(day, str) or day in seen:
            continue
        seen.add(day)
        expected = row.get("expected")
        if not daily and (not isinstance(expected, list) or len(expected) != size):
            continue
        observed = _vector(row.get("observed"), size)
        baseline = _vector(row.get("raw_expected" if daily else "baseline"), size)
        interval = row.get("interval")
        radius = interval.get("radius") if isinstance(interval, dict) and interval.get("nominal_coverage") == .9 else None
        groups.append((_vector(expected, size), observed, baseline, radius))
    return _summarize(groups, minimum_days,
        "prospective issued forecasts vs later provider records; counts may be revised")


def cell_scores(issued, hourly=False, minimum_days=14):
    """Pool only frozen forecasts and later matching cell outcomes.

    An entire day counts as complete only when every issued cell/period is
    matched. Do not assume an unreported cell was zero; the ingestion layer
    supplies explicit zeros only after complete coordinate/time reconciliation.
    Scope is restricted to those cells selected at issuance, never all H3 cells.
    """
    groups, seen, cells = [], set(), set()
    size = 24 if hourly else 1
    for row in issued:
        day, expected = row.get("day"), row.get("expected")
        if not isinstance(day, str) or day in seen or not isinstance(expected, dict) or not expected:
            continue
        seen.add(day)
        observed, baseline = row.get("observed"), row.get("baseline")
        observed = observed if isinstance(observed, dict) else {}
        baseline = baseline if isinstance(baseline, dict) else {}
        p, a, b = [], [], []
        for cell in sorted(expected):
            cells.add(cell)
            p.extend(_vector(expected[cell], size))
            a.extend(_vector(observed.get(cell), size))
            b.extend(_vector(baseline.get(cell), size))
        groups.append((p, a, b, None))
    result = _summarize(groups, minimum_days,
        "prospective matched H3 cell forecasts; selected cells only, provider revisions possible")
    result["unit"] = "cell-hour" if hourly else "cell-day"
    result["unique_issued_cells"] = len(cells)
    return result
