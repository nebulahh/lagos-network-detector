"""Deterministic demo data for NetWatch Lagos.

The seed is intentionally opinionated so a cold-start demo shows every product
state: a structural weak spot, a temporary burst, an official outage, and a
genuinely sparse area. Reports are always `is_seed=true`; they are ignored once
real reports exist, and the UI always labels them.
"""
from __future__ import annotations

import asyncio
import hashlib
import random
from datetime import timedelta

from sqlalchemy import func, select

from app.config import get_settings
from app.database import get_session_factory, init_db
from app.models import Incident, Report
from app.services.gazetteer import area_by_slug
from app.services.validation import make_grid_cell_id
from app.timeutil import utcnow

# (area slug, carrier, day offsets, issue cycle)
_PATTERNS: tuple[tuple[str, str, tuple[float, ...]], ...] = (
    ("agege", "MTN", (0.2, 0.6, 1.1, 3.8, 7.2, 10.8, 14.5, 18.2, 22.6, 26.1)),
    ("lekki-phase-1", "Airtel", (0.15, 0.4, 0.7, 0.9, 1.1, 1.6, 1.9, 2.3)),
    ("ikeja", "Glo", (15.0, 19.0, 23.0, 27.0)),
    ("yaba", "T2", (1.2, 6.3)),
    ("oshodi", "Airtel", (0.2, 0.5, 1.0, 2.0, 3.2)),
    ("apapa", "Glo", (3.2, 6.5, 8.8, 11.2, 14.4, 20.6, 25.1)),
    ("lagos-island", "MTN", (1.0, 4.2, 8.4, 13.7, 18.1, 22.5, 26.2)),
    ("surulere", "MTN", (2.1, 3.3, 4.4, 6.2)),
    ("alimosho", "T2", (1.1, 2.5)),
    ("victoria-island", "Airtel", (3.4, 10.2, 17.5)),
    ("yaba", "Glo", (5.2, 12.4, 20.1)),
    ("ikorodu", "MTN", (4.1, 9.1, 17.2, 25.3)),
    ("agege", "Airtel", (4.0, 11.0, 19.0)),
    ("oshodi", "T2", (2.2, 9.4)),
    ("lekki-phase-1", "Glo", (0.6, 1.8)),
)

_ISSUES = ("no_signal", "no_data", "both", "weak")
_INCIDENTS = (
    {
        "external_id": "seed-active-airtel-lekki",
        "carrier": "Airtel",
        "title": "Airtel - Fibre Cut in Lagos (Lekki, Ajah) affecting Data services",
        "affected_area": "Lagos (Lekki, Ajah)",
        "cause": "Fibre cut",
        "services": "Data",
        "active": True,
        "started_hours_ago": 7,
        "restoration_hours": 6,
    },
    {
        "external_id": "seed-active-mtn-lagos-island",
        "carrier": "MTN",
        "title": "MTN - Power Outage in Lagos (Lagos Island, Victoria Island) affecting Voice, Data services",
        "affected_area": "Lagos (Lagos Island, Victoria Island)",
        "cause": "Power outage",
        "services": "Voice, Data",
        "active": True,
        "started_hours_ago": 3,
        "restoration_hours": 10,
    },
    {
        "external_id": "seed-resolved-mtn-agege",
        "carrier": "MTN",
        "title": "MTN - Power Outage in Lagos (Agege, Ikeja) affecting Voice, Data services",
        "affected_area": "Lagos (Agege, Ikeja)",
        "cause": "Power outage",
        "services": "Voice, Data",
        "active": False,
        "started_hours_ago": 120,
        "restoration_hours": 0,
    },
)


async def seed_demo_data(force: bool = False) -> int:
    """Seed demo data once. Returns the number of reports created."""
    settings = get_settings()
    if not settings.demo_mode and not force:
        return 0

    factory = get_session_factory()
    async with factory() as session:
        real_count = int(
            await session.scalar(select(func.count(Report.id)).where(Report.is_seed.is_(False))) or 0
        )
        seed_count = int(
            await session.scalar(select(func.count(Report.id)).where(Report.is_seed.is_(True))) or 0
        )
        if real_count > 0 or seed_count > 0:
            return 0

        now = utcnow()
        rng = random.Random(20261027)
        created = 0
        report_index = 0

        # Synthetic official incidents (clearly source="seed").
        for spec in _INCIDENTS:
            started = now - timedelta(hours=spec["started_hours_ago"])
            active = bool(spec["active"])
            resolved = None if active else now - timedelta(hours=24)
            expected = (
                now + timedelta(hours=spec["restoration_hours"])
                if active and spec.get("restoration_hours")
                else None
            )
            session.add(
                Incident(
                    external_id=spec["external_id"],
                    carrier=spec["carrier"],
                    title=spec["title"],
                    affected_area=spec["affected_area"],
                    cause=spec["cause"],
                    services=spec["services"],
                    started_at=started,
                    expected_restoration=expected,
                    resolved_at=resolved,
                    is_active=active,
                    source="seed",
                )
            )

        for area_slug, carrier, offsets in _PATTERNS:
            area = area_by_slug(area_slug)
            if area is None:
                continue
            for offset in offsets:
                issue = _ISSUES[report_index % len(_ISSUES)]
                report_index += 1
                jitter_lat = rng.uniform(-0.0038, 0.0038)
                jitter_lon = rng.uniform(-0.0038, 0.0038)
                lat = round(area.lat + jitter_lat, 3)
                lon = round(area.lon + jitter_lon, 3)
                occurred = now - timedelta(days=offset, hours=rng.uniform(0, 5))
                created_at = min(now, occurred + timedelta(minutes=8))
                digest = hashlib.sha256(f"seed-{area_slug}-{carrier}-{report_index}".encode()).hexdigest()[:32]
                session.add(
                    Report(
                        occurred_at=occurred,
                        created_at=created_at,
                        is_retrospective=False,
                        carrier=carrier,
                        issue_type=issue,
                        lat=lat,
                        lon=lon,
                        area_name=area.name,
                        grid_cell_id=make_grid_cell_id(lat, lon),
                        source_channel="seed",
                        reporter_hash=digest,
                        is_seed=True,
                    )
                )
                created += 1

        await session.commit()

        # Materialise scores immediately so the demo is useful on first load.
        from app.jobs.scoring_job import run_scoring_job

        await run_scoring_job(session)

    return created


async def _main() -> None:
    await init_db()
    count = await seed_demo_data()
    if count:
        print(f"Seeded {count} demo reports.")
    else:
        print("Nothing seeded (demo mode off, or reports already exist).")


if __name__ == "__main__":
    asyncio.run(_main())
