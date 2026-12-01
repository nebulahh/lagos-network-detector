"""
NetWatch Lagos input validation helpers.
"""
from __future__ import annotations

import math

from app.config import CARRIERS, GRID_CELL_DEGREES, ISSUE_TYPES, LAGOS_BBOX


def is_in_lagos(lat: float, lon: float) -> bool:
    """Return True if coordinates are within Lagos bounding box."""
    return (
        LAGOS_BBOX["min_lat"] <= lat <= LAGOS_BBOX["max_lat"]
        and LAGOS_BBOX["min_lon"] <= lon <= LAGOS_BBOX["max_lon"]
    )


def normalize_carrier(name: str) -> str | None:
    """
    Normalize a carrier name to its canonical form.
    Returns None if unrecognised.
    """
    name_lower = name.lower().strip()
    for canonical, info in CARRIERS.items():
        if name_lower == canonical.lower() or name_lower == info["display"].lower():
            return canonical
    return None


def normalize_issue_type(issue: str) -> str | None:
    """Normalize an issue type string. Returns None if unrecognised."""
    issue_clean = issue.lower().strip().replace("-", "_").replace(" ", "_")
    if issue_clean in ISSUE_TYPES:
        return issue_clean
    # Common aliases
    aliases = {
        "signal": "no_signal",
        "no_signal": "no_signal",
        "nosignal": "no_signal",
        "data": "no_data",
        "no_data": "no_data",
        "nodata": "no_data",
        "both": "both",
        "weak": "weak",
        "slow": "weak",
        "weak_signal": "weak",
    }
    return aliases.get(issue_clean)


def make_grid_cell_id(lat: float, lon: float) -> str:
    """
    Convert lat/lon to a canonical grid cell ID.
    Each cell is GRID_CELL_DEGREES × GRID_CELL_DEGREES (~2km × 2km at Lagos latitude).
    """
    lat_bin = math.floor(lat / GRID_CELL_DEGREES)
    lon_bin = math.floor(lon / GRID_CELL_DEGREES)
    return f"{lat_bin}:{lon_bin}"


def grid_cell_centroid(cell_id: str) -> tuple[float, float]:
    """Return the centroid (lat, lon) of a grid cell from its ID."""
    lat_bin, lon_bin = (int(x) for x in cell_id.split(":"))
    lat = (lat_bin + 0.5) * GRID_CELL_DEGREES
    lon = (lon_bin + 0.5) * GRID_CELL_DEGREES
    return lat, lon


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculate the great-circle distance in kilometres between two points."""
    R = 6371.0  # Earth's mean radius in km
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * R * math.asin(math.sqrt(a))
