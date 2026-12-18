"""Smoke test: run a Hatchet Cloud task through the crime engine worker.

Reads HATCHET_CLIENT_TOKEN from the environment. Uses synthetic input only.

Usage:
  .venv/bin/python freebuff-hatchet-smoke.py
"""
import os, sys, threading, time
from datetime import timedelta

if not os.environ.get("HATCHET_CLIENT_TOKEN"):
    print("BLOCKED: HATCHET_CLIENT_TOKEN is not set")
    raise SystemExit(2)

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, "backend"))

from pydantic import BaseModel
from hatchet_sdk import Context

from hatchet_tasks import hatchet, ingest_free_sources
from hatchet_worker import build_worker


class SmokeInput(BaseModel):
    message: str
    count: int


class SmokeOutput(BaseModel):
    echo: str
    doubled: int


@hatchet.task(name="freebuff-hatchet-smoke", input_validator=SmokeInput)
def smoke_task(input: SmokeInput, ctx: Context) -> SmokeOutput:
    return SmokeOutput(echo=input.message.strip().lower(), doubled=input.count * 2)


def main() -> int:
    worker = build_worker([ingest_free_sources, smoke_task])
    thread = threading.Thread(target=worker.start, daemon=True)
    thread.start()
    time.sleep(3)

    inp = SmokeInput(message="  Crime Engine Synthetic Input  ", count=21)
    expected = SmokeOutput(echo="crime engine synthetic input", doubled=42)

    ref = smoke_task.run(inp, wait_for_result=False)
    run_id = ref.workflow_run_id
    try:
        result = ref.result(timeout=timedelta(seconds=60))
    except Exception as e:
        status = hatchet.runs.get_status(run_id)
        print(f"Run ID: {run_id}")
        print(f"FAIL: run did not complete: {e} (status={status})")
        return 1

    status = hatchet.runs.get_status(run_id)
    print(f"Run ID: {run_id}")
    print(f"Result: {result.model_dump()}")

    if status != "COMPLETED":
        print(f"FAIL: expected status COMPLETED, got {status}")
        return 1
    if result != expected:
        print(f"FAIL: expected {expected.model_dump()}, got {result.model_dump()}")
        return 1

    print("PASS: Hatchet Cloud run COMPLETED with exact expected output")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
