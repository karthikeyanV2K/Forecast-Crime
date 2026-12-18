from datetime import date, timedelta
import sys
from pathlib import Path

import pytest
h3 = pytest.importorskip("h3")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend import micro_history as m


START = date(2001, 1, 1)
COVERAGE = m.Coverage("synthetic", "Test jurisdiction",
                      "https://example.org/official", START,
                      START + timedelta(days=169), True)
COORDS = (41.88, -87.63)


def row(day, key, coords=COORDS):
    return dict(source_id=str(key), date=day.isoformat(),
                lat=coords[0], lon=coords[1])


def sample():
    return [row(day, f"{day}-{i}") for day in m.iter_days(START, COVERAGE.end)
            for i in range(2)]


def test_grid_and_dedup():
    rows = sample()
    counts, quality = m.aggregate(rows + [rows[0]], COVERAGE)
    cell = next(iter(counts[START]))
    assert h3.get_resolution(cell) == 8
    assert counts[START][cell] == 2
    assert quality == {"unique_records": len(rows), "duplicate_rows": 1}
    with pytest.raises(ValueError, match="conflicting duplicate"):
        m.aggregate([rows[0], row(START + m.ONE_DAY, rows[0]["source_id"])], COVERAGE)


def test_no_test_leakage_and_coverage():
    rows = sample()
    origin = COVERAGE.end - timedelta(days=6)
    unseen = (51.5, -0.13)
    rows.extend(row(origin, f"new-{i}", unseen) for i in range(50))
    counts, _ = m.aggregate(rows, COVERAGE)
    model, baseline = m.fit(counts, COVERAGE, origin)
    assert len(model) == len(baseline) == 1
    assert h3.latlng_to_cell(*unseen, 8) not in model
    actual = m.evaluate(counts, COVERAGE, horizon=7, folds=1)["overall"]
    assert actual["scored_cell_days"] == 7
    assert actual["all_incidents"] == 64
    assert actual["scored_incidents"] == 14
    assert actual["model_mae"] == pytest.approx(0)
    assert actual["incident_coverage"] == pytest.approx(14 / 64)


def test_sparse_and_unknown_are_not_zero_risk():
    counts, _ = m.aggregate([row(START, "one")], COVERAGE)
    metrics = m.evaluate(counts, COVERAGE, horizon=7, folds=2)["overall"]
    assert metrics["scored_cell_days"] == 0
    assert metrics["model_mae"] is None
    assert metrics["incident_coverage"] is None


def test_invalid_coverage_and_input():
    with pytest.raises(ValueError, match="certified"):
        m.Coverage("synthetic", "city", "https://example.org", START, START, False)
    with pytest.raises(ValueError, match="coordinate"):
        m.aggregate([row(START, "bad", (0, 0))], COVERAGE)
    with pytest.raises(ValueError, match="outside"):
        m.aggregate([row(START - m.ONE_DAY, "old")], COVERAGE)


def test_rolling_folds_and_perfect_baseline():
    result = m.report(sample(), COVERAGE, 7, 8)
    assert result["complete_days"] == 170
    ev = result["evaluation"]
    assert ev["completed_folds"] == 8
    assert ev["overall"]["model_mae"] == pytest.approx(0)
    assert ev["overall"]["baseline_mae"] == 0
    assert ev["overall"]["incident_coverage"] == 1
    assert ev["overall"]["scored_cell_days"] == 56


def test_read_only_sqlite_and_source_scope(tmp_path):
    import sqlite3
    path = tmp_path / "test.db"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE incidents (source, source_id, datetime, lat, lon, event_type)")
        db.executemany("INSERT INTO incidents VALUES (?,?,?,?,?,?)", [
            ("chicago_crime", "1", "2001-01-01T00:00", *COORDS, "crime"),
            ("gdelt", "2", "2001-01-01T00:00", *COORDS, "crime"),
            ("chicago_crime", "3", "2001-01-01T00:00", *COORDS, "news"),
        ])
    cov = m.Coverage("chicago_crime", "Chicago", "https://example.org",
                     START, COVERAGE.end, True)
    counts, quality = m.aggregate(m.database_rows(path, "chicago_crime", cov), cov)
    assert quality["unique_records"] == 1
    assert sum(counts[START].values()) == 1
    with pytest.raises(ValueError, match="unsupported"):
        list(m.database_rows(path, "gdelt", cov))


def test_candidates_and_exclusive_report(tmp_path):
    import csv
    import json
    source = tmp_path / "incidents.csv"
    with source.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["source_id", "date", "lat", "lon"])
        writer.writeheader()
        writer.writerows(sample())
    manifest = tmp_path / "coverage.json"
    manifest.write_text(json.dumps({
        "dataset": COVERAGE.dataset, "jurisdiction": COVERAGE.jurisdiction,
        "provenance_url": COVERAGE.provenance_url, "start": START.isoformat(),
        "end": COVERAGE.end.isoformat(), "complete": True,
    }))
    output = tmp_path / "report.json"
    args = ["--csv", str(source), "--coverage", str(manifest), "--output", str(output),
            "--include-candidates", "--horizon", "7"]
    m.main(args)
    saved = output.read_bytes()
    data = json.loads(saved)
    candidates = data["candidate_rates"]["rates"]
    assert len(candidates) == 7
    assert candidates[0]["date"] == (COVERAGE.end + m.ONE_DAY).isoformat()
    assert candidates[0]["model_expected_count"] == pytest.approx(2)
    with pytest.raises(FileExistsError):
        m.main(args)
    assert output.read_bytes() == saved
