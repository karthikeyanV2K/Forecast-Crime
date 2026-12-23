"""Tests for aggregate-only replay, immutable issuance and comparable outcomes."""
from datetime import datetime, timezone, timedelta
from dataclasses import replace

import pytest
import sqlite3

from backend import event_replay as replay


UTC = timezone.utc
DAY = timedelta(days=1)
START = datetime(2024, 1, 1, tzinfo=UTC)
ARTIFACT = "a" * 64
CORRECTION = "b" * 64
EVIDENCE = "c" * 64


def crime(**kwargs):
    values = dict(source="chicago", area="CHI", level="city", category="all_crime",
                  period="day", definition="v1", native_code="all")
    values.update(kwargs)
    return replay.Series(**values)


def observation(conn, series, day, count, *, state="complete", collected=None,
                published=None, artifact=ARTIFACT, **extra):
    end = replay.next_period(day, series.period)
    return replay.append_observation(
        conn, series, start=day, published_at=published or end,
        collected_at=collected or end, state=state, count=count,
        artifact_sha256=artifact, **extra,
    )


def populated(n=42):
    conn = replay.connect()
    series = crime()
    for i in range(n):
        observation(conn, series, START + i * DAY, 4 + (i % 7))
    return conn, series, START + n * DAY


def test_as_of_revision_excludes_late_capture_and_future_buckets():
    conn = replay.connect()
    series = crime()
    first = observation(conn, series, START, 2)
    revision = observation(conn, series, START, 9, published=START + 2 * DAY,
                           collected=START + 4 * DAY, artifact=CORRECTION)
    observation(conn, series, START + 4 * DAY, 1)

    before = replay.as_of(conn, series, START + 3 * DAY)
    assert [(r["count"], r["hash"]) for r in before] == [(2, first)]
    after = replay.as_of(conn, series, START + 4 * DAY)
    assert [(r["count"], r["hash"]) for r in after] == [(9, revision)]
    assert len(replay.as_of(conn, series, START + 5 * DAY)) == 2
    # A later export cannot be backdated past its actual captured timestamp.
    assert replay.as_of(conn, series, START) == []


def test_missing_sampled_and_partial_never_count_as_zero():
    conn = replay.connect()
    series = crime()
    observation(conn, series, START, 0)
    observation(conn, series, START + DAY, None, state="sampled")
    observation(conn, series, START + 3 * DAY, None, state="unavailable")
    observation(conn, series, START + 4 * DAY, None, state="partial")
    rows, coverage = replay.training(conn, series, START + 5 * DAY)
    assert [r["count"] for r in rows] == [0]
    assert coverage == pytest.approx(1 / 5)
    with pytest.raises(ValueError):
        observation(conn, series, START + 5 * DAY, 0, state="partial")
    with pytest.raises(ValueError):
        observation(conn, series, START + 5 * DAY, None, state="complete")
    with pytest.raises(ValueError):
        observation(conn, series, START + 5 * DAY, True)
    # A later incomplete report supersedes a previously complete one.
    observation(conn, series, START, None, state="unavailable",
                published=START + 5 * DAY, collected=START + 6 * DAY,
                artifact=CORRECTION)
    assert replay.as_of(conn, series, START + 6 * DAY)[0]["count"] is None


@pytest.mark.parametrize("bad", [
    dict(source="social"),
    dict(category="strike"),
    dict(area="person@example.com"),
    dict(area="123 Main St."),
    dict(level="h3"),
    dict(source="uk_police", period="hour"),
    dict(source="unodc", period="month", level="country"),
    dict(source="eurostat", period="year", level="city"),
    dict(source="acled", category="C01", level="region"),
    dict(source="acled", category="protest", level="city"),
    dict(source="acled", category="protest", level="region", period="hour"),
    dict(category="C01", level="city", period="hour"),
    dict(category="C09", level="district"),
])
def test_source_category_time_and_geo_constraints(bad):
    with pytest.raises(ValueError):
        crime(**bad)


def test_activity_is_not_a_crime_series_and_source_measure_isolated():
    conn = replay.connect()
    activity = crime(source="acled", category="protest", level="region")
    official = crime(level="region")
    assert activity.measure == "public_event"
    assert official.measure == "official_crime"
    assert activity.key != official.key
    observation(conn, activity, START, 20)
    assert replay.as_of(conn, official, START + DAY) == []
    assert len(replay.as_of(conn, activity, START + DAY)) == 1


def test_series_key_separates_native_code_and_definition_versions():
    conn = replay.connect()
    first = crime()
    observation(conn, first, START, 5)
    for second in (replace(first, native_code="other"), replace(first, definition="v2"),
                   replace(first, source="datasf")):
        assert first.key != second.key
        assert replay.as_of(conn, second, START + DAY) == []


def test_bucket_end_publication_capture_and_timezone_required():
    conn = replay.connect()
    series = crime()
    with pytest.raises(ValueError):
        observation(conn, series, START.replace(hour=1), 1)
    with pytest.raises(ValueError):
        observation(conn, series, START, 1, published=START)
    with pytest.raises(ValueError):
        observation(conn, series, START, 1, published=START+2*DAY, collected=START+DAY)
    with pytest.raises(ValueError):
        replay.as_of(conn, series, START.replace(tzinfo=None))
    with pytest.raises(ValueError):
        observation(conn, series, START, 1, artifact="not-a-hash")


def test_documented_cause_requires_evidence_and_unknown_is_default():
    conn = replay.connect()
    series = crime()
    with pytest.raises(ValueError):
        observation(conn, series, START, 1, documented_cause="economic")
    observation(conn, series, START, 1, documented_cause="economic",
                cause_evidence_sha256=EVIDENCE)
    import json
    payload = json.loads(conn.execute("SELECT payload FROM observations").fetchone()[0])
    assert payload["documented_cause"] == "economic"
    assert payload["cause_evidence_sha256"] == EVIDENCE


def test_same_capture_conflict_and_immutable_vintage():
    conn = replay.connect()
    series = crime()
    id1 = observation(conn, series, START, 3)
    assert observation(conn, series, START, 3) == id1
    with pytest.raises(ValueError):
        observation(conn, series, START, 4)
    assert conn.execute("SELECT COUNT(*) FROM observations").fetchone()[0] == 1
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE observations SET count=4")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("DELETE FROM observations")
    # SQLite REPLACE is DELETE+INSERT; it must not bypass the append-only promise.
    raw = tuple(conn.execute("SELECT * FROM observations").fetchone())
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT OR REPLACE INTO observations VALUES(?,?,?,?,?,?,?,?,?)", raw)


def test_issue_freezes_and_late_revision_does_not_leak():
    conn, series, origin = populated()
    first = replay.issue(conn, series, origin, origin)
    assert first["state"] == "issued"
    assert first["training_count"] == 42
    assert first["replay_matched"] >= 20
    assert first["validation"] == "historical_as_of_selection_not_independent_accuracy"
    # Revision is published and captured only after forecast issuance.
    future_hash = observation(conn, series, START, 1000, published=origin + DAY,
                              collected=origin + DAY, artifact=CORRECTION)
    assert future_hash not in first["input_hashes"]
    assert replay.issue(conn, series, origin, origin) == first
    assert conn.execute("SELECT COUNT(*) FROM issues").fetchone()[0] == 1
    later = replay.issue(conn, series, origin + DAY, origin + DAY)
    assert future_hash in later["input_hashes"]
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE issues SET payload='{}'")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("DELETE FROM issues")


def test_historical_timeline_alignment_rollover_and_limits():
    conn = replay.connect()
    series = crime(source="uk_police", period="month")
    origin = datetime(2024, 11, 25, 21, 0, tzinfo=UTC)
    outputs = replay.timeline(conn, series, origin, horizon=3)
    expected = [datetime(2024, 12, 1, tzinfo=UTC), datetime(2025,1,1,tzinfo=UTC),
                datetime(2025,2,1,tzinfo=UTC)]
    assert [replay.instant(x["target"]) for x in outputs] == expected
    assert [x["state"] for x in outputs] == ["withheld"] * 3
    assert len({x["id"] for x in outputs}) == 3
    assert replay.timeline(conn, series, origin, horizon=3) == outputs
    with pytest.raises(ValueError):
        replay.timeline(conn, series, origin, horizon=31)
    with pytest.raises(ValueError):
        replay.issue(conn, series, origin, origin - DAY)
    with pytest.raises(ValueError):
        replay.issue(conn, series, origin, origin + DAY)


def test_sparse_history_abstains_even_with_complete_coverage():
    conn = replay.connect()
    series = crime()
    for i in range(20):
        observation(conn, series, START + i * DAY, 1 if i==1 else 0)
    result = replay.issue(conn, series, START + 20 * DAY, START + 20 * DAY)
    assert result["state"] == "withheld"
    assert result["reason"] == "sparse_history_requires_broader_area_or_period"
    assert result["expected"] is None
    assert result["history_coverage"] == 1


def test_media_is_context_not_verified_count_and_never_leaks_future_capture():
    conn, series, origin = populated()
    issue = replay.issue(conn, series, origin, origin)
    day = origin
    kwargs = dict(area=series.area, level=series.level, category=series.category,
                  day=day, published_at=day, collected_at=day+DAY,
                  cluster="cluster1", artifact_sha256=ARTIFACT)
    for group in ("wire1", "wire2", "wire2"):
        replay.append_context(conn, publisher_group=group, **kwargs)
    before = replay.context_for(conn, series, day, day+DAY/2)
    assert before["cluster_count"] == 0
    after = replay.context_for(conn, series, day, day+DAY)
    assert after["cluster_count"] == 1
    assert after["multi_publisher_clusters"] == 1
    assert after["verifies_count"] is False and after["verifies_incident"] is False
    assert replay.verify(conn, series, issue, day+DAY/2)["state"] == "pending"
    assert replay.verify(conn, series, issue, day+DAY)["state"] == "outcome_unavailable"
    observation(conn, series, day, 0, collected=day+2*DAY)
    assert replay.verify(conn, series, issue, day+DAY)["state"] == "outcome_unavailable"
    actual = replay.verify(conn, series, issue, day+2*DAY)
    assert actual["state"] == "matched_reported_count" and actual["observed"] == 0
    assert actual["absolute_error"] == pytest.approx(issue["expected"])
    # Matching rows of a different area, code, provider or series definition
    # must not be mistaken for evidence supporting the original issue.
    with pytest.raises(ValueError):
        replay.verify(conn, replace(series, area="OTHER"), issue, day+2*DAY)
    with pytest.raises(ValueError):
        replay.verify(conn, series, {**issue, "expected": 0.0}, day+2*DAY)
    with pytest.raises(ValueError):
        replay.append_context(conn, publisher_group="wire1",
                              **{**kwargs, "level":"district"})


def test_reporting_age_gate_prevents_old_history_from_issuing():
    conn, series, origin = populated()
    stale = origin + timedelta(days=61)
    result = replay.issue(conn, series, stale, stale)
    assert result["state"] == "withheld"
    assert result["reason"] == "insufficient_complete_or_current_history"
    assert result["history_age_days"] == 61
    assert result["expected"] is None


def test_historical_replay_requires_vintages_available_at_each_training_cutoff():
    conn = replay.connect()
    series = crime()
    origin = START + 50 * DAY
    # All these buckets happened in the past, but they were collected in one
    # retrospective batch. They can train at the present cutoff, but cannot
    # establish past as-of performance.
    for i in range(40):
        observation(conn, series, START + i*DAY, 4,
                    collected=origin)
    result = replay.issue(conn, series, origin, origin)
    assert result["state"] == "issued"
    assert result["replay_matched"] == 0
    assert result["model"] == "mean"
    assert result["interval"] is None
    with pytest.raises(ValueError):
        replay.verify(conn, series, result, origin-DAY)


def test_descriptive_rarity_uses_complete_buckets_and_not_guessed_causes():
    conn=replay.connect(); series=crime()
    for i in range(40):
        observation(conn,series,START+i*DAY,1 if i==0 else 0)
    result=replay.historical_profile(conn,series,START+40*DAY)
    assert result["rarity"]=="rare_in_sample"
    assert result["single_positive_bucket"] is True
    assert result["documented_cause_bucket_counts"]=={"unknown":40}
    assert result["positive_frequency"]==pytest.approx(1/40)
