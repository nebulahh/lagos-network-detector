"""Report submission endpoint."""
from __future__ import annotations

import logging
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database import get_db
from app.models import SignalObservation
from app.schemas import (
    ErrorResponse,
    RecentSignalObservationOut,
    ReportCreate,
    ReportResponse,
    SignalObservationCreate,
)
from app.services.geocoder import AreaNotFound, resolve_area_name
from app.services.reporting import (
    DuplicateReport,
    ReportRateLimited,
    create_report,
    reporter_hash,
)
from app.services.validation import make_grid_cell_id
from app.timeutil import ensure_utc, utcnow

logger = logging.getLogger(__name__)
router = APIRouter(tags=["reports"])


def client_ip(request: Request) -> str:
    """Best-effort client IP, trusting X-Forwarded-For only when configured."""
    settings = get_settings()
    if settings.trust_proxy_headers:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",", 1)[0].strip()
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


@router.post(
    "/reports",
    response_model=ReportResponse,
    status_code=status.HTTP_201_CREATED,
    responses={409: {"model": ErrorResponse}, 422: {"model": ErrorResponse}, 429: {"model": ErrorResponse}},
    summary="Submit a service report",
)
async def submit_report(
    payload: ReportCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> ReportResponse:
    user_agent = request.headers.get("user-agent", "")[:300]
    identifier = f"{client_ip(request)}|{user_agent}"

    try:
        report = await create_report(
            db,
            payload,
            source_channel="android" if request.headers.get("x-client-platform", "").lower() == "android" else "web",
            reporter_identifier=identifier,
        )
    except ReportRateLimited as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                "Too many reports from this device. Please wait before submitting again. "
                f"(Max {get_settings().rate_limit_reports_per_hour} per hour.)"
            ),
            headers={"Retry-After": str(exc.retry_after_seconds)},
        ) from exc
    except DuplicateReport as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A report from you for this carrier and area was already received this hour. Thank you!",
        ) from exc

    return ReportResponse(
        id=report.id,
        carrier=report.carrier,
        issue_type=report.issue_type,
        area_name=report.area_name,
        occurred_at=ensure_utc(report.occurred_at),  # type: ignore[arg-type]
        is_retrospective=report.is_retrospective,
        is_demo=report.is_seed,
    )


@router.post(
    "/signal-observations",
    response_model=RecentSignalObservationOut,
    status_code=status.HTTP_201_CREATED,
    responses={409: {"model": ErrorResponse}, 422: {"model": ErrorResponse}, 429: {"model": ErrorResponse}},
    summary="Submit an opted in Android signal reading",
)
async def submit_signal_observation(
    payload: SignalObservationCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> RecentSignalObservationOut:
    """Save an opt in device reading apart from user confirmed service reports."""
    current = utcnow()
    observed = ensure_utc(payload.observed_at) or current
    if observed > current + timedelta(minutes=5):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="The observation time cannot be in the future.")

    settings = get_settings()
    user_agent = request.headers.get("user-agent", "")[:300]
    digest = reporter_hash(f"{client_ip(request)}|{user_agent}", "android", current)
    cutoff = current - timedelta(hours=24)
    recent = await db.execute(
        select(SignalObservation.created_at)
        .where(SignalObservation.reporter_hash == digest, SignalObservation.created_at >= cutoff)
        .order_by(SignalObservation.created_at.asc())
    )
    timestamps = [ensure_utc(row[0]) for row in recent.all()]
    timestamps = [stamp for stamp in timestamps if stamp is not None]
    if len(timestamps) >= 24:
        retry_after = max(1, int((timestamps[0] + timedelta(hours=24) - current).total_seconds()))
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="The app has sent enough automatic readings for today.",
            headers={"Retry-After": str(retry_after)},
        )

    try:
        resolved = await resolve_area_name(db, payload.area_name)
    except AreaNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"message": f"Could not find '{exc.query}' in Lagos. Choose a nearby area."},
        ) from exc

    cell = make_grid_cell_id(resolved.lat, resolved.lon, settings.grid_cell_degrees)
    duplicate = await db.execute(
        select(SignalObservation.id)
        .where(
            SignalObservation.reporter_hash == digest,
            SignalObservation.carrier == payload.carrier,
            SignalObservation.grid_cell_id == cell,
            SignalObservation.observed_at >= observed - timedelta(minutes=15),
            SignalObservation.observed_at <= observed + timedelta(minutes=15),
        )
        .limit(1)
    )
    if duplicate.scalar() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This signal reading was already received.")

    row = SignalObservation(
        observed_at=observed,
        created_at=current,
        carrier=payload.carrier,
        area_name=resolved.name,
        lat=round(resolved.lat, 3),
        lon=round(resolved.lon, 3),
        grid_cell_id=cell,
        signal_dbm=payload.signal_dbm,
        signal_level=payload.signal_level,
        radio_technology=payload.radio_technology,
        internet_transport=payload.internet_transport,
        internet_validated=payload.internet_validated,
        reporter_hash=digest,
        source_channel="android",
    )
    db.add(row)
    await db.flush()
    return RecentSignalObservationOut(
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
