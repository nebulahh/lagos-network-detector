from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.database import get_session_factory
from app.jobs.ncc import run_ncc_job
from app.jobs.towers import _tiles, _upsert_rows, parse_opencellid_cells, run_tower_job
from app.models import Incident, SyncLog, Tower
from app.timeutil import utcnow

FIXTURES = Path(__file__).parent / "fixtures"


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class FakeClient:
    def __init__(self, payloads):
        self.payloads = list(payloads)
        self.calls = 0

    async def get(self, *args, **kwargs):
        self.calls += 1
        payload = self.payloads.pop(0) if len(self.payloads) > 1 else self.payloads[0]
        if isinstance(payload, Exception):
            raise payload
        return FakeResponse(payload)


def ncc_payload():
    return json.loads((FIXTURES / "ncc_history.json").read_text(encoding="utf-8"))


def opencellid_payload():
    return json.loads((FIXTURES / "opencellid.json").read_text(encoding="utf-8"))


@pytest.mark.asyncio
async def test_ncc_job_upserts_and_resolves(app_client):
    async with get_session_factory()() as session:
        first = await run_ncc_job(session, client=FakeClient([ncc_payload()]))
        assert first["status"] == "success"
        assert first["records"] == 3

        total = await session.scalar(select(func.count(Incident.id)))
        active = await session.scalar(
            select(func.count(Incident.id)).where(Incident.is_active.is_(True))
        )
        assert total == 3
        assert active == 2

        empty = {"error": None, "data": {"active_incidents": [], "past_incidents": []}}
        second = await run_ncc_job(session, client=FakeClient([empty]))
        assert second["status"] == "success"
        active_after = await session.scalar(
            select(func.count(Incident.id)).where(Incident.is_active.is_(True))
        )
        assert active_after == 0

        log = await session.scalar(
            select(SyncLog).where(SyncLog.job_name == "ncc_ingest").order_by(SyncLog.id.desc())
        )
        assert log is not None
        assert log.status == "success"


@pytest.mark.asyncio
async def test_ncc_failure_keeps_last_good_data(app_client):
    async with get_session_factory()() as session:
        await run_ncc_job(session, client=FakeClient([ncc_payload()]))
        failed = await run_ncc_job(session, client=FakeClient([RuntimeError("portal down")]))
        assert failed["status"] == "error"
        active = await session.scalar(
            select(func.count(Incident.id)).where(Incident.is_active.is_(True))
        )
        assert active == 2


def test_opencellid_parsing_filters_bad_rows():
    rows = parse_opencellid_cells(opencellid_payload())
    assert len(rows) == 3
    assert {row["carrier"] for row in rows} == {"MTN", "Airtel", "T2"}
    mtn = next(row for row in rows if row["carrier"] == "MTN")
    assert mtn["mcc"] == "621"
    assert mtn["mnc"] == "30"


def test_lagos_tiling_is_bounded():
    tiles = _tiles()
    assert len(tiles) == 700
    for lat1, lon1, lat2, lon2 in tiles:
        assert lat1 < lat2 and lon1 < lon2
        assert 6.35 <= lat1 <= 6.71
        assert 3.09 <= lon1 <= 3.73


@pytest.mark.asyncio
async def test_tower_upsert_is_idempotent(app_client):
    rows = parse_opencellid_cells(opencellid_payload())
    async with get_session_factory()() as session:
        await _upsert_rows(session, rows, utcnow())
        await session.commit()
        await _upsert_rows(session, rows, utcnow())
        await session.commit()
        total = await session.scalar(select(func.count(Tower.id)))
        assert total == 3


@pytest.mark.asyncio
async def test_tower_job_skips_without_key(app_client):
    async with get_session_factory()() as session:
        result = await run_tower_job(session)
        assert result["status"] == "skipped"
        log = await session.scalar(
            select(SyncLog).where(SyncLog.job_name == "tower_ingest").order_by(SyncLog.id.desc())
        )
        assert log.status == "skipped"
        assert "OPENCELLID_API_KEY" in (log.error_message or "")


@pytest.mark.asyncio
async def test_tower_job_skips_unconfirmed_api_access(app_client, monkeypatch):
    from app.config import get_settings

    monkeypatch.setenv("OPENCELLID_API_KEY", "test-key")
    monkeypatch.setenv("OPENCELLID_API_ACCESS_APPROVED", "false")
    get_settings.cache_clear()
    client = FakeClient([opencellid_payload()])
    try:
        async with get_session_factory()() as session:
            result = await run_tower_job(session, client=client)
            assert result["status"] == "skipped"
            assert client.calls == 0
            log = await session.scalar(
                select(SyncLog)
                .where(SyncLog.job_name == "tower_ingest")
                .order_by(SyncLog.id.desc())
            )
            assert log.status == "skipped"
            assert "OPENCELLID_API_ACCESS_APPROVED" in (log.error_message or "")
    finally:
        get_settings.cache_clear()
