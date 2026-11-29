"""
Household Document Vault & DigiLocker Integration Router
"""
import secrets
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, File, Form, Header, HTTPException, Request, Response, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse

from .. import id_gen, image_storage
from ..db import db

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


@router.post("/households/{household_id}/documents", status_code=201)
async def upload_document(
    household_id: str,
    doc_type: str = Form(...),
    file: UploadFile = File(...),
    x_household_token: Optional[str] = Header(None),
):
    hh = _get_household_with_auth(household_id, x_household_token)
    file_bytes = await file.read()
    content_type = file.content_type or "application/octet-stream"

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


# --- DigiLocker Mock Consent Integration ---

# one-time consent codes: code -> (household_id, expires_at)
_CONSENT_CODES: Dict[str, Tuple[str, float]] = {}


def _household_for_code(code: str, use_up: bool) -> str:
    entry = _CONSENT_CODES.get(code)
    if not entry or entry[1] < time.time():
        _CONSENT_CODES.pop(code, None)
        raise HTTPException(403, "This DigiLocker link has expired. Please start again from the app.")
    if use_up:
        _CONSENT_CODES.pop(code, None)
    return entry[0]

@router.get("/households/{household_id}/digilocker/start")
async def start_digilocker(household_id: str, x_household_token: Optional[str] = Header(None)):
    _get_household_with_auth(household_id, x_household_token)
    # The consent page is opened in the browser (no headers), so it gets a one-time code instead.
    code = secrets.token_urlsafe(24)
    _CONSENT_CODES[code] = (household_id, time.time() + 600)
    consent_url = f"/digilocker/consent?code={code}"
    return {
        "consent_url": consent_url,
        "banner": "DigiLocker Mock (Pre-disaster document retrieval)",
    }


@router.get("/digilocker/consent")
async def digilocker_consent_page(code: str):
    household_id = _household_for_code(code, use_up=False)
    html_content = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <title>DigiLocker Consent — Aapke Liye</title>
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <style>
            body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #f8fafc; padding: 2rem; display: flex; justify-content: center; }}
            .card {{ background: white; border-radius: 12px; padding: 2rem; max-width: 480px; box-shadow: 0 4px 6px -1px rgba(0,0,0,0.1); }}
            .badge {{ background: #e0f2fe; color: #0369a1; padding: 4px 10px; border-radius: 9999px; font-weight: 600; font-size: 12px; }}
            h2 {{ color: #0f172a; margin-top: 1rem; }}
            p {{ color: #475569; font-size: 14px; line-height: 1.5; }}
            .btn {{ display: block; width: 100%; text-align: center; background: #2563eb; color: white; padding: 12px; border-radius: 8px; text-decoration: none; font-weight: 600; margin-top: 1rem; }}
        </style>
    </head>
    <body>
        <div class="card">
            <span class="badge">Official DigiLocker Gateway (Demo Mode)</span>
            <h2>Disaster Document Vault Sync</h2>
            <p>You are granting <b>Aapke Liye</b> secure permission to fetch verified demographic credentials (Aadhaar & NFSA Ration Card) directly into your disaster preparedness vault.</p>
            <p>Household ID: <code>{household_id}</code></p>
            <a href="callback?code={code}" class="btn">Allow & Import Verified Records</a>
        </div>
    </body>
    </html>
    """
    return HTMLResponse(content=html_content)


@router.get("/digilocker/callback")
async def digilocker_callback(code: str):
    household_id = _household_for_code(code, use_up=True)
    hh = db.get_household(household_id)
    if not hh:
        raise HTTPException(404, "Household not found")

    now_iso = datetime.now(timezone.utc).isoformat()
    # Add verified mock documents
    sample_docs = [
        {
            "id": "dl-aadhaar-" + uuid.uuid4().hex[:6],
            "doc_type": "aadhaar",
            "content_type": "application/pdf",
            "source": "digilocker_mock",
            "created_at": now_iso,
            "file_url": "/static/sample_aadhaar.pdf",
        },
        {
            "id": "dl-ration-" + uuid.uuid4().hex[:6],
            "doc_type": "ration_card",
            "content_type": "application/pdf",
            "source": "digilocker_mock",
            "created_at": now_iso,
            "file_url": "/static/sample_ration.pdf",
        },
    ]

    existing_types = {d.get("doc_type") for d in hh.get("documents", [])}
    for doc in sample_docs:
        if doc["doc_type"] not in existing_types:
            hh["documents"].append(doc)

    db.save_household(household_id, hh)
    db.log_audit(None, "digilocker_imported", household_id=household_id)
    return RedirectResponse(url="/prepare")


@router.post("/households/{household_id}/digilocker/mock")
async def digilocker_mock_api(household_id: str, x_household_token: Optional[str] = Header(None)):
    hh = _get_household_with_auth(household_id, x_household_token)

    now_iso = datetime.now(timezone.utc).isoformat()
    sample_docs = [
        {
            "id": "dl-aadhaar-" + uuid.uuid4().hex[:6],
            "doc_type": "aadhaar",
            "content_type": "application/pdf",
            "source": "digilocker_mock",
            "created_at": now_iso,
            "file_url": "/static/sample_aadhaar.pdf",
        },
        {
            "id": "dl-ration-" + uuid.uuid4().hex[:6],
            "doc_type": "ration_card",
            "content_type": "application/pdf",
            "source": "digilocker_mock",
            "created_at": now_iso,
            "file_url": "/static/sample_ration.pdf",
        },
    ]

    existing_types = {d.get("doc_type") for d in hh.get("documents", [])}
    added = []
    for doc in sample_docs:
        if doc["doc_type"] not in existing_types:
            hh["documents"].append(doc)
            added.append(doc)

    db.save_household(household_id, hh)
    return added
