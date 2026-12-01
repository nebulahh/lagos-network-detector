"""Tower-context queries. OpenCellID data is context, never ground truth."""
from __future__ import annotations

import logging

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Tower
from app.services.validation import bbox_for_radius, haversine_km

logger = logging.getLogger(__name__)


async def has_nearby_tower(
    session: AsyncSession,
    carrier: str,
    lat: float,
    lon: float,
    radius_km: float,
) -> bool | None:
    """Return True/False, or None when no tower dataset exists for the carrier.

    Distinguishing "no nearby tower" from "we have no tower data" prevents the
    UI from making a structural claim it cannot support.
    """
    try:
        total = await session.scalar(select(func.count(Tower.id)).where(Tower.carrier == carrier))
        if not total:
            return None

        min_lat, min_lon, max_lat, max_lon = bbox_for_radius(lat, lon, radius_km)
        result = await session.execute(
            select(Tower.lat, Tower.lon).where(
                Tower.carrier == carrier,
                Tower.lat >= min_lat,
                Tower.lat <= max_lat,
                Tower.lon >= min_lon,
                Tower.lon <= max_lon,
            )
        )
        for tower_lat, tower_lon in result.all():
            if haversine_km(lat, lon, tower_lat, tower_lon) <= radius_km:
                return True
        return False
    except Exception as exc:  # noqa: BLE001
        logger.warning("Tower context lookup failed for %s: %s", carrier, exc)
        return None
