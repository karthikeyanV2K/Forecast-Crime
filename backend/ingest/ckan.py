"""CKAN datastore connector (data.gov.uk etc)."""
import os, sys, requests
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from ingest.base import Connector, make_incident, request_with_retry


class CkanConnector(Connector):
    name = "ckan"

    def fetch(self, base_url, resource_id, q=None, limit=5000, offset=0, **kwargs):
        if not base_url:
            raise ValueError("CKAN requires base_url")
        if not resource_id:
            raise ValueError("CKAN requires resource_id")
        url = base_url.rstrip("/") + "/api/3/action/datastore_search"
        params = {"resource_id": resource_id, "limit": limit, "offset": offset}
        if q:
            params["q"] = q
        params.update(kwargs)
        r = request_with_retry("GET", url, params=params, timeout=120)
        data = r.json()
        if not isinstance(data, dict):
            return []
        res = data.get("result", {})
        if not isinstance(res, dict):
            return []
        rows = res.get("records", [])
        if not isinstance(rows, list):
            rows = []
        return rows[:limit]

    def normalize(self, raw):
        from ingest.csv_connector import CsvConnector
        return CsvConnector().normalize(raw)
