from datetime import datetime, timezone, timedelta
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import public_atlas as atlas
import quality
import news


def row(i, kind="THEFT", lat=41.88, lon=-87.63):
    day = (datetime.now(timezone.utc).date() - timedelta(days=2)).isoformat()
    return {"id": str(i), "date": day + "T12:00:00", "latitude": lat, "longitude": lon,
            "primary_type": kind, "district": "012", "description": "private fixture detail"}


def test_official_sample_deduplicates_filters_and_aggregates():
    now = datetime.now(timezone.utc)
    since = (now.date() - timedelta(days=30)).isoformat()
    value = atlas.aggregate("chicago", [row(1), row(2), row(3), row(3), row(4, "NON-CRIMINAL"),
                                       row(5, "UNKNOWN"), row(6, lat=42.1), row(7, lat=100)], since, now)
    assert value["state"] == "sampled"
    assert value["sample_rows"] == 8
    assert value["crime_reports"] == 4
    assert value["displayed_cells"] == 1 and value["withheld_cells"] == 1
    cell = value["cells"][0]
    assert cell["count"] == 3
    assert len(cell["boundary"]) >= 5
    assert atlas.h3.get_resolution(cell["h3"]) == 8
    assert "private fixture detail" not in str(value)
    assert "source_id" not in str(value)


def test_missing_and_failed_sources_are_not_zeros(monkeypatch):
    monkeypatch.setattr(atlas, "CITIES", ("chicago", "sanfrancisco", "newyork"))
    now = datetime.now(timezone.utc)
    old = atlas.aggregate("chicago", [row(1), row(2), row(3)], (now.date() - timedelta(days=30)).isoformat(), now)

    def fetch(city, since):
        if city == "sanfrancisco":
            return []
        raise ValueError("feed unavailable")

    result = atlas.refresh({"sources": {"chicago": old}}, fetch=fetch, now=now)
    assert result["sources"]["chicago"]["state"] == "retained_after_error"
    assert result["sources"]["chicago"]["cells"] == old["cells"]
    assert result["sources"]["sanfrancisco"]["state"] == "no_usable_reports"
    assert result["sources"]["newyork"]["state"] == "unavailable"
    assert "crime_reports" not in result["sources"]["newyork"]


def test_empty_quality_counts_are_not_an_exception():
    empty = quality._check("empty", "Empty", "Empty", None, False)
    assert empty["count"] == 0 and empty["status"] == "ok"


def test_news_is_not_forecast_verification(monkeypatch):
    monkeypatch.setattr(news, "fetch_news", lambda *a: [{"title": "related article"}])
    result = news.verify_predictions([{"area": "Chicago", "predicted_count": 1}], city="Chicago")
    assert result["Chicago"]["related_articles_found"] is True
    assert result["Chicago"]["verified"] is False
