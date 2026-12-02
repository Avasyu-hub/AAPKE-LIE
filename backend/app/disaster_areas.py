"""Live disaster areas: where a disaster is actually happening, from live official feeds.

Nothing here is drawn in advance. Every 30 minutes (and on demand) the server reads:

  * NDMA SACHET   - every official Indian alert (IMD, CWC, INCOIS, GSI, state SDMAs) with the exact
                    polygon of the area it covers. No key.
  * GDACS         - UN/EU global disaster alerts: earthquakes, cyclones, floods, wildfires, droughts,
                    with affected-area polygons. No key.
  * USGS          - earthquakes in and around India within minutes; the strong-shaking zone is
                    estimated from the magnitude. No key.
  * NASA FIRMS    - fire hotspots seen by satellites several times a day. Free map key (FIRMS_MAP_KEY).
  * Copernicus GFM- satellite (Sentinel-1 radar) flood maps, within ~8 hours of each pass. No key.
                    Not stored as shapes: the flood map pixels at a photo's location are read directly.

Each area is saved with its source, type, time window and shape. A photo's GPS + time (proven by the
in-app camera) is then tested against the areas of the reported disaster type that were active
around that time:

    inside        - inside a live affected area
    near          - within 2 km of one (map edges are approximate)
    outside       - live data exists for this disaster around that time, but not at this spot
                    (never an automatic rejection: the officer reviews it)
    pending       - no live map for this disaster type yet (e.g. the satellite has not passed);
                    checked again automatically
    no_live_data  - no live source covers this kind of event (e.g. a single house fire)
"""
from __future__ import annotations

import asyncio
import csv
import io
import json
import logging
import math
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

import httpx
from shapely.geometry import MultiPolygon, Point, Polygon, mapping, shape
from shapely.ops import transform as shp_transform
from shapely.ops import unary_union

from . import config
from .db import db

log = logging.getLogger("aapke-liye.disasters")

INDIA_BBOX = (67.5, 5.5, 98.0, 37.5)  # west, south, east, north (with neighbours' border areas)
NEAR_KM = 2.0
KEEP_DAYS = 60                        # areas older than this are removed
PHOTO_AFTER_DAYS = 30                 # damage photos may be taken up to this long after an event ends
PENDING_DAYS = 7                      # how long to wait for a live map before "no live data"
MAX_GEOMETRY_CHARS = 250_000          # Firestore documents are limited to 1 MB
FEED_TIMEOUT_S = 240                  # one slow feed must not hold up the others
SACHET_PER_RUN = 40                   # new alerts processed per refresh (keeps one run short)
USER_AGENT = "AapkeLiye-relief/1.0 (+https://aapke-liye.onrender.com)"

SOURCES = ["SACHET", "GDACS", "USGS", "NASA FIRMS", "Copernicus GFM"]

# Which live area types count as evidence for each disaster type a claimant reports.
CLAIM_HAZARDS: Dict[str, set] = {
    "flood": {"flood", "tsunami"},
    "cyclone": {"cyclone", "tsunami", "flood"},
    "earthquake": {"earthquake"},
    "fire": {"fire"},
    "landslide": {"landslide"},
    "drought": {"drought"},
    "hail": {"hail", "cyclone"},
}
ALL_HAZARDS = {"flood", "cyclone", "earthquake", "fire", "landslide", "drought", "hail", "tsunami"}

# SACHET alert words (English event name + headline) -> area types. Alerts that match none
# (fog, cold wave, heat wave, air quality...) are not disasters this app handles and are skipped.
SACHET_KEYWORDS: List[Tuple[str, Tuple[str, ...]]] = [
    ("flood", ("flood", "inundation", "heavy rain", "heavy rainfall", "very heavy", "extremely heavy",
               "cloudburst", "cloud burst", "rising water", "water level", "dam ")),
    ("landslide", ("landslide", "landslip", "mudslide", "debris flow", "avalanche", "cloudburst",
                   "cloud burst", "extremely heavy", "very heavy")),
    ("cyclone", ("cyclone", "cyclonic", "depression", "deep depression", "storm", "squall", "gale",
                 "strong wind", "gusty wind")),
    ("tsunami", ("tsunami", "storm surge", "high wave", "swell surge", "coastal flooding")),
    ("earthquake", ("earthquake",)),
    ("fire", ("forest fire", "wildfire", "fire")),
    ("drought", ("drought",)),
    ("hail", ("hail", "thunderstorm", "lightning")),
]

GDACS_TYPES = {"EQ": "earthquake", "TC": "cyclone", "FL": "flood", "WF": "fire", "DR": "drought"}

# Estimated radius of strong shaking (intensity VI and above) by magnitude. Approximate, labelled so.
QUAKE_RADIUS_KM = [(4.5, 10), (5.0, 20), (5.5, 35), (6.0, 60), (6.5, 100), (7.0, 150), (7.5, 220), (8.0, 300)]

SOURCE_LABEL = {
    "warning": "official alert area",
    "observed": "observed by satellite",
    "estimated": "estimated from the event",
}


# ----------------------------------------------------------------------------- helpers
def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: Optional[datetime]) -> Optional[str]:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z") if dt else None


def _parse_time(value: Any) -> Optional[datetime]:
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000.0, tz=timezone.utc)
    s = str(value).strip()
    for fmt in ("%a, %d %b %Y %H:%M:%S %Z", "%a, %d %b %Y %H:%M:%S %z"):
        try:
            dt = datetime.strptime(s, fmt)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _km_projector(lat0: float):
    """Local flat projection in km around a latitude (good to a few % over tens of km)."""
    kx = 111.32 * math.cos(math.radians(lat0))
    ky = 110.57
    return lambda x, y, z=None: (x * kx, y * ky)


def distance_km(geom, lon: float, lat: float) -> float:
    proj = _km_projector(lat)
    return shp_transform(proj, geom).distance(shp_transform(proj, Point(lon, lat)))


def circle(lon: float, lat: float, radius_km: float, segments: int = 32) -> Polygon:
    kx = 111.32 * math.cos(math.radians(lat))
    pts = [
        (lon + radius_km * math.cos(2 * math.pi * i / segments) / kx,
         lat + radius_km * math.sin(2 * math.pi * i / segments) / 110.57)
        for i in range(segments)
    ]
    return Polygon(pts)


def _valid(geom):
    """Repairs self-crossing or badly ordered shapes (common in public feeds)."""
    if geom is None or geom.is_empty or geom.is_valid:
        return geom
    try:
        from shapely.validation import make_valid
        geom = make_valid(geom)
    except Exception:
        geom = geom.buffer(0)
    if geom.geom_type not in ("Polygon", "MultiPolygon"):
        parts = [g for g in getattr(geom, "geoms", [geom]) if g.geom_type in ("Polygon", "MultiPolygon")]
        geom = unary_union(parts) if parts else None
    return geom


def _union(geoms):
    """Joins shapes; repairs them first, and if joining still fails keeps them as separate parts."""
    geoms = [g for g in (_valid(g) for g in geoms) if g is not None and not g.is_empty]
    if not geoms:
        return None
    try:
        return unary_union(geoms)
    except Exception:
        try:
            return unary_union([g.buffer(0) for g in geoms])
        except Exception:
            polys = [pp for g in geoms for pp in getattr(g, "geoms", [g]) if pp.geom_type == "Polygon"]
            return MultiPolygon(polys) if polys else None


def _clean(geom):
    if geom is None or geom.is_empty:
        return None
    if not geom.is_valid:
        geom = _valid(geom)
        if geom is None or geom.is_empty:
            return None
    if geom.geom_type not in ("Polygon", "MultiPolygon"):
        geom = unary_union([g for g in getattr(geom, "geoms", [geom]) if g.geom_type in ("Polygon", "MultiPolygon")])
    return None if geom is None or geom.is_empty else geom


SIMPLIFY_DEG = 0.0008  # ~80 m: far finer than any alert or satellite edge, keeps shapes small


def _round_coords(obj):
    if isinstance(obj, (list, tuple)):
        if obj and isinstance(obj[0], (int, float)):
            return [round(obj[0], 5), round(obj[1], 5)]
        return [_round_coords(o) for o in obj]
    return obj


def _compact(geom) -> str:
    """GeoJSON text small enough for one database document (coordinates rounded to ~1 m)."""
    def dump(g):
        m = mapping(g)
        return json.dumps({"type": m["type"], "coordinates": _round_coords(m["coordinates"])}, separators=(",", ":"))

    text = dump(geom)
    tol = SIMPLIFY_DEG * 2
    while len(text) > MAX_GEOMETRY_CHARS and tol < 0.2:
        g = _clean(geom.simplify(tol, preserve_topology=False))
        if g is not None:
            text = dump(g)
        tol *= 2
    return text


def _quake_radius(mag: float) -> float:
    pts = QUAKE_RADIUS_KM
    if mag <= pts[0][0]:
        return pts[0][1]
    for (m1, r1), (m2, r2) in zip(pts, pts[1:]):
        if mag <= m2:
            return r1 + (r2 - r1) * (mag - m1) / (m2 - m1)
    return pts[-1][1]


def sachet_hazards(text: str) -> List[str]:
    t = f" {text.lower()} "
    out = []
    for h, words in SACHET_KEYWORDS:
        # a thunderstorm is not a cyclone, and "fire brigade" in advice text is not a fire
        tt = t.replace("thunderstorm", " ") if h == "cyclone" else t
        tt = tt.replace("fire brigade", " ").replace("fire service", " ") if h == "fire" else tt
        if any(w in tt for w in words):
            out.append(h)
    return out


def parse_cap_polygons(text: str) -> List[Polygon]:
    """CAP polygons: "lat,lon lat,lon ..." (first point repeated at the end)."""
    polys = []
    for body in re.findall(r"<(?:\w+:)?polygon>\s*([^<]+?)\s*</(?:\w+:)?polygon>", text):
        pts = []
        for pair in body.split():
            try:
                la, lo = pair.split(",")[:2]
                pts.append((float(lo), float(la)))
            except ValueError:
                continue
        if len(pts) >= 4:
            p = _clean(Polygon(pts).simplify(SIMPLIFY_DEG, preserve_topology=False))
            if p is not None:
                polys.append(p)
    return polys


def parse_cap_alert(xml_text: str) -> Dict[str, Any]:
    """Key facts from a CAP 1.2 alert, preferring the English info block."""
    root = ET.fromstring(xml_text.encode("utf-8") if isinstance(xml_text, str) else xml_text)

    def local(tag: str) -> str:
        return tag.rsplit("}", 1)[-1]

    def child(el, name):
        for c in el:
            if local(c.tag) == name:
                return c
        return None

    def text(el, name):
        c = child(el, name) if el is not None else None
        return (c.text or "").strip() if c is not None and c.text else ""

    infos = [c for c in root if local(c.tag) == "info"]
    info = next((i for i in infos if text(i, "language").lower().startswith("en")), infos[0] if infos else None)
    area_desc, polygon_url, cap_polygons = [], None, []
    for i in infos or []:
        for c in i:
            if local(c.tag) == "parameter" and text(c, "valueName").lower() == "polygon url":
                polygon_url = polygon_url or text(c, "value")
            if local(c.tag) == "area":
                d = text(c, "areaDesc")
                if d and d not in area_desc:
                    area_desc.append(d)
                for p in c:
                    if local(p.tag) == "polygon" and p.text:
                        cap_polygons.append(p.text.strip())
    return {
        "identifier": text(root, "identifier"),
        "sender": text(root, "sender"),
        "sent": text(root, "sent"),
        "event": text(info, "event"),
        "headline": text(info, "headline"),
        "severity": text(info, "severity"),
        "urgency": text(info, "urgency"),
        "certainty": text(info, "certainty"),
        "onset": text(info, "onset") or text(info, "effective"),
        "expires": text(info, "expires"),
        "area_desc": "; ".join(area_desc),
        "polygon_url": polygon_url,
        "cap_polygons": cap_polygons,
    }


# ----------------------------------------------------------------------------- in-memory index
class _Index:
    def __init__(self):
        self.loaded = False
        self.areas: Dict[str, Dict[str, Any]] = {}   # id -> record (with "_geom")

    def load(self):
        if self.loaded:
            return
        for rec in db.list_disaster_areas():
            self._add(rec)
        self.loaded = True

    def _add(self, rec: Dict[str, Any]):
        try:
            rec = dict(rec)
            rec["_geom"] = shape(json.loads(rec["geometry_json"]))
            rec["_start"] = _parse_time(rec.get("start"))
            rec["_end"] = _parse_time(rec.get("end")) or ((rec["_start"] or _now()) + timedelta(days=7))
            self.areas[rec["id"]] = rec
        except Exception as e:  # a damaged record must not break checks
            log.warning("Skipping disaster area %s: %s", rec.get("id"), e)

    def put(self, rec: Dict[str, Any]):
        db.save_disaster_area(rec["id"], rec)
        self._add(rec)

    def drop(self, area_id: str):
        db.delete_disaster_area(area_id)
        self.areas.pop(area_id, None)


INDEX = _Index()
_refresh_lock = asyncio.Lock()
_STATUS_KEY = "disaster_feeds"


def _status() -> Dict[str, Any]:
    return db.get_meta(_STATUS_KEY)


def _record(rec_id: str, source: str, hazards: Iterable[str], title: str, kind: str, geom,
            start: Optional[datetime], end: Optional[datetime], **extra) -> Optional[Dict[str, Any]]:
    geom = _clean(geom)
    if geom is None:
        return None
    minx, miny, maxx, maxy = geom.bounds
    return {
        "id": rec_id,
        "source": source,
        "hazards": sorted(set(hazards)),
        "title": title[:300],
        "kind": kind,  # warning | observed | estimated
        "start": _iso(start),
        "end": _iso(end),
        "bbox": [round(minx, 5), round(miny, 5), round(maxx, 5), round(maxy, 5)],
        "geometry_json": _compact(geom),
        "fetched_at": _iso(_now()),
        **{k: v for k, v in extra.items() if v not in (None, "")},
    }


# ----------------------------------------------------------------------------- feeds
async def fetch_sachet(client: httpx.AsyncClient) -> List[Dict[str, Any]]:
    rss = await client.get("https://sachet.ndma.gov.in/cap_public_website/rss/rss_india.xml")
    rss.raise_for_status()
    root = ET.fromstring(rss.content)
    items = []
    for it in root.iter("item"):
        guid = (it.findtext("guid") or "").strip()
        link = (it.findtext("link") or "").strip()
        if guid and link and f"sachet:{guid}" not in INDEX.areas:
            items.append((guid, link, (it.findtext("category") or "").strip()))

    sem = asyncio.Semaphore(2)  # small server: two alerts at a time
    out: List[Dict[str, Any]] = []

    async def one(guid: str, link: str, category: str):
        async with sem:
            try:
                cap = parse_cap_alert((await client.get(link)).text)
            except Exception as e:
                log.info("SACHET alert %s unreadable: %s", guid, e)
                return
            hazards = sachet_hazards(f"{cap['event']} {cap['headline']}")
            if not hazards:
                return  # fog, cold wave, heat, air quality...: not a damage event
            text = "".join(f"<polygon>{p}</polygon>" for p in cap["cap_polygons"])
            if not cap["cap_polygons"] and cap["polygon_url"]:
                try:
                    text = (await client.get(cap["polygon_url"])).text
                except Exception as e:
                    log.info("SACHET polygons for %s unreadable: %s", guid, e)
                    return
            start = _parse_time(cap["onset"]) or _parse_time(cap["sent"])

            def build():
                polys = parse_cap_polygons(text)
                if not polys:
                    return None
                return _record(
                    f"sachet:{guid}", "SACHET", hazards,
                    f"{cap['event'] or category} — {cap['area_desc'] or cap['sender']}", "warning",
                    _union(polys), start, _parse_time(cap["expires"]),
                    severity=cap["severity"], sender=cap["sender"], headline=cap["headline"][:500],
                    url=link,
                )

            # shapes can be ~1 MB of points: build them off the event loop so the site stays responsive
            rec = await asyncio.to_thread(build)
            if rec:
                out.append(rec)

    # newest first; the rest are picked up by the next refresh (every 30 minutes)
    await asyncio.gather(*(one(*i) for i in items[:SACHET_PER_RUN]))
    return out


async def fetch_gdacs(client: httpx.AsyncClient) -> List[Dict[str, Any]]:
    today = _now().date()
    params = {
        "country": "India",
        "fromDate": (today - timedelta(days=KEEP_DAYS)).isoformat(),
        "toDate": (today + timedelta(days=1)).isoformat(),
        "eventlist": "EQ;TC;FL;WF;DR",
    }
    r = await client.get("https://www.gdacs.org/gdacsapi/api/events/geteventlist/SEARCH", params=params)
    if r.status_code == 204:
        return []
    r.raise_for_status()
    out = []
    for f in (r.json() or {}).get("features", []):
        p = f.get("properties", {})
        hazard = GDACS_TYPES.get(p.get("eventtype"))
        geom_url = (p.get("url") or {}).get("geometry")
        if not hazard or not geom_url:
            continue
        polys = []
        try:
            g = (await client.get(geom_url)).json()
            for gf in g.get("features", []):
                cls = str((gf.get("properties") or {}).get("Class", ""))
                if cls.startswith("Poly_") and gf.get("geometry", {}).get("type") in ("Polygon", "MultiPolygon"):
                    polys.append(shape(gf["geometry"]))
        except Exception as e:
            log.info("GDACS geometry for %s unreadable: %s", p.get("eventid"), e)
        kind = "warning"
        if not polys:
            # no area shape: use a small circle around the reported point, marked as estimated
            coords = (f.get("geometry") or {}).get("coordinates") or []
            if len(coords) >= 2:
                polys = [circle(float(coords[0]), float(coords[1]), 25)]
                kind = "estimated"
        if not polys:
            continue
        try:  # one broken shape must not stop the other GDACS events
            rec = await asyncio.to_thread(
                lambda: _record(
                    f"gdacs:{p.get('eventtype')}:{p.get('eventid')}", "GDACS", [hazard],
                    p.get("name") or p.get("description") or f"{hazard} event", kind,
                    _union(polys), _parse_time(p.get("fromdate")), _parse_time(p.get("todate")),
                    severity=p.get("alertlevel"), url=(p.get("url") or {}).get("report"),
                    detail=((p.get("severitydata") or {}).get("severitytext") or "")[:200],
                )
            )
        except Exception as e:
            log.warning("GDACS event %s skipped: %s", p.get("eventid"), e)
            continue
        if rec:
            out.append(rec)
    return out


async def fetch_usgs(client: httpx.AsyncClient) -> List[Dict[str, Any]]:
    w, s, e, n = INDIA_BBOX
    params = {
        "format": "geojson", "minmagnitude": 4.5,
        "starttime": (_now() - timedelta(days=KEEP_DAYS)).date().isoformat(),
        "minlatitude": s, "maxlatitude": n, "minlongitude": w, "maxlongitude": e,
    }
    r = await client.get("https://earthquake.usgs.gov/fdsnws/event/1/query", params=params)
    r.raise_for_status()
    out = []
    for f in r.json().get("features", []):
        p = f.get("properties", {})
        lon, lat = f["geometry"]["coordinates"][:2]
        mag = float(p.get("mag") or 0)
        when = _parse_time(p.get("time"))
        radius = _quake_radius(mag)
        rec = _record(
            f"usgs:{f.get('id')}", "USGS", ["earthquake"],
            f"M{mag:.1f} earthquake — {p.get('place') or ''}", "estimated",
            circle(lon, lat, radius), when, (when or _now()) + timedelta(days=3),
            magnitude=mag, radius_km=round(radius), url=p.get("url"),
            detail=f"Strong-shaking zone estimated as {round(radius)} km around the epicentre",
        )
        if rec:
            out.append(rec)
    return out


async def fetch_firms(client: httpx.AsyncClient) -> List[Dict[str, Any]]:
    if not config.FIRMS_MAP_KEY:
        raise RuntimeError("FIRMS_MAP_KEY not set (free key from firms.modaps.eosdis.nasa.gov)")
    w, s, e, n = INDIA_BBOX
    url = f"https://firms.modaps.eosdis.nasa.gov/api/area/csv/{config.FIRMS_MAP_KEY}/VIIRS_SNPP_NRT/{w},{s},{e},{n}/2"
    r = await client.get(url)
    r.raise_for_status()
    if "latitude" not in r.text[:200]:
        raise RuntimeError(f"FIRMS answered: {r.text[:120]}")
    by_day: Dict[str, List[Polygon]] = {}
    for row in csv.DictReader(io.StringIO(r.text)):
        if (row.get("confidence") or "").lower().startswith("l"):
            continue  # low-confidence detections
        try:
            lat, lon = float(row["latitude"]), float(row["longitude"])
        except (KeyError, ValueError):
            continue
        by_day.setdefault(row.get("acq_date", ""), []).append(circle(lon, lat, 1.5, 12))
    out = []
    for day, polys in by_day.items():
        start = _parse_time(f"{day}T00:00:00+00:00")
        rec = await asyncio.to_thread(lambda: _record(
            f"firms:{day}", "NASA FIRMS", ["fire"], f"Satellite fire hotspots on {day} ({len(polys)})", "observed",
            _union(polys), start, (start or _now()) + timedelta(days=1), hotspots=len(polys),
            url="https://firms.modaps.eosdis.nasa.gov/map/",
        ))
        if rec:
            out.append(rec)
    return out


FEEDS = {"SACHET": fetch_sachet, "GDACS": fetch_gdacs, "USGS": fetch_usgs, "NASA FIRMS": fetch_firms}


async def refresh(force: bool = False) -> Dict[str, Any]:
    """Reads every live feed and stores new/updated areas. Safe to call often: skips if fresh."""
    INDEX.load()
    status = _status()
    last = _parse_time(status.get("last_run"))
    if not force and last and _now() - last < timedelta(minutes=config.DISASTER_REFRESH_MINUTES):
        return status
    async with _refresh_lock:
        status = _status()
        last = _parse_time(status.get("last_run"))
        if not force and last and _now() - last < timedelta(minutes=config.DISASTER_REFRESH_MINUTES):
            return status
        sources = status.get("sources", {})
        started = _now()
        db.set_meta(_STATUS_KEY, {**status, "running_since": _iso(started), "sources": sources})

        async def run_feed(name, fn, client):
            src = sources.setdefault(name, {})
            src["last_try"] = _iso(_now())
            try:
                res = await asyncio.wait_for(fn(client), timeout=FEED_TIMEOUT_S)
            except Exception as e:
                src["last_error"] = f"{type(e).__name__}: {e}"[:300]
                log.warning("Disaster feed %s failed: %s", name, e)
                return
            for rec in res:
                await asyncio.to_thread(INDEX.put, rec)  # database write: keep it off the event loop
            src.update({"last_ok": _iso(_now()), "last_error": None, "new_or_updated": len(res)})

        async with httpx.AsyncClient(timeout=30, follow_redirects=True, headers={"User-Agent": USER_AGENT}) as client:
            await asyncio.gather(*(run_feed(n, f, client) for n, f in FEEDS.items()))
        # forget old areas
        cutoff = _now() - timedelta(days=KEEP_DAYS)
        for area_id, rec in list(INDEX.areas.items()):
            if rec["_end"] < cutoff:
                INDEX.drop(area_id)
        for name in FEEDS:
            sources.setdefault(name, {})["active_areas"] = sum(1 for r in INDEX.areas.values() if r["source"] == name)
        sources.setdefault("Copernicus GFM", {})["note"] = "read live at each photo's location (no stored shapes)"
        status = {"last_run": _iso(_now()), "took_seconds": round((_now() - started).total_seconds(), 1),
                  "sources": sources, "total_areas": len(INDEX.areas)}
        await asyncio.to_thread(db.set_meta, _STATUS_KEY, status)
        return status


_bg_task: Optional[asyncio.Task] = None


async def ensure_fresh(wait_if_empty: bool = True) -> None:
    """Starts a background refresh when the data is older than the refresh interval. On a cold start
    with nothing stored yet, waits (up to 12 s) so the first check has data."""
    global _bg_task
    INDEX.load()
    last = _parse_time(_status().get("last_run"))
    stale = not last or _now() - last >= timedelta(minutes=config.DISASTER_REFRESH_MINUTES)
    if not stale:
        return
    if _bg_task is None or _bg_task.done():
        _bg_task = asyncio.create_task(refresh())
    if wait_if_empty and not INDEX.areas:
        try:
            await asyncio.wait_for(asyncio.shield(_bg_task), timeout=12)
        except Exception:
            pass


# ----------------------------------------------------------------------------- Copernicus GFM
GFM_STAC = "https://stac.eodc.eu/api/v1/collections/GFM/items"
_gfm_cache: Dict[str, Tuple[float, Dict[str, Any]]] = {}


def _read_flood_window(href: str, lon: float, lat: float, radius_km: float) -> Optional[Dict[str, Any]]:
    """Reads the flood-map pixels around a point straight from the cloud file (a few KB)."""
    try:
        import rasterio
        from rasterio.warp import transform as rio_transform
        from rasterio.windows import Window
    except ImportError:
        return None
    env = {"GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR", "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif",
           "GDAL_HTTP_TIMEOUT": "20", "GDAL_HTTP_USERAGENT": USER_AGENT}
    with rasterio.Env(**env), rasterio.open(href) as ds:
        xs, ys = rio_transform("EPSG:4326", ds.crs, [lon], [lat])
        row, col = ds.index(xs[0], ys[0])
        if not (0 <= row < ds.height and 0 <= col < ds.width):
            return {"covered": False}
        px = abs(ds.res[0]) if ds.crs and ds.crs.is_projected else abs(ds.res[0]) * 111_320
        r = max(1, int(radius_km * 1000 / px))
        win = Window(col - r, row - r, 2 * r + 1, 2 * r + 1)
        data = ds.read(1, window=win, boundless=True, fill_value=255)
    import numpy as np

    centre = int(data[r, r])
    ii, jj = np.nonzero(data == 1)
    near_km = float(np.hypot(ii - r, jj - r).min()) * px / 1000.0 if ii.size else None
    valid = int((data != 255).sum())
    return {"covered": centre != 255 or valid > 0, "centre": centre, "nearest_flood_km": near_km, "valid_pixels": valid}


async def gfm_check(client: httpx.AsyncClient, lon: float, lat: float, at: datetime) -> Dict[str, Any]:
    """Satellite flood maps over this spot from ~12 days before to 3 days after the photo."""
    key = f"{round(lon, 4)}:{round(lat, 4)}:{at.date()}"
    hit = _gfm_cache.get(key)
    if hit and time.time() - hit[0] < 3600:
        return hit[1]
    d = 0.01
    params = {
        "bbox": f"{lon - d},{lat - d},{lon + d},{lat + d}",
        "datetime": f"{_iso(at - timedelta(days=12))}/{_iso(at + timedelta(days=3))}",
        "limit": 20,
    }
    r = await client.get(GFM_STAC, params=params)
    r.raise_for_status()
    items = sorted(r.json().get("features", []), key=lambda f: f.get("properties", {}).get("datetime", ""), reverse=True)
    result: Dict[str, Any] = {"passes": 0, "flooded": None, "nearest_km": None, "date": None, "url": None}
    for it in items[:6]:
        href = ((it.get("assets") or {}).get("ensemble_flood_extent") or {}).get("href")
        if not href:
            continue
        try:
            px = await asyncio.to_thread(_read_flood_window, href, lon, lat, NEAR_KM)
        except Exception as e:
            log.info("GFM read failed for %s: %s", it.get("id"), e)
            continue
        if not px or not px.get("covered"):
            continue
        result["passes"] += 1
        when = it.get("properties", {}).get("datetime")
        if px["nearest_flood_km"] is not None and (result["nearest_km"] is None or px["nearest_flood_km"] < result["nearest_km"]):
            result.update(nearest_km=round(px["nearest_flood_km"], 2), date=when, url=href)
        if px["centre"] == 1:
            result.update(flooded=True, nearest_km=0.0, date=when, url=href)
            break
        if result["flooded"] is None and px["centre"] == 0:
            result["flooded"] = False
            result["date"] = result["date"] or when
    _gfm_cache[key] = (time.time(), result)
    return result


# ----------------------------------------------------------------------------- the check
def hazards_for(disaster_type: Optional[str]) -> set:
    return CLAIM_HAZARDS.get((disaster_type or "").strip().lower(), ALL_HAZARDS)


def _active(rec: Dict[str, Any], at: datetime) -> bool:
    start = rec["_start"] or rec["_end"] - timedelta(days=7)
    return start - timedelta(days=1) <= at <= rec["_end"] + timedelta(days=PHOTO_AFTER_DAYS)


def _match(rec: Dict[str, Any], dist: float) -> Dict[str, Any]:
    return {
        "source": rec["source"],
        "title": rec["title"],
        "kind": rec["kind"],
        "kind_text": SOURCE_LABEL.get(rec["kind"], rec["kind"]),
        "hazards": rec["hazards"],
        "start": rec.get("start"),
        "end": rec.get("end"),
        "distance_km": round(dist, 2),
        "url": rec.get("url"),
        "area_id": rec["id"],
    }


async def check_point(lat: float, lon: float, at: Optional[datetime], disaster_type: Optional[str],
                      use_gfm: bool = True) -> Dict[str, Any]:
    await ensure_fresh()
    at = at or _now()
    wanted = hazards_for(disaster_type)
    pt = Point(lon, lat)
    inside, near, any_active = [], [], False
    for rec in INDEX.areas.values():
        if not (wanted & set(rec["hazards"])) or not _active(rec, at):
            continue
        any_active = True
        minx, miny, maxx, maxy = rec["bbox"]
        pad = 0.05  # ~5 km
        if not (minx - pad <= lon <= maxx + pad and miny - pad <= lat <= maxy + pad):
            continue
        if rec["_geom"].contains(pt):
            inside.append(_match(rec, 0.0))
            continue
        dist = distance_km(rec["_geom"], lon, lat)
        if dist <= NEAR_KM:
            near.append(_match(rec, dist))

    gfm = None
    if use_gfm and "flood" in wanted:
        try:
            async with httpx.AsyncClient(timeout=25, headers={"User-Agent": USER_AGENT}) as client:
                gfm = await gfm_check(client, lon, lat, at)
        except Exception as e:
            log.info("GFM check failed: %s", e)
            gfm = {"error": str(e)[:200]}
        if gfm and gfm.get("flooded"):
            inside.append({"source": "Copernicus GFM", "title": "Satellite flood map (Sentinel-1 radar)",
                           "kind": "observed", "kind_text": SOURCE_LABEL["observed"], "hazards": ["flood"],
                           "start": gfm.get("date"), "end": None, "distance_km": 0.0, "url": gfm.get("url")})
        elif gfm and gfm.get("nearest_km") is not None and gfm["nearest_km"] <= NEAR_KM:
            near.append({"source": "Copernicus GFM", "title": "Satellite flood map (Sentinel-1 radar)",
                         "kind": "observed", "kind_text": SOURCE_LABEL["observed"], "hazards": ["flood"],
                         "start": gfm.get("date"), "end": None, "distance_km": gfm["nearest_km"], "url": gfm.get("url")})

    observed_dry = bool(gfm and gfm.get("passes") and gfm.get("flooded") is False)
    if inside:
        status = "inside"
    elif near:
        status = "near"
    elif any_active or observed_dry:
        status = "outside"
    elif _now() - at < timedelta(days=PENDING_DAYS):
        status = "pending"
    else:
        status = "no_live_data"
    inside.sort(key=lambda m: (m["kind"] != "observed", m["source"]))
    near.sort(key=lambda m: m["distance_km"])
    return {
        "status": status,
        "disaster_type": disaster_type,
        "lat": lat,
        "lon": lon,
        "at": _iso(at),
        "matches": (inside + near)[:6],
        "satellite_flood": gfm,
        "checked_at": _iso(_now()),
        "feeds_updated_at": _status().get("last_run"),
    }


STATUS_RANK = {"inside": 0, "near": 1, "outside": 2, "pending": 3, "no_live_data": 4}


def _needs_check(prev: Optional[Dict[str, Any]], feeds_at: Optional[str]) -> bool:
    if not prev:
        return True
    if prev.get("status") in ("inside",):
        return False
    checked = _parse_time(prev.get("checked_at"))
    if prev.get("status") in ("pending", "outside", "near", "no_live_data"):
        # look again when the feeds have new data, at most every 30 minutes
        return not checked or (feeds_at and _parse_time(feeds_at) and _parse_time(feeds_at) > checked
                               and _now() - checked > timedelta(minutes=30))
    return False


async def check_claim(claim: Dict[str, Any], force: bool = False) -> bool:
    """Checks every located photo of a claim against the live areas. Returns True if anything changed.
    The claim summary keeps the best result (one photo inside is enough to place the claim)."""
    disaster_type = (claim.get("fields") or {}).get("disaster_type") or claim.get("disaster_type")
    feeds_at = _status().get("last_run")
    changed = False
    for p in claim.get("photos", []):
        lat, lon = p.get("lat"), p.get("lon")
        if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
            continue
        prev = p.get("area_check")
        if not force and prev and prev.get("disaster_type") == disaster_type and not _needs_check(prev, feeds_at):
            continue
        at = _parse_time((p.get("capture") or {}).get("captured_at") or p.get("taken_at"))
        try:
            p["area_check"] = await check_point(float(lat), float(lon), at, disaster_type)
            changed = True
        except Exception as e:
            log.warning("Area check failed for claim %s photo %s: %s", claim.get("id"), p.get("id"), e)
    results = [p["area_check"] for p in claim.get("photos", []) if p.get("area_check")]
    if results:
        best = min(results, key=lambda r: STATUS_RANK.get(r["status"], 9))
        summary = {
            "status": best["status"],
            "matches": best["matches"][:3],
            "photos_checked": len(results),
            "photos_inside": sum(1 for r in results if r["status"] == "inside"),
            "checked_at": best["checked_at"],
        }
        if claim.get("area_check") != summary:
            claim["area_check"] = summary
            changed = True
    return changed


async def safe_check_claim(claim: Dict[str, Any], timeout: float = 30.0, force: bool = False) -> bool:
    """check_claim that never breaks the request it runs in (slow feeds, network errors)."""
    try:
        return await asyncio.wait_for(check_claim(claim, force=force), timeout=timeout)
    except Exception as e:
        log.warning("Area check skipped for claim %s: %s", claim.get("id"), e)
        return False


# ----------------------------------------------------------------------------- map data
def areas_geojson(days: int = 14, hazard: Optional[str] = None) -> Dict[str, Any]:
    INDEX.load()
    since = _now() - timedelta(days=days)
    wanted = hazards_for(hazard) if hazard else ALL_HAZARDS
    features = []
    for rec in INDEX.areas.values():
        if rec["_end"] < since or not (wanted & set(rec["hazards"])):
            continue
        features.append({
            "type": "Feature",
            "geometry": json.loads(rec["geometry_json"]),
            "properties": {k: rec.get(k) for k in (
                "id", "source", "hazards", "title", "kind", "start", "end", "severity", "url", "detail",
                "magnitude", "hotspots",
            ) if rec.get(k) is not None},
        })
    features.sort(key=lambda f: f["properties"].get("start") or "")
    return {"type": "FeatureCollection", "features": features, "updated_at": _status().get("last_run")}


async def gfm_scenes(days: int = 7, limit: int = 15) -> List[Dict[str, Any]]:
    """Recent satellite flood maps over India that found flooding, for the officer's map layer."""
    w, s, e, n = INDIA_BBOX
    params = {"bbox": f"{w},{s},{e},{n}", "datetime": f"{_iso(_now() - timedelta(days=days))}/{_iso(_now())}", "limit": 100}
    out = []
    try:
        async with httpx.AsyncClient(timeout=25, headers={"User-Agent": USER_AGENT}) as client:
            r = await client.get(GFM_STAC, params=params)
            r.raise_for_status()
            feats = r.json().get("features", [])
    except Exception as e:
        log.info("GFM scene list failed: %s", e)
        return out
    feats = [f for f in feats if (f.get("properties") or {}).get("flooded_pixels", 0) > 0]
    feats.sort(key=lambda f: f["properties"].get("flooded_pixels", 0), reverse=True)
    for f in feats[:limit]:
        assets = f.get("assets") or {}
        out.append({
            "id": f.get("id"),
            "datetime": f["properties"].get("datetime"),
            "flooded_pixels": f["properties"].get("flooded_pixels"),
            "bbox": f.get("bbox"),
            "tilejson": (assets.get("tilejson") or {}).get("href"),
        })
    return out
