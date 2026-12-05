"""
Attaches a family's DigiLocker documents to a claim when it reaches the server, and records what
is still pending, so the officer always sees one of:
  fetched      - documents came straight from DigiLocker
  partial      - some came, some are not in the family's DigiLocker
  pending_link - the family never connected DigiLocker (they get a link in the app)
  expired      - their DigiLocker permission ran out (they get a link in the app)
  unreachable  - DigiLocker was down; tried again on the next claim update
"""
import logging
import secrets
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import Request

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from . import config, digilocker, image_storage, mesh_crypto
from .db import db

log = logging.getLogger(__name__)
FINAL_STATUSES = {"Disbursed", "Rejected"}


def server_base(request: Request) -> str:
    """Public address of this server (Render/Cloud Run sit behind a proxy)."""
    if config.PUBLIC_BASE_URL:
        return config.PUBLIC_BASE_URL
    proto = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip()
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    return f"{proto}://{host}"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _file_key() -> AESGCM:
    return AESGCM(mesh_crypto.mesh_engine.derive_secret("digilocker-file-v1"))


def encrypt_file(data: bytes, claim_id: str, doc_id: str) -> bytes:
    """Official documents are stored encrypted: a leaked storage link reveals nothing."""
    iv = secrets.token_bytes(12)
    return iv + _file_key().encrypt(iv, data, f"{claim_id}/{doc_id}".encode())


def decrypt_file(blob: bytes, claim_id: str, doc_id: str) -> bytes:
    return _file_key().decrypt(blob[:12], blob[12:], f"{claim_id}/{doc_id}".encode())


async def read_document(claim: Dict[str, Any], doc_id: str):
    """(bytes, content_type, filename) of one document on a claim; decrypts DigiLocker copies."""
    d = next((x for x in claim.get("documents", []) if str(x.get("id")) == str(doc_id)), None)
    if not d:
        raise LookupError("Document not found")
    if d.get("purged_at"):
        raise LookupError("This copy was deleted when the claim was closed. The original is in DigiLocker.")
    blob = await image_storage.storage_service.read_file(d.get("path"), d.get("url"))
    data = decrypt_file(blob, claim["id"], d["id"]) if d.get("encrypted") else blob
    return data, d.get("content_type") or "application/octet-stream", d.get("filename") or d.get("doc_type") or "document"


async def attach_from_digilocker(claim: Dict[str, Any], household: Optional[Dict[str, Any]], base: str,
                                 doc_types: Optional[List[str]] = None, reason: str = "claim submitted") -> Dict[str, Any]:
    """Fetches the requested (default: all allowed) documents and adds them to claim["documents"].
    Never raises: problems become a status the officer can see."""
    claim.setdefault("documents", [])
    state = claim.setdefault("digilocker", {})
    if not household:
        state.update({"status": "pending_link", "checked_at": _now()})
        return state
    st = digilocker.status(household)
    if not st["linked"]:
        state.update({"status": "expired" if st["expired"] else "pending_link", "checked_at": _now()})
        return state

    wanted = doc_types or st["consented_docs"]
    have = {d.get("doc_type") for d in claim["documents"] if d.get("source") == "digilocker"}
    wanted = [d for d in wanted if d not in have]
    res = await digilocker.fetch_documents(household, wanted, base) if wanted else {"files": [], "missing": [], "not_allowed": [], "error": None}

    for doc_type, name, data, ctype, meta in res["files"]:
        doc_id = f"dl-{secrets.token_hex(6)}"
        url, path = await image_storage.storage_service.save_image(
            encrypt_file(data, claim["id"], doc_id), f"{doc_id}.bin", "application/octet-stream", folder="digilocker"
        )
        claim["documents"].append({
            "id": doc_id,
            "encrypted": True,
            "size": len(data),
            "doc_type": doc_type,
            "filename": name,
            "content_type": ctype,
            "source": "digilocker",
            "issuer": meta.get("issuer"),
            "digilocker_uri": meta.get("uri"),
            "url": url,
            "path": path,
            "received_at": _now(),
        })
        db.log_audit(claim["id"], "digilocker_document_fetched", doc_type=doc_type, reason=reason,
                     household_id=household.get("household_id"))

    fetched = sorted({d["doc_type"] for d in claim["documents"] if d.get("source") == "digilocker"})
    missing = sorted(set(res["missing"]) - set(fetched))
    if res["error"] in ("not_linked", "consent_expired"):
        status = "expired" if res["error"] == "consent_expired" else "pending_link"
    elif res["error"]:
        status = "unreachable"
    else:
        status = "fetched" if not missing else ("partial" if fetched else "missing")
    state.update({"status": status, "fetched": fetched, "missing": missing,
                  "not_allowed": res.get("not_allowed", []), "checked_at": _now()})
    db.save_household(household["household_id"], household)  # keeps refreshed tokens / document list
    return state


def fulfil_requests(claim: Dict[str, Any]) -> None:
    """Marks officer requests done when the document is now on the claim."""
    have = {d.get("doc_type") for d in claim.get("documents", []) if d.get("source") in ("digilocker", "upload")}
    for r in claim.get("document_requests", []):
        if r.get("status") != "received" and r.get("doc_type") in have:
            r["status"] = "received"
            r["received_at"] = _now()


async def purge_digilocker_copies(claim: Dict[str, Any]) -> int:
    """When a claim is closed, delete our copies of DigiLocker documents (the originals stay in DigiLocker)."""
    n = 0
    for d in claim.get("documents", []):
        if d.get("source") not in ("digilocker", "upload") or d.get("purged_at"):
            continue
        try:
            await image_storage.storage_service.delete_file(d.get("path"), d.get("url"))
        except Exception as e:
            log.warning("Could not delete DigiLocker copy %s: %s", d.get("id"), e)
        d["url"] = None
        d["path"] = None
        d["purged_at"] = _now()
        n += 1
    if n:
        db.log_audit(claim["id"], "digilocker_copies_deleted", count=n)
    return n
