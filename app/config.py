"""Application configuration and product constants.

Carrier names, colours, and issue types live here because they are product
copy, not secrets. Everything deployment-specific comes from environment
variables (see .env.example).
"""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Environment-driven settings."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- Product / runtime -------------------------------------------------
    app_name: str = "NetWatch Lagos"
    app_version: str = "1.0.0"
    debug: bool = False
    demo_mode: bool = False
    log_level: str = "INFO"
    log_format: str = "text"  # text | json
    public_base_url: str = "http://127.0.0.1:8000"

    # --- Storage -----------------------------------------------------------
    database_url: str = "sqlite+aiosqlite:///./netwatch.db"

    # --- Security / privacy ------------------------------------------------
    reporter_hash_secret: str = "change-me-in-production"
    admin_api_key: str = ""
    trust_proxy_headers: bool = False
    privacy_contact_email: str = "privacy@netwatchlagos.ng"

    # --- Reporting limits --------------------------------------------------
    rate_limit_reports_per_hour: int = 5
    rate_limit_window_seconds: int = 3600
    report_retention_days: int = 90

    # --- Scoring / checking ------------------------------------------------
    scoring_window_days: int = 30
    check_radius_km: float = 2.5
    grid_cell_degrees: float = 0.018
    structural_min_weeks: int = 3
    score_high_threshold: float = 70.0
    score_medium_threshold: float = 35.0
    score_saturation_k: float = 3.0
    min_reports_for_verdict: int = 3

    # --- Scheduler ---------------------------------------------------------
    scheduler_enabled: bool = True
    scoring_interval_minutes: int = 15
    ncc_interval_minutes: int = 60
    tower_ingest_day_of_week: str = "sun"
    tower_ingest_hour: int = 2
    tower_ingest_minute: int = 0
    retention_hour: int = 3
    retention_minute: int = 15
    timezone: str = "Africa/Lagos"

    # --- NCC ---------------------------------------------------------------
    ncc_base_url: str = "https://uptime.com"
    ncc_history_path: str = "/statuspage/ncc/history"
    ncc_timeout_seconds: float = 30.0
    ncc_user_agent: str = "NetWatchLagos/1.0 (coverage research; hourly)"
    ncc_max_retries: int = 1

    # --- OpenCellID --------------------------------------------------------
    opencellid_api_key: str = ""
    # Automated community API access stays off until eligibility is confirmed.
    opencellid_api_access_approved: bool = False
    opencellid_base_url: str = "https://opencellid.org"
    opencellid_tile_degrees: float = 0.018
    opencellid_max_requests: int = 950
    opencellid_max_pages_per_tile: int = 4
    opencellid_timeout_seconds: float = 30.0

    # --- Geocoding ---------------------------------------------------------
    nominatim_base_url: str = "https://nominatim.openstreetmap.org"
    nominatim_user_agent: str = "NetWatchLagos/1.0 (coverage research; low volume)"
    nominatim_min_interval_seconds: float = 1.1
    geocode_cache_miss_days: int = 30
    nominatim_enabled: bool = True

    # --- Telegram ----------------------------------------------------------
    telegram_bot_token: str = ""
    telegram_mode: str = "off"  # off | polling | webhook
    telegram_webhook_secret: str = ""
    telegram_poll_timeout: int = 25

    @property
    def ncc_history_url(self) -> str:
        return f"{self.ncc_base_url.rstrip('/')}{self.ncc_history_path}"

    @property
    def admin_key_required(self) -> bool:
        return bool(self.admin_api_key.strip())

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache
def get_settings() -> Settings:
    """Return the cached settings instance."""
    return Settings()


# ---------------------------------------------------------------------------
# Geography
# ---------------------------------------------------------------------------

# Lagos metro bounding box used for all reports. This intentionally covers the
# dense Lagos metropolis rather than the full state (Badagry/Epe are outside).
LAGOS_BBOX: dict[str, float] = {
    "min_lat": 6.3553,
    "max_lat": 6.7027,
    "min_lon": 3.0982,
    "max_lon": 3.7244,
}

MCC_NIGERIA = "621"

# ---------------------------------------------------------------------------
# Carriers
# ---------------------------------------------------------------------------

CARRIERS: dict[str, dict[str, Any]] = {
    "MTN": {
        "mnc": "30",
        "display": "MTN",
        "full_display": "MTN",
        "color": "#FFCB05",
        "text_color": "#201A00",
        "aliases": ["mtn", "mtn nigeria", "mtn ng"],
    },
    "Airtel": {
        "mnc": "20",
        "display": "Airtel",
        "full_display": "Airtel",
        "color": "#E23B3B",
        "text_color": "#FFFFFF",
        "aliases": ["airtel", "airtel nigeria", "airtel ng"],
    },
    "Glo": {
        "mnc": "50",
        "display": "Glo",
        "full_display": "Glo",
        "color": "#38B66B",
        "text_color": "#06150C",
        "aliases": ["glo", "globacom", "glo mobile", "globacom limited"],
    },
    "T2": {
        "mnc": "60",
        "display": "T2",
        "full_display": "T2 (formerly 9mobile)",
        "color": "#2FB7A8",
        "text_color": "#041C1A",
        "aliases": ["t2", "t2 mobile", "9mobile", "9 mobile", "emts", "etisalat"],
    },
}

CARRIER_NAMES: list[str] = list(CARRIERS.keys())
MNC_TO_CARRIER: dict[str, str] = {v["mnc"]: k for k, v in CARRIERS.items()}


def _norm_token(value: str) -> str:
    """Normalise a carrier/alias string for comparison."""
    cleaned = re.sub(r"[^a-z0-9]+", " ", value.casefold())
    return re.sub(r"\s+", " ", cleaned).strip()


CARRIER_ALIASES: dict[str, str] = {}
for _key, _info in CARRIERS.items():
    CARRIER_ALIASES[_norm_token(_key)] = _key
    for _alias in _info["aliases"]:
        CARRIER_ALIASES[_norm_token(_alias)] = _key


def normalize_carrier(value: str | None) -> str | None:
    """Return the canonical carrier key, or None if unrecognised."""
    if not value:
        return None
    return CARRIER_ALIASES.get(_norm_token(value))


def carrier_options() -> list[dict[str, Any]]:
    """Public carrier metadata for the frontend and /meta."""
    return [
        {
            "key": key,
            "display": info["display"],
            "full_display": info["full_display"],
            "mnc": info["mnc"],
            "color": info["color"],
            "text_color": info["text_color"],
        }
        for key, info in CARRIERS.items()
    ]


# ---------------------------------------------------------------------------
# Issue types
# ---------------------------------------------------------------------------

ISSUE_TYPES: dict[str, dict[str, str]] = {
    "working": {
        "label": "Working normally",
        "hint": "Calls and data are working",
        "icon": "signal",
    },
    "no_signal": {
        "label": "No signal",
        "hint": "Calls won't connect",
        "icon": "signal-off",
    },
    "no_data": {
        "label": "No data",
        "hint": "Internet won't load",
        "icon": "cloud-off",
    },
    "both": {
        "label": "Both",
        "hint": "No calls or data",
        "icon": "wifi-off",
    },
    "weak": {
        "label": "Slow / weak",
        "hint": "Signal drops or crawls",
        "icon": "signal-low",
    },
}
ISSUE_KEYS: list[str] = list(ISSUE_TYPES.keys())


def issue_options() -> list[dict[str, str]]:
    return [{"key": k, **v} for k, v in ISSUE_TYPES.items()]


# ---------------------------------------------------------------------------
# Attribution and product copy
# ---------------------------------------------------------------------------

ATTRIBUTION_OPENCELLID = (
    "Cell tower data from OpenCellID, licensed under CC BY-SA 4.0."
)
ATTRIBUTION_NCC = "Official incidents from the NCC Major Outages Portal."
PRIVACY_SUMMARY = (
    "We store an approximate location and a temporary device hash. "
    "No name or phone number."
)

# Cause labels we normalise from NCC titles.
NCC_CAUSE_LABELS = (
    "Power Outage",
    "Fibre Cut",
    "Fiber Cut",
    "Vandalism",
    "Equipment failure",
    "Maintenance",
    "Other",
)

MAX_RETROSPECTIVE_HOURS = 24
