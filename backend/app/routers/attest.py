"""Neighbour / panchayat confirmations. The family shares a link; the witness opens it on their own
phone, sees only a short summary (name, village, disaster, date: no documents or photos of the
inside of the house) and confirms what they know. Each confirmation adds to the trust score."""
import hashlib
import re
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .. import evidence, trust
from ..db import db

router = APIRouter(prefix="/attest", tags=["attest"])
MAX_ATTESTATIONS = 5


class Attestation(BaseModel):
    name: str = Field(..., min_length=2, max_length=80)
    phone: str = Field(..., min_length=10, max_length=15)
    role: str
    relation: Optional[str] = Field(None, max_length=80)
    knows_family: bool
    lives_there: bool
    intact_before: bool
    damaged_by_disaster: bool
    note: Optional[str] = Field(None, max_length=400)
    # where the witness is when confirming (optional; asked from their phone's location)
    lat: Optional[float] = Field(None, ge=-90, le=90)
    lon: Optional[float] = Field(None, ge=-180, le=180)
    accuracy_m: Optional[float] = Field(None, ge=0, le=100000)


def _claim(token: str):
    try:
        claim_id = evidence.read_attest_token(token)
    except ValueError as e:
        raise HTTPException(400, str(e))
    claim = db.get_claim(claim_id)
    if not claim or claim.get("status") == "Draft":
        raise HTTPException(404, "Claim not found")
    return claim


def _digits(p) -> str:
    return re.sub(r"\D", "", str(p or ""))[-10:]


@router.get("/{token}")
async def summary(token: str):
    claim = _claim(token)
    f = claim.get("fields") or {}
    return {
        "claim_id": claim["id"],
        "name": f.get("name"),
        "village": f.get("village"),
        "district": f.get("district"),
        "disaster_type": f.get("disaster_type") or claim.get("disaster_type"),
        "submitted_at": claim.get("submitted_at"),
        "date_of_incident": f.get("date_of_incident"),
        "losses": [l.get("type") for l in f.get("losses", []) if isinstance(l, dict)][:6],
        "confirmations": len(claim.get("attestations") or []),
    }


@router.post("/{token}")
async def confirm(token: str, body: Attestation, request: Request):
    claim = _claim(token)
    if body.role not in evidence.ROLES:
        raise HTTPException(422, "Choose who you are")
    phone = _digits(body.phone)
    if len(phone) != 10:
        raise HTTPException(422, "Enter a 10-digit mobile number")
    if phone == _digits((claim.get("fields") or {}).get("phone")):
        raise HTTPException(422, "The family cannot confirm their own claim. Ask a neighbour or panchayat member.")
    atts = claim.setdefault("attestations", [])
    phone_hash = hashlib.sha256(phone.encode()).hexdigest()[:20]
    if any(a.get("phone_hash") == phone_hash for a in atts):
        raise HTTPException(409, "This phone number has already confirmed this claim.")
    if len(atts) >= MAX_ATTESTATIONS:
        raise HTTPException(409, "This claim already has enough confirmations.")
    if not (body.knows_family and (body.lives_there or body.damaged_by_disaster)):
        raise HTTPException(422, "Only confirm what you know to be true. If you cannot confirm, close this page.")
    atts.append({
        "name": body.name.strip(),
        "phone_masked": f"XXXXXX{phone[-4:]}",
        "phone_hash": phone_hash,
        "role": body.role,
        "relation": (body.relation or "").strip(),
        "confirms": {"knows_family": body.knows_family, "lives_there": body.lives_there,
                     "intact_before": body.intact_before, "damaged_by_disaster": body.damaged_by_disaster},
        "note": (body.note or "").strip(),
        "at": datetime.now(timezone.utc).isoformat(),
        "ip_hash": hashlib.sha256((request.client.host if request.client else "").encode()).hexdigest()[:12],
        "lat": body.lat,
        "lon": body.lon,
        "accuracy_m": body.accuracy_m,
    })
    claim["witness_checks"] = evidence.witness_check(claim)
    claim["trust"] = trust.compute(claim)
    db.save_claim(claim["id"], claim)
    db.log_audit(claim["id"], "attestation_added", role=body.role)
    return {"ok": True, "confirmations": len(atts)}
