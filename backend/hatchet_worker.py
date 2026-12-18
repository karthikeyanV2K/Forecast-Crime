"""Hatchet worker for the crime engine background ingestion job.

Usage:
  HATCHET_CLIENT_TOKEN=... .venv/bin/python backend/hatchet_worker.py
"""
import os, sys
sys.path.insert(0, os.path.dirname(__file__))

from hatchet_tasks import hatchet, ingest_free_sources


def build_worker(workflows=None):
    return hatchet.worker(
        "crime-engine-worker",
        workflows=workflows or [ingest_free_sources],
    )


if __name__ == "__main__":
    if not os.environ.get("HATCHET_CLIENT_TOKEN"):
        raise SystemExit("HATCHET_CLIENT_TOKEN is not set")
    worker = build_worker()
    worker.start()
