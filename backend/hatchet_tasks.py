"""Hatchet tasks for the crime engine background jobs."""
import os, sys
sys.path.insert(0, os.path.dirname(__file__))

from pydantic import BaseModel
from hatchet_sdk import Context, Hatchet

import scheduler

hatchet = Hatchet()


class IngestInput(BaseModel):
    sources: list[str] = []


class SourceResult(BaseModel):
    source: str
    status: str
    error: str = ""


class IngestOutput(BaseModel):
    results: list[SourceResult] = []


@hatchet.task(name="ingest-free-sources", input_validator=IngestInput)
def ingest_free_sources(input: IngestInput, ctx: Context) -> IngestOutput:
    selected = input.sources or None
    return IngestOutput(
        results=[SourceResult(**r) for r in scheduler.run_sources(selected)]
    )
