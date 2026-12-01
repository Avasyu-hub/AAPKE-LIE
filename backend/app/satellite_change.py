"""Satellite before/after at a photo's exact spot.

Free satellites see 10 m squares, so one house is 1-2 pixels: this cannot see a broken wall. What it
can show reliably is whether THAT SPOT changed after the disaster, which a fake claim cannot arrange:

  * flood      - water appeared (Copernicus GFM radar flood maps before vs after; Sentinel-2 water index)
  * fire       - the land burnt (Sentinel-2 burn ratio dropped: dNBR)
  * cyclone    - trees / crops flattened (vegetation index dropped), or water appeared
  * landslide  - vegetation replaced by bare earth or debris
  * earthquake, drought, hail - no reliable signal at 10 m: "not applicable" (other checks are used)

Sources (no account needed):
  * Sentinel-2 L2A cloud-optimised images, Element 84 Earth Search (AWS open data)
  * Copernicus GFM flood maps (see disaster_areas.gfm_check)

Only a ~50 m window around the point is read from each image (a few KB), never whole scenes.
"""
from __future__ import annotations

import asyncio
import logging
import math
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import httpx

log = logging.getLogger("aapke-liye.satellite")

EARTH_SEARCH = "https://earth-search.aws.element84.com/v1/search"
USER_AGENT = "AapkeLiye-relief/1.0 (+https://aapke-liye.onrender.com)"
WINDOW_M = 50               # radius read around the photo
BEFORE_DAYS = 75            # look this far back for a clear "before" image
AFTER_DAYS = 20             # and this far after the photo for an "after" image
MAX_CLOUD = 60              # scene cloud cover (%) worth trying; clouds at the spot are masked per pixel
VALID_SCL = {4, 5, 6, 7, 11}  # vegetation, bare soil, water, unclassified, snow (not cloud/shadow)

# change thresholds (standard values from the remote-sensing literature)
DNBR_BURNT = 0.27           # moderate burn severity (USGS FIREMON)
DNDVI_LOSS = 0.20           # clear vegetation loss
WATER_MNDWI = 0.10          # water present
DRY_MNDWI = 0.0

SIGNALS = {
    "flood": ["water_appeared"],
    "cyclone": ["vegetation_loss", "water_appeared"],
    "fire": ["burnt"],
    "landslide": ["vegetation_loss", "bare_ground"],
}

SIGNAL_TEXT = {
    "water_appeared": "Water appeared at this spot after the disaster date",
    "burnt": "The land at this spot burnt after the disaster date",
    "vegetation_loss": "Trees/crops at this spot were lost after the disaster date",
    "bare_ground": "Fresh bare earth or debris appeared at this spot",
}


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse(s: Any) -> Optional[datetime]:
    if not s:
        return None
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _read_window(href: str, lon: float, lat: float, radius_m: float):
    """Pixels within radius of the point from a cloud-optimised GeoTIFF (numpy array or None)."""
    import numpy as np
    import rasterio
    from rasterio.warp import transform as rio_transform
    from rasterio.windows import Window

    env = {"GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR", "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif",
           "GDAL_HTTP_TIMEOUT": "20", "AWS_NO_SIGN_REQUEST": "YES", "GDAL_HTTP_USERAGENT": USER_AGENT}
    with rasterio.Env(**env), rasterio.open(href) as ds:
        xs, ys = rio_transform("EPSG:4326", ds.crs, [lon], [lat])
        row, col = ds.index(xs[0], ys[0])
        res = abs(ds.res[0]) if ds.crs.is_projected else abs(ds.res[0]) * 111_320
        r = max(1, int(math.ceil(radius_m / res)))
        if not (-r <= row < ds.height + r and -r <= col < ds.width + r):
            return None
        data = ds.read(1, window=Window(col - r, row - r, 2 * r + 1, 2 * r + 1), boundless=True, fill_value=0)
    return data.astype("float64")


def _scale(asset: Dict[str, Any]):
    bands = asset.get("raster:bands") or [{}]
    return float(bands[0].get("scale", 0.0001)), float(bands[0].get("offset", 0.0))


def _scene_indices(item: Dict[str, Any], lon: float, lat: float) -> Optional[Dict[str, Any]]:
    """Median NDVI / NBR / MNDWI of the clear pixels around the point in one Sentinel-2 scene."""
    import numpy as np

    assets = item.get("assets") or {}
    need = ("red", "green", "nir", "swir16", "swir22", "scl")
    if not all(k in assets for k in need):
        return None
    scl = _read_window(assets["scl"]["href"], lon, lat, WINDOW_M)
    if scl is None or scl.size == 0:
        return None
    clear = np.isin(scl, list(VALID_SCL))
    if clear.mean() < 0.5:
        return {"clear": float(clear.mean())}  # too cloudy at the spot

    def band(name):
        arr = _read_window(assets[name]["href"], lon, lat, WINDOW_M)
        sc, off = _scale(assets[name])
        return arr * sc + off

    vals = {k: band(k) for k in ("red", "green", "nir", "swir16", "swir22")}

    def med(a, b):
        # 20 m bands (scl, swir) are half the size of 10 m bands: compare medians, not pixel by pixel
        m = (a - b) / np.where((a + b) == 0, 1e-6, a + b)
        return float(np.nanmedian(m))

    def masked(name):
        a = vals[name]
        if a.shape == scl.shape:
            return a[clear]
        return a.ravel()

    red, green, nir, sw16, sw22 = (np.nanmedian(masked(k)) for k in ("red", "green", "nir", "swir16", "swir22"))
    safe = lambda x, y: float((x - y) / (x + y)) if (x + y) else 0.0
    return {
        "date": item.get("properties", {}).get("datetime"),
        "clear": float(clear.mean()),
        "ndvi": round(safe(nir, red), 3),          # vegetation
        "nbr": round(safe(nir, sw22), 3),          # burn ratio
        "mndwi": round(safe(green, sw16), 3),      # water
        "brightness": round(float((red + green + nir) / 3), 3),
        "scene": item.get("id"),
    }


async def _search(client: httpx.AsyncClient, lon: float, lat: float, start: datetime, end: datetime) -> List[Dict]:
    body = {
        "collections": ["sentinel-2-l2a"],
        "intersects": {"type": "Point", "coordinates": [lon, lat]},
        "datetime": f"{_iso(start)}/{_iso(end)}",
        "query": {"eo:cloud_cover": {"lt": MAX_CLOUD}},
        "limit": 30,
    }
    r = await client.post(EARTH_SEARCH, json=body)
    r.raise_for_status()
    return r.json().get("features", [])


async def _best(items: List[Dict], lon: float, lat: float, prefer_late: bool) -> Optional[Dict[str, Any]]:
    """First scene (nearest the event) with a clear view of the spot; tries up to 4."""
    items = sorted(items, key=lambda f: f.get("properties", {}).get("datetime", ""), reverse=prefer_late)
    items = sorted(items, key=lambda f: f.get("properties", {}).get("eo:cloud_cover", 100) > 30)  # clearer first
    for it in items[:4]:
        try:
            got = await asyncio.to_thread(_scene_indices, it, lon, lat)
        except Exception as e:
            log.info("Sentinel-2 read failed for %s: %s", it.get("id"), e)
            continue
        if got and "ndvi" in got:
            return got
    return None


async def check_spot(lat: float, lon: float, photo_at: datetime, event_start: Optional[datetime],
                     disaster_type: Optional[str]) -> Dict[str, Any]:
    """Did this exact spot change after the disaster, the way that disaster changes land?"""
    dt = (disaster_type or "").lower()
    now = datetime.now(timezone.utc)
    out: Dict[str, Any] = {"disaster_type": disaster_type, "checked_at": _iso(now), "signals": [], "lat": lat, "lon": lon}
    if dt not in SIGNALS:
        out.update(status="not_applicable",
                   summary="Free satellite images cannot show this kind of damage at 10 m (other checks are used)")
        return out
    ref = event_start or (photo_at - timedelta(days=3))
    ref = min(ref, photo_at)
    before_win = (ref - timedelta(days=BEFORE_DAYS), ref - timedelta(days=1))
    after_win = (ref, min(now, photo_at + timedelta(days=AFTER_DAYS)))

    gfm_before = gfm_after = None
    async with httpx.AsyncClient(timeout=30, headers={"User-Agent": USER_AGENT}) as client:
        try:
            items_b, items_a = await asyncio.gather(
                _search(client, lon, lat, *before_win), _search(client, lon, lat, *after_win))
            before, after = await asyncio.gather(_best(items_b, lon, lat, True), _best(items_a, lon, lat, False))
        except Exception as e:
            log.info("Sentinel-2 search failed: %s", e)
            before = after = None
            out["error"] = str(e)[:200]
        if "water_appeared" in SIGNALS[dt]:
            from . import disaster_areas
            try:
                gfm_after = await disaster_areas.gfm_check(client, lon, lat, photo_at)
                gfm_before = await disaster_areas.gfm_check(client, lon, lat, ref - timedelta(days=14))
            except Exception as e:
                log.info("GFM before/after failed: %s", e)
    out["before"], out["after"] = before, after
    if gfm_after is not None:
        out["satellite_flood"] = {
            "after_flooded": gfm_after.get("flooded"), "after_date": gfm_after.get("date"),
            "before_flooded": (gfm_before or {}).get("flooded"), "before_date": (gfm_before or {}).get("date"),
        }

    signals: List[str] = []
    if before and after:
        out["change"] = {
            "ndvi": round(after["ndvi"] - before["ndvi"], 3),
            "nbr": round(after["nbr"] - before["nbr"], 3),
            "mndwi": round(after["mndwi"] - before["mndwi"], 3),
        }
        if before["mndwi"] < DRY_MNDWI and after["mndwi"] > WATER_MNDWI:
            signals.append("water_appeared")
        if before["nbr"] - after["nbr"] > DNBR_BURNT:
            signals.append("burnt")
        if before["ndvi"] - after["ndvi"] > DNDVI_LOSS:
            signals.append("vegetation_loss")
            if after["brightness"] > before["brightness"] * 1.15 and after["mndwi"] < WATER_MNDWI:
                signals.append("bare_ground")
    sf = out.get("satellite_flood") or {}
    if sf.get("after_flooded") and sf.get("before_flooded") is not True and "water_appeared" not in signals:
        signals.append("water_appeared")
    out["signals"] = [{"signal": s, "text": SIGNAL_TEXT[s]} for s in signals]
    fits = [s for s in signals if s in SIGNALS[dt]]

    if fits:
        out.update(status="changed", summary="; ".join(SIGNAL_TEXT[s] for s in fits))
    elif (before and after) or sf.get("after_flooded") is False:
        out.update(status="no_change",
                   summary=f"No {dt} change visible at this spot from space (water may have gone down before the pass, or the damage is too small)")
    elif not after and (now - photo_at) < timedelta(days=AFTER_DAYS):
        out.update(status="waiting", summary="Waiting for a clear satellite image after the disaster (checked again automatically)")
    else:
        out.update(status="unavailable", summary="No clear satellite image of this spot (clouds or no pass)")
    return out
