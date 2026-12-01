"""SQLite/SQLAlchemy setup and session management."""
from __future__ import annotations

import logging
from collections.abc import AsyncGenerator
from typing import Any

from sqlalchemy import event, inspect
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.config import get_settings

logger = logging.getLogger(__name__)

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


def _engine_kwargs(url: str) -> dict[str, Any]:
    kwargs: dict[str, Any] = {"echo": get_settings().debug, "pool_pre_ping": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
    elif url.startswith(("postgres://", "postgresql://", "postgresql+asyncpg://")):
        parsed = make_url(url)
        query = dict(parsed.query)
        sslmode = query.pop("sslmode", None)
        # Neon includes these libpq options in its connection URL. asyncpg
        # uses `ssl` and does not accept libpq's `sslmode` or `channel_binding`.
        query.pop("channel_binding", None)
        kwargs["connect_args"] = (
            {"ssl": True} if sslmode in {"require", "verify-ca", "verify-full"} else {}
        )
        kwargs["url"] = parsed.set(drivername="postgresql+asyncpg", query=query)
    return kwargs


def get_engine() -> AsyncEngine:
    """Return (creating if needed) the async engine."""
    global _engine
    if _engine is None:
        settings = get_settings()
        engine_kwargs = _engine_kwargs(settings.database_url)
        engine_url = engine_kwargs.pop("url", settings.database_url)
        _engine = create_async_engine(engine_url, **engine_kwargs)

        if settings.database_url.startswith("sqlite"):

            @event.listens_for(_engine.sync_engine, "connect")
            def _set_sqlite_pragmas(dbapi_connection, _connection_record):  # type: ignore[no-untyped-def]
                cursor = dbapi_connection.cursor()
                try:
                    cursor.execute("PRAGMA journal_mode=WAL")
                    cursor.execute("PRAGMA synchronous=NORMAL")
                    cursor.execute("PRAGMA busy_timeout=5000")
                    cursor.execute("PRAGMA foreign_keys=ON")
                finally:
                    cursor.close()

    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """Return (creating if needed) the async session factory."""
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(
            bind=get_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )
    return _session_factory


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency that yields a session and handles commit/rollback."""
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def init_db() -> None:
    """Create all tables. Safe to call on every startup (MVP migration story)."""
    from app import models  # noqa: F401  (register models on Base.metadata)

    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.run_sync(_add_signal_columns)
    logger.info("Database tables created/verified")


def _add_signal_columns(sync_connection) -> None:  # type: ignore[no-untyped-def]
    """Add optional Android readings to databases created before the prototype."""
    columns = {column["name"] for column in inspect(sync_connection).get_columns("reports")}
    for name, sql_type in (
        ("signal_dbm", "INTEGER"),
        ("signal_level", "INTEGER"),
        ("radio_technology", "VARCHAR(12)"),
    ):
        if name not in columns:
            sync_connection.exec_driver_sql(f"ALTER TABLE reports ADD COLUMN {name} {sql_type}")


async def reset_engine() -> None:
    """Dispose and forget the current engine. Used by tests and scripts."""
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _session_factory = None
