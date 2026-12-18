"""Run historical backfill from the command line.

Usage:
  .venv/bin/python scripts/run_backfill.py --kinds gdelt --opts '{"rows_per_unit": 5500}'
  .venv/bin/python scripts/run_backfill.py --kinds stats,uk_police
"""
import os, sys, json, argparse

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backend"))
import backfill


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--kinds", default="all", help="comma list: gdelt,uk_police,stats or all")
    ap.add_argument("--opts", default="{}", help="JSON object with backfill options")
    args = ap.parse_args()
    opts = json.loads(args.opts or "{}")
    kinds = [k.strip() for k in args.kinds.split(",") if k.strip()]
    for kind in kinds:
        print(f"=== backfill start: {kind} {opts}", flush=True)
        backfill._run_kind(kind, opts)
        print(f"=== backfill end: {kind}", flush=True)


if __name__ == "__main__":
    main()
