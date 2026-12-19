import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
fastapi_testclient = pytest.importorskip("fastapi.testclient")

import db  # noqa: E402
import main  # noqa: E402

TOKEN = "t" * 40


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("FORECAST_ADMIN_TOKEN", TOKEN)
    db.init_db()
    return fastapi_testclient.TestClient(main.app, raise_server_exceptions=False)


def _insert(n, area="A", source="s1"):
    db.insert_incidents_bulk([
        {"id": f"{area}{source}{i}", "source": source, "source_id": f"{area}{source}{i}",
         "datetime": f"2024-01-{(i % 28) + 1:02d} 10:00:00", "lat": 41.0, "lon": -87.0,
         "area": area, "country": "US", "incident_type": "theft"}
        for i in range(n)])


def test_quality_report_on_empty_database(client):
    r = client.get("/api/quality/report?force=true")
    assert r.status_code == 200
    assert r.json()["total"] == 0
    assert r.json()["mismatch_total"] == 0
    assert r.json()["status"] == "no_incident_data"


def test_incidents_limit_is_capped_and_validated(client):
    for bad in ("0", "-1", str(main.MAX_PAGE + 1), "1000000000"):
        assert client.get(f"/api/incidents?limit={bad}").status_code == 422
    assert client.get("/api/incidents?offset=-1").status_code == 422
    assert client.get(f"/api/incidents?limit={main.MAX_PAGE}").status_code == 200


def test_incident_filters_apply_before_paging(client):
    _insert(30, area="A")
    _insert(3, area="B")
    rows = client.get("/api/incidents?limit=5&area=B").json()["incidents"]
    assert len(rows) == 3 and {r["area"] for r in rows} == {"B"}
    assert len(client.get("/api/incidents?limit=5&source=s1").json()["incidents"]) == 5


def test_filter_value_is_parameterized(client):
    _insert(3)
    r = client.get("/api/incidents", params={"area": "A' OR '1'='1"})
    assert r.status_code == 200 and r.json()["incidents"] == []


def test_exports_are_bounded_and_flag_truncation(client):
    _insert(10)
    j = client.get("/api/export/json?limit=4").json()
    assert len(j["incidents"]) == 4 and j["total"] == 10 and j["truncated"] is True
    assert client.get("/api/export/json?limit=10").json()["truncated"] is False
    assert client.get(f"/api/export/json?limit={main.MAX_EXPORT + 1}").status_code == 422
    c = client.get("/api/export/csv?limit=4")
    assert c.headers["x-truncated"] == "true" and c.headers["x-total-count"] == "10"
    assert len(c.text.strip().splitlines()) == 5


def test_other_list_routes_reject_huge_limits(client):
    for path in ("/api/jobs", "/api/statistics", "/api/forecasts", "/api/forecasts/latest",
                 "/api/news/verifications", "/api/map/incidents"):
        assert client.get(path + "?limit=1000000000").status_code == 422, path


def test_news_verification_preserves_bounds_and_distinguishes_related_articles(client, monkeypatch):
    monkeypatch.setattr(db, "get_news_verifications", lambda limit: [
        {"area": "fixture", "article_count": 1, "verified": True}
    ])
    assert client.get("/api/news/verifications?limit=1001").status_code == 422
    row = client.get("/api/news/verifications?limit=1").json()["verifications"][0]
    assert row["related_articles_found"] is True
    assert row["verified"] is False


def test_writes_still_require_admin_token(client):
    assert client.post("/api/incidents/clear").status_code == 401
    assert client.post("/api/incidents/clear",
                       headers={"Authorization": "Bearer " + TOKEN}).status_code == 200
