"""Incident parsing, matching, and active-incident lookup."""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import CARRIERS, get_settings, normalize_carrier
from app.models import Incident
from app.services.gazetteer import find_area, normalize_name
from app.timeutil import ensure_utc, utcnow


def parse_carrier_from_title(title: str) -> str | None:
    """Parse the carrier prefix of an NCC incident title."""
    if not title:
        return None
    prefix = re.split(r"\s+-\s+", title, maxsplit=1)[0].strip()
    carrier = normalize_carrier(prefix)
    if carrier:
        return carrier
    lowered = title.casefold()
    if "9mobile" in lowered or "t2" in lowered:
        return "T2"
    if "airtel" in lowered:
        return "Airtel"
    if "mtn" in lowered:
        return "MTN"
    if "glo" in lowered:
        return "Glo"
    return None


def parse_cause(title: str) -> str | None:
    lowered = (title or "").casefold()
    if "power outage" in lowered or "power failure" in lowered:
        return "Power outage"
    if "fibre cut" in lowered or "fiber cut" in lowered:
        return "Fibre cut"
    if "vandal" in lowered:
        return "Vandalism"
    if "equipment failure" in lowered:
        return "Equipment failure"
    if "maintenance" in lowered:
        return "Maintenance"
    if " - " in title:
        part = title.split(" - ", 1)[1]
        part = part.split(" in ", 1)[0].split(" affecting ", 1)[0].strip()
        return part[:120] or None
    return "Other"


def parse_affected_area(title: str) -> str:
    """Extract a human-readable area from the NCC title."""
    if not title:
        return "Unknown area"
    match = re.search(r"\s+in\s+(.+?)(?:\s+affecting\s+|\s*$)", title, flags=re.IGNORECASE)
    if match:
        area = match.group(1).strip().rstrip(".")
        return area[:400] or "Unknown area"
    return "Unknown area"


def parse_services(title: str) -> str | None:
    """Extract the affected services and ignore trailing culprit prose."""
    if " affecting " not in title.casefold():
        return None
    tail = re.split(r"\s+affecting\s+", title, maxsplit=1, flags=re.IGNORECASE)[-1]
    tail = re.split(r"\s+services\b", tail, maxsplit=1, flags=re.IGNORECASE)[0]
    services = tail.strip().rstrip(".")
    return services[:120] or None


def parse_iso(value: Any) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    try:
        return ensure_utc(datetime.fromisoformat(value.replace("Z", "+00:00")))
    except ValueError:
        return None


def _terms_for_area(area_name: str) -> set[str]:
    terms = {normalize_name(area_name)}
    area = find_area(area_name)
    if area is not None:
        terms.add(normalize_name(area.name))
        terms.update(normalize_name(alias) for alias in area.aliases)
    return {term for term in terms if len(term) >= 3}


def incident_matches_area(incident: Incident, area_name: str) -> bool:
    """Match an incident to an area without over-broad state matching."""
    combined = normalize_name(f"{incident.title} {incident.affected_area}")
    if not combined:
        return False
    if "all states" in combined:
        return True

    area_normalised = normalize_name(incident.affected_area)
    target_normalised = normalize_name(area_name)
    if target_normalised in {"", "lagos", "lagos state"}:
        # Without a district, only a statewide incident or an explicit
        # "All states" incident is a safe match. A Lagos Island incident must
        # not be applied to an unknown point elsewhere in Lagos.
        return area_normalised in {"lagos", "lagos state"}

    if area_normalised in {"lagos", "lagos state"}:
        return True

    padded = f" {combined} "
    for term in _terms_for_area(area_name):
        if f" {term} " in padded:
            return True
    return False


def incident_to_dict(incident: Incident) -> dict[str, Any]:
    return {
        "id": incident.id,
        "carrier": incident.carrier,
        "title": incident.title,
        "affected_area": incident.affected_area,
        "cause": incident.cause,
        "services": incident.services,
        "started_at": incident.started_at,
        "expected_restoration": incident.expected_restoration,
        "source": incident.source,
    }


async def find_active_incident(
    session: AsyncSession,
    carrier: str,
    area_name: str,
    include_seed: bool | None = None,
) -> Incident | None:
    """Return the best active incident matching carrier and area.

    Real NCC data takes precedence over synthetic demo incidents.
    """
    settings = get_settings()
    if include_seed is None:
        include_seed = settings.demo_mode

    result = await session.execute(
        select(Incident)
        .where(Incident.carrier == carrier, Incident.is_active.is_(True))
        .order_by(Incident.started_at.desc(), Incident.id.desc())
    )
    incidents = list(result.scalars().all())

    real_match: Incident | None = None
    seed_match: Incident | None = None
    for incident in incidents:
        if incident.source == "seed" and not include_seed:
            continue
        if not incident_matches_area(incident, area_name):
            continue
        if incident.source == "seed":
            seed_match = seed_match or incident
        else:
            real_match = real_match or incident
    return real_match or seed_match


async def active_incidents(session: AsyncSession, include_seed: bool | None = None) -> list[Incident]:
    settings = get_settings()
    if include_seed is None:
        include_seed = settings.demo_mode
    result = await session.execute(
        select(Incident)
        .where(Incident.is_active.is_(True))
        .order_by(Incident.started_at.desc())
    )
    rows = list(result.scalars().all())
    if not include_seed:
        rows = [row for row in rows if row.source != "seed"]
    return rows


def carrier_display(carrier: str) -> str:
    return CARRIERS.get(carrier, {}).get("display", carrier)
