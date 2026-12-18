"""FBI CDE (Crime Data Explorer) connector."""
import os, sys, requests
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from ingest.base import Connector, make_incident, request_with_retry, env_value


class FbiConnector(Connector):
    name = "fbi"

    def fetch(self, path="summarized/state/CA/V", params=None, api_key=None, **kwargs):
        api_key = api_key or env_value("FBI_API_KEY", "FBI_CDE_API_KEY") or "DEMO_KEY"
        url = f"https://api.usa.gov/crime/fbi/cde/{path.lstrip('/')}"
        p = dict(params or {})
        p.setdefault("api_key", api_key)
        r = request_with_retry("GET", url, params=p, timeout=120)
        return r.json()

    def normalize(self, raw):
        r = raw if isinstance(raw, dict) else {}
        return None
