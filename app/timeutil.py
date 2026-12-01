"""Timezone-safe helpers used across the application."""
from __future__ import annotations

from datetime import datetime, timezone


def utcnow() -> datetime:
    """Return an aware UTC datetime."""
    return datetime.now(timezone.utc)


def ensure_utc(value: datetime | None) -> datetime | None:
    """Return a timezone-aware UTC datetime.

    SQLite drops timezone information, so values read back from the database
    are often naive. We treat naive database values as UTC, which is how they
    were written.
    """
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def iso_z(value: datetime | None) -> str | None:
    """Serialize a datetime as ISO 8601 with a trailing Z."""
    dt = ensure_utc(value)
    if dt is None:
        return None
    return dt.isoformat().replace("+00:00", "Z")


def age_seconds(value: datetime, now: datetime | None = None) -> float:
    """Seconds since a datetime, clamped at zero for small clock skew."""
    current = ensure_utc(now) or utcnow()
    then = ensure_utc(value)
    if then is None:
        return 0.0
    return max(0.0, (current - then).total_seconds())
