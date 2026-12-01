"""
NetWatch Lagos rate limiter.
In-memory, per reporter-hash. Resets on process restart (acceptable for MVP).
"""
from __future__ import annotations

import logging
import time
from collections import defaultdict, deque
from typing import Deque, Dict

from app.config import get_settings

logger = logging.getLogger(__name__)

# {reporter_hash: deque of Unix timestamps}
_rate_store: Dict[str, Deque[float]] = defaultdict(deque)


def is_rate_limited(reporter_hash: str) -> bool:
    """
    Return True if the reporter has exceeded the allowed report rate.
    Uses a sliding window: counts reports within the last rate_limit_window_seconds.
    """
    settings = get_settings()
    now = time.time()
    window = settings.rate_limit_window_seconds
    max_reports = settings.rate_limit_reports_per_hour

    timestamps = _rate_store[reporter_hash]

    # Remove timestamps outside the window
    while timestamps and timestamps[0] < now - window:
        timestamps.popleft()

    if len(timestamps) >= max_reports:
        logger.debug(
            "Rate limit hit for reporter_hash=%s (count=%d in last %ds)",
            reporter_hash[:8],
            len(timestamps),
            window,
        )
        return True

    return False


def record_report(reporter_hash: str) -> None:
    """Record a new report submission for rate-limiting purposes."""
    _rate_store[reporter_hash].append(time.time())


def current_count(reporter_hash: str) -> int:
    """Return the number of reports in the current window for this reporter."""
    settings = get_settings()
    now = time.time()
    window = settings.rate_limit_window_seconds
    timestamps = _rate_store[reporter_hash]
    while timestamps and timestamps[0] < now - window:
        timestamps.popleft()
    return len(timestamps)
