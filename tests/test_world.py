from datetime import datetime, timezone
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import headlines
import regions


def test_headline_filter():
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    def items(title, url="https://example.org/story", published=now.isoformat()):
        xml = f"""<rss><channel><item><title>{title}</title><link>{url}</link>
        <pubDate>{published}</pubDate></item></channel></rss>"""
        return list(headlines.parse(xml, "Europe", "Example", now))
    assert items("Fraud suspect arrested")[0]["topic"] == "Fraud"
    assert not items("Rail link to Crimea")
    assert not items("Grand Theft Auto sales")
    assert not items("Arrest at 123 Test Street")
    assert not items("Fraud arrest", "javascript:alert(1)")
    assert not items("Arrest", published="2025-11-01T00:00:00Z")


def test_month_rollover():
    assert regions.months(datetime(2026, 1, 1), 3) == ["2025-11", "2025-12", "2026-01"]


def test_monthly_coverage_and_first_estimate(tmp_path, monkeypatch):
    import io
    now = datetime.now(timezone.utc)
    prior = regions.months(now, 2)[0]
    monkeypatch.setattr(regions, "ROOT", tmp_path)
    monkeypatch.setattr(regions, "sleep", lambda *_: None)
    monkeypatch.setattr(regions, "urlopen", lambda *a, **kw: io.StringIO(json.dumps({"date": prior+"-01"})))
    monkeypatch.setattr(regions, "count", lambda lat, lng, m: 1 if m == prior and lat == 51.48 else 100)
    regions.refresh()
    path = tmp_path / "regions.json"
    data = json.loads(path.read_text())
    assert data["withheld"] == ["Cardiff"]
    assert "Cardiff" not in data["areas"]
    assert prior not in data["history"]["Cardiff"]
    first = data["forecasts"]
    regions.refresh()
    assert json.loads(path.read_text())["forecasts"] == first
