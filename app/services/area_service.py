"""Area checking: resolve a place, aggregate nearby reports, apply context."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import (
    ATTRIBUTION_OPENCELLID,
    CARRIERS,
    get_settings,
    normalize_carrier,
)
from app.models import AreaScore, Report, SyncLog
from app.services.data_mode import get_data_mode
from app.services.gazetteer import find_area, nearest_area, search_areas
from app.services.geocoder import AreaNotFound, ResolvedArea, resolve_area_name, reverse_area_name
from app.services.incidents import find_active_incident, incident_to_dict
from app.services.scoring import score_reports, tower_context_note
from app.services.towers import has_nearby_tower
from app.services.validation import bbox_for_radius, haversine_km, is_in_lagos
from app.timeutil import ensure_utc, utcnow

logger = logging.getLogger(__name__)


class CheckError(Exception):
    """Base for user-correctable check errors."""


class InvalidCarrier(CheckError):
    pass


class InvalidLocation(CheckError):
    pass


async def _resolve_check_location(
    session: AsyncSession,
    area_name: str | None,
    lat: float | None,
    lon: float | None,
) -> ResolvedArea:
    if lat is not None and lon is not None:
        if not is_in_lagos(lat, lon):
            raise InvalidLocation("That location is outside Lagos.")
        local = find_area(area_name) if area_name else None
        if local is not None:
            name = local.name
            source = "gazetteer"
        elif area_name:
            name = area_name.strip()
            source = "user"
        else:
            reverse = await reverse_area_name(session, lat, lon)
            name = reverse.name
            source = reverse.source
        return ResolvedArea(name, lat, lon, source)

    if not area_name:
        raise InvalidLocation("Enter an area or share your location.")

    resolved = await resolve_area_name(session, area_name)
    return resolved


async def _last_scored_at(session: AsyncSession) -> datetime | None:
    result = await session.execute(
        select(SyncLog)
        .where(SyncLog.job_name == "scoring", SyncLog.status.in_(("success", "partial")))
        .order_by(SyncLog.started_at.desc())
        .limit(1)
    )
    row = result.scalars().first()
    if row is None:
        return None
    return ensure_utc(row.finished_at or row.started_at)


async def check_area(
    session: AsyncSession,
    carrier: str,
    area_name: str | None = None,
    lat: float | None = None,
    lon: float | None = None,
    now: datetime | None = None,
) -> dict:
    """Return a complete, honest check result as a plain dict."""
    settings = get_settings()
    current = ensure_utc(now) or utcnow()

    canonical = normalize_carrier(carrier)
    if canonical is None:
        raise InvalidCarrier("Choose MTN, Airtel, Glo or T2.")

    try:
        resolved = await _resolve_check_location(session, area_name, lat, lon)
    except AreaNotFound as exc:
        raise AreaNotFound(exc.query, exc.suggestions) from exc

    radius = settings.check_radius_km
    cutoff = current - timedelta(days=settings.scoring_window_days)
    mode = await get_data_mode(session)

    min_lat, min_lon, max_lat, max_lon = bbox_for_radius(resolved.lat, resolved.lon, radius)
    stmt = select(Report).where(
        Report.carrier == canonical,
        Report.occurred_at >= cutoff,
        Report.lat >= min_lat,
        Report.lat <= max_lat,
        Report.lon >= min_lon,
        Report.lon <= max_lon,
    )
    if not mode.include_seed:
        stmt = stmt.where(Report.is_seed.is_(False))
    result = await session.execute(stmt.order_by(Report.occurred_at.desc()))
    nearby: list[Report] = []
    for report in result.scalars().all():
        if haversine_km(resolved.lat, resolved.lon, report.lat, report.lon) <= radius:
            nearby.append(report)

    incident = await find_active_incident(
        session,
        canonical,
        resolved.name,
        include_seed=mode.include_seed,
    )
    tower = await has_nearby_tower(session, canonical, resolved.lat, resolved.lon, radius)
    score = score_reports(nearby, current, has_official_outage=incident is not None)

    display = CARRIERS[canonical]["display"]
    note = tower_context_note(tower, score.risk_level, canonical)
    if score.has_official_outage:
        coverage_note = (
            "An official NCC incident is active. User reports may be sparse because "
            "the problem itself can prevent people from reporting."
        )
    elif score.not_enough_data:
        coverage_note = (
            f"At least {settings.min_reports_for_verdict} reports are needed for a verdict. "
            f"Showing reports within {radius:g} km."
        )
    elif score.structural_history:
        coverage_note = (
            f"Problem reports recur across {score.distinct_weeks} separate weeks within "
            f"{radius:g} km. This is a recurring pattern."
        )
    else:
        coverage_note = (
            f"Based on {score.report_count} reports within {radius:g} km over the "
            f"last {settings.scoring_window_days} days. Working reports: "
            f"{score.working_report_count}; problem reports: {score.problem_report_count}."
        )

    return {
        "area_name": resolved.name,
        "carrier": canonical,
        "carrier_display": display,
        "risk_level": score.risk_level,
        "classification": score.classification,
        "confidence": score.confidence,
        "report_count": score.report_count,
        "working_report_count": score.working_report_count,
        "problem_report_count": score.problem_report_count,
        "latest_report_at": score.latest_report_at,
        "score": score.score,
        "not_enough_data": score.not_enough_data,
        "structural_history": score.structural_history,
        "has_official_outage": score.has_official_outage,
        "active_incident": incident_to_dict(incident) if incident is not None else None,
        "has_nearby_tower": tower,
        "tower_context_note": note,
        "last_scored_at": await _last_scored_at(session),
        "is_demo": mode.include_seed and bool(nearby),
        "radius_km": radius,
        "area_source": resolved.source,
        "attribution": ATTRIBUTION_OPENCELLID,
        "coverage_note": coverage_note,
    }


async def area_lookup(session: AsyncSession, query: str) -> ResolvedArea:
    return await resolve_area_name(session, query)


def suggestions_for(query: str, limit: int = 8) -> list[dict[str, object]]:
    return [area.to_dict() for area in search_areas(query, limit=limit)]


def nearest_name(lat: float, lon: float) -> str | None:
    nearby = nearest_area(lat, lon, max_km=4.0)
    return nearby[0].name if nearby else None
