"""Generic URL ingestion connector (CSV or JSON endpoints)."""
import os, sys, io, csv, json
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from ingest.base import Connector, make_incident, request_with_retry


class UrlConnector(Connector):
    name = "url"

    def fetch(self, url, params=None, headers=None, format=None, data_path=None, limit=1000, **kwargs):
        r = request_with_retry("GET", url, params=params, headers=headers, timeout=60)
        ctype = r.headers.get("content-type", "")
        if format == "csv" or "csv" in ctype or url.lower().endswith(".csv"):
            reader = csv.DictReader(io.StringIO(r.text))
            return list(reader)[:limit] if limit else list(reader)
        data = r.json()
        if isinstance(data, list):
            rows = data
        elif isinstance(data, dict):
            if data_path and data_path in data:
                rows = data[data_path]
            else:
                for key in ("results", "data", "records", "items", "features", "value"):
                    if key in data and isinstance(data[key], list):
                        rows = data[key]
                        break
                else:
                    rows = [data]
        else:
            rows = []
        if limit:
            rows = rows[:limit]
        out = []
        for row in rows:
            if isinstance(row, dict) and row.get("type") == "Feature" and "properties" in row:
                p = dict(row["properties"])
                geom = row.get("geometry") or {}
                coords = geom.get("coordinates") or []
                if coords and p.get("lat") is None:
                    p.setdefault("lon", coords[0])
                    p.setdefault("lat", coords[1])
                out.append(p)
            else:
                out.append(row)
        return out

    def normalize(self, raw):
        from ingest.csv_connector import CsvConnector
        return CsvConnector().normalize(raw)
