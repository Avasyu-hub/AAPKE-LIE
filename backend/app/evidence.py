"""Evidence checks on a claim, all automatic. Each writes its result on the claim for the officer and
for the trust score (trust.py):

  * before/after  - the family's own "before" photo (taken with the app camera in normal times) vs.
                    each damage photo: same property? already damaged before? new damage that fits
                    the disaster? Also checks the two photos were taken at the same spot (GPS).
  * ownership     - reads the claim's documents (DigiLocker land record, Aadhaar, ration card...) and
                    checks the holder's name, village and plot against the claim. Tenants without a
                    land record are checked by the address on their identity documents instead.
  * duplicates    - the same photo, spot, plot, person, phone number or phone (device) in other claims.
  * attestations  - neighbours / panchayat members confirming the claim through a shared link.
"""
from __future__ import annotations

import asyncio
import base64
import difflib
import hashlib
import hmac
import io
import json
import logging
import math
import re
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from . import config, image_storage, mesh_crypto, vision_service
from .db import db

log = logging.getLogger("aapke-liye.evidence")

SAME_SPOT_M = 100          # damage photo vs. the family's before photo
DUPLICATE_SPOT_M = 25      # photos of two different claims this close = possibly the same house
NAME_MATCH = 0.75
MANY_CLAIMS_PER_PHONE = 3  # more claims than this from one phone (device) are flagged
LAND_DOCS = {"land_record"}
ID_DOCS = {"aadhaar", "ration_card", "income_certificate", "caste_certificate", "driving_licence", "pan", "bank_passbook"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse(s: Any) -> Optional[datetime]:
    if not s:
        return None
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def metres(a_lat, a_lon, b_lat, b_lon) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (a_lat, a_lon, b_lat, b_lon))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6_371_000 * 2 * math.asin(math.sqrt(h))


def _has_gps(x: Dict[str, Any]) -> bool:
    return isinstance(x.get("lat"), (int, float)) and isinstance(x.get("lon"), (int, float))


# ----------------------------------------------------------------------------- before / after
def _baseline(household: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Newest before photo of the property, preferring ones taken with the app camera."""
    if not household:
        return None
    docs = [d for d in household.get("documents", []) if d.get("doc_type") == "baseline_photo"]
    if not docs:
        return None
    in_app = [d for d in docs if (d.get("capture") or {}).get("in_app")]
    return (in_app or docs)[-1]


async def compare_with_baseline(claim: Dict[str, Any], photo: Dict[str, Any], photo_bytes: Optional[bytes] = None,
                                household: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    household = household or (db.get_household(claim["household_id"]) if claim.get("household_id") else None)
    base = _baseline(household)
    if not base:
        return None
    try:
        base_bytes = await image_storage.storage_service.read_file(base.get("path"), base.get("file_url"))
        if photo_bytes is None:
            photo_bytes = await image_storage.storage_service.read_file(photo.get("path"), photo.get("url"))
    except Exception as e:
        log.warning("Before/after: could not read photos for %s: %s", claim.get("id"), e)
        return {"status": "unavailable", "reason": "The before photo or the damage photo could not be read.",
                "needs_human_review": True, "checked_at": _now()}
    disaster = (claim.get("fields") or {}).get("disaster_type") or claim.get("disaster_type") or "disaster"
    comp = await vision_service.compare_photos(base_bytes, base.get("content_type") or "image/jpeg",
                                               photo_bytes, "image/jpeg", disaster_type=disaster)
    cap = base.get("capture") or {}
    comp.update({
        "baseline_document_id": base.get("id"),
        "baseline_url": base.get("file_url"),
        "baseline_taken_at": cap.get("captured_at") or base.get("created_at"),
        "baseline_in_app": bool(cap.get("in_app")),
        "checked_at": _now(),
    })
    # A "before" photo only counts if it was taken before the disaster (not just before the claim)
    b_at = _parse(cap.get("captured_at") or base.get("created_at"))
    m = ((claim.get("area_check") or {}).get("matches") or [{}])[0]
    event = _parse(m.get("start"))
    p_at = _parse((photo.get("capture") or {}).get("captured_at") or photo.get("taken_at") or photo.get("captured_at"))
    limit = event or (p_at - timedelta(days=2) if p_at else None)
    comp["baseline_after_event"] = bool(b_at and limit and b_at >= limit)
    if _has_gps(cap) and _has_gps(photo):
        d = metres(cap["lat"], cap["lon"], photo["lat"], photo["lon"])
        comp["distance_m"] = round(d)
        comp["same_spot"] = d <= SAME_SPOT_M + (cap.get("accuracy_m") or 0) + (photo.get("accuracy_m") or 0)
        if not comp["same_spot"]:
            comp["needs_human_review"] = True
    return comp


async def ensure_before_after(claim: Dict[str, Any], force: bool = False) -> bool:
    """Compares every damage photo with the family's before photo (when there is one)."""
    if not claim.get("household_id"):
        return False
    household = db.get_household(claim["household_id"])
    base = _baseline(household)
    if not base:
        return False
    changed = False
    for p in claim.get("photos", [])[:10]:
        prev = (p.get("verification") or {}).get("before_after") or {}
        if not force and prev.get("status") == "complete" and prev.get("baseline_document_id") == base.get("id"):
            continue
        comp = await compare_with_baseline(claim, p, household=household)
        if comp:
            p.setdefault("verification", {})["before_after"] = comp
            changed = True
    return changed


# ----------------------------------------------------------------------------- names & places
_HONORIFICS = {"shri", "sri", "smt", "smti", "kumari", "km", "mr", "mrs", "ms", "md", "mohd", "late", "dr", "sk", "seikh"}


def _norm(s: Any) -> str:
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9 ]+", " ", s).strip()


def _tokens(s: Any) -> List[str]:
    return [t for t in _norm(s).split() if t and t not in _HONORIFICS]


def name_score(a: Any, b: Any) -> float:
    """0-1 similarity of two person names, tolerant of order, spelling and honorifics."""
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    whole = difflib.SequenceMatcher(None, " ".join(sorted(ta)), " ".join(sorted(tb))).ratio()
    hits = sum(1 for x in ta if max((difflib.SequenceMatcher(None, x, y).ratio() for y in tb), default=0) >= 0.8)
    overlap = hits / max(len(ta), len(tb))
    return round(max(whole, overlap), 2)


def place_match(a: Any, b: Any) -> Optional[bool]:
    na, nb = _norm(a), _norm(b)
    if not na or not nb:
        return None
    return na in nb or nb in na or difflib.SequenceMatcher(None, na, nb).ratio() >= 0.8


# ----------------------------------------------------------------------------- reading documents
_LABELS = {
    "name": r"(?:owner\s*\(raiyat\)|owner|raiyat|name of (?:the )?(?:holder|owner|applicant)|holder|name)",
    "guardian": r"(?:father/husband|father'?s? name|husband'?s? name|s/o|d/o|w/o|guardian)",
    "village": r"(?:village\s*\(mouza\)|village|mouza|gram)",
    "district": r"(?:district|zila|jilla)",
    "state": r"(?:state)",
    "plot": r"(?:plot\s*\(dag\)\s*no\.?|plot no\.?|dag no\.?|khasra no\.?|survey no\.?|plot)",
    "khata": r"(?:khatian no\.?|khata no\.?|khatauni no\.?|khatian|khata)",
    "id_number": r"(?:aadhaar no\.?|aadhaar number|uid)",
    "address": r"(?:address)",
}


def parse_document_text(text: str) -> Dict[str, Any]:
    """Labelled fields from a document's text layer ("Name: ...", "Village (Mouza): ...")."""
    out: Dict[str, Any] = {}
    for line in text.splitlines():
        for key, pat in _LABELS.items():
            m = re.match(rf"\s*{pat}\s*[:\-]\s*(.+)$", line, flags=re.I)
            if m and key not in out:
                out[key] = m.group(1).strip()
                break
    if "id_number" in out:
        digits = re.sub(r"\D", "", out.pop("id_number"))
        if len(digits) >= 4:
            out["id_last4"] = digits[-4:]
    return out


def _pdf_text(data: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError:
        return ""
    try:
        return "\n".join((pg.extract_text() or "") for pg in PdfReader(io.BytesIO(data)).pages[:3])
    except Exception:
        return ""


DOC_PROMPT = """Read this Indian government document (it may be in English, Hindi, Bengali or another Indian
language). Return only a JSON object with what is printed on it, in English letters, empty string if absent:
{"document_kind": "land_record|aadhaar|ration_card|other", "name": "holder or owner (first owner if several)",
 "other_owners": ["..."], "guardian": "father's or husband's name", "address": "", "village": "", "district": "",
 "state": "", "plot": "plot / dag / khasra / survey number", "khata": "khatian / khata number",
 "id_last4": "last 4 digits of the Aadhaar/ID number", "date_of_birth": "", "is_sample": true|false}"""


async def read_document_fields(data: bytes, content_type: str) -> Dict[str, Any]:
    """Holder name, village, plot... from one document: Gemini first (any language/layout), then the
    PDF's own text layer."""
    fields: Dict[str, Any] = {}
    method = None
    if config.GEMINI_API_KEY and len(data) < 15_000_000:
        mime = (content_type or "application/pdf").split(";")[0]
        if mime == "application/octet-stream":
            mime = "application/pdf" if data[:4] == b"%PDF" else "image/jpeg"
        raw = await asyncio.to_thread(vision_service._call_gemini_vision, [
            {"text": DOC_PROMPT}, {"inline_data": {"mime_type": mime, "data": base64.b64encode(data).decode()}},
        ])
        try:
            got = json.loads(raw) if raw else {}
            fields = {k: v for k, v in got.items() if v not in ("", None, [])}
            method = "ai" if fields else None
        except Exception as e:
            log.info("Document reading reply unreadable: %s", e)
    if not fields and data[:4] == b"%PDF":
        fields = parse_document_text(_pdf_text(data))
        method = "text" if fields else None
    return {"fields": fields, "method": method, "read_at": _now()}


async def read_claim_documents(claim: Dict[str, Any], force: bool = False) -> bool:
    """Reads each identity / land document on the claim once (result cached on the document)."""
    from . import doc_fetch  # late import: doc_fetch imports heavy modules

    changed = False
    for d in claim.get("documents", []):
        if d.get("doc_type") not in LAND_DOCS | ID_DOCS or d.get("purged_at"):
            continue
        if d.get("extracted") and not force and (d["extracted"].get("fields") or d["extracted"].get("tries", 0) >= 2):
            continue
        try:
            data, ctype, _ = await doc_fetch.read_document(claim, d["id"])
            res = await read_document_fields(data, ctype)
        except Exception as e:
            log.info("Could not read document %s of %s: %s", d.get("id"), claim.get("id"), e)
            res = {"fields": {}, "method": None, "error": str(e)[:200], "read_at": _now()}
        res["tries"] = (d.get("extracted") or {}).get("tries", 0) + 1
        d["extracted"] = res
        changed = True
    return changed


def _identity_key(fields: Dict[str, Any]) -> Optional[str]:
    if not fields.get("id_last4") or not fields.get("name"):
        return None
    raw = f"{' '.join(sorted(_tokens(fields['name'])))}|{fields['id_last4']}|{_norm(fields.get('date_of_birth'))}"
    return hashlib.sha256(raw.encode()).hexdigest()[:20]


def _plot_key(fields: Dict[str, Any], claim_fields: Dict[str, Any]) -> Optional[str]:
    plot = _norm(fields.get("plot"))
    village = _norm(fields.get("village") or claim_fields.get("village"))
    if not plot or plot in ("", "na", "none") or not village:
        return None
    return f"{village}|{plot}"


def ownership_check(claim: Dict[str, Any]) -> Dict[str, Any]:
    """Does the property belong to (or is it the home of) the claimant, by their own documents?"""
    f = claim.get("fields") or {}
    claimant = f.get("name") or ""
    docs = [d for d in claim.get("documents", []) if d.get("doc_type") in LAND_DOCS | ID_DOCS]
    read = [d for d in docs if (d.get("extracted") or {}).get("fields")]
    checks: List[Dict[str, Any]] = []
    out: Dict[str, Any] = {"checked_at": _now(), "checks": checks}

    if not docs:
        out.update(status="no_documents", summary="No identity or land documents on the claim yet")
        return out
    if not read:
        pending = any(not d.get("extracted") for d in docs)
        out.update(status="pending" if pending else "unreadable",
                   summary="Documents are being read" if pending else "The documents could not be read automatically")
        return out

    land = next((d for d in read if d["doc_type"] in LAND_DOCS), None)
    ident = next((d for d in read if d["doc_type"] == "aadhaar"), None) or next((d for d in read if d["doc_type"] in ID_DOCS), None)

    def check(label, ok, detail, source):
        checks.append({"check": label, "ok": ok, "detail": detail, "source": source})

    if ident:
        fi = ident["extracted"]["fields"]
        sc = name_score(fi.get("name"), claimant)
        check("Name on identity document matches the claimant", sc >= NAME_MATCH,
              f"{fi.get('name') or '?'} vs {claimant or '?'} ({int(sc * 100)}%)", ident["doc_type"])
        out["identity_key"] = _identity_key(fi)
    if land:
        fl = land["extracted"]["fields"]
        owners = [fl.get("name")] + list(fl.get("other_owners") or [])
        sc = max((name_score(o, claimant) for o in owners if o), default=0.0)
        if ident and sc < NAME_MATCH:  # the claimant may file for land in a family member's name
            sc_g = name_score(fl.get("guardian"), claimant)
            sc = max(sc, sc_g * 0.9)
        out["owner_name_score"] = sc
        check("Claimant is an owner on the land record", sc >= NAME_MATCH,
              f"Owner: {', '.join(o for o in owners if o) or '?'} ({int(sc * 100)}%)", land.get("source") or "document")
        vm = place_match(fl.get("village"), f.get("village"))
        dm = place_match(fl.get("district"), f.get("district"))
        if vm is not None:
            check("Land record village matches the claim", vm, f"{fl.get('village')} vs {f.get('village')}", "land_record")
        if dm is not None:
            check("Land record district matches the claim", dm, f"{fl.get('district')} vs {f.get('district')}", "land_record")
        out["plot"] = {"plot": fl.get("plot"), "khata": fl.get("khata"), "village": fl.get("village"), "district": fl.get("district")}
        out["plot_key"] = _plot_key(fl, f)
        if sc < NAME_MATCH:
            out.update(status="name_mismatch", summary="The land record is in another person's name")
        elif vm is False or dm is False:
            out.update(status="place_mismatch", summary="The land record is for a different village or district")
        else:
            out.update(status="owner_verified", summary="Land record in the claimant's name for this place")
    else:
        # no land record: tenants and landless families -> where do they live, by their documents?
        addr_docs = [d for d in read if d["doc_type"] in ID_DOCS]
        lives = None
        for d in addr_docs:
            fd = d["extracted"]["fields"]
            text = " ".join(str(fd.get(k) or "") for k in ("address", "village", "district"))
            m = place_match(f.get("village"), text) if f.get("village") else None
            if m:
                lives = d
                break
        check("Address on documents is in the claimed village", bool(lives),
              (lives["extracted"]["fields"].get("address") if lives else "village not found on the documents") or "",
              lives["doc_type"] if lives else "documents")
        if lives and (not ident or name_score(ident["extracted"]["fields"].get("name"), claimant) >= NAME_MATCH):
            out.update(status="resident_verified", tenant_path=True,
                       summary="No land record: lives in this village by their documents (tenant/landless path)")
        else:
            out.update(status="not_verified", tenant_path=True,
                       summary="No land record, and the address could not be matched to the claimed village")
    if any(d["extracted"]["fields"].get("is_sample") or str(d.get("digilocker_uri") or "").startswith("in.gov.sandbox")
           for d in read):
        out["sandbox"] = True
    return out


# ----------------------------------------------------------------------------- duplicates
def duplicate_check(claim: Dict[str, Any], others: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """The same photo, spot, plot, person, phone number or phone (device) in other claims."""
    if others is None:
        others = db.list_claims(limit=1000)
    me, hh = claim.get("id"), claim.get("household_id")
    others = [o for o in others if o.get("id") != me and o.get("status") != "Draft"
              and not (hh and o.get("household_id") == hh)]
    found: List[Dict[str, Any]] = []
    f = claim.get("fields") or {}

    def add(kind, other_id, detail, severity):
        if not any(x["type"] == kind and x["claim_id"] == other_id for x in found):
            found.append({"type": kind, "claim_id": other_id, "detail": detail, "severity": severity})

    for p in claim.get("photos", []):
        if p.get("duplicate_of_claim_id"):
            add("same_photo", p["duplicate_of_claim_id"], "The same photo is used in another claim", "high")
    mine = [p for p in claim.get("photos", []) if _has_gps(p)]
    own = claim.get("ownership") or {}
    my_phone = re.sub(r"\D", "", str(f.get("phone") or ""))[-10:]
    devices = {(p.get("capture") or {}).get("device") for p in claim.get("photos", [])} - {None}
    device_claims: Dict[str, set] = {}
    for o in others:
        of = o.get("fields") or {}
        for p in mine:
            for q in o.get("photos", []):
                if _has_gps(q):
                    d = metres(p["lat"], p["lon"], q["lat"], q["lon"])
                    if d <= DUPLICATE_SPOT_M:
                        add("same_spot", o["id"], f"Photos taken {round(d)} m from another claim's photos", "medium")
        oo = o.get("ownership") or {}
        if own.get("plot_key") and own.get("plot_key") == oo.get("plot_key"):
            add("same_plot", o["id"], f"The same plot ({(own.get('plot') or {}).get('plot')}) is claimed in another claim", "high")
        if own.get("identity_key") and own.get("identity_key") == oo.get("identity_key"):
            add("same_person", o["id"], "The same person (identity document) has another claim", "high")
        op = re.sub(r"\D", "", str(of.get("phone") or ""))[-10:]
        if my_phone and len(my_phone) == 10 and my_phone == op:
            add("same_phone_number", o["id"], "Another claim gives the same phone number", "medium")
        for q in o.get("photos", []):
            dev = (q.get("capture") or {}).get("device")
            if dev in devices:
                device_claims.setdefault(dev, set()).add(o["id"])
    for dev, ids in device_claims.items():
        if len(ids) >= MANY_CLAIMS_PER_PHONE:
            found.append({"type": "many_claims_one_phone", "claim_id": sorted(ids)[0],
                          "detail": f"This phone took photos for {len(ids) + 1} different claims", "severity": "medium"})
    return {"items": found, "checked_at": _now(), "compared_with": len(others)}


# ----------------------------------------------------------------------------- attestations
ATTEST_DAYS = 30
ROLES = {"neighbour", "panchayat_member", "ward_member", "volunteer", "relative", "other"}


def _attest_mac(claim_id: str, exp: int) -> str:
    key = mesh_crypto.mesh_engine.derive_secret("attest-link-v1")
    return hmac.new(key, f"{claim_id}|{exp}".encode(), hashlib.sha256).hexdigest()[:24]


def attest_token(claim_id: str) -> Dict[str, Any]:
    exp = int(time.time() + ATTEST_DAYS * 86400)
    raw = f"{claim_id}.{exp}.{_attest_mac(claim_id, exp)}"
    return {"token": base64.urlsafe_b64encode(raw.encode()).decode().rstrip("="), "expires_at": exp}


def read_attest_token(token: str) -> str:
    try:
        raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)).decode()
        claim_id, exp_s, mac = raw.rsplit(".", 2)
        exp = int(exp_s)
    except Exception:
        raise ValueError("This link is not valid.")
    if not hmac.compare_digest(mac, _attest_mac(claim_id, exp)):
        raise ValueError("This link is not valid.")
    if exp < time.time():
        raise ValueError("This link has expired. Ask the family for a new one.")
    return claim_id


# ----------------------------------------------------------------------------- witness checks
WITNESS_MANY = 5          # one phone confirming more claims than this is suspicious
WITNESS_FAR_KM = 10       # witness this far from the property when confirming
BURST_MIN = 10            # confirmations within this many minutes...
BURST_COUNT = 3           # ...from the same network, at least this many


def witness_check(claim: Dict[str, Any], others: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Are the confirmations trustworthy? Flags a witness who confirms many claims, a witness far
    from the property when confirming, and a burst of confirmations from one network."""
    atts = claim.get("attestations") or []
    if not atts:
        return {"items": [], "checked_at": _now()}
    if others is None:
        others = db.list_claims(limit=1000)
    counts: Dict[str, int] = {}
    for o in others:
        if o.get("id") == claim.get("id"):
            continue
        for a in o.get("attestations") or []:
            counts[a.get("phone_hash")] = counts.get(a.get("phone_hash"), 0) + 1
    spot = next((p for p in claim.get("photos", []) if _has_gps(p)), None)
    items = []
    for i, a in enumerate(atts):
        flags = []
        n = counts.get(a.get("phone_hash"), 0)
        if n >= WITNESS_MANY:
            flags.append(f"confirmed {n} other claims")
        if spot and isinstance(a.get("lat"), (int, float)) and isinstance(a.get("lon"), (int, float)):
            km = metres(spot["lat"], spot["lon"], a["lat"], a["lon"]) / 1000
            a["distance_km"] = round(km, 1)
            if km > WITNESS_FAR_KM:
                flags.append(f"was {round(km)} km from the property when confirming")
        t = _parse(a.get("at"))
        same_net = [b for b in atts if b is not a and b.get("ip_hash") == a.get("ip_hash") and t and _parse(b.get("at"))
                    and abs((_parse(b["at"]) - t).total_seconds()) <= BURST_MIN * 60]
        if len(same_net) + 1 >= BURST_COUNT:
            flags.append("several confirmations sent within minutes from the same network")
        items.append({"index": i, "name": a.get("name"), "flags": flags, "ok": not flags})
    return {"items": items, "checked_at": _now(),
            "trusted": sum(1 for x in items if x["ok"]), "flagged": sum(1 for x in items if not x["ok"])}
