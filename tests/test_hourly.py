import sys
from pathlib import Path

import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import hourly
import main


def sample():
    index = pd.date_range("2025-01-01", periods=24 * 40, freq="h")
    counts = pd.DataFrame(np.ones((len(index), 22), dtype=int), index=index,
                          columns=hourly.DISTRICTS)
    weather = pd.DataFrame(np.ones((len(index), 3)), index=index, columns=hourly.FIELDS)
    return counts, weather


def test_forecast_and_verification():
    c, w = sample()
    target = c.index[-1]
    report = hourly.make_report(c.iloc[:-24], w, target)
    assert report["expected_incidents"] == 22
    assert hourly.verify(report, c.iloc[:-1])["status"] == "pending"
    compared = hourly.verify(report, c)
    assert compared["absolute_error"] == 0
    assert compared["observed_in_top5"] == 5
    assert report["status"] == "pending"


def test_weather_no_future_features():
    c, w = sample()
    first = hourly.features(c.index[4:6], w)
    w.iloc[6:] = 100
    np.testing.assert_equal(first, hourly.features(c.index[4:6], w))


def test_capture_weighted_by_incident():
    actual = np.array([[8, 1, 1, 0, 0, 0], [0, 0, 0, 0, 0, 10]])
    score = hourly.metrics(actual, np.array([[6, 5, 4, 3, 2, 1]] * 2))
    assert score["top5_incident_share"] == .5
    assert score["districts_for_80pct"] == 6


def test_dashboard_api(tmp_path, monkeypatch):
    monkeypatch.setattr(hourly, "ROOT", tmp_path)
    client = TestClient(main.app)
    assert client.get("/hourly").status_code == 200
    assert client.get("/api/hourly/latest").status_code == 503
    # Unrecognized API paths default to private; public aggregate views remain readable.
    assert client.get("/api/hourly/invalid").status_code in (401, 503)
    hourly.save(tmp_path / "latest.json", {"target_hour": "2020-01-01T00:00:00"})
    assert client.get("/api/hourly/latest").json()["expired"]
