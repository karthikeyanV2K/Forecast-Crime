"""Eurostat crime statistics connector (aggregate)."""
import os, sys, requests, csv, io
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import db
from ingest.base import Connector, request_with_retry


class EurostatConnector(Connector):
    name = "eurostat"

    def fetch(self, dataset="crim_off_cat", format="TSV", **kwargs):
        if not dataset:
            raise ValueError("Eurostat requires dataset")
        url = f"https://ec.europa.eu/eurostat/api/dissemination/sdmx/2.1/data/{dataset}"
        params = {"format": format}
        params.update(kwargs)
        r = request_with_retry("GET", url, params=params, timeout=180)
        return r.text

    def run(self, dataset="crim_off_cat", limit=5000, **kwargs):
        src = f"eurostat:{dataset}"
        job_id = db.add_job(f"ingest:{self.name}", details={"dataset": dataset})
        try:
            text = self.fetch(dataset=dataset, **kwargs)
            lines = text.splitlines()
            if not lines:
                raise RuntimeError("empty eurostat response")
            header = lines[0].split("\t")
            dim_names = [d.strip() for d in header[0].split(",")]
            periods = [h.strip() for h in header[1:]]
            n = 0
            for line in lines[1:]:
                if not line.strip():
                    continue
                cells = line.split("\t")
                if len(cells) < 2:
                    continue
                dims = [d.strip() for d in cells[0].split(",")]
                rec = dict(zip(dim_names, dims))
                for j, val in enumerate(cells[1:]):
                    if j >= len(periods):
                        break
                    val = val.strip()
                    if val in ("", ":", "NA", None):
                        continue
                    try:
                        fval = float(val)
                    except Exception:
                        continue
                    db.insert_statistic(src, region=rec.get("geo"), country=rec.get("geo"), period=periods[j], metric=rec.get("iccs"), value=fval, unit=rec.get("unit"), raw=rec)
                    n += 1
                    if n >= limit:
                        break
                if n >= limit:
                    break
            db.finish_job(job_id, "done", {"inserted": n})
            db.upsert_source(src, self.name, {"dataset": dataset}, "ok")
            return {"inserted": n, "job_id": job_id}
        except Exception as e:
            db.finish_job(job_id, "error", {"error": str(e)})
            try:
                db.upsert_source(src, self.name, {"dataset": dataset}, f"error: {e}")
            except Exception:
                pass
            raise
