"""
Status & Claim Tracking Router
"""
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from fastapi import APIRouter, Header, HTTPException

from .. import config, doc_fetch
from ..db import db
from ..schemas import StatusUpdate

router = APIRouter(prefix="/status", tags=["tracking"])

ALLOWED_STATUSES = {"Draft", "Submitted", "Under Review", "Verified", "Approved", "Disbursed", "Rejected"}


def _verify_staff(x_staff_key: Optional[str] = Header(None)) -> str:
    if not x_staff_key:
        raise HTTPException(401, "Staff key required")
    key = x_staff_key.strip()
    for name, s_key in config.STAFF_API_KEYS.items():
        if key == s_key:
            return name
    if key == config.DASHBOARD_API_KEY:
        return "dashboard_admin"
    raise HTTPException(401, "Invalid staff key")


@router.get("/{claim_id}")
async def get_status(
    claim_id: str,
    x_claim_token: Optional[str] = Header(None),
    x_staff_key: Optional[str] = Header(None),
):
    # The family (claim token) or an official (staff key) may see the timeline.
    if x_staff_key:
        _verify_staff(x_staff_key)
        claim = db.get_claim(claim_id)
        if not claim:
            raise HTTPException(404, "Claim not found")
    else:
        from .claims import _get_claim_with_auth
        claim = _get_claim_with_auth(claim_id, x_claim_token)
    return {
        "claim_id": claim.get("id"),
        "status": claim.get("status", "Draft"),
        "updated_at": claim.get("updated_at"),
        "timeline": claim.get("history", []),
    }


@router.put("/{claim_id}")
async def update_status(
    claim_id: str,
    body: StatusUpdate,
    x_staff_key: Optional[str] = Header(None),
):
    staff_name = _verify_staff(x_staff_key)
    if body.status not in ALLOWED_STATUSES:
        raise HTTPException(422, f"status must be one of {sorted(ALLOWED_STATUSES)}")

    claim = db.get_claim(claim_id)
    if not claim:
        raise HTTPException(404, "Claim not found")

    old_status = claim.get("status", "Draft")
    if old_status == body.status and not (body.note or "").strip():
        # same status again (e.g. a double click): nothing changes, nothing is logged twice
        return {"claim_id": claim_id, "status": old_status, "updated_at": claim.get("updated_at"),
                "timeline": claim.get("history", []), "unchanged": True}
    now_iso = datetime.now(timezone.utc).isoformat()
    claim["status"] = body.status
    claim["updated_at"] = now_iso
    claim["history"].append({
        "status": body.status,
        "note": body.note or f"Status changed to {body.status} by {staff_name}",
        "at": now_iso,
    })

    # a status change answers the family's open "why is it stuck" request
    from .staff import close_reraise
    close_reraise(claim, staff_name, body.note or f"Status changed to {body.status}.")

    if body.status in doc_fetch.FINAL_STATUSES:
        # Claim closed: delete our copies of DigiLocker documents (the originals stay in DigiLocker).
        await doc_fetch.purge_digilocker_copies(claim)

    db.save_claim(claim_id, claim)
    db.log_audit(claim_id, "status_changed", actor=f"staff:{staff_name}", old=old_status, new=body.status)

    return {
        "claim_id": claim_id,
        "status": body.status,
        "updated_at": now_iso,
        "timeline": claim["history"],
    }
