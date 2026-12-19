import hashlib
import hmac
import time
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from fastapi.testclient import TestClient
import pytest
import main
import d1_storage as storage

SECRET = "s" * 40
ADMIN = "a" * 40
PATH = "/api/internal/forecast-refresh"


def signed(at, scope="cities"):
    signature = hmac.new(SECRET.encode(), f"forecast-cron-v1\n{at}\n{scope}".encode(), hashlib.sha256).hexdigest()
    return {"Authorization": "Forecast-Schedule " + signature, "x-forecast-scheduled-at": str(at)}


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("FORECAST_STORAGE_TOKEN", SECRET)
    monkeypatch.setenv("FORECAST_ADMIN_TOKEN", ADMIN)
    return TestClient(main.app)


def test_only_fresh_scope_bound_schedule_can_start(api, monkeypatch):
    calls = []
    monkeypatch.setattr(storage, "start_scheduled_job", lambda slot, include_atlas: calls.append((slot, include_atlas)) or True)
    now = int(time.time())
    for headers in ({}, {"Authorization": "Bearer " + SECRET}, {"Authorization": "Bearer " + ADMIN},
                    signed(now - 901), signed(now, "all"), signed(now + 901)):
        assert api.post(PATH, headers=headers).status_code == 401
    assert calls == []
    assert api.post(PATH + "?scope=all", headers=signed(now, "all")).status_code == 202
    assert calls == [(now // 3600, True)]
    assert api.get("/api/incidents", headers=signed(now)).status_code == 401


def test_schedule_rejects_duplicate_and_unconfigured(api, monkeypatch):
    monkeypatch.setattr(storage, "start_scheduled_job", lambda *a, **kw: False)
    assert api.post(PATH, headers=signed(int(time.time()))).status_code == 409
    monkeypatch.delenv("FORECAST_STORAGE_TOKEN")
    assert api.post(PATH, headers=signed(int(time.time()))).status_code == 503


def test_coalesces_same_hour_except_failed_retry(monkeypatch):
    monkeypatch.setattr(storage, "_last_scheduled_slot", None)
    calls = []
    monkeypatch.setattr(storage, "start_job", lambda *a, **kw: calls.append(kw["scheduled_slot"]) or True)
    monkeypatch.setattr(storage, "_status", {"state": "running"})
    assert storage.start_scheduled_job(12)
    assert not storage.start_scheduled_job(12)
    assert not storage.start_scheduled_job(11)
    monkeypatch.setattr(storage, "_status", {"state": "partial"})
    assert storage.start_scheduled_job(12)
    assert storage.start_scheduled_job(13)
    assert calls == [12, 12, 13]
