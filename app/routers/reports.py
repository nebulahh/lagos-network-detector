"""Report submission endpoint."""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database import get_db
from app.schemas import ErrorResponse, ReportCreate, ReportResponse
from app.services.reporting import (
    DuplicateReport,
    ReportRateLimited,
    create_report,
)
from app.timeutil import ensure_utc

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
            source_channel="web",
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
