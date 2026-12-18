"""GDELT historical archive connector (1979-present, all countries).

Archive layout at https://data.gdeltproject.org/events/:
  - 1979.zip ... 2005.zip        yearly files (57 columns, no SOURCEURL)
  - 200601.zip ... 201212.zip    monthly files
  - 20130401.export.CSV.zip ...  daily files (58 cols until 2015-02-17, 61 cols after)
"""
import io, os, sys, csv, zipfile, random, uuid
from datetime import datetime
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import db
from ingest.base import Connector, request_with_retry

BASE = "https://data.gdeltproject.org/events/"
ROOTS = {"13", "14", "17", "18", "19", "20"}

# root -> (label, event_type, iccs, cause, severity, motive, tags)
ROOT_INFO = {
    "13": ("Threaten", "crime", "C02", "social", "S2", "interpersonal_conflict", []),
    "14": ("Protest", "protest", "C08", "political", "S1", "political_agenda", ["civil_unrest", "political_agenda"]),
    "17": ("Coerce", "crime", "C02", "social", "S2", "interpersonal_conflict", []),
    "18": ("Assault", "crime", "C02", "social", "S3", "interpersonal_conflict", ["interpersonal"]),
    "19": ("Fight", "riot", "C02", "social", "S3", "interpersonal_conflict", ["interpersonal"]),
    "20": ("Mass violence", "crime", "C09", "political", "S4", "political_agenda", ["terrorism", "political_agenda"]),
}

SEASONS_N = {12: "winter", 1: "winter", 2: "winter", 3: "spring", 4: "spring", 5: "spring",
             6: "summer", 7: "summer", 8: "summer", 9: "autumn", 10: "autumn", 11: "autumn"}
SEASONS_S = {"winter": "summer", "summer": "winter", "spring": "autumn", "autumn": "spring"}


def _float(v):
    try:
        f = float(v)
        return f
    except Exception:
        return None


def row_to_incident(row, now_iso=None):
    """Fast normalizer for a raw GDELT row list. Returns None when unusable."""
    L = len(row)
    if L < 57:
        return None
    root = row[28]
    if root not in ROOTS:
        return None
    sql = row[1].strip() if len(row) > 1 else ""
    if len(sql) != 8 or not sql.isdigit():
        return None
    try:
        dt = datetime(int(sql[0:4]), int(sql[4:6]), int(sql[6:8]))
    except Exception:
        return None
    year = dt.year
    if year < 1979 or year > 2035:
        return None

    if L >= 61:
        lat_s, lon_s, full, ctry, adm1, adm2 = row[56], row[57], row[52], row[53], row[54], row[55]
    else:
        lat_s, lon_s, full, ctry, adm1, adm2 = row[53], row[54], row[50], row[51], row[52], ""
        adm2 = ""

    lat = _float(lat_s)
    lon = _float(lon_s)
    if lat is None or lon is None:
        return None
    if lat < -90 or lat > 90 or lon < -180 or lon > 180 or (lat == 0 and lon == 0):
        return None
    full = (full or "").strip()
    if not full:
        return None

    label, etype, iccs, cause, base_sev, motive, tags = ROOT_INFO[root]
    code = (row[26] or root).strip()
    gold = _float(row[30]) or 0.0
    # severity adjusted by Goldstein scale
    sev_rank = {"S1": 1, "S2": 2, "S3": 3, "S4": 4}.get(base_sev, 1)
    if gold <= -8:
        sev_rank = max(sev_rank, 4)
    elif gold <= -4:
        sev_rank = max(sev_rank, 3)
    severity = f"S{sev_rank}"
    incident_type = f"{label} ({code})" if code and code != root else label

    parts = [p.strip() for p in full.split(",") if p.strip()]
    country_name = parts[-1] if len(parts) >= 2 else (ctry or "")
    admin1_name = parts[-2] if len(parts) >= 3 else (adm1 or "")
    admin2_name = adm2 or (parts[-3] if len(parts) >= 4 else "")

    dow = dt.weekday()
    month = dt.month
    season = SEASONS_N.get(month)
    if lat < 0:
        season = SEASONS_S.get(season, season)
    area = full[:160]
    return {
        "id": str(uuid.uuid4()),
        "source": "gdelt",
        "source_id": (row[0] or "").strip() or None,
        "event_type": etype,
        "datetime": dt.strftime("%Y-%m-%d 00:00:00"),
        "datetime_precision": "date_only",
        "tz_offset": None,
        "lat": lat,
        "lon": lon,
        "area": area,
        "country": country_name[:80],
        "admin1": admin1_name[:80] or None,
        "admin2": admin2_name[:80] or None,
        "region": (ctry or "")[:8] or None,
        "incident_type": incident_type,
        "crime_category": iccs,
        "iccs_codes": '["%s"]' % iccs,
        "cause_primary": cause,
        "cause_secondary": "[]",
        "cause_evidence": "GDELT CAMEO event root code (algorithmic, not verified)",
        "cause_confidence": 0.35,
        "context_tags": "[" + ",".join('"%s"' % t for t in tags) + "]",
        "motive": motive,
        "time_hour": None,
        "day_of_week": dow,
        "is_weekend": 1 if dow >= 5 else 0,
        "month": month,
        "season": season,
        "is_holiday": 0,
        "duration_minutes": None,
        "datetime_end": None,
        "occurrence_dates": None,
        "severity": severity,
        "severity_score": int(severity[1]),
        "deaths": 0,
        "injured": 0,
        "victims_count": None,
        "property_loss": None,
        "attempted": 0,
        "rarity_tier": None,
        "rarity_baseline": None,
        "verified": 0,
        "raw": '{"root":"%s","goldstein":%s}' % (root, round(gold, 1)),
        "ingested_at": now_iso,
    }


def fetch_archive_rows(url, limit=3000, seed=42, timeout=300):
    """Download one archive, uniformly sample matching rows across the whole file.

    Returns (rows, stats) where rows is a list of raw GDELT row lists.
    Returns ([], {"missing": True}) when the archive does not exist.
    """
    import requests
    try:
        r = requests.get(url, timeout=timeout, stream=True)
    except Exception:
        return [], {"error": "network", "url": url}
    if r.status_code == 404:
        r.close()
        return [], {"missing": True, "url": url}
    if r.status_code != 200:
        r.close()
        return [], {"error": f"http {r.status_code}", "url": url}
    content = r.content
    r.close()
    rng = random.Random(seed)
    reservoir = []
    matched = 0
    total = 0
    try:
        zf = zipfile.ZipFile(io.BytesIO(content))
    except Exception:
        return [], {"error": "bad zip", "url": url}
    for name in zf.namelist():
        if not name.lower().endswith(".csv"):
            continue
        with zf.open(name) as f:
            reader = csv.reader(io.TextIOWrapper(f, encoding="utf-8", errors="replace"), delimiter="\t")
            for row in reader:
                total += 1
                if len(row) < 57:
                    continue
                if row[28] not in ROOTS:
                    continue
                matched += 1
                if len(reservoir) < limit:
                    reservoir.append(row)
                else:
                    j = rng.randrange(matched)
                    if j < limit:
                        reservoir[j] = row
    return reservoir, {"total_rows": total, "matched_rows": matched, "selected": len(reservoir)}


class GdeltHistoryConnector(Connector):
    name = "gdelt_history"

    def fetch(self, archive=None, archives=None, limit=2000, seed=42, **kwargs):
        """Return sampled raw rows from one or more archive file names."""
        names = []
        if archive:
            names.append(archive)
        if archives:
            names.extend(archives)
        out = []
        for nm in names:
            rows, stats = fetch_archive_rows(BASE + nm, limit=limit, seed=seed)
            out.extend(rows)
        return out

    def normalize(self, raw):
        if isinstance(raw, dict):
            return None
        return row_to_incident(raw, now_iso=db.now_iso())

    def run(self, archive=None, archives=None, limit=2000, seed=42, **kwargs):
        job_id = db.add_job(f"ingest:{self.name}", details={"archive": archive, "archives": archives})
        try:
            raws = self.fetch(archive=archive, archives=archives, limit=limit, seed=seed)
            now_iso = db.now_iso()
            incs = []
            for r in raws:
                inc = row_to_incident(r, now_iso=now_iso)
                if inc:
                    incs.append(inc)
            n = db.insert_incidents_bulk(incs)
            try:
                import rarity
                rarity.apply_rarity_to_db("area")
            except Exception:
                pass
            db.finish_job(job_id, "done", {"inserted": n})
            db.upsert_source(self.name, self.name, {"archive": archive}, "ok")
            return {"inserted": n, "job_id": job_id}
        except Exception as e:
            db.finish_job(job_id, "error", {"error": str(e)})
            db.upsert_source(self.name, self.name, {"archive": archive}, f"error: {e}")
            raise
