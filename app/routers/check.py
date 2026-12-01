"""Area checking, suggestions, resolution, and incident lookup."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings, normalize_carrier
from app.database import get_db
from app.schemas import (
    ActiveIncidentOut,
    AreaCheckResponse,
    AreaResolveResponse,
    AreaSuggestion,
)
from app.services.area_service import (
    CheckError,
    InvalidCarrier,
    InvalidLocation,
    check_area,
    suggestions_for,
)
from app.services.data_mode import get_data_mode
from app.services.geocoder import AreaNotFound, resolve_area_name
from app.services.incidents import active_incidents, incident_matches_area
from app.timeutil import ensure_utc

router = APIRouter(tags=["coverage"])


@router.get("/check", response_model=AreaCheckResponse, summary="Check an area and carrier")
async def check(
    carrier: str = Query(..., description="MTN, Airtel, Glo or T2"),
    area_name: str | None = Query(default=None, max_length=120),
    lat: float | None = Query(default=None, ge=-90, le=90),
    lon: float | None = Query(default=None, ge=-180, le=180),
    db: AsyncSession = Depends(get_db),
) -> AreaCheckResponse:
    if (lat is None) != (lon is None):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Provide both lat and lon, or use area_name.",
        )
    if normalize_carrier(carrier) is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Choose MTN, Airtel, Glo or T2.",
        )

    try:
        result = await check_area(db, carrier=carrier, area_name=area_name, lat=lat, lon=lon)
    except AreaNotFound as exc:
        suggestions = [a.to_dict() for a in exc.suggestions]
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "message": f"Could not find '{exc.query}' in Lagos. Try a nearby area.",
                "code": "AREA_NOT_FOUND",
                "suggestions": suggestions,
            },
        ) from exc
    except (InvalidCarrier, InvalidLocation) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except CheckError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return AreaCheckResponse(**result)


@router.get("/areas", response_model=list[AreaSuggestion], summary="Area autocomplete")
async def areas(
    q: str | None = Query(default=None, max_length=80),
    limit: int = Query(default=10, ge=1, le=50),
) -> list[AreaSuggestion]:
    rows = suggestions_for(q or "", limit=limit)
    return [AreaSuggestion(**row) for row in rows]


@router.get("/areas/resolve", response_model=AreaResolveResponse, summary="Resolve an area name")
async def resolve(
    q: str = Query(..., min_length=1, max_length=120),
    db: AsyncSession = Depends(get_db),
) -> AreaResolveResponse:
    try:
        resolved = await resolve_area_name(db, q)
    except AreaNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "message": f"Could not find '{exc.query}' in Lagos. Try a nearby area.",
                "code": "AREA_NOT_FOUND",
                "suggestions": [a.to_dict() for a in exc.suggestions],
            },
        ) from exc
    return AreaResolveResponse(
        name=resolved.name,
        lat=resolved.lat,
        lon=resolved.lon,
        source=resolved.source,
        suggestions=resolved.suggestions,  # type: ignore[arg-type]
    )


@router.get("/incidents", response_model=list[ActiveIncidentOut], summary="Active official incidents")
async def incidents(
    carrier: str | None = Query(default=None),
    area: str | None = Query(default=None, max_length=120),
    db: AsyncSession = Depends(get_db),
) -> list[ActiveIncidentOut]:
    mode = await get_data_mode(db)
    rows = await active_incidents(db, include_seed=mode.include_seed)
    canonical = normalize_carrier(carrier) if carrier else None
    output: list[ActiveIncidentOut] = []
    for row in rows:
        if canonical and row.carrier != canonical:
            continue
        if area and not incident_matches_area(row, area):
            continue
        output.append(
            ActiveIncidentOut(
                id=row.id,
                carrier=row.carrier,
                title=row.title,
                affected_area=row.affected_area,
                cause=row.cause,
                services=row.services,
                started_at=ensure_utc(row.started_at),
                expected_restoration=ensure_utc(row.expected_restoration),
                source=row.source,
            )
        )
    return output


@router.get("/config/radius")
async def radius_config() -> dict[str, float]:
    return {"radius_km": get_settings().check_radius_km}
