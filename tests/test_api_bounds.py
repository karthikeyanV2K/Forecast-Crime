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
    monkeypatch.setattr(main, "_report_cache", {"ts": 0.0, "data": None})
    db.init_db()
    return fastapi_testclient.TestClient(main.app, raise_server_exceptions=False,
                                        headers={"Authorization": "Bearer " + TOKEN})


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
    page = client.get("/api/incidents?limit=5&area=B").json()
    rows = page["incidents"]
    assert len(rows) == 3 and {r["area"] for r in rows} == {"B"}
    assert page["total"] == 3 and page["next_offset"] is None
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


def test_manual_writes_are_disabled_even_for_admin(client):
    # Manual injection/clear was intentionally disabled in the read-only dashboard.
    for path in ("/api/incidents/clear", "/api/incidents/add", "/api/incidents/upload"):
        assert client.post(path, headers={"Authorization": ""}).status_code == 405
        assert client.post(path, headers={"Authorization": "Bearer " + TOKEN}).status_code == 405
    assert client.post("/api/forecast", headers={"Authorization": ""}, json={}).status_code == 401


def test_private_workspace_reads_are_denied_anonymously(client):
    for path in ("/api/incidents", "/api/export/json", "/api/export/csv", "/api/map/incidents",
                 "/api/quality/report?force=true", "/api/quality/status", "/api/analytics/summary",
                 "/api/analytics/trends", "/api/alerts", "/api/forecasts/latest", "/api/jobs",
                 "/api/news/latest", "/api/news/verifications", "/api/admin/session"):
        response = client.get(path, headers={"Authorization": ""})
        assert response.status_code == 401, path
        assert response.headers["cache-control"] == "no-store"
    assert client.get("/api/health", headers={"Authorization": ""}).json() == {"status": "ok"}
    assert client.get("/api/hourly/refresh-status", headers={"Authorization": ""}).status_code == 200
    assert client.get("/api/admin/session").json() == {"authorized": True}
    assert client.get("/api/incidents").headers["cache-control"] == "no-store"


def test_huge_offsets_rejected_and_next_page_is_explicit(client):
    _insert(4)
    for path in ("/api/incidents", "/api/export/json", "/api/export/csv"):
        assert client.get(path + "?offset=9223372036854775808").status_code == 422
    first = client.get("/api/export/json?limit=2").json()
    second = client.get(f"/api/export/json?limit=2&offset={first['next_offset']}").json()
    assert first["next_offset"] == 2 and second["next_offset"] is None
    assert not ({x["id"] for x in first["incidents"]} & {x["id"] for x in second["incidents"]})


def test_export_byte_budget_and_csv_formula_safety(client):
    for i in range(3):
        db.insert_incident({"id": str(i), "datetime": "2024-01-01", "area": "=1+1",
                            "raw": {"fixture": "x" * 400_000}})
    result = client.get("/api/export/json?limit=1000")
    assert result.status_code == 200
    page = result.json()
    assert len(page["incidents"]) == 2 and page["next_offset"] == 2 and page["total"] == 3
    assert len(result.content) < 1_010_000
    csv = client.get("/api/export/csv")
    assert csv.status_code == 200 and "'=1+1" in csv.text
    assert csv.headers["x-page-count"] == "3"


def test_force_does_not_bypass_quality_cooldown(client, monkeypatch):
    calls = []
    monkeypatch.setattr(main.quality, "run_checks", lambda: calls.append(1) or {"total": 0})
    for _ in range(3):
        assert client.get("/api/quality/report?force=true").status_code == 200
    assert len(calls) == 1
