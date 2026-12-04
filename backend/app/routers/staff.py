"""
Officials Dashboard & GIS Mapping Router for Aapke Liye
"""
import asyncio
import json
import logging
from typing import Any, Dict, List, Optional
from pathlib import Path

import secrets
from datetime import datetime, timezone

from fastapi import APIRouter, Header, HTTPException, Query, Request
from pydantic import BaseModel

from .. import config, digilocker, disaster_areas, doc_fetch, evidence, patterns, trust
from ..db import db
from .status import _verify_staff

log = logging.getLogger(__name__)
router = APIRouter(prefix="/staff", tags=["staff"])

_STATE_CENTRES = {
    k: v for k, v in json.loads((config.RULES_DIR / "state_centroids.json").read_text(encoding="utf-8")).items()
    if not k.startswith("_")
}
_DAMAGE_SCORE = {"none": 10, "partial": 50, "severe": 80, "total": 95}


@router.get("/claims")
async def list_staff_claims(
    status: Optional[str] = Query(None),
    limit: int = Query(100),
    x_staff_key: Optional[str] = Header(None),
):
    staff_name = _verify_staff(x_staff_key)
    all_claims = db.list_claims(status=status, limit=limit)

    # Transform for officials
    results = []
    for c in all_claims:
        if c.get("status") == "Draft":
            continue  # officials only review submitted or in-progress claims
        fields = c.get("fields", {})
        vuln = fields.get("vulnerability", [])
        c_copy = dict(c)
        c_copy["vulnerability_flags"] = {
            "is_vulnerable": len(vuln) > 0,
            "categories": vuln,
        }
        c_copy["reraised"] = bool((c.get("escalated") or {}).get("open"))
        results.append(c_copy)

    # All automatic checks (live area, satellite, before photo, documents, duplicates, trust score):
    # claims never checked, or checked more than an hour ago without a final answer, are checked
    # again in the background, a few at a time, so the list stays fast.
    def stale(c):
        t = c.get("trust") or {}
        when = evidence._parse(t.get("computed_at"))
        return not t or not when or (datetime.now(timezone.utc) - when).total_seconds() > 3600
    for c in [c for c in results if stale(c)][:5]:
        trust.run_in_background(c["id"])

    # Vulnerable households first, then the claims that most need a person (lowest trust) first
    # Families who asked why their claim is stuck first (oldest request first), then vulnerable
    # households, then the claims that most need a person (lowest trust)
    results.sort(key=lambda x: (not x.get("reraised"), (x.get("escalated") or {}).get("since") or "",
                                not x.get("vulnerability_flags", {}).get("is_vulnerable", False),
                                (x.get("trust") or {}).get("score", 50)))
    db.log_audit(None, "staff_claims_listed", actor=f"staff:{staff_name}", count=len(results))
    return results


@router.get("/claims/{claim_id}")
async def get_staff_claim(claim_id: str, x_staff_key: Optional[str] = Header(None)):
    staff_name = _verify_staff(x_staff_key)
    claim = db.get_claim(claim_id)
    if not claim:
        raise HTTPException(404, "Claim not found")
    # quick checks now (score always current); slow ones (satellite, AI, live maps) in the background
    await trust.run_checks(claim, slow=False)
    trust.save_evidence(claim_id, claim)
    trust.run_in_background(claim_id)
    db.log_audit(claim_id, "staff_claim_viewed", actor=f"staff:{staff_name}")
    return db.get_claim(claim_id) or claim


class FieldVisit(BaseModel):
    result: str  # confirmed | partly | not_confirmed
    note: Optional[str] = None


@router.post("/claims/{claim_id}/field-visit")
async def record_field_visit(claim_id: str, body: FieldVisit, x_staff_key: Optional[str] = Header(None)):
    """The officer's own finding on the spot: the strongest signal in the trust score."""
    staff_name = _verify_staff(x_staff_key)
    if body.result not in ("confirmed", "partly", "not_confirmed"):
        raise HTTPException(422, "result must be confirmed, partly or not_confirmed")
    claim = db.get_claim(claim_id)
    if not claim:
        raise HTTPException(404, "Claim not found")
    claim["field_visit"] = {"result": body.result, "note": (body.note or "")[:500], "by": staff_name,
                            "at": datetime.now(timezone.utc).isoformat()}
    claim["trust"] = trust.compute(claim)
    db.save_claim(claim_id, claim)
    db.log_audit(claim_id, "field_visit_recorded", actor=f"staff:{staff_name}", result=body.result)
    return claim


class ReraiseReply(BaseModel):
    note: str


def close_reraise(claim: Dict[str, Any], by: str, note: str) -> bool:
    """Answers the family's open re-raise (shown on their Track page). True if one was open."""
    rr = claim.get("reraises") or []
    if not rr or rr[-1].get("reply"):
        return False
    now = datetime.now(timezone.utc).isoformat()
    rr[-1]["reply"] = {"by": by, "at": now, "note": note[:1000]}
    claim["escalated"] = {**(claim.get("escalated") or {}), "open": False, "answered_at": now}
    claim.setdefault("history", []).append({"status": claim.get("status"), "kind": "reraise_reply", "at": now,
                                            "note": f"Officer replied: {note[:300]}"})
    return True


@router.post("/claims/{claim_id}/reraise/reply")
async def reply_reraise(claim_id: str, body: ReraiseReply, x_staff_key: Optional[str] = Header(None)):
    """The officer answers 'why is my claim stuck'. The family sees the answer on their Track page."""
    staff_name = _verify_staff(x_staff_key)
    if not body.note.strip():
        raise HTTPException(400, "Please write a reply for the family.")
    claim = db.get_claim(claim_id)
    if not claim:
        raise HTTPException(404, "Claim not found")
    if not close_reraise(claim, staff_name, body.note.strip()):
        raise HTTPException(409, "There is no open request from the family.")
    db.save_claim(claim_id, claim)
    db.log_audit(claim_id, "reraise_answered", actor=f"staff:{staff_name}")
    return claim


@router.get("/claims/{claim_id}/history")
async def claim_history(claim_id: str, x_staff_key: Optional[str] = Header(None)):
    """Every recorded action on a claim (who, what, when), from the tamper-proof audit log."""
    _verify_staff(x_staff_key)
    rows = db.audit_entries(claim_id=claim_id, limit=500)
    keep = {"seq", "timestamp", "event", "actor", "extra", "hash"}
    return {"entries": [{k: r.get(k) for k in keep} for r in rows if r.get("event") != "staff_claim_viewed"],
            "chain": db.verify_audit(last_n=500)}


@router.get("/audit/verify")
async def audit_verify(x_staff_key: Optional[str] = Header(None)):
    """Re-checks the audit chain: reports any entry that was changed, removed or inserted."""
    _verify_staff(x_staff_key)
    return db.verify_audit()


@router.post("/claims/{claim_id}/recheck")
async def recheck_claim(claim_id: str, x_staff_key: Optional[str] = Header(None)):
    """Runs every automatic check again now (e.g. after new satellite images or documents)."""
    _verify_staff(x_staff_key)
    if not db.get_claim(claim_id):
        raise HTTPException(404, "Claim not found")
    trust.run_in_background(claim_id, force=True)
    return {"started": True}


@router.get("/claims/{claim_id}/documents/{doc_id}/file")
async def staff_open_document(claim_id: str, doc_id: str, x_staff_key: Optional[str] = Header(None)):
    """An officer opens a document on a claim. Every opening is written to the audit log."""
    staff_name = _verify_staff(x_staff_key)
    claim = db.get_claim(claim_id)
    if not claim:
        raise HTTPException(404, "Claim not found")
    try:
        data, ctype, name = await doc_fetch.read_document(claim, doc_id)
    except LookupError as e:
        raise HTTPException(404, str(e))
    db.log_audit(claim_id, "document_opened", actor=f"staff:{staff_name}", doc_id=doc_id)
    from fastapi import Response
    return Response(data, media_type=ctype, headers={"Content-Disposition": f'inline; filename="{name}"',
                                                     "Cache-Control": "private, no-store"})


class DocumentRequest(BaseModel):
    doc_type: str
    note: str = ""


@router.post("/claims/{claim_id}/document-requests")
async def request_document(claim_id: str, body: DocumentRequest, request: Request, x_staff_key: Optional[str] = Header(None)):
    """Officer asks for one more document. If the family already allowed it in DigiLocker it is fetched
    now; otherwise the family sees the request in the app and approves it on DigiLocker's page."""
    staff_name = _verify_staff(x_staff_key)
    if body.doc_type not in digilocker.RELIEF_DOCS:
        raise HTTPException(422, f"doc_type must be one of {sorted(digilocker.RELIEF_DOCS)}")
    claim = db.get_claim(claim_id)
    if not claim:
        raise HTTPException(404, "Claim not found")
    reqs = claim.setdefault("document_requests", [])
    existing = next((r for r in reqs if r["doc_type"] == body.doc_type and r["status"] != "received"), None)
    req = existing or {
        "id": f"req-{secrets.token_hex(4)}",
        "doc_type": body.doc_type,
        "label": digilocker.RELIEF_DOCS[body.doc_type]["label"],
        "note": body.note[:300],
        "requested_by": staff_name,
        "requested_at": datetime.now(timezone.utc).isoformat(),
        "status": "waiting_for_family",
    }
    if not existing:
        reqs.append(req)
    household = db.get_household(claim["household_id"]) if claim.get("household_id") else None
    st = digilocker.status(household)
    if st["linked"] and body.doc_type in st["consented_docs"]:
        await doc_fetch.attach_from_digilocker(claim, household, doc_fetch.server_base(request), [body.doc_type],
                                               reason=f"requested by {staff_name}")
        doc_fetch.fulfil_requests(claim)
    db.save_claim(claim_id, claim)
    db.log_audit(claim_id, "document_requested", actor=f"staff:{staff_name}", doc_type=body.doc_type,
                 result=req["status"])
    return {"request": req, "digilocker": claim.get("digilocker"), "documents": claim.get("documents", [])}


@router.post("/claims/{claim_id}/digilocker/refresh")
async def refresh_digilocker(claim_id: str, request: Request, x_staff_key: Optional[str] = Header(None)):
    """Try DigiLocker again (e.g. after the family connected it, or DigiLocker was down)."""
    staff_name = _verify_staff(x_staff_key)
    claim = db.get_claim(claim_id)
    if not claim:
        raise HTTPException(404, "Claim not found")
    household = db.get_household(claim["household_id"]) if claim.get("household_id") else None
    await doc_fetch.attach_from_digilocker(claim, household, doc_fetch.server_base(request), reason=f"refresh by {staff_name}")
    doc_fetch.fulfil_requests(claim)
    db.save_claim(claim_id, claim)
    return {"digilocker": claim.get("digilocker"), "documents": claim.get("documents", [])}


@router.get("/dashboard/{view}")
async def get_staff_dashboard(view: str, x_staff_key: Optional[str] = Header(None)):
    staff_name = _verify_staff(x_staff_key)
    all_claims = [c for c in db.list_claims(limit=500) if c.get("status") != "Draft"]

    if view == "summary":
        total_claims = len(all_claims)
        total_relief = sum(float(c.get("relief", {}).get("total", 0.0) or 0.0) for c in all_claims)
        total_claimed = sum(float(c.get("relief", {}).get("claimed_total", 0.0) or 0.0) for c in all_claims)
        approved = len([c for c in all_claims if c.get("status") in ["Approved", "Disbursed"]])
        disbursed = len([c for c in all_claims if c.get("status") == "Disbursed"])
        vulnerable = len([c for c in all_claims if len(c.get("fields", {}).get("vulnerability", [])) > 0])
        return {
            "total_claims": total_claims,
            "total_estimated_relief_inr": round(total_relief, 2),
            "total_claimed_inr": round(total_claimed, 2),
            "approved_claims": approved,
            "disbursed_claims": disbursed,
            "vulnerable_households": vulnerable,
            "avg_processing_time_days": 3.4,
            # used by the map strip
            "claims": total_claims,
            "photos": sum(len(c.get("photos", [])) for c in all_claims),
            "claims_inside_area": sum(1 for c in all_claims if (c.get("area_check") or {}).get("status") == "inside"),
            "claims_outside_area": sum(1 for c in all_claims if (c.get("area_check") or {}).get("status") == "outside"),
            "by_severity": {
                "severe": len([c for c in all_claims if any(
                    (p.get("verification") or {}).get("damage_level") in ("severe", "total") for p in c.get("photos", [])
                )]),
            },
        }

    elif view == "claims.geojson":
        features = []
        no_location = 0
        for c in all_claims:
            photos = c.get("photos", [])
            lat, lon = None, None
            # Extract coordinates from photos or fields
            for p in photos:
                if p.get("lat") and p.get("lon"):
                    lat = float(p["lat"])
                    lon = float(p["lon"])
                    break

            fields = c.get("fields", {})
            location = "photo_gps"
            if lat is None or lon is None:
                # No GPS in any photo: put the claim at its state's centre, marked approximate.
                centre = _STATE_CENTRES.get(str(fields.get("state") or "").strip().lower())
                if not centre:
                    no_location += 1
                    continue  # nowhere honest to put it; counted instead
                lat, lon = centre
                location = "approximate_state"

            fields = c.get("fields", {})
            relief = c.get("relief", {})
            ver = photos[0].get("verification", {}) if photos else {}

            features.append({
                "type": "Feature",
                "geometry": {
                    "type": "Point",
                    "coordinates": [lon, lat],
                },
                "properties": {
                    "claim_id": c.get("id"),
                    "name": fields.get("name", "Claimant"),
                    "village": fields.get("village", ""),
                    "district": fields.get("district", ""),
                    "status": c.get("status", "Submitted"),
                    "disaster_type": c.get("disaster_type", "cyclone"),
                    "total_relief": relief.get("total", 0),
                    "damage_level": ver.get("damage_level", "severe"),
                    "vulnerable": len(fields.get("vulnerability", [])) > 0,
                    "location": location,
                    "damage_score": _DAMAGE_SCORE.get(ver.get("damage_level") or "", 0),
                    "area_status": (c.get("area_check") or {}).get("status"),
                    "area_match": ((c.get("area_check") or {}).get("matches") or [{}])[0].get("title"),
                },
            })
        return {"type": "FeatureCollection", "features": features, "no_location_count": no_location}

    elif view == "heatmap.geojson":
        # Generate heatmap clusters from submitted claims
        features = []
        for c in all_claims:
            photos = c.get("photos", [])
            lat, lon = 19.8135, 85.8312
            for p in photos:
                if p.get("lat") and p.get("lon"):
                    lat, lon = float(p["lat"]), float(p["lon"])
                    break
            intensity = min(1.0, float(c.get("relief", {}).get("total", 50000)) / 150000.0)
            features.append({
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [lon, lat]},
                "properties": {"intensity": intensity, "weight": intensity * 10},
            })
        return {"type": "FeatureCollection", "features": features}

    elif view == "patterns":
        # Village pattern alerts: amounts far above the village, one phone filing many claims,
        # bursts, odd-one-out locations, the same witness on many claims
        return patterns.village_report(all_claims)

    elif view in ("flood-extent.geojson", "disaster-areas.geojson"):
        # Live affected areas from SACHET, GDACS, USGS and NASA FIRMS (no fixed or demo maps).
        await disaster_areas.ensure_fresh()
        return disaster_areas.areas_geojson(days=14)

    elif view == "fraud-flags":
        flags = []
        phone_map: Dict[str, List[str]] = {}
        for c in all_claims:
            phone = c.get("fields", {}).get("phone")
            cid = c.get("id")
            if phone:
                phone_map.setdefault(phone, []).append(cid)

            # Check cross-claim duplicate photos
            for p in c.get("photos", []):
                dup_of = p.get("duplicate_of_claim_id")
                if dup_of:
                    flags.append({
                        "type": "duplicate_photo",
                        "severity": "high",
                        "claim_id": cid,
                        "flagged_photo_id": p.get("id"),
                        "matched_earlier_claim": dup_of,
                        "description": f"Photo hash matches an earlier claim ({dup_of})",
                    })

        for phone, cids in phone_map.items():
            if len(cids) > 1:
                flags.append({
                    "type": "phone_reuse",
                    "severity": "medium",
                    "phone": phone[:4] + "******",
                    "claim_ids": cids,
                    "description": f"Phone number used across {len(cids)} separate claims",
                })

        for c in all_claims:
            area = c.get("area_check") or {}
            if area.get("status") == "outside":
                flags.append({
                    "type": "outside_disaster_area",
                    "severity": "medium",
                    "claim_id": c.get("id"),
                    "description": "Photo location is outside every live disaster area for this disaster type",
                })

        return {"total_flags": len(flags), "flags": flags}

    raise HTTPException(404, f"Unknown dashboard view: {view}")
