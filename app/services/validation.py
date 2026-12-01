"""Validation and geometry helpers."""
from __future__ import annotations

import math

from app.config import LAGOS_BBOX, get_settings


def is_in_lagos(lat: float, lon: float) -> bool:
    """Return True when coordinates are inside the Lagos metro bounding box."""
    if not (math.isfinite(lat) and math.isfinite(lon)):
        return False
    return (
        LAGOS_BBOX["min_lat"] <= lat <= LAGOS_BBOX["max_lat"]
        and LAGOS_BBOX["min_lon"] <= lon <= LAGOS_BBOX["max_lon"]
    )


def make_grid_cell_id(lat: float, lon: float, cell_size: float | None = None) -> str:
    """Return the canonical grid cell key for a coordinate."""
    size = cell_size or get_settings().grid_cell_degrees
    lat_bin = math.floor(lat / size)
    lon_bin = math.floor(lon / size)
    return f"{lat_bin}:{lon_bin}"


def grid_cell_centroid(cell_id: str, cell_size: float | None = None) -> tuple[float, float]:
    """Return the centroid of a grid cell key."""
    size = cell_size or get_settings().grid_cell_degrees
    lat_bin, lon_bin = (int(part) for part in cell_id.split(":"))
    return (lat_bin + 0.5) * size, (lon_bin + 0.5) * size


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in kilometres."""
    radius = 6371.0088
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(a))


def bbox_for_radius(lat: float, lon: float, radius_km: float) -> tuple[float, float, float, float]:
    """Return a lat/lon bounding box around a point, safe near the equator."""
    lat_delta = radius_km / 111.32
    cos_lat = max(0.01, math.cos(math.radians(lat)))
    lon_delta = radius_km / (111.32 * cos_lat)
    return lat - lat_delta, lon - lon_delta, lat + lat_delta, lon + lon_delta


def round_coord(value: float) -> float:
    """Round to the persisted precision (~110m)."""
    return round(float(value), 3)


def clamp(value: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, value))
