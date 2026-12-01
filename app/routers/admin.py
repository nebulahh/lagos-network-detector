"""Operator status, recent reports, and authenticated job triggers."""
from __future__ import annotations

import secrets
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database import get_db
from app.models import Report, SignalObservation
from app.schemas import AdminStatusResponse, JobTriggerResponse, RecentReportOut, RecentSignalObservationOut
from app.services.status import build_status
from app.timeutil import ensure_utc

router = APIRouter(tags=["admin"])


def require_admin(x_admin_key: str | None = Header(default=None, alias="X-Admin-Key")) -> None:
    settings = get_settings()
    if not settings.admin_key_required:
        return
    if not x_admin_key or not secrets.compare_digest(x_admin_key, settings.admin_api_key):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Admin key required. Set X-Admin-Key.",
        )


@router.get("/admin/status", response_model=AdminStatusResponse, dependencies=[Depends(require_admin)])
async def admin_status(db: AsyncSession = Depends(get_db)) -> AdminStatusResponse:
    return AdminStatusResponse(**await build_status(db))


@router.get(
    "/admin/recent-reports",
    response_model=list[RecentReportOut],
    dependencies=[Depends(require_admin)],
)
async def recent_reports(
    limit: int = Query(default=25, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
) -> list[RecentReportOut]:
    result = await db.execute(select(Report).order_by(Report.created_at.desc()).limit(limit))
    rows = result.scalars().all()
    return [
        RecentReportOut(
            id=row.id,
            carrier=row.carrier,
            issue_type=row.issue_type,
            area_name=row.area_name,
            source_channel=row.source_channel,
            occurred_at=ensure_utc(row.occurred_at),  # type: ignore[arg-type]
            is_retrospective=row.is_retrospective,
            is_seed=row.is_seed,
            signal_dbm=row.signal_dbm,
            signal_level=row.signal_level,
            radio_technology=row.radio_technology,
        )
        for row in rows
    ]


@router.get(
    "/admin/recent-signal-observations",
    response_model=list[RecentSignalObservationOut],
    dependencies=[Depends(require_admin)],
)
async def recent_signal_observations(
    limit: int = Query(default=25, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
) -> list[RecentSignalObservationOut]:
    result = await db.execute(
        select(SignalObservation).order_by(SignalObservation.created_at.desc()).limit(limit)
    )
    return [
        RecentSignalObservationOut(
            id=row.id,
            carrier=row.carrier,
            area_name=row.area_name,
            signal_dbm=row.signal_dbm,
            signal_level=row.signal_level,
            radio_technology=row.radio_technology,
            internet_transport=row.internet_transport,
            internet_validated=row.internet_validated,
            observed_at=ensure_utc(row.observed_at),  # type: ignore[arg-type]
            created_at=ensure_utc(row.created_at),  # type: ignore[arg-type]
        )
        for row in result.scalars().all()
    ]


@router.post(
    "/admin/jobs/{job}/run",
    response_model=JobTriggerResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_admin)],
)
async def run_job(
    job: Literal["scoring", "ncc", "towers", "retention"],
    background: BackgroundTasks,
    wait: bool = Query(default=False),
    db: AsyncSession = Depends(get_db),
) -> JobTriggerResponse:
    """Trigger a job. Idempotent by design; returns immediately by default."""
    from app.jobs.runner import execute_job

    mapping = {"ncc": "ncc_ingest", "towers": "tower_ingest"}
    internal = mapping.get(job, job)
    if wait:
        result = await execute_job(internal)
        return JobTriggerResponse(
            job=internal,
            status=result.get("status", "unknown"),
            message=str(result.get("message", "Job finished.")),
        )
    background.add_task(execute_job, internal)
    return JobTriggerResponse(
        job=internal,
        status="started",
        message="Job started in the background. Refresh sync status in a few seconds.",
    )
