"""Live disaster areas (public data): status, refresh, map layer and a point check.
See disaster_areas.py for the sources and how the check works."""
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from .. import disaster_areas

router = APIRouter(prefix="/disasters", tags=["disasters"])


@router.get("/status")
async def status():
    """When each live feed was last read, any error, and how many areas are active."""
    await disaster_areas.ensure_fresh(wait_if_empty=False)
    return disaster_areas._status() or {"last_run": None, "note": "first refresh is starting"}


@router.get("/refresh")
async def refresh():
    """Starts reading the live feeds in the background if the data is older than the refresh
    interval (called every 30 min by a scheduled GitHub workflow, so the map stays current) and
    answers at once. Never refreshes more often than the interval."""
    await disaster_areas.ensure_fresh(wait_if_empty=False)
    return disaster_areas._status() or {"last_run": None, "note": "first refresh is starting"}


@router.get("/areas.geojson")
async def areas(days: int = Query(14, ge=1, le=60), hazard: Optional[str] = None):
    """Affected areas from the live feeds, for the map."""
    await disaster_areas.ensure_fresh()
    return disaster_areas.areas_geojson(days=days, hazard=hazard)


@router.get("/flood-scenes")
async def flood_scenes(days: int = Query(7, ge=1, le=30)):
    """Recent Copernicus satellite flood maps over India that found flooding (map overlay tiles)."""
    return {"scenes": await disaster_areas.gfm_scenes(days=days)}


@router.get("/check")
async def check(
    lat: float = Query(..., ge=-90, le=90),
    lon: float = Query(..., ge=-180, le=180),
    at: Optional[str] = None,
    disaster_type: Optional[str] = None,
):
    """Is this point inside a live affected area of this disaster type around this time?"""
    when = None
    if at:
        try:
            when = datetime.fromisoformat(at.replace("Z", "+00:00"))
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
        except ValueError:
            raise HTTPException(422, "at must be an ISO date/time")
    return await disaster_areas.check_point(lat, lon, when, disaster_type)
