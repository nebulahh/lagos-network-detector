"""Materialise per-cell scores from reports."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import AreaScore, Report, SyncLog
from app.services.data_mode import get_data_mode
from app.services.gazetteer import nearest_area
from app.services.incidents import find_active_incident
from app.services.scoring import score_reports
from app.services.towers import has_nearby_tower
from app.services.validation import grid_cell_centroid
from app.timeutil import ensure_utc, utcnow

logger = logging.getLogger(__name__)


async def _upsert_score(
    session: AsyncSession,
    *,
    grid_cell_id: str,
    carrier: str,
    area_name: str,
    score,
    has_tower: bool | None,
    incident_id: int | None,
    is_demo: bool,
    now: datetime,
) -> None:
    existing = await session.scalar(
        select(AreaScore).where(
            AreaScore.grid_cell_id == grid_cell_id,
            AreaScore.carrier == carrier,
        )
    )
    if existing is None:
        existing = AreaScore(grid_cell_id=grid_cell_id, carrier=carrier)
        session.add(existing)
    existing.area_name = area_name
    existing.score = score.score
    existing.risk_level = score.risk_level
    existing.classification = score.classification
    existing.confidence = score.confidence
    existing.report_count = score.report_count
    existing.latest_report_at = score.latest_report_at
    existing.distinct_weeks = score.distinct_weeks
    existing.has_nearby_tower = has_tower
    existing.active_incident_id = incident_id
    existing.is_demo = is_demo
    existing.last_scored_at = now


async def run_scoring_job(session: AsyncSession, now: datetime | None = None) -> dict[str, Any]:
    """Score every (cell, carrier) pair in the window. Safe to re-run."""
    started_at = utcnow()
    current = ensure_utc(now) or started_at
    log = SyncLog(job_name="scoring", started_at=started_at, status="running")
    session.add(log)
    await session.commit()

    try:
        settings = get_settings()
        cutoff = current - timedelta(days=settings.scoring_window_days)
        mode = await get_data_mode(session)

        pair_stmt = (
            select(Report.grid_cell_id, Report.carrier)
            .where(Report.occurred_at >= cutoff)
            .group_by(Report.grid_cell_id, Report.carrier)
        )
        if not mode.include_seed:
            pair_stmt = pair_stmt.where(Report.is_seed.is_(False))
        pairs = (await session.execute(pair_stmt)).all()

        updated = 0
        for index, (grid_cell_id, carrier) in enumerate(pairs, start=1):
            report_stmt = select(Report).where(
                Report.grid_cell_id == grid_cell_id,
                Report.carrier == carrier,
                Report.occurred_at >= cutoff,
            )
            if not mode.include_seed:
                report_stmt = report_stmt.where(Report.is_seed.is_(False))
            reports = list(
                (await session.execute(report_stmt.order_by(Report.occurred_at.desc())))
                .scalars()
                .all()
            )
            if not reports:
                continue

            centroid_lat, centroid_lon = grid_cell_centroid(
                grid_cell_id, settings.grid_cell_degrees
            )
            area_name = reports[0].area_name
            if not area_name:
                nearby = nearest_area(centroid_lat, centroid_lon, max_km=8.0)
                area_name = nearby[0].name if nearby else "Lagos"

            incident = await find_active_incident(
                session,
                carrier,
                area_name,
                include_seed=mode.include_seed,
            )
            has_tower = await has_nearby_tower(
                session, carrier, centroid_lat, centroid_lon, settings.check_radius_km
            )
            score = score_reports(
                reports,
                current,
                has_official_outage=incident is not None,
            )
            await _upsert_score(
                session,
                grid_cell_id=grid_cell_id,
                carrier=carrier,
                area_name=area_name,
                score=score,
                has_tower=has_tower,
                incident_id=incident.id if incident else None,
                is_demo=bool(reports[0].is_seed),
                now=current,
            )
            updated += 1
            if index % 100 == 0:
                await session.commit()

        await session.commit()
        log.status = "success"
        log.records_processed = updated
        log.finished_at = utcnow()
        await session.commit()
        logger.info("scoring complete pairs=%d", updated)
        return {"status": "success", "message": f"Scored {updated} area/carrier pairs.", "records": updated}
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        log = await session.scalar(select(SyncLog).where(SyncLog.id == log.id))
        if log is None:
            log = SyncLog(job_name="scoring", started_at=started_at, status="running")
            session.add(log)
        log.status = "error"
        log.finished_at = utcnow()
        log.error_message = str(exc)[:1000]
        await session.commit()
        logger.error("scoring failed: %s", exc)
        return {"status": "error", "message": "Scoring failed; previous scores remain."}
