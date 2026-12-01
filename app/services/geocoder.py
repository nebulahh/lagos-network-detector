"""Geocoding with a local-first strategy and persistent Nominatim cache."""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from datetime import timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import LAGOS_BBOX, get_settings
from app.models import GeocodeCache
from app.services.gazetteer import Area, find_area, nearest_area, normalize_name, search_areas
from app.services.validation import is_in_lagos
from app.timeutil import ensure_utc, utcnow

logger = logging.getLogger(__name__)

_last_nominatim_request = 0.0
_rate_lock = asyncio.Lock()


class AreaNotFound(Exception):
    """Raised when an area name cannot be resolved."""

    def __init__(self, query: str, suggestions: list[Area] | None = None):
        self.query = query
        self.suggestions = suggestions or []
        super().__init__(f"Could not find '{query}' in Lagos")


@dataclass
class ResolvedArea:
    name: str
    lat: float
    lon: float
    source: str
    suggestions: list[dict[str, object]] = field(default_factory=list)


def area_suggestions(query: str | None, limit: int = 5) -> list[dict[str, object]]:
    return [a.to_dict() for a in search_areas(query, limit=limit)]


async def _nominatim_get(path: str, params: dict[str, object], session: AsyncSession | None = None) -> list | dict | None:
    """Make one rate-limited Nominatim request. Returns parsed JSON or None."""
    global _last_nominatim_request
    settings = get_settings()

    async with _rate_lock:
        wait = settings.nominatim_min_interval_seconds - (time.monotonic() - _last_nominatim_request)
        if wait > 0:
            await asyncio.sleep(wait)
        try:
            headers = {"User-Agent": settings.nominatim_user_agent, "Accept-Language": "en"}
            async with httpx.AsyncClient(timeout=12.0, headers=headers) as client:
                response = await client.get(f"{settings.nominatim_base_url}{path}", params=params)
                _last_nominatim_request = time.monotonic()
                response.raise_for_status()
                return response.json()
        except Exception as exc:  # noqa: BLE001 - external service must degrade
            _last_nominatim_request = time.monotonic()
            logger.warning("Nominatim request failed: %s", exc)
            return None


async def _cache_get(session: AsyncSession, query: str) -> GeocodeCache | None:
    result = await session.execute(select(GeocodeCache).where(GeocodeCache.query == query))
    return result.scalars().first()


def _cache_fresh(entry: GeocodeCache) -> bool:
    fetched = ensure_utc(entry.fetched_at)
    if fetched is None:
        return False
    settings = get_settings()
    if entry.status == "hit":
        return True
    return (utcnow() - fetched) < timedelta(days=settings.geocode_cache_miss_days)


async def resolve_area_name(
    session: AsyncSession,
    query: str,
    allow_external: bool = True,
) -> ResolvedArea:
    """Resolve a typed area name to coordinates.

    Local gazetteer first, then cached Nominatim, then a single Nominatim call.
    """
    cleaned = " ".join((query or "").split())
    if not cleaned:
        raise AreaNotFound(query, [])

    local = find_area(cleaned)
    if local is not None:
        return ResolvedArea(local.name, local.lat, local.lon, "gazetteer")

    cache_key = f"forward:{normalize_name(cleaned)}"
    cached = await _cache_get(session, cache_key)
    if cached and _cache_fresh(cached):
        if cached.status == "hit" and cached.lat is not None and cached.lon is not None:
            return ResolvedArea(cached.display_name or cleaned, cached.lat, cached.lon, "nominatim-cache")
        raise AreaNotFound(cleaned, search_areas(cleaned, limit=5))

    if not allow_external or not get_settings().nominatim_enabled:
        raise AreaNotFound(cleaned, search_areas(cleaned, limit=5))

    settings = get_settings()
    params = {
        "q": f"{cleaned}, Lagos, Nigeria",
        "format": "jsonv2",
        "limit": 5,
        "addressdetails": 0,
        "bounded": 1,
        "viewbox": f"{LAGOS_BBOX['min_lon']},{LAGOS_BBOX['max_lat']},{LAGOS_BBOX['max_lon']},{LAGOS_BBOX['min_lat']}",
    }
    data = await _nominatim_get("/search", params, session)

    if isinstance(data, list):
        for item in data:
            try:
                lat = float(item["lat"])
                lon = float(item["lon"])
            except (KeyError, TypeError, ValueError):
                continue
            if not is_in_lagos(lat, lon):
                continue
            name = (item.get("name") or item.get("display_name") or cleaned).split(",")[0].strip()
            await _upsert_cache(session, cache_key, "forward", lat, lon, name, "hit")
            return ResolvedArea(name or cleaned, lat, lon, "nominatim")

    await _upsert_cache(session, cache_key, "forward", None, None, None, "miss")
    raise AreaNotFound(cleaned, search_areas(cleaned, limit=5))


async def reverse_area_name(
    session: AsyncSession,
    lat: float,
    lon: float,
    allow_external: bool = True,
) -> ResolvedArea:
    """Resolve coordinates to a display area name.

    Prefer the nearest gazetteer entry within 4km; call Nominatim only when the
    point is genuinely outside the curated set. Cache by rounded coordinate.
    """
    nearby = nearest_area(lat, lon, max_km=4.0)
    if nearby is not None:
        area, distance = nearby
        return ResolvedArea(area.name, lat, lon, "gazetteer", [])

    cache_key = f"reverse:{round(lat, 3)}:{round(lon, 3)}"
    cached = await _cache_get(session, cache_key)
    if cached and _cache_fresh(cached):
        if cached.status == "hit" and cached.display_name:
            return ResolvedArea(cached.display_name, lat, lon, "nominatim-cache")
        return ResolvedArea("Lagos", lat, lon, "fallback")

    if allow_external and get_settings().nominatim_enabled:
        data = await _nominatim_get(
            "/reverse",
            {"lat": round(lat, 3), "lon": round(lon, 3), "format": "jsonv2", "zoom": 14, "addressdetails": 1},
            session,
        )
        if isinstance(data, dict):
            address = data.get("address", {}) or {}
            name = (
                address.get("suburb")
                or address.get("neighbourhood")
                or address.get("city_district")
                or address.get("town")
                or address.get("city")
                or address.get("county")
                or "Lagos"
            )
            await _upsert_cache(session, cache_key, "reverse", lat, lon, str(name), "hit")
            return ResolvedArea(str(name), lat, lon, "nominatim")

    await _upsert_cache(session, cache_key, "reverse", lat, lon, "Lagos", "miss")
    return ResolvedArea("Lagos", lat, lon, "fallback")


async def _upsert_cache(
    session: AsyncSession,
    query: str,
    kind: str,
    lat: float | None,
    lon: float | None,
    display_name: str | None,
    status: str,
) -> None:
    entry = await _cache_get(session, query)
    if entry is None:
        entry = GeocodeCache(query=query, kind=kind)
        session.add(entry)
    entry.lat = lat
    entry.lon = lon
    entry.display_name = display_name
    entry.status = status
    entry.fetched_at = utcnow()
