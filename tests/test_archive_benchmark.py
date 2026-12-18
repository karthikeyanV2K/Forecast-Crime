from datetime import date
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend import archive_benchmark as archive


def fake_fetch(_domain, _dataset, params, fmt="json"):
    if fmt == "csv":
        return [{"source_id": "abc", "day": "2024-01-01T00:00:00", "lat": "41.88", "lon": "-87.63"}]
    count = 1 if "latitude IS NOT NULL" in params["$where"] else 2
    return [{"day": "2024-01-01T00:00:00", "n": str(count)}]


def test_reconciles_published_and_geocoded_counts():
    rows, coverage, published = archive.collect("chicago", date(2024, 1, 1), date(2024, 1, 1), fake_fetch)
    assert len(rows) == 1 and published == 2
    assert rows[0]["date"] == "2024-01-01"
    assert coverage.complete


def test_rejects_truncated_archive():
    def truncated(domain, dataset, params, fmt="json"):
        return [] if fmt == "csv" else fake_fetch(domain, dataset, params, fmt)
    with pytest.raises(ValueError, match="count mismatch"):
        archive.collect("chicago", date(2024, 1, 1), date(2024, 1, 1), truncated)


def test_rejects_unknown_day():
    with pytest.raises(ValueError, match="unverified or empty"):
        archive.collect("chicago", date(2024, 1, 1), date(2024, 1, 2), fake_fetch)
