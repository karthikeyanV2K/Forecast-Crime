"""UK police.uk connector (street-level crimes, England/Wales/NI)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from ingest.base import Connector, make_incident, request_with_retry


class UkPoliceConnector(Connector):
    name = "uk_police"

    def fetch(self, lat=None, lon=None, date=None, category=None, location_id=None, limit=10000, **kwargs):
        base = "https://data.police.uk/api"
        if not date:
            try:
                lu = request_with_retry("GET", f"{base}/crime-last-updated", timeout=30).json()
                date = str(lu.get("date") or "")[:7] or None
            except Exception:
                date = None
        if location_id:
            url = f"{base}/crimes-at-location"
            params = {"location_id": location_id}
            if date:
                params["date"] = date
        elif lat is not None and lon is not None:
            url = f"{base}/crimes-street/all-crime"
            params = {"lat": lat, "lng": lon}
            if date:
                params["date"] = date
        else:
            return []
        r = request_with_retry("GET", url, params=params, timeout=120)
        data = r.json()
        if not isinstance(data, list):
            data = []
        if category:
            data = [d for d in data if d.get("category") == category]
        return data[:limit]

    def normalize(self, raw):
        r = raw
        loc = r.get("location") or {}
        lat = loc.get("latitude")
        lon = loc.get("longitude")
        try:
            lat = float(lat) if lat not in (None, "") else None
        except Exception:
            lat = None
        try:
            lon = float(lon) if lon not in (None, "") else None
        except Exception:
            lon = None
        street = (loc.get("street") or {}).get("name")
        area = street or r.get("location_type") or "unknown"
        cat = r.get("category") or "unknown"
        outcome = r.get("outcome_status") or {}
        inc = make_incident(
            source="uk_police",
            source_id=r.get("persistent_id") or r.get("id"),
            datetime=(r.get("month") + "-01" if r.get("month") else None),
            lat=lat, lon=lon,
            area=area,
            country="United Kingdom",
            admin1=None,
            admin2=street,
            region=r.get("context"),
            incident_type=cat,
            raw=r,
            text=outcome.get("category") or "",
        )
        return inc
