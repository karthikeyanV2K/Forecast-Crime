"""Generic statistics ingestion (aggregate counts/rates from any URL)."""
import os, sys, requests
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import db
from ingest.url_connector import UrlConnector


class StatisticsConnector(UrlConnector):
    name = "statistics"

    def run(self, url, source=None, region_col=None, period_col=None, metric_col=None,
            value_col=None, country_col=None, admin1_col=None, limit=5000, **kwargs):
        src = source or "statistics"
        job_id = db.add_job(f"ingest:{self.name}", details={"url": url})
        try:
            rows = self.fetch(url, limit=limit, **kwargs)
            n = 0
            for r in rows:
                if not isinstance(r, dict):
                    continue
                region = r.get(region_col) if region_col else (r.get("region") or r.get("area") or r.get("location"))
                period = r.get(period_col) if period_col else (r.get("period") or r.get("year") or r.get("date"))
                metric = r.get(metric_col) if metric_col else (r.get("metric") or r.get("indicator") or r.get("offense") or r.get("crime_type"))
                value = None
                if value_col and value_col in r:
                    try:
                        value = float(r[value_col])
                    except Exception:
                        value = None
                else:
                    for k, v in r.items():
                        try:
                            value = float(v)
                            if metric is None:
                                metric = k
                            break
                        except Exception:
                            continue
                country = r.get(country_col) if country_col else r.get("country")
                admin1 = r.get(admin1_col) if admin1_col else (r.get("state") or r.get("province"))
                db.insert_statistic(src, region=region, country=country, admin1=admin1,
                                    period=str(period) if period is not None else None,
                                    metric=str(metric) if metric is not None else None,
                                    value=value, raw=r)
                n += 1
            db.finish_job(job_id, "done", {"inserted": n})
            db.upsert_source(src, self.name, {"url": url}, "ok")
            return {"inserted": n, "job_id": job_id}
        except Exception as e:
            db.finish_job(job_id, "error", {"error": str(e)})
            raise
