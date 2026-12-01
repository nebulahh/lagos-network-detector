"""OpenCellID weekly tower ingestion.

Current API (verified 2026-10-27):
  GET https://opencellid.org/cell/getInArea
      ?key=...&BBOX=latmin,lonmin,latmax,lonmax&mcc=621&format=json&limit=50&offset=...

OpenCellID publishes a 1,000-credit daily allowance and recommends downloads
for bulk work. The job requires an explicit access-approval setting and also
enforces a per-run HTTP-request cap; that cap is not a credit guarantee.
"""
from __future__ import annotations

import logging
import math
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import LAGOS_BBOX, MCC_NIGERIA, MNC_TO_CARRIER, get_settings
from app.models import SyncLog, Tower
from app.services.validation import is_in_lagos
from app.timeutil import utcnow

logger = logging.getLogger(__name__)


def parse_opencellid_cells(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Validate and normalise a getInArea response."""
    if not isinstance(payload, dict):
        return []
    if payload.get("error"):
        raise ValueError(str(payload.get("error")))
    raw_cells = payload.get("cells")
    if not isinstance(raw_cells, list):
        return []

    parsed: list[dict[str, Any]] = []
    for cell in raw_cells:
        if not isinstance(cell, dict):
            continue
        try:
            lat = float(cell["lat"])
            lon = float(cell["lon"])
            cell_id = int(cell["cellid"])
            mcc = str(cell.get("mcc", MCC_NIGERIA))
            mnc = str(cell.get("mnc", ""))
        except (KeyError, TypeError, ValueError):
            continue
        if mcc != MCC_NIGERIA or mnc not in MNC_TO_CARRIER:
            continue
        if not is_in_lagos(lat, lon):
            continue
        try:
            range_m = int(cell["range"]) if cell.get("range") not in (None, "") else None
        except (TypeError, ValueError):
            range_m = None
        try:
            samples = int(cell["samples"]) if cell.get("samples") not in (None, "") else None
        except (TypeError, ValueError):
            samples = None
        parsed.append(
            {
                "cell_id": cell_id,
                "mcc": mcc,
                "mnc": mnc,
                "carrier": MNC_TO_CARRIER[mnc],
                "lat": lat,
                "lon": lon,
                "range_m": range_m,
                "samples": samples,
            }
        )
    return parsed


def _tiles() -> list[tuple[float, float, float, float]]:
    settings = get_settings()
    size = settings.opencellid_tile_degrees
    min_lat, max_lat = LAGOS_BBOX["min_lat"], LAGOS_BBOX["max_lat"]
    min_lon, max_lon = LAGOS_BBOX["min_lon"], LAGOS_BBOX["max_lon"]
    lat_steps = max(1, math.ceil((max_lat - min_lat) / size))
    lon_steps = max(1, math.ceil((max_lon - min_lon) / size))
    tiles: list[tuple[float, float, float, float]] = []
    for i in range(lat_steps):
        for j in range(lon_steps):
            y1 = min_lat + i * size
            x1 = min_lon + j * size
            tiles.append((y1, x1, min(y1 + size, max_lat), min(x1 + size, max_lon)))
    return tiles


async def _upsert_rows(
    session: AsyncSession,
    rows: list[dict[str, Any]],
    refreshed_at,
) -> None:
    if not rows:
        return
    values = [{**row, "last_refreshed": refreshed_at, "data_source": "opencellid"} for row in rows]
    insert = postgresql_insert if session.bind and session.bind.dialect.name == "postgresql" else sqlite_insert
    stmt = insert(Tower).values(values)
    stmt = stmt.on_conflict_do_update(
        index_elements=["cell_id", "mcc", "mnc"],
        set_={
            "carrier": stmt.excluded.carrier,
            "lat": stmt.excluded.lat,
            "lon": stmt.excluded.lon,
            "range_m": stmt.excluded.range_m,
            "samples": stmt.excluded.samples,
            "last_refreshed": stmt.excluded.last_refreshed,
            "data_source": stmt.excluded.data_source,
        },
    )
    await session.execute(stmt)


async def run_tower_job(session: AsyncSession, client: httpx.AsyncClient | None = None) -> dict[str, Any]:
    """Weekly job boundary: partial success is allowed."""
    settings = get_settings()
    started_at = utcnow()
    log = SyncLog(job_name="tower_ingest", started_at=started_at, status="running")
    session.add(log)
    await session.commit()

    if not settings.opencellid_api_key.strip():
        log.status = "skipped"
        log.finished_at = utcnow()
        log.error_message = "OPENCELLID_API_KEY is not configured."
        await session.commit()
        logger.info("tower_ingest skipped: no API key")
        return {"status": "skipped", "message": "Tower ingestion skipped: no OpenCellID key."}

    if not settings.opencellid_api_access_approved:
        log.status = "skipped"
        log.finished_at = utcnow()
        log.error_message = (
            "OpenCellID API access is not confirmed. Set "
            "OPENCELLID_API_ACCESS_APPROVED=true only after confirming "
            "contributor/whitelist access or another permitted access path."
        )
        await session.commit()
        logger.info("tower_ingest skipped: API access not confirmed")
        return {
            "status": "skipped",
            "message": "Tower ingestion skipped: confirm permitted OpenCellID API access first.",
        }

    owns_client = client is None
    if client is None:
        client = httpx.AsyncClient(timeout=settings.opencellid_timeout_seconds)

    requests_made = 0
    records: set[tuple[int, str, str]] = set()
    errors: list[str] = []
    budget_exhausted = False
    tiles = _tiles()

    try:
        for index, (lat1, lon1, lat2, lon2) in enumerate(tiles):
            offset = 0
            for _page in range(settings.opencellid_max_pages_per_tile):
                if requests_made >= settings.opencellid_max_requests:
                    budget_exhausted = True
                    break
                params = {
                    "key": settings.opencellid_api_key,
                    "BBOX": f"{lat1:.5f},{lon1:.5f},{lat2:.5f},{lon2:.5f}",
                    "mcc": MCC_NIGERIA,
                    "format": "json",
                    "limit": 50,
                    "offset": offset,
                }
                try:
                    response = await client.get(
                        f"{settings.opencellid_base_url.rstrip('/')}/cell/getInArea",
                        params=params,
                    )
                    requests_made += 1
                    response.raise_for_status()
                    payload = response.json()
                    raw_cells = payload.get("cells", []) if isinstance(payload, dict) else []
                    rows = parse_opencellid_cells(payload)
                    for row in rows:
                        records.add((row["cell_id"], row["mcc"], row["mnc"]))
                    await _upsert_rows(session, rows, utcnow())
                    if len(raw_cells) < 50:
                        break
                    offset += 50
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"tile {index}: {exc}"[:200])
                    logger.warning("OpenCellID tile %d failed: %s", index, exc)
                    break

            if budget_exhausted:
                break
            if index % 25 == 0:
                await session.commit()

        await session.commit()

        if errors and requests_made == 0:
            status = "error"
        elif errors or budget_exhausted:
            status = "partial"
        else:
            status = "success"

        log.status = status
        log.records_processed = len(records)
        log.finished_at = utcnow()
        notes = []
        if errors:
            notes.append(f"{len(errors)} tile error(s): " + "; ".join(errors[:3]))
        if budget_exhausted:
            notes.append(f"Request budget of {settings.opencellid_max_requests} exhausted.")
        log.error_message = " ".join(notes)[:1000] or None
        await session.commit()
        logger.info(
            "tower_ingest complete status=%s records=%d requests=%d",
            status,
            len(records),
            requests_made,
        )
        return {
            "status": status,
            "message": f"Tower ingestion {status}: {len(records)} cells, {requests_made} requests.",
            "records": len(records),
        }
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        log = await session.scalar(select(SyncLog).where(SyncLog.id == log.id))
        if log is None:
            log = SyncLog(job_name="tower_ingest", started_at=started_at, status="running")
            session.add(log)
        log.status = "error"
        log.finished_at = utcnow()
        log.error_message = str(exc)[:1000]
        await session.commit()
        logger.error("tower_ingest failed: %s", exc)
        return {"status": "error", "message": "Tower ingestion failed; previous data was kept."}
    finally:
        if owns_client:
            await client.aclose()
