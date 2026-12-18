"""Socrata SODA connector (city open data portals)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from ingest.base import Connector, make_incident, request_with_retry


class SocrataConnector(Connector):
    name = "socrata"

    def fetch(self, domain, dataset_id, query=None, limit=5000, app_token=None, **kwargs):
        url = f"https://{domain}/resource/{dataset_id}.json"
        params = {"$limit": limit}
        if query:
            params["$where"] = query
        params.update(kwargs)
        headers = {}
        if app_token:
            headers["X-App-Token"] = app_token
        r = request_with_retry("GET", url, params=params, headers=headers, timeout=120)
        data = r.json()
        if not isinstance(data, list):
            data = []
        return data[:limit]

    def normalize(self, raw):
        from ingest.csv_connector import CsvConnector
        return CsvConnector().normalize(raw)
