"""
Mesh Relay Intake and Verification Router

Accepts claims carried phone-to-phone with no network:
  v1  - small sealed envelope (form fields only; QR / file hand-off)
  v2  - one signed package with everything: fields, photos (GPS + time + fingerprint),
        vault / DigiLocker documents, voice note, and the claimant's private tracking token.

Any phone that gets internet can POST a package here. The server checks the sealing phone's
signature, opens it, stores the files exactly like a normal upload, and returns a signed
receipt that travels back through the mesh so every relay phone can delete its copy.
"""
import base64
import hashlib
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request

from .. import ai_service, capture_proof, digilocker, disaster_areas, trust, doc_fetch, id_gen, image_storage, mesh_crypto, vision_service
from ..db import db
from .claims import _recalculate_claim

log = logging.getLogger(__name__)
router = APIRouter(prefix="/mesh", tags=["mesh"])

MAX_PHOTOS = 10
MAX_DOCUMENTS = 12
PHOTO_TYPES = {"image/jpeg", "image/png", "image/webp", "image/heic", "image/heif"}
DOC_TYPES = PHOTO_TYPES | {"application/pdf"}
AUDIO_TYPES = {"audio/webm", "audio/ogg", "audio/mpeg", "audio/mp4", "audio/wav", "audio/x-wav", "audio/aac"}
HEADER_FIELDS = ("v", "claim_id", "created_at", "priority", "expires_at", "device_key", "alg")


@router.get("/public-key")
async def get_mesh_public_key():
    return mesh_crypto.mesh_engine.get_public_key_info()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _header_only(envelope: Dict[str, Any]) -> Dict[str, Any]:
    """What we keep about the carried package (never the encrypted bytes: Firestore has a 1 MB limit)."""
    rec = {k: envelope.get(k) for k in HEADER_FIELDS if envelope.get(k) is not None}
    if envelope.get("ct"):
        rec["ct_sha256"] = hashlib.sha256(envelope["ct"].encode("ascii")).hexdigest()
        rec["ct_chars"] = len(envelope["ct"])
    rec["received_at"] = _now_iso()
    return rec


def _receipt_for(claim_id: str) -> Dict[str, Any]:
    receipt = db.get_mesh_receipt(claim_id)
    if not receipt or not receipt.get("signature_p256"):
        receipt = mesh_crypto.mesh_engine.sign_receipt(claim_id)
        db.save_mesh_receipt(claim_id, receipt)
    return receipt


def _decode_file(item: Dict[str, Any], allowed: set, kind: str) -> bytes:
    ctype = (item.get("content_type") or "").lower()
    if ctype not in allowed:
        raise mesh_crypto.PackageError(f"{kind} type not allowed: {ctype or 'missing'}")
    data = base64.b64decode(item.get("data") or "", validate=False)
    if not data:
        raise mesh_crypto.PackageError(f"empty {kind}")
    if item.get("sha256") and hashlib.sha256(data).hexdigest() != item["sha256"]:
        raise mesh_crypto.PackageError(f"{kind} fingerprint does not match")
    return data


def _num(v):
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


async def _store_photos(claim: Dict[str, Any], photos: List[Dict[str, Any]], package_device_key: Optional[str] = None):
    """Stores relayed photos. Like direct uploads, only in-app camera photos are accepted: each must
    carry the proof signed on the phone at the click (fingerprint + GPS + time). Others are left out
    and listed in `rejected_photos` so the officer can see that something was refused and why."""
    for item in photos[:MAX_PHOTOS]:
        data = _decode_file(item, PHOTO_TYPES, "photo")
        digest = vision_service.hash_photo(data)
        if any(p.get("sha256") == digest for p in claim["photos"]):
            continue
        try:
            capture = capture_proof.check(
                data, item.get("capture_proof"), item.get("capture_sig"), claim, package_device_key=package_device_key
            )
        except capture_proof.ProofError as e:
            claim.setdefault("rejected_photos", []).append({"sha256": digest, "reason": str(e)})
            db.log_audit(claim["id"], "photo_rejected", reason=str(e), via="mesh")
            continue
        dup_claim = db.find_duplicate_photo(digest, current_claim_id=claim["id"])
        url, path = await image_storage.storage_service.save_image(
            data, item.get("filename") or "photo.jpg", item.get("content_type") or "image/jpeg"
        )
        verification = await vision_service.verify_damage_photo(
            data, item.get("content_type") or "image/jpeg", disaster_type=claim.get("disaster_type") or "disaster"
        )
        verification["duplicate"] = dup_claim is not None
        verification["sealed_on_device"] = True  # the whole package was also signed by the phone
        record = {
            "id": len(claim["photos"]) + 1,
            "sha256": digest,
            "url": url,
            "path": path,
            "duplicate_of_claim_id": dup_claim,
            "verification": verification,
        }
        capture_proof.apply(record, capture)
        claim["photos"].append(record)
        db.index_photo(digest, claim["id"])


async def _store_documents(claim: Dict[str, Any], documents: List[Dict[str, Any]]):
    for item in documents[:MAX_DOCUMENTS]:
        data = _decode_file(item, DOC_TYPES, "document")
        digest = hashlib.sha256(data).hexdigest()
        if any(d.get("sha256") == digest for d in claim["documents"]):
            continue
        url, path = await image_storage.storage_service.save_image(
            data, item.get("filename") or "document", item.get("content_type") or "application/pdf", folder="mesh-documents"
        )
        claim["documents"].append({
            "id": len(claim["documents"]) + 1,
            "doc_type": str(item.get("doc_type") or "other")[:40],
            "filename": str(item.get("filename") or "document")[:120],
            "content_type": item.get("content_type"),
            "source": item.get("source") if item.get("source") in ("upload", "digilocker", "digilocker_mock", "vault") else "vault",
            "sha256": digest,
            "size": len(data),
            "url": url,
            "path": path,
            "received_at": _now_iso(),
        })


def _household_from_payload(payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The package may name the family's vault. It must carry that vault's own token (inside the
    sealed part), so a package can never pull in another family's DigiLocker documents."""
    ref = payload.get("household") or {}
    hid, token = str(ref.get("id") or ""), str(ref.get("token") or "")
    if not hid or not token:
        return None
    hh = db.get_household(hid)
    if not hh or not hh.get("token_hash") or not id_gen.verify_token(token, hh["token_hash"]):
        log.warning("Mesh package named a family vault without a valid token")
        return None
    return hh


async def _ingest_v2(envelope: Dict[str, Any], base: str) -> Dict[str, Any]:
    claim_id = str(envelope.get("claim_id") or "")
    existing = db.get_claim(claim_id) if claim_id else None
    if existing:
        if existing.get("mesh_device_key") == envelope.get("device_key"):
            # Same package arriving again through another relay: already done.
            return {"status": "already_delivered", "receipt": _receipt_for(claim_id)}
        raise HTTPException(409, "This claim ID is already used by another claim")

    try:
        payload = mesh_crypto.mesh_engine.open_package_v2(envelope)
    except mesh_crypto.PackageError as e:
        log.warning("Rejected mesh package %s: %s", claim_id, e)
        raise HTTPException(422, f"Package rejected: {e}")

    now_iso = _now_iso()
    fields = payload.get("fields") or {}
    token = str(payload.get("claim_token") or "")
    if len(token) < 20:
        raise HTTPException(422, "Package rejected: missing claim token")
    claim: Dict[str, Any] = {
        "id": claim_id,
        "token_hash": id_gen.hash_token(token),
        "language": payload.get("language", "en"),
        "disaster_type": payload.get("disaster_type") or fields.get("disaster_type") or "disaster",
        "consent_text_version": payload.get("consent_text_version", "v1"),
        "consent_given_at": payload.get("sealed_at") or envelope["created_at"],
        "status": "Draft",
        "transcript": payload.get("transcript"),
        "fields": fields,
        "missing_fields": [],
        "follow_up_questions": [],
        "photos": [],
        "documents": [],
        "recordings": [],
        "history": [{"status": "Draft", "note": "Sealed offline in the disaster area", "at": envelope["created_at"]}],
        "created_at": envelope["created_at"],
        "updated_at": now_iso,
        "relayed_via_mesh": True,
        "mesh_device_key": envelope["device_key"],
        "mesh_priority": envelope["priority"],
        "mesh_package_version": 2,
    }
    try:
        # Voice note: transcribe + fill missing fields, the same as a normal recording.
        audio = payload.get("audio")
        if audio:
            audio_bytes = _decode_file(audio, AUDIO_TYPES, "voice note")
            result = await ai_service.process_audio_claim(
                audio_bytes, audio["content_type"], claim["language"], existing_fields=claim["fields"]
            )
            claim["transcript"] = result.get("transcript") or claim.get("transcript")
            claim["fields"] = {**(result.get("fields") or {}), **{k: v for k, v in fields.items() if v not in (None, "", [])}}
            claim["recordings"].append({"id": 1, "uploaded_at": now_iso, "status": "processed", "via": "mesh"})
        # Typed description (offline): same field extraction as a normal text claim.
        text = str(payload.get("text") or "").strip()[:5000]
        if text:
            result = await ai_service.process_text_claim(text, claim["language"], existing_fields=claim["fields"])
            prior = claim.get("transcript") or ""
            claim["transcript"] = f"{prior}\n{text}".strip()
            claim["fields"] = {**(result.get("fields") or {}), **{k: v for k, v in fields.items() if v not in (None, "", [])}}
        if claim["fields"].get("disaster_type"):
            claim["disaster_type"] = claim["fields"]["disaster_type"]
        await _store_photos(claim, payload.get("photos") or [], package_device_key=envelope["device_key"])
        await _store_documents(claim, payload.get("documents") or [])
    except mesh_crypto.PackageError as e:
        raise HTTPException(422, f"Package rejected: {e}")

    # Official documents: fetched now from the family's DigiLocker (the package only says which).
    household = _household_from_payload(payload)
    if household:
        claim["household_id"] = household["household_id"]
        claim["fields"]["household_id"] = household["household_id"]
    wanted = (payload.get("household") or {}).get("digilocker_docs") or None
    await doc_fetch.attach_from_digilocker(claim, household, base, wanted, reason="delivered through the mesh")

    _recalculate_claim(claim)
    if payload.get("submit", True):
        claim["status"] = "Submitted"
        claim["submitted_at"] = now_iso
        claim["history"].append({"status": "Submitted", "note": "Delivered via phone-to-phone relay", "at": now_iso})

    await disaster_areas.safe_check_claim(claim, timeout=15)  # the relay phone is waiting
    db.save_claim(claim_id, claim)
    trust.run_in_background(claim_id)  # satellite, before photo, documents, trust score
    db.save_mesh_envelope(claim_id, _header_only(envelope))
    receipt = _receipt_for(claim_id)
    db.log_audit(claim_id, "mesh_claim_ingested", version=2, priority=envelope["priority"],
                 photos=len(claim["photos"]), documents=len(claim["documents"]))
    return {"status": "delivered", "receipt": receipt}


async def _ingest_v1(envelope: Dict[str, Any]) -> Dict[str, Any]:
    claim_id = envelope.get("claim_id")
    if db.get_claim(claim_id):
        receipt = db.get_mesh_receipt(claim_id)
        if receipt:
            return {"status": "already_delivered", "receipt": _receipt_for(claim_id)}
        raise HTTPException(409, "This claim ID is already used by another claim")
    try:
        payload = mesh_crypto.mesh_engine.open_envelope(envelope)
    except Exception as e:
        log.error("Failed to decrypt mesh envelope: %s", e)
        raise HTTPException(400, "Envelope integrity verification failed")
    if payload.get("consent") is not True:
        raise HTTPException(422, "Claimant consent missing")

    now_iso = _now_iso()
    fields = payload.get("fields", {})
    claim_data = {
        "id": claim_id,
        "token_hash": id_gen.hash_token(id_gen.new_token()),
        "language": payload.get("language", "en"),
        "disaster_type": fields.get("disaster_type", "disaster"),
        "consent_text_version": payload.get("consent_text_version", "v1"),
        "consent_given_at": payload.get("created_at", now_iso),
        "status": "Submitted",
        "submitted_at": now_iso,
        "fields": fields,
        "missing_fields": [],
        "follow_up_questions": [],
        "photos": [],
        "documents": [],
        "recordings": [],
        "history": [
            {"status": "Draft", "note": "Created offline in disaster area", "at": payload.get("created_at", now_iso)},
            {"status": "Submitted", "note": "Delivered via store-and-forward mesh relay", "at": now_iso},
        ],
        "created_at": payload.get("created_at", now_iso),
        "updated_at": now_iso,
        "relayed_via_mesh": True,
        "mesh_package_version": 1,
    }
    try:
        await _store_photos(claim_data, payload.get("photos") or [])
    except mesh_crypto.PackageError as e:
        log.warning("v1 envelope %s: photos skipped: %s", claim_id, e)
    _recalculate_claim(claim_data)
    db.save_claim(claim_id, claim_data)
    db.save_mesh_envelope(claim_id, _header_only(envelope))
    receipt = _receipt_for(claim_id)
    db.log_audit(claim_id, "mesh_claim_ingested", version=1, priority=envelope.get("priority", "normal"))
    return {"status": "delivered", "receipt": receipt}


@router.post("/envelopes")
async def submit_mesh_envelope(request: Request):
    raw = await request.body()
    if len(raw) > mesh_crypto.MAX_PACKAGE_BYTES * 1.4 + 65536:  # base64 + JSON overhead
        raise HTTPException(413, "Package too large")
    try:
        import json
        envelope = json.loads(raw)
    except Exception:
        raise HTTPException(400, "Body must be a JSON package")
    if not isinstance(envelope, dict) or not envelope.get("claim_id"):
        raise HTTPException(400, "Missing claim_id in envelope")
    if len(str(envelope["claim_id"])) > 80:
        raise HTTPException(400, "Bad claim_id")
    if envelope.get("v") == 2:
        return await _ingest_v2(envelope, doc_fetch.server_base(request))
    return await _ingest_v1(envelope)


@router.get("/receipts/{claim_id}")
async def get_mesh_receipt(claim_id: str):
    receipt = db.get_mesh_receipt(claim_id)
    if not receipt:
        raise HTTPException(404, "No receipt found for this claim")
    if not receipt.get("signature_p256"):
        receipt = _receipt_for(claim_id)
    return receipt
