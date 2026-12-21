import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

import db
from fastapi.testclient import TestClient
import main

import pytest
from datetime import datetime, timezone, timedelta


@pytest.fixture(autouse=True)
def isolated_history(tmp_path, monkeypatch):
    monkeypatch.setenv("FORECAST_ADMIN_TOKEN", "test-token-" + "a" * 32)
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    yesterday = datetime.now(timezone.utc).date() - timedelta(days=1)
    db.insert_incident(dict(area="A", datetime=yesterday.isoformat(), incident_type="theft"))


client = TestClient(main.app, headers={"Authorization": "Bearer test-token-" + "a" * 32})


def test_baseline_forecast_fast():
    r = client.post("/api/forecast", json={"horizon_days": 1, "group_by": "area", "model": "baseline"})
    assert r.status_code == 200
    d = r.json()
    assert "predictions" in d
    assert len(d["predictions"]) > 0
    # baseline model name stored
    assert d.get("run_id")


def test_min_total_filter():
    r_all = client.post("/api/forecast", json={"horizon_days": 1, "group_by": "area", "min_total": 0, "model": "baseline"})
    r_filt = client.post("/api/forecast", json={"horizon_days": 1, "group_by": "area", "min_total": 1000, "model": "baseline"})
    areas_all = {p["area"] for p in r_all.json()["predictions"]}
    areas_filt = {p["area"] for p in r_filt.json().get("predictions", [])}
    assert areas_filt.issubset(areas_all)
    assert len(areas_filt) <= len(areas_all)


def test_timesfm_optional_flag_accepted():
    # just ensure request schema accepts use_timesfm without erroring on validation
    r = client.post("/api/forecast", json={"horizon_days": 1, "group_by": "area", "use_timesfm": False, "model": "baseline"})
    assert r.status_code == 200


def test_window_before_ranking_and_dates():
    origin = datetime(2025, 1, 10).date()
    rows = [dict(area="A", datetime="2025-01-09T18:00:00", lat=1, lon=2)]
    for day in ["2025-01-02", "2025-01-10", "2025-01-11"]:
        rows.extend(dict(area="B", datetime=day) for _ in range(3))
    preds, dates = main.fc.forecast_areas(rows, origin=origin, window_days=7, max_areas=1)
    assert len(preds) == 7
    assert dates[0] == origin + timedelta(days=1)
    assert {p["area"] for p in preds} == {"A"}
    assert main.fc.forecast_areas(rows, origin=origin, window_days=7, min_total=2)[0] == []


def test_daily_source_boundaries():
    for stamp, source in [("2020-01-01", "test"), ("2020-01-02T23:59:59", "test"),
                          ("2020-01-02", "uk_police"), ("2020-01-03", "test")]:
        db.insert_incident(dict(area="X", datetime=stamp, source=source))
    rows = db.forecast_source_rows(1, "2020-01-02")
    assert [r["datetime"] for r in rows] == ["2020-01-02T23:59:59"]


def test_stale_history():
    db.clear_incidents()
    db.insert_incident(dict(area="X", datetime="2001-01-01"))
    assert "error" in client.post("/api/forecast", json={}).json()


def test_recent_level():
    origin = datetime(2025, 1, 10).date()
    rows = [dict(area="X", datetime=(origin - timedelta(days=i)).isoformat())
            for i in range(1, 113) for _ in range(3 if i <= 56 else 1)]
    preds, _ = main.fc.forecast_areas(rows, origin=origin, window_days=112)
    assert [p["predicted_count"] for p in preds] == [3.0] * 7


def test_timesfm_skips_partial_day(monkeypatch):
    import numpy as np

    class FakeModel:
        def forecast(self, horizon, inputs):
            assert horizon == 3
            return np.array([[99, 4, 5]]), np.zeros((1, 3, 10))

    monkeypatch.setattr(main.fc, "ensure_compiled", lambda *_: (FakeModel(), 32, 128))
    preds, _ = main.fc.forecast_areas([dict(area="X", datetime="2025-01-09")],
                                      origin=datetime(2025, 1, 10).date(),
                                      horizon_days=2, use_timesfm=True)
    assert [p["predicted_count"] for p in preds] == [4, 5]


def test_missing_day_is_not_zero_and_stale_area_is_excluded():
    origin = datetime(2025, 1, 10).date()
    rows = [dict(area="A", datetime="2025-01-09") for _ in range(4)]
    rows += [dict(area="A", datetime="2025-01-07") for _ in range(20)]
    rows += [dict(area="B", datetime="2025-01-08") for _ in range(20)]
    preds, _ = main.fc.forecast_areas(rows, origin=origin, window_days=30)
    assert {p["area"] for p in preds} == {"A"}
    assert all(p["predicted_count"] == 4 and p["training_observed_days"] == 1 for p in preds)


def test_mutations_fail_closed(monkeypatch):
    anonymous = TestClient(main.app)
    assert anonymous.get("/api/health").status_code == 200
    assert anonymous.get("/api/alerts").status_code == 401
    assert db.latest_run_id() is None
    assert anonymous.post("/api/incidents/clear").status_code == 405
    assert anonymous.post("/api/forecast", json={}, headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert db.count_incidents() == 1
    monkeypatch.delenv("FORECAST_ADMIN_TOKEN")
    assert client.post("/api/incidents/clear").status_code == 405
    assert client.post("/api/forecast", json={}).status_code == 503
    assert db.count_incidents() == 1
