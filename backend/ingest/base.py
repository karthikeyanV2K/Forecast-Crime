"""Base connector utilities."""
import os, time, json, requests


def env_value(*names):
    for n in names:
        v = os.getenv(n)
        if v:
            return v
    return None


def request_with_retry(method, url, **kwargs):
    retries = kwargs.pop("retries", 3)
    backoff = kwargs.pop("backoff", 1.5)
    last = None
    for attempt in range(retries + 1):
        try:
            r = requests.request(method, url, **kwargs)
            r.raise_for_status()
            return r
        except Exception as e:
            last = e
            if attempt < retries:
                time.sleep(backoff * (attempt + 1))
            else:
                raise
    raise last


def make_incident(**kw):
    import uuid
    inc = dict(kw)
    if not inc.get("id"):
        inc["id"] = str(uuid.uuid4())
    if not inc.get("ingested_at"):
        from datetime import datetime, timezone
        inc["ingested_at"] = datetime.now(timezone.utc).isoformat()
    return inc


class Connector:
    name = "base"

    def fetch(self, **kwargs):
        raise NotImplementedError

    def normalize(self, raw):
        raise NotImplementedError

    def run(self, **kwargs):
        import db
        job_id = db.add_job(f"ingest:{self.name}", details=kwargs)
        try:
            raws = self.fetch(**kwargs)
            incs = [self.normalize(r) for r in raws]
            incs = [x for x in incs if x]
            n = db.insert_incidents_bulk(incs) if incs else 0
            db.finish_job(job_id, "done", {"inserted": n, "fetched": len(raws)})
            return {"inserted": n, "fetched": len(raws), "job_id": job_id}
        except Exception as e:
            db.finish_job(job_id, "error", {"error": str(e)})
            raise
