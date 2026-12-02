"""
Household Document Vault & DigiLocker Integration Router
"""
import secrets
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, File, Form, Header, HTTPException, Request, Response, UploadFile
import logging

from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel

from .. import ai_service, config, digilocker, doc_fetch, id_gen, image_storage, capture_proof
from ..db import db

log = logging.getLogger(__name__)

router = APIRouter(tags=["vault"])


def _get_household_with_auth(household_id: str, x_household_token: Optional[str] = Header(None)) -> Dict[str, Any]:
    hh = db.get_household(household_id)
    if not hh:
        raise HTTPException(404, "Household not found")
    # The vault's secret token is always required: knowing a household ID is not enough.
    token_hash = hh.get("token_hash")
    if not x_household_token:
        raise HTTPException(401, "Household token missing. Open your vault on the phone that created it.")
    if not token_hash or not id_gen.verify_token(x_household_token, token_hash):
        raise HTTPException(403, "Invalid household token")
    return hh


@router.post("/households", status_code=201)
async def create_household():
    ai_service.wake_ai_helper()
    hh_id = id_gen.generate_household_id()
    token = id_gen.new_token()
    token_hash = id_gen.hash_token(token)
    now_iso = datetime.now(timezone.utc).isoformat()

    hh_data = {
        "household_id": hh_id,
        "token_hash": token_hash,
        "created_at": now_iso,
        "updated_at": now_iso,
        "documents": [],
    }

    db.save_household(hh_id, hh_data)
    db.log_audit(None, "household_created", household_id=hh_id)
    return {"household_id": hh_id, "household_token": token}


@router.get("/households/{household_id}")
async def get_household(household_id: str, x_household_token: Optional[str] = Header(None)):
    hh = _get_household_with_auth(household_id, x_household_token)
    return hh


@router.get("/households/{household_id}/documents")
async def list_household_documents(household_id: str, x_household_token: Optional[str] = Header(None)):
    hh = _get_household_with_auth(household_id, x_household_token)
    return hh.get("documents", [])


@router.get("/households/{household_id}/photo-nonce")
def household_photo_nonce(household_id: str, x_household_token: Optional[str] = Header(None)):
    """One-time code for the family's "before" photo, taken with the in-app camera."""
    _get_household_with_auth(household_id, x_household_token)
    return capture_proof.issue_nonce(household_id)


@router.post("/households/{household_id}/documents", status_code=201)
async def upload_document(
    household_id: str,
    doc_type: str = Form(...),
    file: UploadFile = File(...),
    capture_proof_json: Optional[str] = Form(None, alias="capture_proof"),
    capture_sig: Optional[str] = Form(None),
    x_household_token: Optional[str] = Header(None),
):
    hh = _get_household_with_auth(household_id, x_household_token)
    file_bytes = await file.read()
    content_type = file.content_type or "application/octet-stream"

    # The "before" photo of the property must be taken live with the app camera (like damage photos):
    # its GPS and time are what later prove the damage photo shows the same place, and that it was fine
    # before. A gallery or downloaded picture is refused.
    capture = None
    if doc_type == "baseline_photo":
        earlier = [{"lat": (d.get("capture") or {}).get("lat"), "lon": (d.get("capture") or {}).get("lon"),
                    "capture": d.get("capture")} for d in hh.get("documents", []) if d.get("doc_type") == "baseline_photo"]
        try:
            capture = capture_proof.check(file_bytes, capture_proof_json, capture_sig,
                                          {"id": household_id, "photos": [e for e in earlier if e["capture"]]})
        except capture_proof.ProofError as e:
            raise HTTPException(422, str(e))

    url, path = await image_storage.storage_service.save_image(
        file_bytes, file.filename or "doc.jpg", content_type, folder="vault"
    )

    doc_id = str(uuid.uuid4().hex[:8])
    doc_entry = {
        "id": doc_id,
        "doc_type": doc_type,
        "content_type": content_type,
        "source": "upload",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "file_url": url,
        "path": path,
    }
    if capture:
        doc_entry["capture"] = capture
        doc_entry["source"] = "app_camera"

    hh["documents"].append(doc_entry)
    db.save_household(household_id, hh)
    db.log_audit(None, "vault_doc_uploaded", household_id=household_id, doc_type=doc_type)
    return doc_entry


@router.delete("/households/{household_id}/documents/{doc_id}")
async def delete_document(
    household_id: str,
    doc_id: str,
    x_household_token: Optional[str] = Header(None),
):
    hh = _get_household_with_auth(household_id, x_household_token)
    hh["documents"] = [d for d in hh.get("documents", []) if str(d.get("id")) != str(doc_id)]
    db.save_household(household_id, hh)
    return {"ok": True}


@router.get("/households/{household_id}/documents/{doc_id}/file")
async def get_document_file(
    household_id: str,
    doc_id: str,
    x_household_token: Optional[str] = Header(None),
):
    hh = _get_household_with_auth(household_id, x_household_token)
    doc = next((d for d in hh.get("documents", []) if str(d.get("id")) == str(doc_id)), None)
    if not doc:
        raise HTTPException(404, "Document not found")

    try:
        file_bytes = await image_storage.storage_service.read_file(doc.get("path"), doc.get("file_url"))
    except Exception:
        raise HTTPException(404, "This file is no longer stored on the server. Please upload it again.")
    return Response(content=file_bytes, media_type=doc.get("content_type", "image/jpeg"))


# --- DigiLocker: consent once, documents fetched by the server when a claim arrives ---
# The family approves on DigiLocker's own page; the token stays encrypted on this server.
# Mode "simulator" (default) uses the built-in sandbox at /digilocker-sim; "live" uses DigiLocker.

class DigiLockerStart(BaseModel):
    doc_types: Optional[List[str]] = None
    return_to: Optional[str] = "/prepare"
    claim_id: Optional[str] = None      # set when approving an officer's request for one claim


@router.get("/digilocker/info")
async def digilocker_info():
    return {
        "mode": digilocker.mode(),
        "consent_days": config.DIGILOCKER_CONSENT_DAYS,
        "default_docs": digilocker.DEFAULT_DOCS,
        "documents": [{"doc_type": k, "label": v["label"]} for k, v in digilocker.RELIEF_DOCS.items()],
    }


@router.get("/households/{household_id}/digilocker")
async def digilocker_status(household_id: str, x_household_token: Optional[str] = Header(None)):
    hh = _get_household_with_auth(household_id, x_household_token)
    return digilocker.status(hh)


@router.post("/households/{household_id}/digilocker/start")
async def digilocker_start(household_id: str, body: DigiLockerStart, request: Request,
                           x_household_token: Optional[str] = Header(None)):
    hh = _get_household_with_auth(household_id, x_household_token)
    if body.claim_id:
        claim = db.get_claim(body.claim_id)
        if not claim or claim.get("household_id") != household_id:
            raise HTTPException(403, "This claim does not belong to this family")
    url = digilocker.start_link(hh, body.doc_types or [], doc_fetch.server_base(request),
                                return_to=body.return_to or "/prepare", claim_id=body.claim_id)
    db.save_household(household_id, hh)
    db.log_audit(body.claim_id, "digilocker_consent_started", household_id=household_id,
                 docs=digilocker.clean_doc_types(body.doc_types or []))
    return {"authorize_url": url, "mode": digilocker.mode()}


@router.get("/digilocker/callback")
async def digilocker_callback(request: Request, state: str = "", code: Optional[str] = None, error: Optional[str] = None):
    """DigiLocker sends the family back here after they Allow or Deny."""
    try:
        household_id, nonce = digilocker.parse_state(state)
    except PermissionError:
        return RedirectResponse("/prepare?digilocker=error")
    hh = db.get_household(household_id)
    if not hh:
        return RedirectResponse("/prepare?digilocker=error")
    attempt = (hh.get("digilocker_pending") or {}).get(nonce) or {}
    back = attempt.get("return_to") or "/prepare"
    sep = "&" if "?" in back else "?"
    if error or not code:
        (hh.get("digilocker_pending") or {}).pop(nonce, None)
        db.save_household(household_id, hh)
        db.log_audit(attempt.get("claim_id"), "digilocker_consent_denied", household_id=household_id)
        return RedirectResponse(f"{back}{sep}digilocker=denied")
    base = doc_fetch.server_base(request)
    try:
        attempt = await digilocker.finish_link(hh, nonce, code, base)
    except Exception as e:
        log.warning("DigiLocker linking failed: %s", e)
        db.save_household(household_id, hh)
        return RedirectResponse(f"{back}{sep}digilocker=error")
    db.save_household(household_id, hh)
    db.log_audit(attempt.get("claim_id"), "digilocker_consent_given", household_id=household_id,
                 docs=attempt.get("doc_types"), mode=digilocker.mode())

    # Approving an officer's request: fetch just those documents into that claim now.
    if attempt.get("claim_id"):
        claim = db.get_claim(attempt["claim_id"])
        if claim and claim.get("household_id") == household_id:
            await doc_fetch.attach_from_digilocker(claim, hh, base, attempt["doc_types"], reason="officer request approved")
            doc_fetch.fulfil_requests(claim)
            db.save_claim(claim["id"], claim)
    return RedirectResponse(f"{back}{sep}digilocker=linked")


@router.delete("/households/{household_id}/digilocker")
async def digilocker_disconnect(household_id: str, x_household_token: Optional[str] = Header(None)):
    """The family withdraws permission: the server forgets the DigiLocker token at once."""
    hh = _get_household_with_auth(household_id, x_household_token)
    digilocker.unlink(hh)
    db.save_household(household_id, hh)
    db.log_audit(None, "digilocker_disconnected", household_id=household_id)
    return digilocker.status(hh)
