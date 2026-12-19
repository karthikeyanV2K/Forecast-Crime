import hashlib
import json
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import d1_storage as store
import main

TOKEN = "fixture-only-" + "x" * 32
KEY = "20261218-17.json"
REPORT = {"target_hour": "2026-12-18T17:00:00", "issued_utc": "2026-12-18T22:05:00+00:00",
          "expected_incidents": 9.0, "districts": {"005": 5, "001": 4}}


def row(value=REPORT):
    payload = json.dumps(value, separators=(",", ":"))
    return {"archive_key": KEY, "payload": payload, "sha256": hashlib.sha256(payload.encode()).hexdigest()}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("FORECAST_STORAGE_URL", store.ORIGIN)
    monkeypatch.setenv("FORECAST_STORAGE_TOKEN", TOKEN)
    return store.Storage()


def test_source_pinning_and_redirects(client, monkeypatch):
    response = Mock(status_code=307, ok=True)
    request = Mock(return_value=response)
    monkeypatch.setattr(store.requests, "request", request)
    with pytest.raises(store.StorageError, match="307"):
        client.init()
    assert request.call_args.args[1] == store.ORIGIN + "/api/storage/init"
    assert request.call_args.kwargs["allow_redirects"] is False
    assert request.call_args.kwargs["headers"]["Authorization"] == "Bearer " + TOKEN
    monkeypatch.setenv("FORECAST_STORAGE_URL", "https://untrusted.example")
    with pytest.raises(store.StorageError, match="not configured"):
        store.Storage()


def test_archive_hash_and_rank_order():
    assert store.checked_row(row()) == (KEY, REPORT)
    bad = row()
    bad["payload"] += " "
    with pytest.raises(store.StorageError, match="integrity"):
        store.checked_row(bad)
    altered = {**REPORT, "districts": {"001": 4, "005": 5}}
    assert not store.same(altered, REPORT)


def test_restore_preserves_first_issuance(tmp_path):
    mock = Mock()
    mock.archive.return_value = [(KEY, REPORT)]
    store.restore(mock, "chicago", tmp_path)
    path = tmp_path / "forecasts" / KEY
    original = path.read_bytes()
    mock.archive.return_value = [(KEY, {**REPORT, "expected_incidents": 12})]
    with pytest.raises(store.StorageError, match="conflict"):
        store.restore(mock, "chicago", tmp_path)
    assert path.read_bytes() == original


def test_readback_checks_archives_and_public_view(client, monkeypatch):
    # Network mock validates that public snapshot readback does not send the credential.
    def request(method, url, **kwargs):
        result = Mock(status_code=200, ok=True)
        if url.endswith("/publish"):
            result.json.return_value = {"accepted": 1, "snapshots": 1}
        elif "/issuance?" in url:
            result.json.return_value = row()
        else:
            assert "Authorization" not in kwargs["headers"]
            result.json.return_value = {**REPORT, "expired": True}
        return result
    monkeypatch.setattr(store.requests, "request", request)
    client.publish([store.entry("chicago", KEY, REPORT)], {"latest": REPORT})


def test_import_state_preserves_records_without_publication_when_archives_only():
    mock = Mock()
    store.import_state(mock, {"forecasts": {KEY: REPORT}, "latest": REPORT}, archives_only=True)
    mock.init.assert_called_once()
    mock.publish.assert_called_once_with([store.entry("chicago", KEY, REPORT)], {})


def test_manual_endpoints_fail_closed(monkeypatch):
    monkeypatch.delenv("FORECAST_ADMIN_TOKEN", raising=False)
    client = TestClient(main.app)
    assert client.post("/api/hourly/refresh").status_code == 503
    monkeypatch.setenv("FORECAST_ADMIN_TOKEN", TOKEN)
    assert client.post("/api/hourly/storage-check").status_code == 401
    monkeypatch.delenv("FORECAST_STORAGE_TOKEN", raising=False)
    assert client.post("/api/hourly/refresh", headers={"Authorization": "Bearer " + TOKEN}).status_code == 503


def test_refresh_attempts_both_cities_without_overwriting_failed_city(monkeypatch, client):
    monkeypatch.setattr(store, "Storage", lambda: Mock())
    attempted = []
    def refresh_city(_client, city):
        attempted.append(city)
        if city == "sf":
            raise ValueError("feed unavailable")
    monkeypatch.setattr(store, "refresh_city", refresh_city)
    assert store.refresh() == {"sf": "ValueError", "chicago": "saved_and_verified"}
    assert attempted == ["sf", "chicago"]


def test_full_refresh_attempts_independent_atlas_views(monkeypatch):
    monkeypatch.setattr(store, "Storage", lambda: Mock())
    attempted = []
    progress = []
    def collect(_client, name):
        attempted.append(name)
        if name == "headlines":
            raise ValueError("feed unavailable")
    monkeypatch.setattr(store, "refresh_city", collect)
    monkeypatch.setattr(store, "refresh_atlas", collect)
    result = store.refresh(include_atlas=True, progress=lambda name, prev: progress.append((name, prev)))
    assert attempted == ["sf", "chicago", "headlines", "observed", "regions"]
    assert result["sf"] == result["chicago"] == result["observed"] == result["regions"] == "saved_and_verified"
    assert result["headlines"] == "ValueError"
    assert progress[-1][1]["observed"] == "saved_and_verified"


def test_snapshot_integrity_and_absence(client, monkeypatch):
    value = {"fetched_at": "2026-12-18T00:00:00+00:00", "sources": {}}
    payload = json.dumps(value)
    digest = hashlib.sha256(payload.encode()).hexdigest()
    request = Mock(side_effect=[{"snapshot": None}, {"snapshot": {"payload": payload, "sha256": digest}},
                                {"snapshot": {"payload": payload, "sha256": "invalid"}}])
    monkeypatch.setattr(client, "request", request)
    assert client.snapshot("regions") is None
    assert client.snapshot("observed") == value
    with pytest.raises(store.StorageError, match="integrity"):
        client.snapshot("headlines")
