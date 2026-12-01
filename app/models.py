"""SQLAlchemy ORM models.

The schema deliberately stores no names, phone numbers, raw IPs, user agents,
or precise coordinates. See AGENT.md §8 before adding a field.
"""
from __future__ import annotations

import math
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.timeutil import utcnow


class Report(Base):
    """A user observation about mobile service."""

    __tablename__ = "reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    is_retrospective: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    carrier: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    issue_type: Mapped[str] = mapped_column(String(20), nullable=False)

    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lon: Mapped[float] = mapped_column(Float, nullable=False)
    area_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    grid_cell_id: Mapped[str] = mapped_column(String(40), nullable=False, index=True)

    signal_dbm: Mapped[int | None] = mapped_column(Integer, nullable=True)
    signal_level: Mapped[int | None] = mapped_column(Integer, nullable=True)
    radio_technology: Mapped[str | None] = mapped_column(String(12), nullable=True)

    source_channel: Mapped[str] = mapped_column(String(20), nullable=False, default="web")
    reporter_hash: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    is_seed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    __table_args__ = (
        Index("ix_reports_carrier_cell_occurred", "carrier", "grid_cell_id", "occurred_at"),
        Index("ix_reports_reporter_created", "reporter_hash", "created_at"),
    )

    @staticmethod
    def make_grid_cell_id(lat: float, lon: float, cell_size: float = 0.018) -> str:
        """Canonical grid key used for de-dup and materialised scores."""
        lat_bin = math.floor(lat / cell_size)
        lon_bin = math.floor(lon / cell_size)
        return f"{lat_bin}:{lon_bin}"

    def __repr__(self) -> str:
        return f"<Report id={self.id} carrier={self.carrier} cell={self.grid_cell_id}>"


class SignalObservation(Base):
    """An opt in Android radio and connectivity reading, separate from user reports."""

    __tablename__ = "signal_observations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)
    carrier: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    area_name: Mapped[str] = mapped_column(String(120), nullable=False)
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lon: Mapped[float] = mapped_column(Float, nullable=False)
    grid_cell_id: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    signal_dbm: Mapped[int | None] = mapped_column(Integer, nullable=True)
    signal_level: Mapped[int] = mapped_column(Integer, nullable=False)
    radio_technology: Mapped[str | None] = mapped_column(String(12), nullable=True)
    internet_transport: Mapped[str] = mapped_column(String(12), nullable=False)
    internet_validated: Mapped[bool] = mapped_column(Boolean, nullable=False)
    reporter_hash: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    source_channel: Mapped[str] = mapped_column(String(20), nullable=False, default="android")

    __table_args__ = (
        Index("ix_signal_obs_cell_carrier_time", "grid_cell_id", "carrier", "observed_at"),
        Index("ix_signal_obs_reporter_created", "reporter_hash", "created_at"),
    )


class Tower(Base):
    """A cell record from OpenCellID. Context only, not a verified tower."""

    __tablename__ = "towers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    cell_id: Mapped[int] = mapped_column(Integer, nullable=False)
    mcc: Mapped[str] = mapped_column(String(5), nullable=False)
    mnc: Mapped[str] = mapped_column(String(5), nullable=False)
    carrier: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lon: Mapped[float] = mapped_column(Float, nullable=False)
    range_m: Mapped[int | None] = mapped_column(Integer, nullable=True)
    samples: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_refreshed: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    data_source: Mapped[str] = mapped_column(String(30), default="opencellid", nullable=False)

    __table_args__ = (
        UniqueConstraint("cell_id", "mcc", "mnc", name="uq_towers_cell"),
        Index("ix_towers_carrier_loc", "carrier", "lat", "lon"),
    )

    def __repr__(self) -> str:
        return f"<Tower id={self.id} carrier={self.carrier} cell_id={self.cell_id}>"


class Incident(Base):
    """An official major outage from the NCC portal (or synthetic demo data)."""

    __tablename__ = "incidents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    external_id: Mapped[str | None] = mapped_column(String(80), nullable=True, unique=True)
    carrier: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    affected_area: Mapped[str] = mapped_column(Text, nullable=False)
    cause: Mapped[str | None] = mapped_column(Text, nullable=True)
    services: Mapped[str | None] = mapped_column(String(120), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expected_restoration: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)
    source: Mapped[str] = mapped_column(String(30), default="ncc", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    __table_args__ = (Index("ix_incidents_active_carrier", "carrier", "is_active", "started_at"),)

    def __repr__(self) -> str:
        return f"<Incident id={self.id} carrier={self.carrier} active={self.is_active}>"


class AreaScore(Base):
    """Materialised score for one grid cell and carrier."""

    __tablename__ = "area_scores"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    grid_cell_id: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    carrier: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    area_name: Mapped[str | None] = mapped_column(String(120), nullable=True)

    score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    risk_level: Mapped[str] = mapped_column(String(10), nullable=False, default="unknown")
    classification: Mapped[str] = mapped_column(String(20), nullable=False, default="unknown")
    confidence: Mapped[str] = mapped_column(String(15), nullable=False, default="insufficient")

    report_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    latest_report_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    distinct_weeks: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    has_nearby_tower: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    active_incident_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    last_scored_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    __table_args__ = (
        UniqueConstraint("grid_cell_id", "carrier", name="uq_area_scores_cell_carrier"),
    )

    def __repr__(self) -> str:
        return f"<AreaScore cell={self.grid_cell_id} carrier={self.carrier} risk={self.risk_level}>"


class SyncLog(Base):
    """One row per scheduled or manual job run."""

    __tablename__ = "sync_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_name: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(12), nullable=False)
    records_processed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (Index("ix_sync_log_job_started", "job_name", "started_at"),)

    def __repr__(self) -> str:
        return f"<SyncLog job={self.job_name} status={self.status}>"


class GeocodeCache(Base):
    """Persistent cache for Nominatim lookups.

    Nominatim's usage policy requires caching. Misses are cached briefly so a
    typo does not hammer the service.
    """

    __tablename__ = "geocode_cache"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    query: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    kind: Mapped[str] = mapped_column(String(12), nullable=False, default="forward")
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    display_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="hit")
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
