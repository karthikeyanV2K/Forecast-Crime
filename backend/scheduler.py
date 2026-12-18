"""Free-source ingestion runner for use by cron or POST /api/ingest/schedule."""
import os, sys
sys.path.insert(0, os.path.dirname(__file__))
import db
from ingest import registry

FREE_SOURCES = [
    ("gdelt", {"limit": 200}),
    ("gdacs", {"limit": 50}),
    ("unodc", {"report": "hom-victim", "limit": 50,
               "unitofmeasurement": "Rate per 100,000 population",
               "year_start": 2022, "year_end": 2022}),
    ("eurostat", {"limit": 50}),
    ("uk_police", {"lat": 51.5, "lon": -0.1, "limit": 100}),
]


def run_sources(sources=None):
    wanted = set(sources) if sources else None
    results = []
    for name, kwargs in FREE_SOURCES:
        if wanted is not None and name not in wanted:
            continue
        try:
            c = registry.get(name)
            c.run(**dict(kwargs))
            results.append({"source": name, "status": "ok"})
        except Exception as e:
            try:
                db.upsert_source(name, name, kwargs, f"error: {e}")
            except Exception:
                pass
            results.append({"source": name, "status": "error", "error": str(e)})
    return results


def _run_once():
    run_sources()


if __name__ == "__main__":
    _run_once()
    print("scheduled ingestion done")