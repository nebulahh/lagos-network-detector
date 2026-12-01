"""Run one ingestion/scoring/retention job from the command line.

Useful for local checks and for hosts that prefer a one-shot process over an
HTTP trigger. If the web process is running with the in-process scheduler, prefer
the authenticated HTTP trigger to avoid two schedulers running concurrently.
"""
from __future__ import annotations

import argparse
import asyncio
import json

from app.database import init_db, reset_engine
from app.jobs.runner import execute_job


async def _main(job: str) -> int:
    await init_db()
    try:
        result = await execute_job(job)
        print(json.dumps(result, indent=2, default=str))
        return 0 if result.get("status") in {"success", "skipped", "partial", "busy"} else 1
    finally:
        await reset_engine()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run a NetWatch Lagos job once.")
    parser.add_argument(
        "job",
        choices=["scoring", "ncc", "towers", "retention"],
        help="Job to run",
    )
    args = parser.parse_args()
    raise SystemExit(asyncio.run(_main(args.job)))
