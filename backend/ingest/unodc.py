"""UNODC data portal connector (aggregate statistics)."""
import os, sys, requests
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import db
from ingest.base import Connector, request_with_retry


def numeric_value(record):
    """Return the numeric value of a UNODC record, or None if it is missing or suppressed."""
    for k in ("value", "Value", "count"):
        if k in record:
            v = record[k]
            if v is None or v == "":
                continue
            try:
                return float(v)
            except Exception:
                continue
    vs = record.get("value_str")
    if isinstance(vs, str):
        try:
            return float(vs.strip().replace(",", ""))
        except Exception:
            return None
    return None


class UnodcConnector(Connector):
    name = "unodc"

    BASE = "https://data.unodc.org/api/dataset/v1"

    def list_reports(self):
        r = request_with_retry("GET", f"{self.BASE}/reports", timeout=60)
        data = r.json()
        return data.get("data", []) if isinstance(data, dict) else []

    def fetch(self, report="hom-victim", limit=10000, offset=0, **kwargs):
        if not report:
            raise ValueError("UNODC requires report id")
        url = f"{self.BASE}/reports/{report}/data"
        params = {"limit": min(limit, 10000), "offset": offset}
        params.update(kwargs)
        r = request_with_retry("GET", url, params=params, timeout=120)
        data = r.json()
        if isinstance(data, dict):
            for key in ("data", "results", "records"):
                if key in data and isinstance(data[key], list):
                    return data[key], data
            return [data], data
        if isinstance(data, list):
            return data, {"data": data}
        return [], {}

    def run(self, report="hom-victim", limit=10000, pages=1, **kwargs):
        src = f"unodc:{report}"
        job_id = db.add_job(f"ingest:{self.name}", details={"report": report})
        try:
            n = 0
            offset = 0
            page_size = min(limit, 10000)
            for _ in range(pages):
                batch, meta = self.fetch(report=report, limit=page_size, offset=offset, **kwargs)
                if not batch:
                    break
                for r in batch:
                    if not isinstance(r, dict):
                        continue
                    period = r.get("year") or r.get("Year") or r.get("period")
                    metric = r.get("indicator") or r.get("Indicator") or r.get("offense") or report
                    value = numeric_value(r)
                    if value is None:
                        continue
                    country = r.get("country") or r.get("Country")
                    region = r.get("region") or r.get("Region")
                    db.insert_statistic(src, region=region, country=country,
                                        period=str(period) if period is not None else None,
                                        metric=str(metric) if metric is not None else None,
                                        value=value, raw=r)
                    n += 1
                    if n >= limit:
                        break
                offset += len(batch)
                if n >= limit:
                    break
                total = None
                if isinstance(meta, dict) and isinstance(meta.get("meta"), dict):
                    total = meta["meta"].get("total")
                if total is not None and offset >= total:
                    break
            db.finish_job(job_id, "done", {"inserted": n})
            db.upsert_source(src, self.name, {"report": report}, "ok")
            return {"inserted": n, "job_id": job_id}
        except Exception as e:
            db.finish_job(job_id, "error", {"error": str(e)})
            raise
