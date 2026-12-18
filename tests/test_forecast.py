import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

import db
import data_store as ds
from fastapi.testclient import TestClient
import main

# ensure data loaded
try:
    ds.load()
except Exception:
    pass

client = TestClient(main.app)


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
    areas_filt = {p["area"] for p in r_filt.json()["predictions"]}
    assert areas_filt.issubset(areas_all)
    assert len(areas_filt) <= len(areas_all)


def test_timesfm_optional_flag_accepted():
    # just ensure request schema accepts use_timesfm without erroring on validation
    r = client.post("/api/forecast", json={"horizon_days": 1, "group_by": "area", "use_timesfm": False, "model": "baseline"})
    assert r.status_code == 200


if __name__ == "__main__":
    test_baseline_forecast_fast()
    test_min_total_filter()
    test_timesfm_optional_flag_accepted()
    print("all forecast tests passed")
