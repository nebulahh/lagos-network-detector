"""Job dispatch with a simple overlap guard."""
from __future__ import annotations

import logging
from typing import Any

from app.database import get_session_factory

logger = logging.getLogger(__name__)

_running: set[str] = set()


async def execute_job(job_name: str) -> dict[str, Any]:
    """Run one job in its own session. Never raises to the caller."""
    aliases = {
        "ncc": "ncc_ingest",
        "towers": "tower_ingest",
        "score": "scoring",
    }
    name = aliases.get(job_name, job_name)
    if name in _running:
        return {"status": "busy", "message": f"{name} is already running."}

    _running.add(name)
    try:
        factory = get_session_factory()
        async with factory() as session:
            if name == "scoring":
                from app.jobs.scoring_job import run_scoring_job

                return await run_scoring_job(session)
            if name == "ncc_ingest":
                from app.jobs.ncc import run_ncc_job

                return await run_ncc_job(session)
            if name == "tower_ingest":
                from app.jobs.towers import run_tower_job

                return await run_tower_job(session)
            if name == "retention":
                from app.jobs.retention import run_retention_job

                return await run_retention_job(session)
            return {"status": "error", "message": f"Unknown job: {name}"}
    except Exception as exc:  # noqa: BLE001
        logger.exception("Unhandled job failure: %s", name)
        return {"status": "error", "message": f"Job failed: {exc}"}
    finally:
        _running.discard(name)
