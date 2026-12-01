"""Report creation: hashing, rate limits, de-duplication, and persistence."""
from __future__ import annotations

import hashlib
import hmac
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Report
from app.schemas import ReportCreate
from app.services.gazetteer import find_area
from app.services.geocoder import reverse_area_name
from app.services.validation import make_grid_cell_id
from app.timeutil import ensure_utc, utcnow

logger = logging.getLogger(__name__)


class ReportRateLimited(Exception):
    def __init__(self, retry_after_seconds: int):
        self.retry_after_seconds = retry_after_seconds
        super().__init__("Too many reports. Please wait before submitting again.")


class DuplicateReport(Exception):
    pass


def reporter_hash(identifier: str, channel: str, day: datetime | None = None) -> str:
    """HMAC a transient identifier into a daily pseudonymous hash.

    The raw IP/UA or Telegram id is never stored or logged.
    """
    settings = get_settings()
    secret = settings.reporter_hash_secret or "dev-only-secret"
    date_part = (ensure_utc(day) or utcnow()).date().isoformat()
    message = f"{identifier}|{date_part}|{channel}".encode()
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()[:32]


async def _rate_limit(session: AsyncSession, digest: str, now: datetime) -> None:
    settings = get_settings()
    window = timedelta(seconds=settings.rate_limit_window_seconds)
    cutoff = now - window
    result = await session.execute(
        select(Report.created_at)
        .where(Report.reporter_hash == digest, Report.created_at >= cutoff)
        .order_by(Report.created_at.asc())
    )
    timestamps = [ensure_utc(row[0]) for row in result.all()]
    timestamps = [stamp for stamp in timestamps if stamp is not None]
    if len(timestamps) >= settings.rate_limit_reports_per_hour:
        oldest = timestamps[0]
        retry = max(1, int((oldest + window - now).total_seconds()))
        raise ReportRateLimited(retry_after_seconds=retry)


async def _deduplicate(
    session: AsyncSession,
    digest: str,
    carrier: str,
    grid_cell_id: str,
    is_working: bool,
    now: datetime,
) -> None:
    hour_start = now.replace(minute=0, second=0, microsecond=0)
    matching_outcome = (
        Report.issue_type == "working"
        if is_working
        else Report.issue_type != "working"
    )
    result = await session.execute(
        select(Report.id)
        .where(
            Report.reporter_hash == digest,
            Report.carrier == carrier,
            Report.grid_cell_id == grid_cell_id,
            matching_outcome,
            Report.created_at >= hour_start,
        )
        .limit(1)
    )
    if result.scalar() is not None:
        raise DuplicateReport()


async def create_report(
    session: AsyncSession,
    payload: ReportCreate,
    *,
    source_channel: str,
    reporter_identifier: str,
    now: datetime | None = None,
) -> Report:
    """Validate limits and persist a report. The caller owns the commit."""
    current = ensure_utc(now) or utcnow()
    digest = reporter_hash(reporter_identifier, source_channel, current)
    settings = get_settings()

    await _rate_limit(session, digest, current)

    grid_cell_id = make_grid_cell_id(payload.lat, payload.lon, settings.grid_cell_degrees)
    await _deduplicate(
        session,
        digest,
        payload.carrier,
        grid_cell_id,
        payload.issue_type == "working",
        current,
    )

    area_name = payload.area_name
    local = find_area(area_name) if area_name else None
    if local is not None:
        area_name = local.name
    else:
        resolved = await reverse_area_name(session, payload.lat, payload.lon)
        area_name = resolved.name if resolved.source != "fallback" else (area_name or "Lagos")

    occurred = ensure_utc(payload.occurred_at) or current
    is_retrospective = (current - occurred).total_seconds() > 60

    report = Report(
        occurred_at=occurred,
        created_at=current,
        is_retrospective=is_retrospective,
        carrier=payload.carrier,
        issue_type=payload.issue_type,
        lat=round(payload.lat, 3),
        lon=round(payload.lon, 3),
        area_name=area_name,
        grid_cell_id=grid_cell_id,
        signal_dbm=payload.signal_dbm,
        signal_level=payload.signal_level,
        radio_technology=payload.radio_technology,
        source_channel=source_channel,
        reporter_hash=digest,
        is_seed=False,
    )
    session.add(report)
    await session.flush()
    await session.refresh(report)

    logger.info(
        "report_created id=%s carrier=%s cell=%s channel=%s retro=%s",
        report.id,
        report.carrier,
        grid_cell_id,
        source_channel,
        is_retrospective,
    )
    return report
