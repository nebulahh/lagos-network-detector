"""APScheduler setup.

The scheduler is convenient, not magical: it dies with the process. Production
deployments should use an always-on container or disable this scheduler and
call the authenticated admin job endpoints from an external cron.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from app.config import Settings
from app.jobs.runner import execute_job

logger = logging.getLogger(__name__)
_scheduler: AsyncIOScheduler | None = None


def _run(name: str):  # type: ignore[no-untyped-def]
    async def _wrapper() -> None:
        try:
            await execute_job(name)
        except Exception:  # noqa: BLE001
            logger.exception("Scheduled job raised: %s", name)

    return _wrapper


def start_scheduler(settings: Settings) -> AsyncIOScheduler | None:
    global _scheduler
    if not settings.scheduler_enabled:
        logger.info("Scheduler disabled by configuration")
        return None
    if _scheduler is not None and _scheduler.running:
        return _scheduler

    tz = ZoneInfo(settings.timezone)
    scheduler = AsyncIOScheduler(timezone=tz)
    scheduler.add_job(
        _run("scoring"),
        IntervalTrigger(minutes=settings.scoring_interval_minutes, timezone=tz),
        id="scoring",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=300,
    )
    scheduler.add_job(
        _run("ncc_ingest"),
        IntervalTrigger(minutes=settings.ncc_interval_minutes, timezone=tz),
        id="ncc_ingest",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=300,
    )
    scheduler.add_job(
        _run("tower_ingest"),
        CronTrigger(
            day_of_week=settings.tower_ingest_day_of_week,
            hour=settings.tower_ingest_hour,
            minute=settings.tower_ingest_minute,
            timezone=tz,
        ),
        id="tower_ingest",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    scheduler.add_job(
        _run("retention"),
        CronTrigger(
            hour=settings.retention_hour,
            minute=settings.retention_minute,
            timezone=tz,
        ),
        id="retention",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    scheduler.start()
    _scheduler = scheduler
    logger.info("Scheduler started timezone=%s", settings.timezone)
    return scheduler


def shutdown_scheduler() -> None:
    global _scheduler
    if _scheduler is not None and _scheduler.running:
        _scheduler.shutdown(wait=False)
        logger.info("Scheduler stopped")
    _scheduler = None


def scheduler_stats() -> list[dict[str, str | None]]:
    if _scheduler is None:
        return []
    return [
        {
            "id": job.id,
            "next_run": job.next_run_time.isoformat() if job.next_run_time else None,
        }
        for job in _scheduler.get_jobs()
    ]
