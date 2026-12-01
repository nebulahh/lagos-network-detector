"""Pure scoring, classification, and confidence rules.

This module is intentionally free of database and HTTP access so the rules can
be tested and reused by the scheduled materialiser and the live check.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime

from app.config import (
    CARRIERS,
    ISSUE_TYPES,
    get_settings,
)
from app.models import Report
from app.timeutil import age_seconds, ensure_utc, utcnow


@dataclass(frozen=True)
class ScoreResult:
    score: float
    risk_level: str
    classification: str
    confidence: str
    report_count: int
    working_report_count: int
    problem_report_count: int
    distinct_weeks: int
    distinct_days: int
    latest_report_at: datetime | None
    structural_history: bool
    has_official_outage: bool
    not_enough_data: bool


def time_decay_weight(age_seconds_value: float, half_life_hours: float = 24.0) -> float:
    """2^(-age_hours/half_life). A 24h-old report weighs 0.5."""
    age_hours = max(0.0, age_seconds_value) / 3600.0
    return math.pow(2.0, -(age_hours / half_life_hours))


def compute_score(weights: list[float], saturation_k: float | None = None) -> float:
    """Score from 0 to 100 with diminishing returns."""
    if not weights:
        return 0.0
    k = saturation_k if saturation_k is not None else get_settings().score_saturation_k
    k = max(0.001, k)
    total = sum(max(0.0, w) for w in weights)
    return round(100.0 * (1.0 - math.exp(-total / k)), 2)


def classify_risk(score: float) -> str:
    settings = get_settings()
    if score >= settings.score_high_threshold:
        return "high"
    if score >= settings.score_medium_threshold:
        return "medium"
    if score > 0:
        return "low"
    return "unknown"


def distinct_weeks(reports: list[Report]) -> int:
    weeks: set[tuple[int, int]] = set()
    for report in reports:
        occurred = ensure_utc(report.occurred_at)
        if occurred is None:
            continue
        iso = occurred.isocalendar()
        weeks.add((iso.year, iso.week))
    return len(weeks)


def distinct_days(reports: list[Report]) -> int:
    days = set()
    for report in reports:
        occurred = ensure_utc(report.occurred_at)
        if occurred is not None:
            days.add(occurred.date())
    return len(days)


def classification_for(reports: list[Report], has_official_outage: bool) -> str:
    if has_official_outage:
        return "temporary"
    problems = [report for report in reports if report.issue_type != "working"]
    if not problems:
        return "mostly_working"
    if len(problems) < get_settings().min_reports_for_verdict:
        return "temporary"
    if distinct_weeks(problems) >= get_settings().structural_min_weeks:
        return "structural"
    return "temporary"


def weighted_problem_share(reports: list[Report], now: datetime) -> float:
    total_weight = 0.0
    problem_weight = 0.0
    for report in reports:
        occurred = ensure_utc(report.occurred_at)
        if occurred is None:
            continue
        weight = time_decay_weight(age_seconds(occurred, now))
        total_weight += weight
        if report.issue_type != "working":
            problem_weight += weight
    if total_weight == 0:
        return 0.0
    return round(100.0 * problem_weight / total_weight, 2)


def confidence_for(reports: list[Report], now: datetime | None = None) -> str:
    count = len(reports)
    settings = get_settings()
    if count < settings.min_reports_for_verdict:
        return "insufficient"
    if count >= 10 and distinct_days(reports) >= 7:
        return "high"
    current = ensure_utc(now) or utcnow()
    recent_48h = 0
    for report in reports:
        occurred = ensure_utc(report.occurred_at)
        if occurred is not None and (current - occurred).total_seconds() <= 48 * 3600:
            recent_48h += 1
    if count >= 5 or recent_48h >= 3:
        return "medium"
    return "low"


def score_reports(
    reports: list[Report],
    now: datetime | None = None,
    has_official_outage: bool = False,
    min_reports: int | None = None,
) -> ScoreResult:
    """Apply every rule to a set of reports."""
    current = ensure_utc(now) or utcnow()
    settings = get_settings()
    minimum = settings.min_reports_for_verdict if min_reports is None else min_reports

    latest: datetime | None = None
    for report in reports:
        occurred = ensure_utc(report.occurred_at)
        if occurred is None:
            continue
        if latest is None or occurred > latest:
            latest = occurred

    count = len(reports)
    score = weighted_problem_share(reports, current)
    problems = [report for report in reports if report.issue_type != "working"]
    working_count = count - len(problems)
    weeks = distinct_weeks(problems)
    days = distinct_days(reports)
    structural_history = weeks >= settings.structural_min_weeks

    if has_official_outage:
        confidence = confidence_for(reports, current)
        return ScoreResult(
            score=score,
            risk_level="high",
            classification="temporary",
            confidence=confidence,
            report_count=count,
            working_report_count=working_count,
            problem_report_count=len(problems),
            distinct_weeks=weeks,
            distinct_days=days,
            latest_report_at=latest,
            structural_history=structural_history,
            has_official_outage=True,
            not_enough_data=False,
        )

    if count < minimum:
        return ScoreResult(
            score=score,
            risk_level="unknown",
            classification="unknown",
            confidence="insufficient",
            report_count=count,
            working_report_count=working_count,
            problem_report_count=len(problems),
            distinct_weeks=weeks,
            distinct_days=days,
            latest_report_at=latest,
            structural_history=structural_history,
            has_official_outage=False,
            not_enough_data=True,
        )

    risk = classify_risk(score)
    if score == 0:
        risk = "low"
    return ScoreResult(
        score=score,
        risk_level=risk,
        classification=classification_for(reports, False),
        confidence=confidence_for(reports, current),
        report_count=count,
        working_report_count=working_count,
        problem_report_count=len(problems),
        distinct_weeks=weeks,
        distinct_days=days,
        latest_report_at=latest,
        structural_history=structural_history,
        has_official_outage=False,
        not_enough_data=False,
    )


def tower_context_note(
    has_nearby_tower: bool | None,
    risk_level: str,
    carrier: str,
) -> str | None:
    """Explain tower context without asserting certainty."""
    if has_nearby_tower is None:
        return None
    display = CARRIERS.get(carrier, {}).get("display", carrier)
    if has_nearby_tower is False:
        return (
            f"No nearby {display} cell record was found. This can point to a "
            "structural coverage gap, although OpenCellID data is incomplete."
        )
    if risk_level == "high":
        return (
            f"A {display} cell record exists nearby, so reports may reflect "
            "congestion, a local fault, or poor indoor coverage."
        )
    return (
        f"A {display} cell record exists nearby. That makes a complete dead "
        "zone less likely, but indoor coverage can still fail."
    )


def issue_label(issue_type: str) -> str:
    return ISSUE_TYPES.get(issue_type, {}).get("label", issue_type.replace("_", " ").title())
