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


def _cached_aggregates(cache):
    """Validate only aggregate counts/weather; never persist raw incident rows."""
    try:
        if cache["kind"] != "chicago-aggregates-v1":
            return None
        start, end = pd.Timestamp(cache["start"]), pd.Timestamp(cache["end"])
        if start != start.normalize() or end != end.normalize() or end-start != pd.Timedelta(days=210):
            return None
        idx = pd.date_range(start, end, freq="h", inclusive="left")
        counts = np.asarray(cache["counts"])
        weather = np.asarray(cache["weather"], dtype=float)
        if (counts.shape != (len(idx), len(DISTRICTS)) or weather.shape != (len(idx), len(FIELDS))
                or not np.issubdtype(counts.dtype, np.number) or not np.isfinite(counts).all()
                or (counts < 0).any() or (counts != np.floor(counts)).any()
                or np.isinf(weather).any()):
            return None
        counts = pd.DataFrame(counts.astype(int), index=idx, columns=DISTRICTS)
        if (counts.sum(axis=1).resample("D").sum() == 0).any():
            return None
        checked = pd.Timestamp(cache["counts_checked_day"])
        if checked != checked.normalize():
            return None
        return counts, pd.DataFrame(weather, index=idx, columns=FIELDS), checked
    except (TypeError, ValueError, KeyError, OverflowError):
        return None


def _download_counts(start, end):
    parts = []
    for first in pd.date_range(start, end, freq="35D", inclusive="left"):
        last = min(first + pd.Timedelta(days=35), end)
        data = fetch(CRIME, {"$select": "date,district",
            "$where": f"date >= '{first.date()}' AND date < '{last.date()}'",
            "$limit": 50000})
        frame = pd.read_csv(BytesIO(data), dtype=str)
        if len(frame) >= 50000 or set(frame.columns) != {"date", "district"}:
            raise ValueError("Incomplete Chicago download")
        parts.append(frame)
    events = pd.concat(parts)
    bins = pd.to_datetime(events.date).dt.floor("h")
    return pd.crosstab(bins, events.district).reindex(
        index=pd.date_range(start, end, freq="h", inclusive="left"), columns=DISTRICTS, fill_value=0)


def collect(target, source_cache=None, cache_saved=None):
    ROOT.mkdir(parents=True, exist_ok=True)
    end = pd.Timestamp(pd.read_csv(BytesIO(fetch(CRIME, {"$select": "max(date)"}))).iloc[0, 0]).normalize()
    if not 0 <= (target.normalize() - end).days <= 14:
        raise ValueError(f"Unexpected Chicago feed cutoff {end}")
    start = end - pd.Timedelta(days=210)
    cached = _cached_aggregates(source_cache or {})
    cache_path = ROOT / "chicago-aggregate-cache.json"
    # Local aggregate cache keeps the direct CLI/watch path efficient, and is
    # a warm-process fallback if the optional durable cache is temporarily
    # unavailable. Prefer the freshest validated window.
    try:
        local = _cached_aggregates(json.loads(cache_path.read_text()))
        if local is not None and (cached is None or
                (local[0].index[-1],local[2]) > (cached[0].index[-1],cached[2])):
            cached = local
    except (OSError, ValueError, TypeError):
        pass
    cached_counts = cached_weather = checked = None
    if cached is not None:
        c, w, checked = cached
        if c.index[0] <= start <= c.index[-1] and c.index[-1] < end and checked <= target.normalize():
            cached_counts, cached_weather = c, w
    # Reuse a same-day count aggregate; on a new issue day or new cutoff,
    # re-fetch the recent 14 days for reporting corrections and all new days.
    if cached_counts is not None:
        cached_end = cached_counts.index[-1] + pd.Timedelta(hours=1)
        if cached_end == end and checked == target.normalize():
            counts = cached_counts
        else:
            first = max(start, min(cached_end, end - pd.Timedelta(days=14)))
            if first > start:
                old = cached_counts.loc[(cached_counts.index >= start) & (cached_counts.index < first)]
                counts = pd.concat([old, _download_counts(first, end)])
            else:
                counts = _download_counts(start, end)
    else:
        counts = _download_counts(start, end)
    count_index = pd.date_range(start, end, freq="h", inclusive="left")
    if not counts.index.equals(count_index) or (counts.sum(axis=1).resample("D").sum() == 0).any():
        raise ValueError("Missing incident days")
    # Historical previous-day weather is stable enough to reuse. Always fetch
    # the most recent three days plus any missing interval and the target's
    # actual previous-day forecast, rather than reuse yesterday's target.
    weather_start = start
    if cached_weather is not None:
        weather_start = max(start, min(cached_weather.index[-1].normalize(),
                                       end - pd.Timedelta(days=3)))
    payload = json.loads(fetch(WEATHER, dict(latitude=41.88, longitude=-87.63,
        hourly=",".join(FIELDS), start_date=str(weather_start.date()),
        end_date=str((target + pd.Timedelta(days=1)).date()))))
    weather = pd.DataFrame(payload["hourly"]).set_index("time")[FIELDS]
    weather.index = pd.to_datetime(weather.index, utc=True).tz_convert(ZONE).tz_localize(None)
    weather = weather.groupby(level=0).mean()
    if cached_weather is not None and weather_start > start:
        old = cached_weather.loc[(cached_weather.index >= start) & (cached_weather.index < weather_start)]
        weather = pd.concat([old, weather.loc[weather.index >= weather_start]])
    weather = weather.reindex(pd.date_range(start, target, freq="h"))
    if np.isfinite(weather.reindex(count_index).to_numpy(dtype=float)).all(axis=1).mean() >= .95:
        hist = weather.reindex(count_index).astype(object)
        hist = hist.where(pd.notna(hist), None)
        value = dict(kind="chicago-aggregates-v1", start=str(start.date()),
            end=str(end.date()), counts_checked_day=str(target.date()),
            counts=counts.to_numpy(dtype=int).tolist(), weather=hist.to_numpy().tolist())
        save(cache_path, value)
        if cache_saved is not None:
            cache_saved(value)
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


def refresh(source_cache=None, cache_saved=None):
    now = pd.Timestamp.now("UTC")
    target = (now.floor("h") + pd.Timedelta(hours=1)).tz_convert(ZONE).tz_localize(None)
    # Source wall times cannot disambiguate the repeated fall hour.
    if pd.isna(target.tz_localize(ZONE, ambiguous="NaT")):
        raise ValueError("Ambiguous local hour")
    counts, weather = collect(target, source_cache, cache_saved)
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
