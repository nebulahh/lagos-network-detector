"""Shared status/health queries for /meta and /admin."""
from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import ATTRIBUTION_OPENCELLID, CARRIER_NAMES, ISSUE_KEYS, get_settings
from app.models import AreaScore, Incident, Report, SyncLog, Tower
from app.services.data_mode import get_data_mode
from app.timeutil import iso_z, utcnow

JOBS = ("scoring", "ncc_ingest", "tower_ingest", "retention")


def sync_row_to_dict(row: SyncLog | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "status": row.status,
        "started_at": iso_z(row.started_at),
        "finished_at": iso_z(row.finished_at),
        "records_processed": row.records_processed,
        "error": row.error_message,
    }


async def last_sync_map(session: AsyncSession) -> dict[str, dict[str, Any] | None]:
    result: dict[str, dict[str, Any] | None] = {}
    for job in JOBS:
        row = await session.scalar(
            select(SyncLog)
            .where(SyncLog.job_name == job)
            .order_by(SyncLog.started_at.desc(), SyncLog.id.desc())
            .limit(1)
        )
        result[job] = sync_row_to_dict(row)
    return result


async def _count_since(session: AsyncSession, days: int) -> int:
    from datetime import timedelta

    cutoff = utcnow() - timedelta(days=days)
    return int(await session.scalar(select(func.count(Report.id)).where(Report.created_at >= cutoff)) or 0)


async def build_status(session: AsyncSession) -> dict[str, Any]:
    settings = get_settings()
    total = int(await session.scalar(select(func.count(Report.id))) or 0)

    by_carrier: dict[str, int] = {name: 0 for name in CARRIER_NAMES}
    carrier_rows = await session.execute(
        select(Report.carrier, func.count(Report.id)).group_by(Report.carrier)
    )
    for carrier, count in carrier_rows.all():
        if carrier in by_carrier:
            by_carrier[carrier] = int(count)

    by_issue: dict[str, int] = {name: 0 for name in ISSUE_KEYS}
    issue_rows = await session.execute(
        select(Report.issue_type, func.count(Report.id)).group_by(Report.issue_type)
    )
    for issue, count in issue_rows.all():
        if issue in by_issue:
            by_issue[issue] = int(count)

    by_channel_rows = await session.execute(
        select(Report.source_channel, func.count(Report.id)).group_by(Report.source_channel)
    )
    by_channel = {str(channel): int(count) for channel, count in by_channel_rows.all()}

    mode = await get_data_mode(session)
    total_towers = int(await session.scalar(select(func.count(Tower.id))) or 0)
    active_stmt = select(func.count(Incident.id)).where(Incident.is_active.is_(True))
    if not mode.include_seed:
        active_stmt = active_stmt.where(Incident.source != "seed")
    active = int(await session.scalar(active_stmt) or 0)
    scored = int(await session.scalar(select(func.count(AreaScore.id))) or 0)

    return {
        "total_reports": total,
        "reports_last_24h": await _count_since(session, 1),
        "reports_last_7d": await _count_since(session, 7),
        "reports_last_30d": await _count_since(session, 30),
        "reports_by_carrier": by_carrier,
        "reports_by_issue_type": by_issue,
        "reports_by_channel": by_channel,
        "demo_mode": settings.demo_mode,
        "demo_seed_active": mode.include_seed and mode.seed_reports > 0,
        "seed_report_count": mode.seed_reports,
        "real_report_count": mode.real_reports,
        "total_towers": total_towers,
        "active_incidents": active,
        "scored_cells": scored,
        "last_sync": await last_sync_map(session),
        "admin_key_required": settings.admin_key_required,
        "server_time": utcnow(),
        "attribution": ATTRIBUTION_OPENCELLID,
    }
