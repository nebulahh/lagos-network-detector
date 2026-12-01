"""Demo/seed data-mode helpers.

The rule is simple and global: if demo mode is on and there are no real reports
in the window, seed data may be shown. As soon as one real report exists, seed
data is ignored everywhere. This prevents mixing simulated and real evidence.
"""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Report


@dataclass(frozen=True)
class DataMode:
    include_seed: bool
    real_reports: int
    seed_reports: int


async def get_data_mode(session: AsyncSession, since=None) -> DataMode:
    real_stmt = select(func.count(Report.id)).where(Report.is_seed.is_(False))
    seed_stmt = select(func.count(Report.id)).where(Report.is_seed.is_(True))
    if since is not None:
        real_stmt = real_stmt.where(Report.occurred_at >= since)
        seed_stmt = seed_stmt.where(Report.occurred_at >= since)
    real_count = int(await session.scalar(real_stmt) or 0)
    seed_count = int(await session.scalar(seed_stmt) or 0)
    return DataMode(
        include_seed=get_settings().demo_mode and real_count == 0,
        real_reports=real_count,
        seed_reports=seed_count,
    )
