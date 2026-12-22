import sys
from pathlib import Path
from datetime import datetime, timezone
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import d1_storage as storage
import singapore_annual as sg
import national_forecasts as national


def test_new_annual_adapter_bypasses_old_weekly_receipt(tmp_path, monkeypatch):
    view = "national-property"
    now = datetime.now(timezone.utc)
    prior = {"target_year": now.year + 1}
    fresh = {"target_year": now.year + 1, "source_status": {d: {"state":"validated"} for d in sg.DATASETS}}
    client = Mock()
    client.snapshot.side_effect = lambda key: {"checks": {view: now.isoformat()}} if key == "national-index" else prior
    fetch = Mock(return_value=fresh)
    monkeypatch.setattr(national, "refresh", fetch)
    storage.refresh_atlas(client, view, root=tmp_path)
    fetch.assert_called_once()
    assert client.publish.call_count == 2


def test_incomplete_supplement_is_not_weekly_fresh():
    assert not storage.annual_supplements_ready("national-violent", {})
    assert not storage.annual_supplements_ready("national-property", {"source_status": {d: {"state":"unavailable"} for d in sg.DATASETS}})
    assert storage.annual_supplements_ready("national-homicide", {})
    assert storage.annual_supplements_ready("national-violent", {"source_status": {d: {"state":"validated"} for d in sg.DATASETS}})
