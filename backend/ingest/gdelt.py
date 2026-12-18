"""GDELT 2.0 events connector (protest/violence/conflict events)."""
import os, sys, io, zipfile, csv
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from ingest.base import Connector, make_incident, request_with_retry

CAMEO_ROOT = {
    "13": "Threaten", "14": "Protest", "15": "Exhibit force posture",
    "16": "Reduce relations", "17": "Coerce", "18": "Assault",
    "19": "Fight", "20": "Use unconventional mass violence",
}

# GDELT events CSV columns (61)
COLS = ["GLOBALEVENTID","SQLDATE","MonthYear","Year","FractionDate","Actor1Code","Actor1Name",
"Actor1CountryCode","Actor1KnownGroupCode","Actor1EthnicCode","Actor1Religion1Code","Actor1Religion2Code",
"Actor1Type1Code","Actor1Type2Code","Actor1Type3Code","Actor2Code","Actor2Name","Actor2CountryCode",
"Actor2KnownGroupCode","Actor2EthnicCode","Actor2Religion1Code","Actor2Religion2Code","Actor2Type1Code",
"Actor2Type2Code","Actor2Type3Code","IsRootEvent","EventCode","EventBaseCode","EventRootCode",
"QuadClass","GoldsteinScale","NumMentions","NumSources","NumArticles","AvgTone","Actor1Geo_Type",
"Actor1Geo_FullName","Actor1Geo_CountryCode","Actor1Geo_ADM1Code","Actor1Geo_ADM2Code","Actor1Geo_Lat","Actor1Geo_Long",
"Actor1Geo_FeatureID","Actor2Geo_Type","Actor2Geo_FullName","Actor2Geo_CountryCode","Actor2Geo_ADM1Code","Actor2Geo_ADM2Code",
"Actor2Geo_Lat","Actor2Geo_Long","Actor2Geo_FeatureID","ActionGeo_Type","ActionGeo_FullName",
"ActionGeo_CountryCode","ActionGeo_ADM1Code","ActionGeo_ADM2Code","ActionGeo_Lat","ActionGeo_Long","ActionGeo_FeatureID",
"DATEADDED","SOURCEURL"]


class GdeltConnector(Connector):
    name = "gdelt"

    def fetch(self, limit=2000, event_roots=None, **kwargs):
        # get latest events file
        r = request_with_retry("GET", "http://data.gdeltproject.org/gdeltv2/lastupdate.txt", timeout=60)
        lines = r.text.strip().splitlines()
        url = None
        for ln in lines:
            parts = ln.split()
            if len(parts) >= 3 and parts[2].endswith("export.CSV.zip"):
                url = parts[2]
                break
        if not url:
            raise RuntimeError("GDELT lastupdate parse failed")
        zr = request_with_retry("GET", url, timeout=300)
        zf = zipfile.ZipFile(io.BytesIO(zr.content))
        name = zf.namelist()[0]
        with zf.open(name) as f:
            reader = csv.reader(io.TextIOWrapper(f, encoding="utf-8", errors="replace"), delimiter="\t")
            rows = []
            roots = event_roots or ["13", "14", "17", "18", "19", "20"]
            for row in reader:
                if len(row) < 61:
                    continue
                rec = dict(zip(COLS, row))
                root = rec.get("EventRootCode")
                if root not in roots:
                    continue
                rows.append(rec)
                if len(rows) >= limit:
                    break
        return rows

    def normalize(self, raw):
        r = raw
        root = r.get("EventRootCode") or ""
        base = r.get("EventBaseCode") or root
        incident_type = CAMEO_ROOT.get(root, "event") + f" ({r.get('EventCode')})"
        sql = r.get("SQLDATE") or ""
        if len(sql) == 8:
            dt = f"{sql[0:4]}-{sql[4:6]}-{sql[6:8]}"
        else:
            dt = sql
        lat = r.get("ActionGeo_Lat")
        lon = r.get("ActionGeo_Long")
        try:
            lat = float(lat) if lat not in (None, "", "0") else None
        except Exception:
            lat = None
        try:
            lon = float(lon) if lon not in (None, "", "0") else None
        except Exception:
            lon = None
        # Events with no usable map location cannot be pinned; skip them.
        if lat is None or lon is None:
            return None
        if abs(lat) > 90 or abs(lon) > 180 or (lat == 0 and lon == 0):
            return None
        try:
            gold = float(r.get("GoldsteinScale") or 0)
        except Exception:
            gold = 0
        # severity: goldstein negative magnitude
        if gold <= -5:
            sev = "S4"
        elif gold <= -2:
            sev = "S3"
        elif gold < 0:
            sev = "S2"
        else:
            sev = "S1"
        area = r.get("ActionGeo_FullName") or r.get("Actor1Geo_FullName")
        tags = []
        if root in ("14",):
            tags.append("civil_unrest")
        if root in ("18", "19", "20"):
            tags.append("interpersonal")
        inc = make_incident(
            source="gdelt",
            source_id=r.get("GLOBALEVENTID"),
            event_type="protest" if root == "14" else ("riot" if root in ("19",) else "crime"),
            datetime=dt,
            lat=lat, lon=lon,
            area=area,
            country=r.get("ActionGeo_CountryCode"),
            admin1=r.get("ActionGeo_ADM1Code"),
            admin2=r.get("ActionGeo_ADM2Code"),
            region=r.get("ActionGeo_CountryCode"),
            incident_type=incident_type,
            severity=sev,
            raw=r,
            text=r.get("SOURCEURL") or "",
        )
        inc["context_tags"] = sorted(set((inc.get("context_tags") or []) + tags))
        return inc
