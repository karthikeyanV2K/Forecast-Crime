"""UCDP GED connector (conflict events)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from ingest.base import Connector, make_incident, request_with_retry, env_value


class UcdpConnector(Connector):
    name = "ucdp"

    def fetch(self, token=None, version=None, pagesize=100, pages=1, **kwargs):
        token = token or env_value("UCDP_TOKEN", "UCDP_ACCESS_TOKEN")
        if not token:
            raise ValueError(
                "UCDP requires access token (set UCDP_TOKEN). "
                "Request a free token at https://ucdp.uu.se/apidocs"
            )
        version = version or env_value("UCDP_VERSION") or "26.1"
        rows = []
        ps = min(pagesize, 1000)
        for p in range(1, pages + 1):
            url = f"https://ucdpapi.pcr.uu.se/api/gedevents/{version}"
            params = {"pagesize": ps, "page": p}
            params.update(kwargs)
            headers = {"x-ucdp-access-token": token}
            r = request_with_retry("GET", url, params=params, headers=headers, timeout=120)
            data = r.json()
            res = data.get("Result") if isinstance(data, dict) else data
            if not isinstance(res, list):
                break
            rows.extend(res)
            if len(res) < ps:
                break
        return rows

    def normalize(self, raw):
        r = raw
        violence = r.get("type_of_violence")
        vmap = {1: "state-based violence", 2: "non-state violence", 3: "one-sided violence"}
        incident_type = vmap.get(violence, "armed conflict")
        deaths = (r.get("deaths_a") or 0) + (r.get("deaths_b") or 0) + (r.get("deaths_civilians") or 0) + (r.get("deaths_unknown") or 0)
        try:
            deaths = int(deaths)
        except Exception:
            deaths = 0
        lat = r.get("latitude")
        lon = r.get("longitude")
        try:
            lat = float(lat) if lat not in (None, "") else None
        except Exception:
            lat = None
        try:
            lon = float(lon) if lon not in (None, "") else None
        except Exception:
            lon = None
        inc = make_incident(
            source="ucdp",
            source_id=r.get("id") or r.get("conflict_new_id"),
            event_type="crime",
            datetime=r.get("date_start"),
            lat=lat, lon=lon,
            area=r.get("adm_2") or r.get("adm_1"),
            country=r.get("country"),
            admin1=r.get("adm_1"),
            admin2=r.get("adm_2"),
            region=r.get("region"),
            incident_type=incident_type,
            deaths=deaths,
            raw=r,
            text=r.get("conflict_name") or r.get("dyad_name") or "",
        )
        return inc
