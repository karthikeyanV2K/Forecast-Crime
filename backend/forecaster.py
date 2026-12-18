import sys, os
sys.path.insert(0, os.path.dirname(__file__))
import time_features
import numpy as np
import pandas as pd
from datetime import date, timedelta, datetime
from collections import defaultdict, Counter
import logging

logging.disable(logging.WARNING)

_model = None
_compiled = {}

# Baseline defaults keep training fast even with millions of rows:
# it uses a recent window and the highest-volume areas.
DEFAULT_WINDOW_DAYS = 365
DEFAULT_MAX_AREAS = 250


def get_model():
    global _model
    if _model is None:
        import timesfm
        _model = timesfm.TimesFM_2p5_200M_torch.from_pretrained("google/timesfm-2.5-200m-pytorch")
    return _model


def ensure_compiled(max_context, max_horizon):
    m = get_model()
    # round up
    mc = ((max_context + 31) // 32) * 32
    mh = ((max_horizon + 127) // 128) * 128
    if mc < 32:
        mc = 32
    if mh < 128:
        mh = 128
    if mc + mh > 16384:
        # shrink context to fit
        mc = 16384 - mh
        if mc < 32:
            mc = 32
            mh = 16384 - mc
        mc = (mc // 32) * 32
        mh = (mh // 128) * 128
    key = (mc, mh)
    if key not in _compiled:
        from timesfm import ForecastConfig
        use_cqh = mh <= 1024
        m.compile(ForecastConfig(
            max_context=mc,
            max_horizon=mh,
            normalize_inputs=True,
            use_continuous_quantile_head=use_cqh,
            infer_is_positive=True,
            fix_quantile_crossing=True,
            force_flip_invariance=True,
            per_core_batch_size=1,
        ))
        _compiled[key] = True
    return m, mc, mh


def _series_key(inc, group_by):
    if group_by == "area_type":
        return f"{inc.get('area')} | {inc.get('incident_type')}"
    return inc.get("area")


def _group_rows(incidents, group_by="area", filter_type=None):
    """Index incidents by group key once (O(n)). Returns key -> list of datetimes."""
    groups = defaultdict(list)
    centers = defaultdict(list)
    for inc in incidents:
        if filter_type and inc.get("incident_type") != filter_type:
            continue
        area = inc.get("area")
        if not area:
            continue
        key = _series_key(inc, group_by)
        raw_dt = inc.get("datetime")
        if not raw_dt:
            continue
        # fast path: normalized ISO-like strings, no occurrence expansion needed
        s = str(raw_dt).strip()
        dt = None
        if len(s) >= 10 and s[4] == "-" and s[7] == "-":
            try:
                dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
                if dt.tzinfo is not None:
                    dt = dt.astimezone(timezone_utc()).replace(tzinfo=None)
            except Exception:
                dt = None
        if dt is None:
            for dt in time_features.incident_datetimes(inc):
                groups[key].append(dt)
        else:
            groups[key].append(dt)
            if inc.get("datetime_end"):
                for d in time_features.incident_datetimes(inc):
                    if d != dt:
                        groups[key].append(d)
        if inc.get("lat") is not None and inc.get("lon") is not None:
            try:
                centers[key].append((float(inc["lat"]), float(inc["lon"])))
            except Exception:
                pass
    center_avg = {}
    for k, pts in centers.items():
        lats = [p[0] for p in pts]
        lons = [p[1] for p in pts]
        center_avg[k] = (float(np.mean(lats)), float(np.mean(lons)))
    return groups, center_avg


def timezone_utc():
    from datetime import timezone
    return timezone.utc


def build_series(incidents, key, group_by="area", freq="D"):
    dts = []
    for inc in incidents:
        if group_by == "area_type":
            if f"{inc.get('area')} | {inc.get('incident_type')}" != key:
                continue
        else:
            if inc.get("area") != key:
                continue
        for dt in time_features.incident_datetimes(inc):
            dts.append(dt)
    if not dts:
        return pd.Series(dtype=float)
    ser = pd.Series(1, index=pd.to_datetime(dts))
    s = ser.resample(freq).size()
    return s.where(s > 0)  # absent reporting bin is unknown


def _recent_observed_series(dts, today, window_days):
    """Latest consecutive observed days; a silent day is not a certified zero."""
    first = today - timedelta(days=int(window_days)-1) if window_days else date.min
    counts = Counter(d.date() for d in dts if first <= d.date() <= today)
    days = []
    day = today
    while day in counts:
        days.append(day)
        day -= timedelta(days=1)
    days.reverse()
    return pd.Series([counts[d] for d in days], index=pd.DatetimeIndex(days), dtype=float)


def _observed_groups(groups, today, window_days, min_total, max_areas):
    series = {k: _recent_observed_series(v, today, window_days) for k, v in groups.items()}
    series = {k: s for k, s in series.items() if len(s) and s.sum() >= (min_total or 0)}
    keys = sorted(series, key=lambda k: (-series[k].sum(), k))
    return {k: series[k] for k in sorted(keys[:max_areas] if max_areas else keys)}



def _forecast_timesfm(incidents, horizon_days=7, max_context=512, group_by="area",
                      filter_type=None, min_total=0, window_days=0, max_areas=250, origin=None):
    groups, center_avg = _group_rows(incidents, group_by=group_by, filter_type=filter_type)
    if not groups:
        return [], []
    today = origin - timedelta(days=1)
    series_map = _observed_groups(groups, today, window_days, min_total, max_areas)
    keys = list(series_map)
    if not keys:
        return [], []
    horizon = min(max(1, horizon_days), 256)
    ctx = min(max_context or 512, max(len(s) for s in series_map.values()) or 8)
    if ctx < 8:
        ctx = 8
    m, mc, mh = ensure_compiled(ctx, horizon + 1)
    if horizon >= mh:
        horizon = mh - 1
    inputs = []
    for k in keys:
        arr = series_map[k].values.astype(float)[-mc:]
        inputs.append(np.asarray(arr, dtype=np.float32))
    point, quant = m.forecast(horizon=horizon + 1, inputs=inputs)
    future_dates = [origin + timedelta(days=d + 1) for d in range(horizon)]
    results = []
    for idx, k in enumerate(keys):
        preds = point[idx].tolist() if hasattr(point[idx], "tolist") else list(point[idx])
        q = quant[idx]
        itype = None
        area_name = k
        if group_by == "area_type" and " | " in k:
            parts = k.split(" | ", 1)
            area_name = parts[0]
            itype = parts[1]
        lat, lon = center_avg.get(k, (None, None))
        for d in range(horizon):
            val = max(0.0, float(preds[d + 1]))
            try:
                if q.ndim == 3:
                    low = float(q[d + 1, 1]) if q.shape[-1] > 1 else val
                    high = float(q[d + 1, 9]) if q.shape[-1] > 9 else val
                elif q.ndim == 2:
                    low = float(q[d + 1, 1]) if q.shape[1] > 1 else val
                    high = float(q[d + 1, -1]) if q.shape[1] > 1 else val
                else:
                    low = high = val
            except Exception:
                low = high = val
            low = max(0.0, min(val, low))
            high = max(val, high)
            results.append({
                "series": k, "area": area_name, "incident_type": itype,
                "lat": lat, "lon": lon,
                "date": future_dates[d].strftime("%Y-%m-%d"),
                "predicted_count": round(val, 2),
                "training_observed_days": len(series_map[k]),
                "low": round(low, 2), "high": round(high, 2),
            })
    return results, future_dates


def weekday_rates(arr, dow):
    """Combine the recent daily level with a regularized weekly pattern."""
    recent = float(arr[-56:].mean())
    overall = float(arr.mean())
    rates = {}
    for w in range(7):
        vals = arr[dow == w]
        weight = len(vals) / (len(vals) + 26)
        effect = float(vals.mean()) - overall if len(vals) else 0.0
        rates[w] = max(0.0, recent + weight * effect)
    return rates


def _forecast_baseline(incidents, horizon_days=7, group_by="area", filter_type=None,
                       min_total=0, window_days=DEFAULT_WINDOW_DAYS, max_areas=DEFAULT_MAX_AREAS, origin=None):
    groups, center_avg = _group_rows(incidents, group_by=group_by, filter_type=filter_type)
    if not groups:
        return [], []
    today = origin - timedelta(days=1)
    series_map = _observed_groups(groups, today, window_days, min_total, max_areas)
    if not series_map:
        return [], []
    horizon = min(max(1, int(horizon_days)), 365)
    future_dates = [origin + timedelta(days=d + 1) for d in range(horizon)]

    results = []
    for k, series in series_map.items():
        arr = series.to_numpy()
        dow = series.index.dayofweek.to_numpy()
        overall = float(arr.mean())
        wd_means = weekday_rates(arr, dow)
        wd_std = {}
        for w in range(7):
            vals = arr[dow == w]
            wd_std[w] = float(vals.std()) if len(vals) > 1 else max(1.0, float(np.sqrt(max(overall, 1.0))))
        itype = None
        area_name = k
        if group_by == "area_type" and " | " in k:
            parts = k.split(" | ", 1)
            area_name = parts[0]
            itype = parts[1]
        lat, lon = center_avg.get(k, (None, None))
        for d in range(horizon):
            fd = future_dates[d]
            w = fd.weekday()
            val = max(0.0, wd_means.get(w, overall))
            std = wd_std.get(w, 1.0)
            low = max(0.0, val - 1.28 * std)
            high = val + 1.28 * std
            results.append({
                "series": k, "area": area_name, "incident_type": itype,
                "lat": lat, "lon": lon,
                "date": fd.strftime("%Y-%m-%d"),
                "predicted_count": round(val, 2),
                "training_observed_days": len(series_map[k]),
                "low": round(low, 2), "high": round(high, 2),
            })
    return results, future_dates


def forecast_areas(incidents, horizon_days=7, max_context=512, group_by="area",
                   filter_type=None, min_total=0, model="baseline", use_timesfm=False,
                   window_days=DEFAULT_WINDOW_DAYS, max_areas=DEFAULT_MAX_AREAS, origin=None):
    origin = origin or datetime.now(timezone_utc()).date()
    start = origin - timedelta(days=window_days) if window_days else date.min

    def eligible(rows):
        for row in rows:
            if row.get("source") == "uk_police" or row.get("datetime_precision") in (
                    "month", "year", "month_only", "year_only"):
                continue
            try:
                day = date.fromisoformat(str(row.get("datetime"))[:10])
            except ValueError:
                continue
            if start <= day < origin:
                yield row

    incidents = eligible(incidents)
    if use_timesfm or model == "timesfm":
        return _forecast_timesfm(incidents, horizon_days=horizon_days, max_context=max_context,
                                 group_by=group_by, filter_type=filter_type, min_total=min_total,
                                 window_days=window_days, max_areas=max_areas, origin=origin)
    return _forecast_baseline(incidents, horizon_days=horizon_days, group_by=group_by,
                              filter_type=filter_type, min_total=min_total,
                              window_days=window_days, max_areas=max_areas, origin=origin)
