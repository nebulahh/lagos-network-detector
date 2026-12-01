"""
NetWatch Lagos scoring engine.
Converts raw reports into area-carrier scores with structural/temporary classification.
Runs every 15 minutes via APScheduler.
"""
from __future__ import annotations

import logging
import math
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import (
    CARRIER_NAMES,
    CONFIDENCE_HIGH_MIN_DAYS,
    CONFIDENCE_HIGH_MIN_REPORTS,
    CONFIDENCE_LOW_MIN_REPORTS,
    CONFIDENCE_MEDIUM_MIN_REPORTS,
    SCORE_HIGH_THRESHOLD,
    SCORE_MEDIUM_THRESHOLD,
    STRUCTURAL_MIN_WEEKS,
    TOWER_NEARBY_KM,
)
from app.models import AreaScore, Incident, Report, SyncLog, Tower
from app.services.validator import grid_cell_centroid, haversine_km

logger = logging.getLogger(__name__)


def time_decay_weight(age_seconds: float, half_life_hours: float = 24.0) -> float:
    """
    Exponential time decay: weight = 2^(-age_hours / half_life_hours).
    A report 24h old has weight 0.5; 48h old has weight 0.25.
    """
    age_hours = age_seconds / 3600.0
    return math.pow(2.0, -(age_hours / half_life_hours))


def compute_score(weights: list[float]) -> float:
    """
    Compute a normalised score from 0 to 100 using report weights.
    Uses a soft normalisation: score = min(100, sum_of_weights * 20).
    The multiplier (20) means 5 equally-fresh reports → score 100.
    Adjust as data accumulates.
    """
    if not weights:
        return 0.0
    raw = sum(weights)
    return min(100.0, raw * 20.0)


def classify_risk(score: float) -> str:
    """Return 'high', 'medium', 'low', or 'unknown' based on score."""
    if score >= SCORE_HIGH_THRESHOLD:
        return "high"
    elif score >= SCORE_MEDIUM_THRESHOLD:
        return "medium"
    elif score > 0:
        return "low"
    return "unknown"


def classify_structural(
    reports: list[Report],
    active_incident: Optional[Incident],
) -> str:
    """
    Classify as 'structural', 'temporary', or 'unknown'.

    - structural: reports span ≥ STRUCTURAL_MIN_WEEKS distinct calendar weeks
    - temporary: reports clustered in fewer weeks, OR an active NCC incident exists
    - unknown: fewer than 3 reports
    """
    if len(reports) < 3:
        return "unknown"

    if active_incident is not None:
        return "temporary"

    # Count distinct ISO calendar weeks
    weeks = set()
    for r in reports:
        dt = r.occurred_at
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        # ISO calendar week: (year, week_number)
        weeks.add(dt.isocalendar()[:2])

    if len(weeks) >= STRUCTURAL_MIN_WEEKS:
        return "structural"
    return "temporary"


def classify_confidence(
    report_count: int,
    reports: list[Report],
) -> str:
    """Return 'high', 'medium', 'low', or 'insufficient'."""
    if report_count < CONFIDENCE_LOW_MIN_REPORTS:
        return "insufficient"

    if report_count >= CONFIDENCE_HIGH_MIN_REPORTS:
        # Also check spread across days
        dates = set()
        for r in reports:
            dt = r.occurred_at
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            dates.add(dt.date())
        if len(dates) >= CONFIDENCE_HIGH_MIN_DAYS:
            return "high"

    if report_count >= CONFIDENCE_MEDIUM_MIN_REPORTS:
        # Or 3+ recent reports
        now = datetime.now(timezone.utc)
        recent = sum(
            1 for r in reports
            if (now - (r.occurred_at if r.occurred_at.tzinfo else r.occurred_at.replace(tzinfo=timezone.utc))).total_seconds() < 48 * 3600
        )
        if report_count >= CONFIDENCE_MEDIUM_MIN_REPORTS or recent >= 3:
            return "medium"

    return "low"


async def find_nearby_tower(
    session: AsyncSession,
    carrier: str,
    cell_id: str,
) -> bool:
    """
    Return True if a tower for this carrier exists within TOWER_NEARBY_KM of the cell centroid.
    """
    try:
        centroid_lat, centroid_lon = grid_cell_centroid(cell_id)
        result = await session.execute(
            select(Tower).where(Tower.carrier == carrier)
        )
        towers = result.scalars().all()
        for tower in towers:
            dist = haversine_km(centroid_lat, centroid_lon, tower.lat, tower.lon)
            if dist <= TOWER_NEARBY_KM:
                return True
        return False
    except Exception as exc:
        logger.warning("Tower proximity check failed for %s/%s: %s", carrier, cell_id, exc)
        return None  # type: ignore


async def find_active_incident(
    session: AsyncSession,
    carrier: str,
) -> Optional[Incident]:
    """Return the most recent active NCC incident for this carrier, or None."""
    try:
        result = await session.execute(
            select(Incident)
            .where(Incident.carrier == carrier, Incident.is_active == True)
            .order_by(Incident.started_at.desc())
            .limit(1)
        )
        return result.scalars().first()
    except Exception as exc:
        logger.warning("Incident lookup failed for %s: %s", carrier, exc)
        return None


async def score_all_cells(session: AsyncSession) -> int:
    """
    Score all area-carrier combinations that have at least 1 report.
    Returns the number of area-carrier pairs updated.
    """
    now = datetime.now(timezone.utc)
    # Reports older than 7 days contribute negligibly; limit to 30d for efficiency
    cutoff = now - timedelta(days=30)

    # Get distinct (grid_cell_id, carrier) pairs with recent reports
    pairs_result = await session.execute(
        select(Report.grid_cell_id, Report.carrier)
        .where(Report.occurred_at >= cutoff, Report.is_seed == False)
        .group_by(Report.grid_cell_id, Report.carrier)
        .having(func.count(Report.id) >= 1)
    )
    pairs = pairs_result.all()

    # Also include pairs with seed data if no real data exists at all
    real_count_result = await session.execute(
        select(func.count(Report.id)).where(Report.is_seed == False)
    )
    real_total = real_count_result.scalar() or 0
    if real_total == 0:
        pairs_result = await session.execute(
            select(Report.grid_cell_id, Report.carrier)
            .where(Report.occurred_at >= cutoff)
            .group_by(Report.grid_cell_id, Report.carrier)
        )
        pairs = pairs_result.all()

    updated = 0
    for grid_cell_id, carrier in pairs:
        try:
            await score_cell_carrier(session, grid_cell_id, carrier, now)
            updated += 1
        except Exception as exc:
            logger.error("Scoring failed for %s/%s: %s", grid_cell_id, carrier, exc)

    await session.commit()
    return updated


async def score_cell_carrier(
    session: AsyncSession,
    grid_cell_id: str,
    carrier: str,
    now: datetime,
) -> None:
    """Score a single (grid_cell_id, carrier) pair and upsert into area_scores."""
    cutoff = now - timedelta(days=30)

    # Fetch recent reports
    is_demo = False
    reports_result = await session.execute(
        select(Report)
        .where(
            Report.grid_cell_id == grid_cell_id,
            Report.carrier == carrier,
            Report.occurred_at >= cutoff,
            Report.is_seed == False,
        )
        .order_by(Report.occurred_at.desc())
    )
    reports = list(reports_result.scalars().all())

    # Fall back to seed data if no real reports
    if not reports:
        reports_result = await session.execute(
            select(Report)
            .where(
                Report.grid_cell_id == grid_cell_id,
                Report.carrier == carrier,
                Report.occurred_at >= cutoff,
            )
            .order_by(Report.occurred_at.desc())
        )
        reports = list(reports_result.scalars().all())
        if reports:
            is_demo = True

    if not reports:
        return

    # Compute weights and score
    weights = []
    for report in reports:
        occurred = report.occurred_at
        if occurred.tzinfo is None:
            occurred = occurred.replace(tzinfo=timezone.utc)
        age_seconds = (now - occurred).total_seconds()
        weights.append(time_decay_weight(age_seconds))

    score = compute_score(weights)
    risk_level = classify_risk(score)

    # Active incident lookup
    active_incident = await find_active_incident(session, carrier)

    # Classification and confidence
    classification = classify_structural(reports, active_incident)
    confidence = classify_confidence(len(reports), reports)
    latest_report = reports[0].occurred_at if reports else None

    # Tower context
    has_nearby_tower = await find_nearby_tower(session, carrier, grid_cell_id)

    # Area name (use from most recent report)
    area_name = reports[0].area_name if reports else None

    # Upsert AreaScore
    existing_result = await session.execute(
        select(AreaScore).where(
            AreaScore.grid_cell_id == grid_cell_id,
            AreaScore.carrier == carrier,
        )
    )
    existing = existing_result.scalars().first()

    if existing:
        existing.score = score
        existing.risk_level = risk_level
        existing.classification = classification
        existing.confidence = confidence
        existing.report_count = len(reports)
        existing.latest_report_at = latest_report
        existing.has_nearby_tower = has_nearby_tower
        existing.active_incident_id = active_incident.id if active_incident else None
        existing.last_scored_at = now
        if area_name:
            existing.area_name = area_name
        # Recalculate distinct weeks
        weeks = set()
        for r in reports:
            dt = r.occurred_at
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            weeks.add(dt.isocalendar()[:2])
        existing.distinct_weeks = len(weeks)
    else:
        weeks = set()
        for r in reports:
            dt = r.occurred_at
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            weeks.add(dt.isocalendar()[:2])

        new_score = AreaScore(
            grid_cell_id=grid_cell_id,
            carrier=carrier,
            area_name=area_name,
            score=score,
            risk_level=risk_level,
            classification=classification,
            confidence=confidence,
            report_count=len(reports),
            latest_report_at=latest_report,
            distinct_weeks=len(weeks),
            has_nearby_tower=has_nearby_tower,
            active_incident_id=active_incident.id if active_incident else None,
            last_scored_at=now,
        )
        session.add(new_score)


async def run_scoring_job(session: AsyncSession) -> None:
    """
    Entry point for the APScheduler scoring job.
    Logs start/end to sync_log table.
    """
    started_at = datetime.now(timezone.utc)
    log_entry = SyncLog(
        job_name="scoring",
        started_at=started_at,
        status="running",
    )
    session.add(log_entry)
    await session.commit()

    try:
        count = await score_all_cells(session)
        log_entry.status = "success"
        log_entry.records_processed = count
        log_entry.finished_at = datetime.now(timezone.utc)
        await session.commit()
        logger.info("Scoring job complete: %d area-carrier pairs scored.", count)
    except Exception as exc:
        log_entry.status = "error"
        log_entry.error_message = str(exc)
        log_entry.finished_at = datetime.now(timezone.utc)
        await session.commit()
        logger.error("Scoring job failed: %s", exc, exc_info=True)
