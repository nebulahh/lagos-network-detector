"""Product metadata, configuration, and active incidents."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import (
    ATTRIBUTION_NCC,
    ATTRIBUTION_OPENCELLID,
    carrier_options,
    get_settings,
    issue_options,
)
from app.database import get_db
from app.schemas import MetaResponse
from app.services.data_mode import get_data_mode
from app.services.status import last_sync_map

router = APIRouter(tags=["meta"])


@router.get("/meta", response_model=MetaResponse, summary="Product metadata")
async def meta(db: AsyncSession = Depends(get_db)) -> MetaResponse:
    settings = get_settings()
    mode = await get_data_mode(db)
    return MetaResponse(
        app_name=settings.app_name,
        version=settings.app_version,
        demo_mode=settings.demo_mode,
        demo_seed_active=mode.include_seed and mode.seed_reports > 0,
        carriers=carrier_options(),
        issue_types=issue_options(),
        check_radius_km=settings.check_radius_km,
        timezone=settings.timezone,
        admin_key_required=settings.admin_key_required,
        privacy_contact_email=settings.privacy_contact_email,
        attribution_opencellid=ATTRIBUTION_OPENCELLID,
        attribution_ncc=ATTRIBUTION_NCC,
        last_sync=await last_sync_map(db),
    )
