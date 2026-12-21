"""Lag-matched retrospective residual bands; never a live accuracy claim."""
from math import ceil, isfinite

CALIBRATION_DAYS=28
NOMINAL=0.9

def band(residuals, method):
    # One residual per day: absolute error (daily), or the maximum across
    # all 24 hours (simultaneous hourly band). Days are not assumed IID.
    values=sorted(residuals)
    if len(values)<CALIBRATION_DAYS or any(not isfinite(x) or x<0 for x in values):
        return None
    rank=ceil((len(values)+1)*NOMINAL)
    if rank>len(values):return None
    # Round upward to preserve the estimated band rather than shrink it.
    return {"radius":ceil(values[rank-1]*1000)/1000,"nominal_coverage":NOMINAL,
            "calibration_days":len(values),"method":method,
            "qualification":"retrospective lag-matched residual band; exchangeability and live coverage unverified"}


def issued_hourly_band(issued, model, cutoff, zone):
    """Use only reconciled outcomes for earlier, immutable issued days.

    No new historical request is required. An old unverified observation or
    unmatched day does not qualify; band is absent until 28 days qualify.
    """
    from datetime import date, datetime
    from forecast_learning import count
    errors = {}
    for row in issued:
        if row.get("model") != model or row.get("observed_complete") is not True:
            continue
        try:
            day = date.fromisoformat(row["day"])
            issued_at = datetime.fromisoformat(row["issued_at"])
            if day > cutoff or issued_at.tzinfo is None or issued_at.astimezone(zone).date() >= day:
                continue
            expected, actual = row["expected"], row["observed"]
            if not (isinstance(expected, list) and isinstance(actual, list)
                    and len(expected) == len(actual) == 24
                    and all(count(n) for n in expected+actual)):
                continue
        except (KeyError, TypeError, ValueError):
            continue
        if day not in errors:
            errors[day] = max(abs(a-p) for p,a in zip(expected, actual))
    # Bounded recent sample; avoid overweighting old reporting patterns.
    sample = [errors[d] for d in sorted(errors)[-CALIBRATION_DAYS:]]
    result = band(sample, "hourly_daily_max_abs_issued_residual")
    if result:
        result["qualification"] = ("empirical band calibrated on previously issued forecasts with reconciled outcomes "
                                   "already available at issuance; future coverage and reporting revisions unverified")
    return result
