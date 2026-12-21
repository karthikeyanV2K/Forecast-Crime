import json
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import sf_live as sf


def test_scoring_delay_and_late_forecasts():
    t = pd.Timestamp("2026-10-12 05:00")
    row = dict(target=t.isoformat(), issued=(t-sf.H).isoformat(),
               estimates=dict(calendar=5, with_dispatch=8))
    reports = pd.Series([7], index=[t])
    assert sf.score([row], reports, t + 168*sf.H)["hours"] == 0
    assert sf.score([row], reports, t + 169*sf.H)["mean_absolute_error"] == {
        "calendar": 2, "with_dispatch": 1}
    with pytest.raises(ValueError):
        sf.score([{**row, "issued": t.isoformat()}], reports, t + 170*sf.H)


def test_refresh_freezes_forecast_and_rejects_stale(tmp_path, monkeypatch):
    now = pd.Timestamp("2026-12-18 10:05")
    idx = pd.date_range(end=now.floor("h"), periods=600, freq="h")
    series = pd.Series(10, index=idx)
    monkeypatch.setattr(sf, "STORE", tmp_path)
    monkeypatch.setattr(sf, "local_now", lambda: now)
    monkeypatch.setattr(sf, "history", lambda day, *_: (series, series))
    monkeypatch.setattr(sf, "hourly_counts", lambda *_: (series, now - sf.H/3))
    sf.refresh()
    series.iloc[:] = 20
    sf.refresh()
    saved = json.loads((tmp_path / "latest.json").read_text())
    assert saved["forecast"]["input_dispatches"] == 10
    assert saved["recent_dispatches"] == 20
    monkeypatch.setattr(sf, "hourly_counts", lambda *_: (series, now - sf.H))
    with pytest.raises(ValueError):
        sf.refresh()
