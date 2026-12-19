"""Chicago district forecasts. All source crime timestamps are local wall time."""
from datetime import timedelta
from io import BytesIO
import json
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

import numpy as np
import pandas as pd

ZONE = "America/Chicago"
DISTRICTS = "001 002 003 004 005 006 007 008 009 010 011 012 014 015 016 017 018 019 020 022 024 025".split()
CRIME = "https://data.cityofchicago.org/resource/ijzp-q8t2.csv"
WEATHER = "https://previous-runs-api.open-meteo.com/v1/forecast"
FIELDS = ["temperature_2m_previous_day1", "precipitation_previous_day1", "wind_speed_10m_previous_day1"]
ROOT = Path(__file__).resolve().parents[1] / "data" / "hourly"


def fetch(url, params):
    with urlopen(url + "?" + urlencode(params), timeout=90) as response:
        return response.read()


def collect(target):
    ROOT.mkdir(parents=True, exist_ok=True)
    end = pd.Timestamp(pd.read_csv(BytesIO(fetch(CRIME, {"$select": "max(date)"}))).iloc[0, 0]).normalize()
    if not 0 <= (target.normalize() - end).days <= 14:
        raise ValueError(f"Unexpected Chicago feed cutoff {end}")
    start = end - pd.Timedelta(days=210)
    parts = []
    for first in pd.date_range(start, end, freq="35D", inclusive="left"):
        last = first + pd.Timedelta(days=35)
        path = ROOT / f"{first.date()}.csv"
        if not path.exists():
            data = fetch(CRIME, {"$select": "date,district",
                "$where": f"date >= '{first.date()}' AND date < '{last.date()}'",
                "$limit": 50000})
            frame = pd.read_csv(BytesIO(data), dtype=str)
            if len(frame) >= 50000 or set(frame.columns) != {"date", "district"}:
                raise ValueError("Incomplete Chicago download")
            path.write_bytes(data)
        parts.append(pd.read_csv(path, dtype=str))
    events = pd.concat(parts)
    bins = pd.to_datetime(events.date).dt.floor("h")
    counts = pd.crosstab(bins, events.district).reindex(
        index=pd.date_range(start, end, freq="h", inclusive="left"), columns=DISTRICTS, fill_value=0)
    if (counts.sum(axis=1).resample("D").sum() == 0).any():
        raise ValueError("Missing incident days")
    payload = json.loads(fetch(WEATHER, dict(latitude=41.88, longitude=-87.63,
        hourly=",".join(FIELDS), start_date=str(start.date()),
        end_date=str((target + pd.Timedelta(days=1)).date()))))
    weather = pd.DataFrame(payload["hourly"]).set_index("time")
    weather.index = pd.to_datetime(weather.index, utc=True).tz_convert(ZONE).tz_localize(None)
    weather = weather.groupby(level=0).mean().reindex(pd.date_range(start, target, freq="h"))
    return counts, weather


def features(index, weather):
    slot = index.weekday * 24 + index.hour
    calendar = np.eye(168)[slot]
    if weather is None:
        return calendar
    values = weather.reindex(index).to_numpy(dtype=float)
    delta = values - weather.reindex(index - pd.Timedelta(hours=3)).to_numpy(dtype=float)
    temp, rain, wind = values.T
    return np.column_stack([calendar, (temp - 10) / 15, np.maximum(temp - 25, 0) / 5,
                            np.log1p(rain), wind / 20, delta[:, 0] / 5, delta[:, 2] / 10])


def predict(history, target, weather=None):
    """Estimate total demand, then distribute it by smoothed district shares."""
    from sklearn.linear_model import Ridge
    train = history.tail(140 * 24)
    x = features(train.index, weather)
    y = train.sum(axis=1).to_numpy()
    valid = np.isfinite(x).all(axis=1)
    query = features(target, weather)
    if valid.mean() < .95 or not np.isfinite(query).all():
        raise ValueError("Weather coverage insufficient")
    model = Ridge(alpha=2).fit(x[valid], y[valid])
    recent = valid & (train.index >= train.index[-1] - pd.Timedelta(days=14))
    adjustment = np.mean(y[recent] - model.predict(x[recent]))
    total = np.maximum(0, model.predict(query) + .5 * adjustment)
    idx = train.index
    hour = train.groupby(idx.hour).sum()
    weekend = train.groupby(idx.hour + 24 * (idx.weekday >= 5)).sum()
    latest = train.tail(28 * 24).sum()
    prior = latest.to_numpy() / latest.sum()
    pooled = hour.loc[target.hour].to_numpy() + 300 * prior
    shares = pooled / pooled.sum(axis=1, keepdims=True)
    local = weekend.loc[target.hour + 24 * (target.weekday >= 5)].to_numpy() + 600 * shares
    return total[:, None] * local / local.sum(axis=1, keepdims=True)


def metrics(actual, forecast):
    error = forecast.sum(axis=1) - actual.sum(axis=1)
    order = np.argsort(-forecast, axis=1, kind="stable")
    captured = np.take_along_axis(actual, order, axis=1).sum(axis=0).cumsum() / actual.sum()
    return dict(city_mae=round(float(np.abs(error).mean()), 3),
                district_mae=round(float(np.abs(forecast-actual).mean()), 3),
                top5_incident_share=round(float(captured[4]), 4),
                districts_for_80pct=int(np.searchsorted(captured, .8)+1),
                districts_for_90pct=int(np.searchsorted(captured, .9)+1))


def backtest(counts, weather, lag=9):
    end = counts.index[-1].normalize() + pd.Timedelta(days=1)
    runs = {"weekday_hour": [], "calendar": [], "weather": []}
    observed = []
    for day in pd.date_range(end - pd.Timedelta(days=42), end, inclusive="left"):
        train = counts[counts.index < day - pd.Timedelta(days=lag)].tail(140 * 24)
        target = pd.date_range(day, periods=24, freq="h")
        observed.append(counts.loc[target].to_numpy())
        baseline = train[train.index.weekday == day.weekday()]
        runs["weekday_hour"].append(baseline.groupby(baseline.index.hour).mean().to_numpy())
        runs["calendar"].append(predict(train, target))
        runs["weather"].append(predict(train, target, weather))
    actual = np.vstack(observed)
    predicted = np.vstack(runs["weather"])
    # Retain aligned district results so misses can be inspected by hour and area.
    replay = dict(districts=list(counts.columns), actual=actual.astype(int).tolist(),
                  predicted=predicted.round(3).tolist())
    return dict(replay=replay, first_day=str(day.date() - timedelta(days=41)), last_day=str(day.date()),
                gap_days=lag, hours=len(actual), incidents=int(actual.sum()),
                scores={name: metrics(actual, np.vstack(values)) for name, values in runs.items()})


def make_report(counts, weather, target):
    forecast = predict(counts, pd.DatetimeIndex([target]), weather)[0]
    ranked = sorted(zip(DISTRICTS, forecast), key=lambda pair: -pair[1])
    last = counts.index[-1]
    same = counts[(counts.index.hour == target.hour) &
                  (counts.index.weekday == target.weekday())].tail(8)
    readings = weather.loc[target]
    return dict(city="Chicago", timezone=ZONE, target_hour=target.isoformat(),
                duration_minutes=60, status="pending", last_reported_hour=last.isoformat(),
                last_reported_count=int(counts.iloc[-1].sum()),
                previous_24h_count=int(counts.tail(24).sum().sum()),
                comparable_hour_mean=round(float(same.sum(axis=1).mean()), 2),
                weather_day_ahead=dict(temperature_c=float(readings.iloc[0]),
                    rain_and_snow_mm=float(readings.iloc[1]), wind_kmh=float(readings.iloc[2]),
                    temperature_change_3h_c=round(float(readings.iloc[0] -
                        weather.loc[target - pd.Timedelta(hours=3)].iloc[0]), 2)),
                expected_incidents=round(float(forecast.sum()), 2),
                districts={district: round(float(value), 4) for district, value in ranked})


def verify(report, counts):
    target = pd.Timestamp(report["target_hour"])
    if target not in counts.index:
        return report
    actual = counts.loc[target]
    total = int(actual.sum())
    return {**report, "status": "compared_with_published_counts", "observed": total,
            "observed_by_district": actual.to_dict(),
            "absolute_error": round(abs(report["expected_incidents"] - total), 2),
            "observed_in_top5": int(actual.loc[list(report["districts"])[:5]].sum())}


def save(path, obj):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(obj, indent=2, allow_nan=False) + "\n")
    temp.replace(path)


def calibrate(report, records, counts, target):
    try:
        from .calibration import fit
    except ImportError:
        from calibration import fit
    pairs = []
    for old in records:
        hour = pd.Timestamp(old["target_hour"])
        if hour <= target - pd.Timedelta(days=7, hours=1) and hour in counts.index:
            # Use the pre-calibration prediction where available.
            if "raw_expected_incidents" not in old and "calibration" in old:
                continue
            pairs.append((hour, old.get("raw_expected_incidents", old["expected_incidents"]),
                          int(counts.loc[hour].sum())))
    result = fit(pairs)
    raw = report["expected_incidents"]
    factor = result["factor"]
    return {**report, "raw_expected_incidents": raw, "calibration": result,
            "expected_incidents": round(raw * factor, 2),
            "districts": {k: round(v * factor, 4) for k, v in report["districts"].items()}}


def refresh():
    now = pd.Timestamp.now("UTC")
    target = (now.floor("h") + pd.Timedelta(hours=1)).tz_convert(ZONE).tz_localize(None)
    # Source wall times cannot disambiguate the repeated fall hour.
    if pd.isna(target.tz_localize(ZONE, ambiguous="NaT")):
        raise ValueError("Ambiguous local hour")
    counts, weather = collect(target)
    archive = ROOT / "forecasts"
    archive.mkdir(exist_ok=True)
    path = archive / target.strftime("%Y%m%d-%H.json")
    if not path.exists():
        report = make_report(counts, weather, target)
        report = calibrate(report, [json.loads(p.read_text()) for p in sorted(archive.glob("*.json"))], counts, target)
        issued = pd.Timestamp.now("UTC")
        if issued >= target.tz_localize(ZONE).tz_convert("UTC"):
            raise ValueError("Target hour already started, refresh again")
        save(path, {**report, "issued_utc": issued.isoformat()})
    verified = []
    issued_hours = []
    for entry in sorted(archive.glob("*.json")):
        old = json.loads(entry.read_text())
        if pd.Timestamp(old["target_hour"]) >= counts.index[0]:
            issued_hours.append(old["target_hour"])
        compared = verify(old, counts)
        if compared["status"] != "pending":
            verified.append(compared)
    save(ROOT / "issued.json", issued_hours)
    # The dashboard is a rolling view, not the immutable issuance archive.
    # Earlier comparison snapshots remain in D1 for scoring/retention.
    save(ROOT / "verified.json", verified[-720:])
    lag = (target.normalize() - counts.index[-1].normalize()).days - 1
    # A single replay per official data cutoff/lag avoids re-running a 42-day
    # replay every hour. Keep earlier immutable replay snapshots in D1.
    replay_path = ROOT / "backtest.json"
    prior = None
    if replay_path.exists():
        prior = json.loads(replay_path.read_text())
    if not prior or prior.get("last_day") != str(counts.index[-1].date()) or prior.get("gap_days") != lag:
        save(replay_path, backtest(counts, weather, lag))
    save(ROOT / "latest.json", json.loads(path.read_text()))
    print((ROOT / "latest.json").read_text(), flush=True)


def watch():
    """One worker per data directory. Retry failed downloads after five minutes."""
    import logging
    import time
    while True:
        try:
            refresh()
        except Exception:
            logging.exception("Hourly refresh failed")
            time.sleep(300)
            continue
        now = pd.Timestamp.now("UTC")
        wake = now.floor("h") + pd.Timedelta(hours=1, minutes=5)
        time.sleep((wake - now).total_seconds())


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--watch", action="store_true", help="Refresh hourly until stopped")
    if parser.parse_args().watch:
        watch()
    else:
        refresh()
