"""
Real Gemini Vision Photo Damage Verification & Before/After Comparison
"""
import asyncio
import base64
import hashlib
import io
import json
import logging
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ExifTags

from . import config

log = logging.getLogger(__name__)


def _call_gemini_vision(parts: List[Dict[str, Any]]) -> Optional[str]:
    """Calls Gemini with configured vision fallback models."""
    for model in config.GEMINI_MODELS:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={config.GEMINI_API_KEY}"
        body = {
            "contents": [{"parts": parts}],
            "generationConfig": {"response_mime_type": "application/json", "temperature": 0.1},
        }
        try:
            req = urllib.request.Request(
                url,
                data=json.dumps(body).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=25) as resp:
                res = json.loads(resp.read().decode("utf-8"))
                candidates = res.get("candidates", [])
                if candidates:
                    return candidates[0]["content"]["parts"][0]["text"]
        except Exception as e:
            log.warning("Gemini Vision model %s failed: %s", model, e)
    return None


def hash_photo(photo_bytes: bytes) -> str:
    """Computes SHA-256 hash of the photo for duplicate detection."""
    return hashlib.sha256(photo_bytes).hexdigest()


def extract_exif_metadata(photo_bytes: bytes) -> Tuple[Optional[float], Optional[float], Optional[str]]:
    """
    Extracts GPS lat, lon, and ISO timestamp from photo EXIF if available.
    """
    lat, lon, taken_at = None, None, None
    try:
        img = Image.open(io.BytesIO(photo_bytes))
        exif = img._getexif()
        if not exif:
            return lat, lon, taken_at

        gps_info = {}
        for tag, value in exif.items():
            tag_name = ExifTags.TAGS.get(tag, tag)
            if tag_name == "DateTimeOriginal" or tag_name == "DateTime":
                taken_at = str(value)
            if tag_name == "GPSInfo":
                gps_info = value

        if gps_info:
            def _to_degrees(val):
                return float(val[0]) + float(val[1]) / 60.0 + float(val[2]) / 3600.0

            if 2 in gps_info and 4 in gps_info:
                lat = _to_degrees(gps_info[2])
                if gps_info.get(1) == "S":
                    lat = -lat
                lon = _to_degrees(gps_info[4])
                if gps_info.get(3) == "W":
                    lon = -lon
    except Exception as e:
        log.debug("EXIF extraction skipped: %s", e)

    return lat, lon, taken_at


DISASTER_SIGNS = {
    "flood": "water marks on walls, mud/silt deposits, standing or flowing water, soaked or collapsed mud walls, submerged crops or belongings",
    "cyclone": "roofs or sheets blown off, uprooted or snapped trees, wind-scattered debris, flattened crops, walls pushed over",
    "earthquake": "diagonal or X-shaped cracks, collapsed masonry, rubble from upper floors, tilted walls or columns",
    "fire": "charring, soot, ash, burnt or melted materials, smoke staining above openings",
    "landslide": "mud and rock debris against or through the structure, buried rooms or fields, broken slope behind",
    "drought": "dry cracked fields, dead or wilted crops, dried water sources",
    "hail": "dented sheets, broken tiles and glass, shredded leaves and crops",
}


def _f(v, default=None):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


async def verify_damage_photo(photo_bytes: bytes, mime_type: str = "image/jpeg", disaster_type: str = "disaster") -> Dict[str, Any]:
    """
    One Gemini look at a damage photo that answers four questions:
      1. how bad is the damage;
      2. is the picture itself genuine: not a photo of a screen or printout, not edited, not AI-made;
      3. does the damage look like the reported disaster (a "flood" claim should show water marks, mud...);
      4. are there signs the damage was caused on purpose (clean cuts, tool marks, no debris pattern).
    If the AI is not reachable the result says so ("unavailable"); it never invents a finding.
    """
    b64_img = base64.b64encode(photo_bytes).decode("utf-8")
    clean_mime = mime_type.split(";")[0]
    signs = DISASTER_SIGNS.get((disaster_type or "").lower(), "physical damage consistent with the reported event")

    prompt = f"""You are an expert government disaster damage surveyor and an image-forensics analyst.
Reported disaster: {disaster_type}. Typical signs of this disaster: {signs}.

Examine the photograph and answer honestly. If something cannot be judged from the photo, say so.

Return only a JSON object:
{{
  "damage_detected": boolean,
  "damage_level": "none" | "partial" | "severe" | "total",
  "damage_score": number 0.0-1.0 (0 undamaged, 0.3 minor, 0.7 severe, 1.0 total destruction),
  "confidence": number 0.0-1.0,
  "notes": ["2-3 specific visual observations"],
  "authenticity": {{
    "photo_of_screen_or_print": boolean (screen edges, pixel grid, moire, glare, paper texture, bezel),
    "edited": boolean (cloned areas, pasted objects, inconsistent lighting or shadows, smeared regions),
    "ai_generated": boolean (warped text or bricks, impossible geometry, melted details, too-smooth textures),
    "reasons": ["short reasons for any true value above; empty if genuine"]
  }},
  "matches_disaster": true | false | null (null = cannot tell),
  "match_reason": "one sentence: which visible signs fit or do not fit a {disaster_type}",
  "deliberate_damage_signs": boolean (clean straight cuts, tool marks, neatly removed parts, damage with no debris pattern, staged look),
  "deliberate_reason": "one sentence, empty if none"
}}
"""

    parts = [
        {"text": prompt},
        {"inline_data": {"mime_type": clean_mime, "data": b64_img}},
    ]

    raw = await asyncio.to_thread(_call_gemini_vision, parts)
    if raw:
        try:
            res = json.loads(raw)
            auth = res.get("authenticity") or {}
            flags = [k for k in ("photo_of_screen_or_print", "edited", "ai_generated") if auth.get(k) is True]
            return {
                "damage_detected": bool(res.get("damage_detected", False)),
                "damage_level": res.get("damage_level") or "none",
                "damage_score": max(0.0, min(1.0, _f(res.get("damage_score"), 0.0))),
                "confidence": max(0.0, min(1.0, _f(res.get("confidence"), 0.5))),
                "notes": res.get("notes") or [],
                "authenticity": {
                    "verdict": "suspicious" if flags else "genuine",
                    "flags": flags,
                    "reasons": auth.get("reasons") or [],
                },
                "matches_disaster": res.get("matches_disaster") if isinstance(res.get("matches_disaster"), bool) else None,
                "match_reason": res.get("match_reason") or "",
                "deliberate_damage_signs": bool(res.get("deliberate_damage_signs", False)),
                "deliberate_reason": res.get("deliberate_reason") or "",
                "status": "complete",  # the app shows the AI result only when this is set
            }
        except Exception as e:
            log.error("Failed to parse Gemini Vision reply: %s", e)

    # AI not reachable: say so plainly, never a made-up damage level
    return {
        "damage_detected": None,
        "damage_level": None,
        "damage_score": None,
        "confidence": None,
        "notes": ["AI photo check was not available. The officer assesses this photo."],
        "authenticity": {"verdict": "unknown", "flags": [], "reasons": []},
        "matches_disaster": None,
        "match_reason": "",
        "deliberate_damage_signs": None,
        "deliberate_reason": "",
        "status": "unavailable",
    }


async def compare_photos(
    baseline_bytes: bytes, baseline_mime: str, damage_bytes: bytes, damage_mime: str, disaster_type: str = "disaster"
) -> Dict[str, Any]:
    """
    Compares the family's own "before" photo (saved in the vault before the disaster) with a damage
    photo: same property? was it already damaged before? what is new, and does it fit the disaster?
    Returns status "unavailable" when the AI cannot be reached: never a made-up "verified".
    """
    b64_base = base64.b64encode(baseline_bytes).decode("utf-8")
    b64_dmg = base64.b64encode(damage_bytes).decode("utf-8")
    signs = DISASTER_SIGNS.get((disaster_type or "").lower(), "physical damage consistent with the reported event")

    prompt = f"""You are a government disaster damage surveyor comparing two photos of a family's property.
IMAGE 1 = BEFORE (taken by the family in normal times, before the disaster).
IMAGE 2 = AFTER (taken after the reported {disaster_type}). Typical signs: {signs}.

Answer honestly; say "cannot tell" through low confidence when the photos do not allow a judgement.
Return only a JSON object:
{{
  "same_property": boolean (same building/field/shop, judged from layout, walls, roof, doors, surroundings),
  "before_already_damaged": boolean (was the damage visible in IMAGE 2 already present in IMAGE 1?),
  "damage_detected": boolean (new damage in IMAGE 2 compared with IMAGE 1),
  "damage_score": integer 0-100 (share of the property newly damaged),
  "level": "none" | "partial" | "severe" | "total",
  "damaged_items": ["e.g. east wall", "tin roof", "paddy field"],
  "fits_disaster": true | false | null,
  "deliberate_damage_signs": boolean (clean cuts, tool marks, removed parts with no debris),
  "reason": "one or two sentences explaining what changed",
  "confidence": number 0.0-1.0
}}
"""

    parts = [
        {"text": prompt},
        {"inline_data": {"mime_type": baseline_mime.split(";")[0], "data": b64_base}},
        {"inline_data": {"mime_type": damage_mime.split(";")[0], "data": b64_dmg}},
    ]

    raw = await asyncio.to_thread(_call_gemini_vision, parts)
    if raw:
        try:
            res = json.loads(raw)
            same = res.get("same_property")
            conf = max(0.0, min(1.0, _f(res.get("confidence"), 0.5)))
            out = {
                "status": "complete",
                "same_property": bool(same) if isinstance(same, bool) else None,
                "before_already_damaged": bool(res.get("before_already_damaged", False)),
                "damage_detected": bool(res.get("damage_detected", False)),
                "damage_score": int(max(0, min(100, _f(res.get("damage_score"), 0)))),
                "level": res.get("level") or "none",
                "damaged_items": res.get("damaged_items") or [],
                "fits_disaster": res.get("fits_disaster") if isinstance(res.get("fits_disaster"), bool) else None,
                "deliberate_damage_signs": bool(res.get("deliberate_damage_signs", False)),
                "reason": res.get("reason") or "",
                "confidence": conf,
            }
            out["needs_human_review"] = (
                out["same_property"] is False or out["before_already_damaged"] or out["deliberate_damage_signs"]
                or out["fits_disaster"] is False or conf < 0.5
            )
            return out
        except Exception as e:
            log.error("Failed to parse Before/After comparison: %s", e)

    return {
        "status": "unavailable",
        "reason": "Before/after comparison could not be done (AI not reachable). The officer compares the two photos.",
        "needs_human_review": True,
    }
