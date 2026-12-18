"""CSV ingestion connector (file path or uploaded bytes)."""
import csv, io, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from ingest.base import Connector, make_incident


class CsvConnector(Connector):
    name = "csv"

    def fetch(self, path=None, content=None, **kwargs):
        if content is not None:
            text = content.decode("utf-8", errors="replace") if isinstance(content, (bytes, bytearray)) else content
        elif path:
            with open(path, newline="", encoding="utf-8", errors="replace") as f:
                text = f.read()
        else:
            raise ValueError("path or content required")
        reader = csv.DictReader(io.StringIO(text))
        return list(reader)

    def normalize(self, raw):
        r = raw
        dt = r.get("datetime") or r.get("date") or r.get("occurred_on") or r.get("incident_date")
        lat = r.get("lat") or r.get("latitude")
        lon = r.get("lon") or r.get("longitude")
        area = r.get("area") or r.get("neighborhood") or r.get("district") or r.get("ward") or r.get("lsoa") or r.get("location")
        itype = r.get("incident_type") or r.get("offense") or r.get("crime_type") or r.get("type") or r.get("category")
        sev = r.get("severity")
        try:
            sev = int(sev) if sev not in (None, "") else None
        except Exception:
            sev = None
        sev_label = None
        if sev is not None:
            sev_label = {1: "S1", 2: "S1", 3: "S2", 4: "S3", 5: "S4"}.get(sev, "S2")
        deaths = r.get("deaths") or r.get("killed") or 0
        injured = r.get("injured") or r.get("wounded") or 0
        dt_end = r.get("datetime_end") or r.get("end_date") or r.get("end_datetime")
        occ_dates = r.get("occurrence_dates") or r.get("occurrence_times")
        try:
            deaths = int(deaths)
        except Exception:
            deaths = 0
        try:
            injured = int(injured)
        except Exception:
            injured = 0
        try:
            lat = float(lat) if lat not in (None, "") else None
        except Exception:
            lat = None
        try:
            lon = float(lon) if lon not in (None, "") else None
        except Exception:
            lon = None
        if lat is None or lon is None:
            return None
        if abs(lat) > 90 or abs(lon) > 180 or (lat == 0 and lon == 0):
            return None
        inc = make_incident(
            source=r.get("source") or "csv",
            source_id=r.get("id") or r.get("incident_id"),
            datetime=dt,
            lat=lat, lon=lon,
            area=area,
            country=r.get("country"),
            admin1=r.get("state") or r.get("province") or r.get("region"),
            admin2=r.get("city") or r.get("county"),
            region=r.get("region"),
            incident_type=itype,
            deaths=deaths, injured=injured,
            property_loss=r.get("loss") or r.get("property_loss"),
            duration_minutes=r.get("duration"),
            datetime_end=dt_end,
            occurrence_dates=occ_dates,
            severity=sev_label,
            raw=r,
            text=r.get("description") or r.get("notes") or "",
        )
        return inc
