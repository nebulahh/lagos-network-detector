from __future__ import annotations

from datetime import timedelta

from app.models import Incident
from app.services.geocoder import AreaNotFound, resolve_area_name, reverse_area_name
from app.services.gazetteer import find_area
from app.database import get_session_factory
from app.timeutil import utcnow
from tests.conftest import add_report


async def test_health_meta_and_areas(app_client):
    health = await app_client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    meta = await app_client.get("/api/v1/meta")
    assert meta.status_code == 200
    assert [c["key"] for c in meta.json()["carriers"]] == ["MTN", "Airtel", "Glo", "T2"]

    areas = await app_client.get("/api/v1/areas?q=ike")
    assert areas.status_code == 200
    assert any(row["name"] == "Ikeja" for row in areas.json())


async def test_report_and_honest_not_enough_data(app_client):
    response = await app_client.post(
        "/api/v1/reports",
        json={
            "carrier": "MTN",
            "issue_type": "no_signal",
            "lat": 6.6018,
            "lon": 3.3515,
            "area_name": "Ikeja",
        },
    )
    assert response.status_code == 201
    body = response.json()
    assert body["area_name"] == "Ikeja"
    assert body["carrier"] == "MTN"

    check = await app_client.get("/api/v1/check?area_name=Ikeja&carrier=MTN")
    assert check.status_code == 200
    result = check.json()
    assert result["report_count"] == 1
    assert result["not_enough_data"] is True
    assert result["risk_level"] == "unknown"
    assert result["classification"] == "unknown"
    assert result["confidence"] == "insufficient"


async def test_duplicate_report_rejected(app_client):
    payload = {
        "carrier": "MTN",
        "issue_type": "no_signal",
        "lat": 6.6018,
        "lon": 3.3515,
        "area_name": "Ikeja",
    }
    first = await app_client.post("/api/v1/reports", json=payload)
    second = await app_client.post("/api/v1/reports", json=payload)
    assert first.status_code == 201
    assert second.status_code == 409


async def test_outside_lagos_rejected(app_client):
    response = await app_client.post(
        "/api/v1/reports",
        json={"carrier": "MTN", "issue_type": "no_signal", "lat": 9.0579, "lon": 7.4951},
    )
    assert response.status_code == 422


async def test_retrospective_and_future_rejected(app_client):
    old = utcnow() - timedelta(hours=25)
    response = await app_client.post(
        "/api/v1/reports",
        json={
            "carrier": "MTN",
            "issue_type": "no_signal",
            "lat": 6.6018,
            "lon": 3.3515,
            "occurred_at": old.isoformat(),
        },
    )
    assert response.status_code == 422

    future = utcnow() + timedelta(hours=2)
    response = await app_client.post(
        "/api/v1/reports",
        json={
            "carrier": "MTN",
            "issue_type": "no_signal",
            "lat": 6.6018,
            "lon": 3.3515,
            "occurred_at": future.isoformat(),
        },
    )
    assert response.status_code == 422


async def test_rate_limit_sixth_report(app_client):
    points = [
        ("MTN", 6.6018, 3.3515),
        ("Airtel", 6.5550, 3.3370),
        ("Glo", 6.4478, 3.4720),
        ("T2", 6.5095, 3.3711),
        ("MTN", 6.5000, 3.3500),
    ]
    for carrier, lat, lon in points:
        response = await app_client.post(
            "/api/v1/reports",
            json={"carrier": carrier, "issue_type": "no_signal", "lat": lat, "lon": lon},
        )
        assert response.status_code == 201, response.text

    sixth = await app_client.post(
        "/api/v1/reports",
        json={"carrier": "Airtel", "issue_type": "no_data", "lat": 6.4541, "lon": 3.3947},
    )
    assert sixth.status_code == 429


async def test_fuzzy_area_names_resolve_same_area(app_client):
    await add_report("MTN", 6.6152, 3.3210, utcnow(), "Agege", reporter="fuzzy-1")
    for query in ("Agege", "AGEGE", "Ageege", "agege"):
        response = await app_client.get(f"/api/v1/check?area_name={query}&carrier=MTN")
        assert response.status_code == 200, response.text
        assert response.json()["area_name"] == "Agege"


async def test_structural_check_from_three_weeks(app_client):
    now = utcnow()
    for index, days in enumerate((1, 8, 15)):
        await add_report("MTN", 6.6018, 3.3515, now - timedelta(days=days), "Ikeja", reporter=f"struct-{index}")
    response = await app_client.get("/api/v1/check?area_name=Ikeja&carrier=MTN")
    assert response.status_code == 200
    data = response.json()
    assert data["report_count"] == 3
    assert data["classification"] == "structural"
    assert data["structural_history"] is True
    assert data["not_enough_data"] is False


async def test_official_incident_matches_only_its_area(app_client):
    async with get_session_factory()() as session:
        session.add(
            Incident(
                external_id="test-active-1",
                carrier="MTN",
                title="MTN - Power Outage in Lagos (Lagos Island) affecting Voice services",
                affected_area="Lagos (Lagos Island)",
                cause="Power outage",
                services="Voice",
                started_at=utcnow() - timedelta(hours=2),
                is_active=True,
                source="ncc",
            )
        )
        await session.commit()

    island = await app_client.get("/api/v1/check?area_name=Lagos%20Island&carrier=MTN")
    assert island.status_code == 200
    data = island.json()
    assert data["has_official_outage"] is True
    assert data["risk_level"] == "high"
    assert data["classification"] == "temporary"

    surulere = await app_client.get("/api/v1/check?area_name=Surulere&carrier=MTN")
    assert surulere.status_code == 200
    assert surulere.json()["has_official_outage"] is False


async def test_unknown_area_returns_suggestions(app_client):
    response = await app_client.get("/api/v1/check?area_name=Nowhereville&carrier=MTN")
    assert response.status_code == 404
    detail = response.json()["detail"]
    assert detail["code"] == "AREA_NOT_FOUND"
    assert isinstance(detail["suggestions"], list)


async def test_admin_requires_key_and_job_runs(app_client):
    unauth = await app_client.get("/api/v1/admin/status")
    assert unauth.status_code == 401

    status = await app_client.get(
        "/api/v1/admin/status", headers={"X-Admin-Key": "test-admin"}
    )
    assert status.status_code == 200
    body = status.json()
    assert body["total_reports"] == 0
    assert "ncc_ingest" in body["last_sync"]
    assert body["admin_key_required"] is True

    run = await app_client.post(
        "/api/v1/admin/jobs/scoring/run?wait=true",
        headers={"X-Admin-Key": "test-admin"},
    )
    assert run.status_code == 202
    assert run.json()["status"] == "success"


async def test_demo_seed_is_labelled_and_yields_to_real_reports(demo_client):
    first = await demo_client.get("/api/v1/check?area_name=Agege&carrier=MTN")
    assert first.status_code == 200
    seeded = first.json()
    assert seeded["is_demo"] is True
    assert seeded["report_count"] >= 3
    assert seeded["not_enough_data"] is False

    real = await demo_client.post(
        "/api/v1/reports",
        json={
            "carrier": "MTN",
            "issue_type": "no_signal",
            "lat": 6.6152,
            "lon": 3.3210,
            "area_name": "Agege",
        },
    )
    assert real.status_code == 201

    second = await demo_client.get("/api/v1/check?area_name=Agege&carrier=MTN")
    assert second.status_code == 200
    assert second.json()["is_demo"] is False
    assert second.json()["report_count"] == 1

    admin = await demo_client.get(
        "/api/v1/admin/status", headers={"X-Admin-Key": "test-admin"}
    )
    assert admin.status_code == 200
    status = admin.json()
    assert status["seed_report_count"] > 0
    assert status["real_report_count"] == 1
    assert status["demo_seed_active"] is False
    # Synthetic incidents must stop being counted once real data wins.
    assert status["active_incidents"] == 0
