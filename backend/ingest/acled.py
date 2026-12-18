"""ACLED connector (conflict/protest/violence/strike events)."""
import os, sys, requests
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from ingest.base import Connector, make_incident, request_with_retry, env_value


class AcledConnector(Connector):
    name = "acled"

    TOKEN_URL = "https://acleddata.com/oauth/token"

    def _get_token(self, email=None, password=None, token=None, access_token=None):
        token = token or access_token or env_value("ACLED_TOKEN", "ACLED_ACCESS_TOKEN")
        if token:
            return token
        email = email or env_value("ACLED_EMAIL")
        password = password or env_value("ACLED_PASSWORD")
        if email and password:
            try:
                r = request_with_retry("POST", self.TOKEN_URL, data={
                    "username": email, "password": password,
                    "grant_type": "password", "client_id": "acled",
                    "scope": "authenticated",
                }, timeout=60)
            except requests.HTTPError as e:
                status = e.response.status_code if e.response is not None else "?"
                body = e.response.text[:300] if e.response is not None else ""
                raise RuntimeError(f"ACLED token request failed ({status}): {body}") from e
            data = r.json()
            tok = data.get("access_token")
            if not tok:
                raise RuntimeError(f"ACLED token response missing access_token: {data}")
            return tok
        return None

    def fetch(self, email=None, password=None, token=None, access_token=None,
              country=None, event_type=None, start_date=None, end_date=None,
              limit=5000, pages=1, **kwargs):
        tok = self._get_token(email=email, password=password, token=token, access_token=access_token)
        if not tok:
            raise ValueError("ACLED requires token or email+password (set ACLED_TOKEN or ACLED_EMAIL/ACLED_PASSWORD)")
        url = "https://acleddata.com/api/acled/read"
        rows = []
        page_size = min(limit, 5000)
        for p in range(1, pages + 1):
            params = {"_format": "json", "limit": page_size, "page": p}
            if country:
                params["country"] = country
            if event_type:
                params["event_type"] = event_type
            if start_date and end_date:
                params["event_date"] = f"{start_date},{end_date}"
                params["event_date_where"] = "BETWEEN"
            elif start_date:
                params["event_date"] = start_date
                params["event_date_where"] = ">="
            elif end_date:
                params["event_date"] = end_date
                params["event_date_where"] = "<="
            params.update(kwargs)
            headers = {"Authorization": f"Bearer {tok}", "Accept": "application/json"}
            try:
                r = request_with_retry("GET", url, params=params, headers=headers, timeout=120)
            except requests.HTTPError as e:
                status = e.response.status_code if e.response is not None else "?"
                body = e.response.text[:300] if e.response is not None else ""
                raise RuntimeError(f"ACLED data request failed ({status}): {body}") from e
            data = r.json()
            batch = data.get("data") if isinstance(data, dict) else data
            if not isinstance(batch, list):
                batch = []
            rows.extend(batch)
            if len(batch) < page_size or len(rows) >= limit:
                break
        return rows[:limit]

    def normalize(self, raw):
        r = raw
        etype = r.get("event_type") or r.get("sub_event_type") or "event"
        sub = r.get("sub_event_type") or ""
        incident_type = f"{etype}: {sub}".strip(": ").strip() or etype
        fatalities = r.get("fatalities") or 0
        try:
            fatalities = int(fatalities)
        except Exception:
            fatalities = 0
        lat = r.get("latitude") or r.get("lat")
        lon = r.get("longitude") or r.get("lon")
        try:
            lat = float(lat) if lat not in (None, "") else None
        except Exception:
            lat = None
        try:
            lon = float(lon) if lon not in (None, "") else None
        except Exception:
            lon = None
        area = r.get("location") or r.get("admin2") or r.get("admin1")
        tags = []
        low = etype.lower()
        if "protest" in low:
            tags.append("civil_unrest")
        if "riot" in low:
            tags.append("civil_unrest")
        if "violence" in low:
            tags.append("terrorism" if "political" in low else "interpersonal")
        inc = make_incident(
            source="acled",
            source_id=r.get("event_id_cnty") or r.get("data_id"),
            event_type="protest" if "protest" in low else ("riot" if "riot" in low else ("civil_unrest" if "unrest" in low else "crime")),
            datetime=r.get("event_date"),
            lat=lat, lon=lon,
            area=area,
            country=r.get("country"),
            admin1=r.get("admin1"),
            admin2=r.get("admin2"),
            region=r.get("region"),
            incident_type=incident_type,
            deaths=fatalities,
            raw=r,
            text=r.get("notes") or "",
        )
        inc["context_tags"] = sorted(set((inc.get("context_tags") or []) + tags))
        return inc
