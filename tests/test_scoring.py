from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

from app.jobs.ncc import parse_ncc_incidents
from app.models import Incident, Report
from app.services.incidents import incident_matches_area, parse_carrier_from_title, parse_services
from app.services.scoring import (
    compute_score,
    confidence_for,
    score_reports,
    time_decay_weight,
    tower_context_note,
)
from app.timeutil import utcnow

FIXTURES = Path(__file__).parent / "fixtures"


def report(days_ago: float, carrier: str = "MTN", issue: str = "no_signal") -> Report:
    return Report(
        carrier=carrier,
        issue_type=issue,
        occurred_at=utcnow() - timedelta(days=days_ago),
        lat=6.6018,
        lon=3.3515,
        area_name="Ikeja",
        grid_cell_id="366:186",
        source_channel="web",
        reporter_hash="a" * 32,
    )


def test_time_decay_halves_every_day():
    assert time_decay_weight(0) == 1.0
    assert abs(time_decay_weight(24 * 3600) - 0.5) < 0.0001
    assert abs(time_decay_weight(48 * 3600) - 0.25) < 0.0001


def test_score_is_bounded_and_diminishing():
    assert compute_score([]) == 0.0
    one = compute_score([1.0])
    three = compute_score([1.0, 1.0, 1.0])
    many = compute_score([1.0] * 1000)
    assert 0 < one < three < 100
    assert one < 35
    assert 60 < three < 70
    assert many == 100.0


def test_fewer_than_three_reports_is_not_a_verdict():
    result = score_reports([report(0.1)])
    assert result.not_enough_data is True
    assert result.risk_level == "unknown"
    assert result.classification == "unknown"
    assert result.confidence == "insufficient"
    assert result.report_count == 1


def test_three_reports_in_one_week_are_temporary():
    reports = [report(0.01), report(0.02), report(0.03)]
    result = score_reports(reports)
    assert result.not_enough_data is False
    assert result.classification == "temporary"
    assert result.confidence == "medium"


def test_three_reports_across_weeks_are_structural():
    reports = [report(1), report(8), report(15)]
    result = score_reports(reports)
    assert result.classification == "structural"
    assert result.structural_history is True
    assert result.report_count == 3
    assert result.confidence == "low"


def test_active_incident_overrides_classification_but_keeps_history():
    reports = [report(1), report(8), report(15)]
    result = score_reports(reports, has_official_outage=True)
    assert result.has_official_outage is True
    assert result.classification == "temporary"
    assert result.structural_history is True
    assert result.risk_level == "high"
    assert result.not_enough_data is False


def test_high_confidence_needs_ten_reports_over_seven_days():
    reports = [report(day * 0.8) for day in range(10)]
    assert confidence_for(reports) == "high"


def test_incident_matching_is_area_aware():
    mtn = Incident(
        carrier="MTN",
        title="MTN - Power Outage in Lagos (Ikeja, Agege) affecting Voice services",
        affected_area="Lagos (Ikeja, Agege)",
        is_active=True,
        source="ncc",
    )
    assert incident_matches_area(mtn, "Ikeja") is True
    assert incident_matches_area(mtn, "Agege") is True
    assert incident_matches_area(mtn, "Surulere") is False

    everywhere = Incident(
        carrier="T2",
        title="9Mobile - Other in All states affecting Voice services",
        affected_area="All states",
        is_active=True,
        source="ncc",
    )
    assert incident_matches_area(everywhere, "Ikeja") is True

    other_state = Incident(
        carrier="Airtel",
        title="Airtel - Fibre Cut in Oyo (Ibadan North) affecting Data services",
        affected_area="Oyo (Ibadan North)",
        is_active=True,
        source="ncc",
    )
    assert incident_matches_area(other_state, "Ikeja") is False

    # A generic coordinate-derived "Lagos" label must not inherit a district
    # incident elsewhere in the city.
    assert incident_matches_area(mtn, "Lagos") is False

    statewide = Incident(
        carrier="MTN",
        title="MTN - Fibre Cut in Lagos affecting Data services",
        affected_area="Lagos",
        is_active=True,
        source="ncc",
    )
    assert incident_matches_area(statewide, "Lagos") is True


def test_ncc_fixture_parsing_skips_non_mvp_carrier():
    payload = json.loads((FIXTURES / "ncc_history.json").read_text(encoding="utf-8"))
    parsed = parse_ncc_incidents(payload)
    assert len(parsed) == 3
    carriers = {item.carrier for item in parsed}
    assert carriers == {"MTN", "T2", "Airtel"}

    mtn = next(item for item in parsed if item.carrier == "MTN")
    assert mtn.is_active is True
    assert mtn.started_at is not None
    assert mtn.affected_area == "Lagos (Ikeja, Agege)"
    assert mtn.cause == "Power outage"
    assert mtn.services == "SMS, Voice, Data"

    t2 = next(item for item in parsed if item.carrier == "T2")
    assert "All states" in t2.affected_area

    past = next(item for item in parsed if item.carrier == "Airtel")
    assert past.is_active is False
    assert past.resolved_at is not None


def test_carrier_prefix_aliases():
    assert parse_carrier_from_title("9Mobile - Other in Lagos affecting Voice services") == "T2"
    assert parse_carrier_from_title("GLO - Fibre Cut in Lagos affecting Data services") == "Glo"


def test_services_ignore_culprit_suffix():
    title = (
        "Airtel - Power Outage in Sokoto (Gada) affecting Voice, Data services. "
        "Culprit: ATC"
    )
    assert parse_services(title) == "Voice, Data"
    assert parse_services("MTN - Fibre Cut in Lagos affecting Data services") == "Data"
    assert parse_services("MTN - Fibre Cut in Lagos") is None


def test_tower_context_never_claims_certainty():
    assert tower_context_note(None, "high", "MTN") is None
    no_tower = tower_context_note(False, "high", "MTN")
    assert "structural" in no_tower.lower()
    assert "incomplete" in no_tower.lower()
    nearby = tower_context_note(True, "high", "Airtel")
    assert "congestion" in nearby.lower()
