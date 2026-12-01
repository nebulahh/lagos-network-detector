"""NCC Major Outages ingestion.

The public status page is client-rendered, but it fetches a public JSON history
endpoint at /statuspage/ncc/history. We use that instead of scraping HTML:
  https://uptime.com/statuspage/ncc/history

This is an unofficial public endpoint, not a contracted API. Failures must be
contained and the previous incidents kept.
"""
from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import CARRIERS, get_settings
from app.models import Incident, SyncLog
from app.services.incidents import (
    parse_affected_area,
    parse_carrier_from_title,
    parse_cause,
    parse_iso,
    parse_services,
)
from app.timeutil import utcnow

logger = logging.getLogger(__name__)


@dataclass
class ParsedIncident:
    external_id: str
    carrier: str
    title: str
    affected_area: str
    cause: str | None
    services: str | None
    started_at: datetime | None
    expected_restoration: datetime | None
    resolved_at: datetime | None
    is_active: bool
    source: str = "ncc"


def _expected_restoration(item: dict[str, Any]) -> datetime | None:
    """Return an explicit ETA only if the source provides one."""
    for update in item.get("updates") or []:
        if not isinstance(update, dict):
            continue
        for key in ("expected_restoration", "estimated_restoration", "eta"):
            parsed = parse_iso(update.get(key))
            if parsed:
                return parsed
    return None


def parse_ncc_incidents(payload: dict[str, Any]) -> list[ParsedIncident]:
    """Parse active and past incidents from the public history response."""
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        return []

    rows: list[dict[str, Any]] = []
    for key in ("active_incidents", "past_incidents"):
        value = data.get(key)
        if isinstance(value, list):
            rows.extend(row for row in value if isinstance(row, dict))

    parsed: list[ParsedIncident] = []
    seen: set[str] = set()
    for item in rows:
        external_id = item.get("id")
        title = item.get("name") or item.get("title") or ""
        if not external_id or not title:
            continue
        identifier = str(external_id)
        if identifier in seen:
            continue

        carrier = parse_carrier_from_title(title)
        if carrier is None:
            # Fall back to affected component names (e.g. "MTN - Voice").
            for component in item.get("affected_components") or []:
                if isinstance(component, dict):
                    carrier = parse_carrier_from_title(str(component.get("name", "")))
                elif isinstance(component, str):
                    carrier = parse_carrier_from_title(component)
                if carrier:
                    break
        if carrier is None or carrier not in CARRIERS:
            continue

        started = parse_iso(item.get("starts_at"))
        ends = parse_iso(item.get("ends_at"))
        if ends is not None:
            is_active = False
        else:
            is_active = True

        seen.add(identifier)
        parsed.append(
            ParsedIncident(
                external_id=identifier,
                carrier=carrier,
                title=title.strip(),
                affected_area=parse_affected_area(title),
                cause=parse_cause(title),
                services=parse_services(title),
                started_at=started,
                expected_restoration=_expected_restoration(item),
                resolved_at=ends,
                is_active=is_active,
            )
        )
    return parsed


async def fetch_ncc_history(client: httpx.AsyncClient | None = None) -> dict[str, Any]:
    """Fetch the public NCC status-page history with one bounded retry."""
    settings = get_settings()
    headers = {"User-Agent": settings.ncc_user_agent, "Accept": "application/json"}
    last_error: Exception | None = None
    owns_client = client is None

    if client is None:
        client = httpx.AsyncClient(timeout=settings.ncc_timeout_seconds, headers=headers)
    try:
        for attempt in range(settings.ncc_max_retries + 1):
            try:
                response = await client.get(settings.ncc_history_url, headers=headers)
                response.raise_for_status()
                payload = response.json()
                if not isinstance(payload, dict):
                    raise ValueError("NCC response was not a JSON object")
                return payload
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                logger.warning("NCC fetch attempt %d failed: %s", attempt + 1, exc)
                if attempt < settings.ncc_max_retries:
                    await asyncio.sleep(2)
        raise RuntimeError(f"NCC fetch failed: {last_error}")
    finally:
        if owns_client:
            await client.aclose()


async def upsert_incidents(session: AsyncSession, parsed: list[ParsedIncident], now: datetime) -> int:
    """Upsert parsed incidents and resolve active NCC rows no longer present."""
    seen_active: set[str] = set()
    for item in parsed:
        existing = await session.scalar(
            select(Incident).where(Incident.external_id == item.external_id)
        )
        if existing is None:
            existing = Incident(
                external_id=item.external_id,
                carrier=item.carrier,
                title=item.title,
                affected_area=item.affected_area,
                source=item.source,
            )
            session.add(existing)
        existing.carrier = item.carrier
        existing.title = item.title
        existing.affected_area = item.affected_area
        existing.cause = item.cause
        existing.services = item.services
        existing.started_at = item.started_at
        existing.expected_restoration = item.expected_restoration
        existing.resolved_at = item.resolved_at
        existing.is_active = item.is_active
        existing.source = item.source
        existing.updated_at = now
        if item.is_active:
            seen_active.add(item.external_id)

    # Resolve previously active NCC incidents that have vanished from the live feed.
    result = await session.execute(
        select(Incident).where(Incident.source == "ncc", Incident.is_active.is_(True))
    )
    for incident in result.scalars().all():
        if incident.external_id and incident.external_id not in seen_active:
            incident.is_active = False
            incident.resolved_at = incident.resolved_at or now
            incident.updated_at = now

    await session.flush()
    return len(parsed)


async def run_ncc_job(session: AsyncSession, client: httpx.AsyncClient | None = None) -> dict[str, Any]:
    """Hourly job boundary: never raises into the scheduler/API process."""
    started_at = utcnow()
    log = SyncLog(job_name="ncc_ingest", started_at=started_at, status="running")
    session.add(log)
    await session.commit()

    try:
        payload = await fetch_ncc_history(client)
        parsed = parse_ncc_incidents(payload)
        count = await upsert_incidents(session, parsed, utcnow())
        log.status = "success"
        log.records_processed = count
        log.finished_at = utcnow()
        await session.commit()
        logger.info("ncc_ingest complete records=%d", count)
        return {"status": "success", "message": f"Ingested {count} NCC incidents.", "records": count}
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        # The log insert may have been rolled back; re-fetch/recreate it.
        log = await session.scalar(select(SyncLog).where(SyncLog.id == log.id))
        if log is None:
            log = SyncLog(job_name="ncc_ingest", started_at=started_at, status="running")
            session.add(log)
        log.status = "error"
        log.finished_at = utcnow()
        log.error_message = str(exc)[:1000]
        await session.commit()
        logger.error("ncc_ingest failed: %s", exc)
        return {"status": "error", "message": "NCC ingestion failed; previous incidents were kept."}
