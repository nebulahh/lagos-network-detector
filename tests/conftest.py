"""Shared fixtures: isolated SQLite DB, app lifespan, and HTTP client."""
from __future__ import annotations

import hashlib
import uuid
from datetime import datetime
from pathlib import Path

import pytest_asyncio
from httpx import ASGITransport, AsyncClient

FIXTURES = Path(__file__).parent / "fixtures"
TEST_DATA = Path(__file__).resolve().parent.parent / "pytest-data"
TEST_DATA.mkdir(parents=True, exist_ok=True)


def _set_common_env(monkeypatch, db_path: Path, demo: bool = False) -> None:
    monkeypatch.setenv("DATABASE_URL", "sqlite+aiosqlite:///" + db_path.as_posix())
    monkeypatch.setenv("DEMO_MODE", "true" if demo else "false")
    monkeypatch.setenv("SCHEDULER_ENABLED", "false")
    monkeypatch.setenv("TELEGRAM_MODE", "off")
    monkeypatch.setenv("REPORTER_HASH_SECRET", "test-secret")
    monkeypatch.setenv("ADMIN_API_KEY", "test-admin")
    monkeypatch.setenv("OPENCELLID_API_KEY", "")
    monkeypatch.setenv("NOMINATIM_ENABLED", "false")
    monkeypatch.setenv("NCC_MAX_RETRIES", "0")
    monkeypatch.setenv("LOG_LEVEL", "WARNING")
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "false")


async def _prepare():
    from app.config import get_settings
    from app.database import reset_engine

    get_settings.cache_clear()
    await reset_engine()


async def _cleanup():
    from app.config import get_settings
    from app.database import reset_engine

    await reset_engine()
    get_settings.cache_clear()


def _db_path(prefix: str) -> Path:
    return TEST_DATA / f"{prefix}-{uuid.uuid4().hex[:12]}.db"


def _remove_db(path: Path) -> None:
    for suffix in ("", "-wal", "-shm"):
        try:
            (path.parent / (path.name + suffix)).unlink(missing_ok=True)
        except OSError:
            pass


@pytest_asyncio.fixture
async def app_client(monkeypatch):
    await _prepare()
    db_path = _db_path("test")
    _set_common_env(monkeypatch, db_path, demo=False)
    from app.main import create_app

    app = create_app()
    try:
        async with app.router.lifespan_context(app):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                yield client
    finally:
        await _cleanup()
        _remove_db(db_path)


@pytest_asyncio.fixture
async def demo_client(monkeypatch):
    await _prepare()
    db_path = _db_path("demo")
    _set_common_env(monkeypatch, db_path, demo=True)
    from app.main import create_app

    app = create_app()
    try:
        async with app.router.lifespan_context(app):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                yield client
    finally:
        await _cleanup()
        _remove_db(db_path)


async def add_report(
    carrier: str,
    lat: float,
    lon: float,
    occurred_at: datetime,
    area_name: str,
    reporter: str = "seed-test",
    issue_type: str = "no_signal",
    is_seed: bool = False,
):
    """Insert a report directly, bypassing API rate limits for check tests."""
    from app.database import get_session_factory
    from app.models import Report
    from app.services.validation import make_grid_cell_id

    async with get_session_factory()() as session:
        session.add(
            Report(
                occurred_at=occurred_at,
                carrier=carrier,
                issue_type=issue_type,
                lat=round(lat, 3),
                lon=round(lon, 3),
                area_name=area_name,
                grid_cell_id=make_grid_cell_id(lat, lon),
                source_channel="web",
                reporter_hash=hashlib.sha256(reporter.encode()).hexdigest()[:32],
                is_seed=is_seed,
            )
        )
        await session.commit()
