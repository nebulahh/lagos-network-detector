"""Pydantic request/response contracts."""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

from app.config import (
    ISSUE_KEYS,
    LAGOS_BBOX,
    MAX_RETROSPECTIVE_HOURS,
    normalize_carrier,
)
from app.timeutil import ensure_utc, utcnow


class ReportCreate(BaseModel):
    """A validated report submission."""

    carrier: str = Field(..., description="MTN, Airtel, Glo or T2 (9mobile accepted)")
    issue_type: str = Field(..., description="working | no_signal | no_data | both | weak")
    lat: float = Field(..., description="Latitude inside the Lagos metro bounding box")
    lon: float = Field(..., description="Longitude inside the Lagos metro bounding box")
    area_name: str | None = Field(default=None, max_length=120)
    signal_dbm: int | None = Field(default=None, ge=-160, le=0)
    signal_level: int | None = Field(default=None, ge=0, le=4)
    radio_technology: str | None = Field(default=None, max_length=12)
    occurred_at: datetime | None = Field(
        default=None,
        description="When the failure occurred. Omit for now; up to 24 hours ago.",
    )

    @field_validator("carrier", mode="before")
    @classmethod
    def _carrier(cls, value: Any) -> str:
        canonical = normalize_carrier(str(value) if value is not None else None)
        if canonical is None:
            raise ValueError("Choose MTN, Airtel, Glo or T2.")
        return canonical

    @field_validator("issue_type", mode="before")
    @classmethod
    def _issue(cls, value: Any) -> str:
        cleaned = str(value or "").strip().lower().replace("-", "_").replace(" ", "_")
        aliases = {
            "slow": "weak",
            "weak_signal": "weak",
            "signal": "no_signal",
            "data": "no_data",
            "working_normally": "working",
            "normal": "working",
        }
        cleaned = aliases.get(cleaned, cleaned)
        if cleaned not in ISSUE_KEYS:
            raise ValueError("Choose working normally, no signal, no data, both, or slow/weak.")
        return cleaned

    @field_validator("lat")
    @classmethod
    def _lat(cls, value: float) -> float:
        if not math.isfinite(value) or not (LAGOS_BBOX["min_lat"] <= value <= LAGOS_BBOX["max_lat"]):
            raise ValueError("That location is outside Lagos. Pick an area inside Lagos.")
        return round(value, 3)

    @field_validator("lon")
    @classmethod
    def _lon(cls, value: float) -> float:
        if not math.isfinite(value) or not (LAGOS_BBOX["min_lon"] <= value <= LAGOS_BBOX["max_lon"]):
            raise ValueError("That location is outside Lagos. Pick an area inside Lagos.")
        return round(value, 3)

    @field_validator("area_name")
    @classmethod
    def _area_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = " ".join(value.split())[:120]
        return cleaned or None

    @field_validator("radio_technology", mode="before")
    @classmethod
    def _radio_technology(cls, value: Any) -> str | None:
        if value is None:
            return None
        cleaned = str(value).strip().lower()
        allowed = {"gsm", "cdma", "wcdma", "tdscdma", "lte", "nr", "unknown"}
        if cleaned not in allowed:
            raise ValueError("Choose a supported radio technology or leave it empty.")
        return cleaned

    @model_validator(mode="after")
    def _occurred_at(self) -> "ReportCreate":
        now = utcnow()
        if self.occurred_at is None:
            return self
        occurred = ensure_utc(self.occurred_at)
        assert occurred is not None
        if occurred > now + timedelta(minutes=5):
            raise ValueError("The time cannot be in the future.")
        if now - occurred > timedelta(hours=MAX_RETROSPECTIVE_HOURS):
            raise ValueError(f"Reports can look back at most {MAX_RETROSPECTIVE_HOURS} hours.")
        self.occurred_at = occurred
        return self


class SignalObservationCreate(BaseModel):
    carrier: str
    area_name: str = Field(..., min_length=2, max_length=120)
    signal_dbm: int | None = Field(default=None, ge=-160, le=0)
    signal_level: int = Field(..., ge=0, le=4)
    radio_technology: str | None = Field(default=None, max_length=12)
    internet_transport: str = Field(default="other", max_length=12)
    internet_validated: bool = False
    observed_at: datetime | None = None

    @field_validator("carrier", mode="before")
    @classmethod
    def _carrier(cls, value: Any) -> str:
        canonical = normalize_carrier(str(value) if value is not None else None)
        if canonical is None:
            raise ValueError("Choose MTN, Airtel, Glo or T2.")
        return canonical

    @field_validator("area_name")
    @classmethod
    def _area_name(cls, value: str) -> str:
        cleaned = " ".join(value.split())[:120]
        if len(cleaned) < 2:
            raise ValueError("Enter an area in Lagos.")
        return cleaned

    @field_validator("radio_technology", mode="before")
    @classmethod
    def _radio_technology(cls, value: Any) -> str | None:
        if value is None:
            return None
        cleaned = str(value).strip().lower()
        if cleaned not in {"gsm", "cdma", "wcdma", "tdscdma", "lte", "nr", "unknown"}:
            raise ValueError("Choose a supported radio technology or leave it empty.")
        return cleaned

    @field_validator("internet_transport", mode="before")
    @classmethod
    def _internet_transport(cls, value: Any) -> str:
        cleaned = str(value or "other").strip().lower()
        if cleaned not in {"wifi", "mobile", "ethernet", "none", "other"}:
            raise ValueError("Choose a supported connection type.")
        return cleaned


class ReportResponse(BaseModel):
    id: int
    message: str = "Report received. Thank you. Your report helps Lagos."
    carrier: str
    issue_type: str
    area_name: str | None
    occurred_at: datetime
    is_retrospective: bool = False
    is_demo: bool = False


class AreaSuggestion(BaseModel):
    name: str
    lat: float
    lon: float
    source: str = "gazetteer"


class AreaResolveResponse(BaseModel):
    name: str
    lat: float
    lon: float
    source: str
    suggestions: list[AreaSuggestion] = Field(default_factory=list)


class ActiveIncidentOut(BaseModel):
    id: int | None = None
    carrier: str
    title: str
    affected_area: str
    cause: str | None = None
    services: str | None = None
    started_at: datetime | None = None
    expected_restoration: datetime | None = None
    source: str = "ncc"


class AreaCheckResponse(BaseModel):
    area_name: str
    carrier: str
    carrier_display: str
    risk_level: str
    classification: str
    confidence: str
    report_count: int
    working_report_count: int = 0
    problem_report_count: int = 0
    latest_report_at: datetime | None = None
    score: float = 0.0
    not_enough_data: bool = False
    structural_history: bool = False
    has_official_outage: bool = False
    active_incident: ActiveIncidentOut | None = None
    has_nearby_tower: bool | None = None
    tower_context_note: str | None = None
    last_scored_at: datetime | None = None
    is_demo: bool = False
    radius_km: float = 2.5
    area_source: str = "gazetteer"
    attribution: str = ""
    coverage_note: str = ""


class AdminStatusResponse(BaseModel):
    total_reports: int
    reports_last_24h: int
    reports_last_7d: int
    reports_last_30d: int
    reports_by_carrier: dict[str, int]
    reports_by_issue_type: dict[str, int]
    reports_by_channel: dict[str, int]
    demo_mode: bool
    demo_seed_active: bool
    seed_report_count: int
    real_report_count: int
    total_towers: int
    active_incidents: int
    scored_cells: int
    last_sync: dict[str, dict[str, Any] | None]
    admin_key_required: bool
    server_time: datetime
    attribution: str


class RecentReportOut(BaseModel):
    id: int
    carrier: str
    issue_type: str
    area_name: str | None
    source_channel: str
    occurred_at: datetime
    is_retrospective: bool
    is_seed: bool
    signal_dbm: int | None = None
    signal_level: int | None = None
    radio_technology: str | None = None


class RecentSignalObservationOut(BaseModel):
    id: int
    carrier: str
    area_name: str
    signal_dbm: int | None
    signal_level: int
    radio_technology: str | None
    internet_transport: str
    internet_validated: bool
    observed_at: datetime
    created_at: datetime


class JobTriggerResponse(BaseModel):
    job: str
    status: str
    message: str


class ErrorResponse(BaseModel):
    detail: str
    code: str | None = None


class HealthResponse(BaseModel):
    status: str = "ok"
    version: str
    demo_mode: bool


class MetaResponse(BaseModel):
    app_name: str
    version: str
    demo_mode: bool
    demo_seed_active: bool
    carriers: list[dict[str, Any]]
    issue_types: list[dict[str, str]]
    check_radius_km: float
    timezone: str
    admin_key_required: bool
    privacy_contact_email: str
    attribution_opencellid: str
    attribution_ncc: str
    last_sync: dict[str, dict[str, Any] | None]
