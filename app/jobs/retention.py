"""Data-retention job."""
from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import GeocodeCache, Report, SignalObservation, SyncLog
from app.timeutil import utcnow

logger = logging.getLogger(__name__)


async def run_retention_job(session: AsyncSession) -> dict[str, Any]:
    started_at = utcnow()
    log = SyncLog(job_name="retention", started_at=started_at, status="running")
    session.add(log)
    await session.commit()

    try:
        settings = get_settings()
        now = utcnow()
        report_cutoff = now - timedelta(days=settings.report_retention_days)
        sync_cutoff = now - timedelta(days=90)
        cache_cutoff = now - timedelta(days=180)

        reports = await session.execute(delete(Report).where(Report.occurred_at < report_cutoff))
        signal_observations = await session.execute(
            delete(SignalObservation).where(SignalObservation.created_at < report_cutoff)
        )
        syncs = await session.execute(delete(SyncLog).where(SyncLog.started_at < sync_cutoff))
        caches = await session.execute(delete(GeocodeCache).where(GeocodeCache.fetched_at < cache_cutoff))
        deleted = (
            int(reports.rowcount or 0)
            + int(signal_observations.rowcount or 0)
            + int(syncs.rowcount or 0)
            + int(caches.rowcount or 0)
        )

        log.status = "success"
        log.records_processed = deleted
        log.finished_at = utcnow()
        await session.commit()
        logger.info("retention complete deleted=%d", deleted)
        return {"status": "success", "message": f"Retention removed {deleted} old rows.", "records": deleted}
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        log = await session.scalar(select(SyncLog).where(SyncLog.id == log.id))
        if log is None:
            log = SyncLog(job_name="retention", started_at=started_at, status="running")
            session.add(log)
        log.status = "error"
        log.finished_at = utcnow()
        log.error_message = str(exc)[:1000]
        await session.commit()
        logger.error("retention failed: %s", exc)
        return {"status": "error", "message": "Retention failed; data was kept."}
