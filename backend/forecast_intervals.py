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
