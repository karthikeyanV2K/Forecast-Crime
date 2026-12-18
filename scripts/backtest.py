"""Rolling weekly evaluation on complete daily count series."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from forecaster import weekday_rates


def evaluate(path):
    rows = pd.read_csv(path, dtype={"district": str}, parse_dates=["day"])
    counts = rows.pivot(index="day", columns="district", values="n").sort_index()
    counts = counts.asfreq("D").dropna(axis=1)
    if counts.empty or len(counts) < 373:
        raise ValueError("Need at least 373 consecutive days for a complete district")
    errors = []
    for i in range(365, len(counts) - 7, 7):
        history = counts.iloc[i-365:i]
        target = counts.iloc[i+1:i+8]
        dow = history.index.weekday.to_numpy()
        for district in counts:
            arr = history[district].to_numpy()
            revised = weekday_rates(arr, dow)
            old = [arr[dow == w].mean() for w in range(7)]
            for day, actual in target[district].items():
                w = day.weekday()
                errors.append((district, actual, round(old[w], 2) - actual,
                               round(revised[w], 2) - actual))
    frame = pd.DataFrame(errors, columns=["district", "actual", "weekday", "revised"])
    err = frame[["weekday", "revised"]]
    print(len(counts.columns), "districts,", len(err), "predictions per model")
    print(pd.DataFrame({"MAE": err.abs().mean(), "RMSE": (err**2).mean()**0.5,
                        "WAPE": err.abs().sum()/frame.actual.sum(), "bias": err.mean()}))
    mae = err.abs().groupby(frame.district).mean()
    print("Districts with lower MAE:", (mae.revised < mae.weekday).sum())


if __name__ == "__main__":
    evaluate(sys.argv[1])
