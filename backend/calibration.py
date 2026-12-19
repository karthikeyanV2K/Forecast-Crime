"""Conservative prospective bias correction, using only mature observed hours.

Never rewrite an issued forecast. Keep the unadjusted estimate beside the
chosen adjustment. An independent chronological holdout must beat the raw
forecast before a bounded multiplicative correction is used.
"""
import math


def fit(pairs):
    """Pairs: chronologically ordered (unique target, raw forecast, observed)."""
    rows = []
    seen = set()
    for target, raw, observed in sorted(pairs, key=lambda item: item[0], reverse=True):
        if target in seen or not all(isinstance(n, (int, float)) and math.isfinite(n) and n >= 0
                                     for n in (raw, observed)):
            continue
        seen.add(target)
        rows.append((raw, observed))
        if len(rows) == 720:
            break
    rows.reverse()
    result = {"factor": 1.0, "mature_hours": len(rows), "holdout_hours": 0,
              "status": "insufficient_evidence"}
    if len(rows) < 120:
        return result
    held = max(48, len(rows) // 3)
    train, validation = rows[:-held], rows[-held:]
    denominator = sum(raw for raw, _ in train)
    if denominator <= 0:
        return result
    ratio = sum(actual for _, actual in train) / denominator
    # Shrink toward no change, cap correction at +/-25%.
    factor = round(max(.75, min(1.25, 1 + (ratio - 1) * len(train) / (len(train) + 72))), 4)
    initial = sum(abs(raw - actual) for raw, actual in validation) / held
    adjusted = sum(abs(raw * factor - actual) for raw, actual in validation) / held
    result.update(holdout_hours=held, raw_mae=round(initial, 3), candidate_mae=round(adjusted, 3),
                  status="holdout_not_improved")
    if initial > 0 and adjusted <= initial * .97:
        result.update(factor=factor, status="holdout_improved")
    return result
