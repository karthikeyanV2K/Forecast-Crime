import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import backfill
from ingest import open_crime


def test_open_crime_preserves_original_error(monkeypatch):
    jobs = []

    def update(_kind, **kwargs):
        if kwargs.get("status") == "done":
            raise RuntimeError("simulated completion failure")

    monkeypatch.setattr(backfill, "_update", update)
    monkeypatch.setattr(backfill, "_stop", {})
    monkeypatch.setattr(backfill.db, "add_job", lambda *a, **kw: "job")
    monkeypatch.setattr(backfill.db, "finish_job", lambda *a: jobs.append(a))
    monkeypatch.setattr(backfill.db, "upsert_source", lambda *a, **kw: None)
    monkeypatch.setattr(open_crime, "fetch_city", lambda *a, **kw: [])
    import rarity
    monkeypatch.setattr(rarity, "apply_rarity_to_db", lambda *a: None)

    with pytest.raises(RuntimeError, match="simulated completion failure"):
        backfill._run_open_crime(cities="chicago")
    assert jobs == [("job", "error", {"error": "simulated completion failure", "rows_added": 0})]
