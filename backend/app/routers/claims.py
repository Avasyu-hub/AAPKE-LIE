"""
Claimant APIs for Aapke Liye
"""
import asyncio
import hashlib
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from pathlib import Path

from pydantic import BaseModel
from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Request, Response, UploadFile
from fastapi.responses import JSONResponse

from .. import interview, ai_service, config, entitlement, id_gen, image_storage, legal_templates, pdf_generator, proofs, vision_service, schemes, digilocker, doc_fetch, capture_proof, disaster_areas, evidence, trust
from ..db import db
from ..schemas import ClaimCreate, ClaimFieldsUpdate, ClaimText, HouseholdLink

log = logging.getLogger(__name__)

router = APIRouter(prefix="/claims", tags=["claims"])


def _get_claim_with_auth(claim_id: str, x_claim_token: Optional[str] = Header(None)) -> Dict[str, Any]:
    claim = db.get_claim(claim_id)
    if not claim:
        raise HTTPException(404, "Claim not found")
    # The secret token is always required: knowing a claim ID is not enough to open it.
    token_hash = claim.get("token_hash")
    if not x_claim_token:
        raise HTTPException(401, "Claim token missing. Open this claim on the phone that filed it.")
    if not token_hash or not id_gen.verify_token(x_claim_token, token_hash):
        raise HTTPException(403, "Invalid claim token")
    return claim


def _recalculate_claim(claim: Dict[str, Any]):
    fields = claim.get("fields", {})
    losses = fields.get("losses", [])
    crop_insured = fields.get("crop_insured", False)
    is_hilly = fields.get("is_hilly", False)
    claim["relief"] = entitlement.calculate_relief(losses, crop_insured, is_hilly)

    # vault entries are saved as {"document": ...}; older ones used "doc_type"
    vault_docs = {d.get("document") or d.get("doc_type") for d in claim.get("documents_in_vault", [])}
    claim["relief"]["may_also_qualify"] = schemes.match_schemes(fields, claim.get("language", "en"), vault_docs)
    lost_docs = [d for d in fields.get("documents_lost", []) if d not in vault_docs]
    claim["proof_suggestions"] = proofs.suggest_proofs(lost_docs)


@router.post("", status_code=201)
async def create_claim(body: ClaimCreate):
    ai_service.wake_ai_helper()
    token = id_gen.new_token()
    token_hash = id_gen.hash_token(token)
    claim_id = id_gen.generate_claim_id()
    now_iso = datetime.now(timezone.utc).isoformat()

    claim_data = {
        "id": claim_id,
        "token_hash": token_hash,
        "language": body.language,
        "disaster_type": body.disaster_type,
        "consent_text_version": body.consent_text_version,
        "consent_given_at": now_iso,
        "status": "Draft",
        "transcript": "",
        "fields": {
            "disaster_type": body.disaster_type,
            "losses": [],
            "documents_lost": [],
            "vulnerability": [],
        },
        "missing_fields": ["name", "phone", "village", "district", "state", "losses"],
        "follow_up_questions": [],
        "relief": None,
        "proof_suggestions": [],
        "photos": [],
        "recordings": [],
        "documents_in_vault": [],
        "history": [{"status": "Draft", "note": "Claim initialized", "at": now_iso}],
        "created_at": now_iso,
        "updated_at": now_iso,
        "submitted_at": None,
    }

    _recalculate_claim(claim_data)
    db.save_claim(claim_id, claim_data)
    db.log_audit(claim_id, "claim_created", actor="claimant")

    return {**claim_data, "claim_token": token}


@router.get("/{claim_id}")
async def get_claim(claim_id: str, x_claim_token: Optional[str] = Header(None)):
    claim = _get_claim_with_auth(claim_id, x_claim_token)
    return claim


@router.get("/{claim_id}/schemes")
async def get_claim_schemes(claim_id: str, x_claim_token: Optional[str] = Header(None)):
    """Government and NGO schemes this family may also apply for."""
    claim = _get_claim_with_auth(claim_id, x_claim_token)
    vault_docs = {d.get("document") or d.get("doc_type") for d in claim.get("documents_in_vault", [])}
    return schemes.match_schemes(claim.get("fields", {}), claim.get("language", "en"), vault_docs)


@router.post("/{claim_id}/audio")
async def upload_audio(
    claim_id: str,
    audio: UploadFile = File(...),
    x_claim_token: Optional[str] = Header(None),
):
    claim = _get_claim_with_auth(claim_id, x_claim_token)
    if claim.get("status") != "Draft":
        raise HTTPException(409, "Claim has already been submitted")

    audio_bytes = await audio.read()
    content_type = audio.content_type or "audio/webm"
    language = claim.get("language", "en")

    # Transcribe and extract using Gemini 3.5 Flash Multimodal
    asked = (claim.get("interview") or {}).get("question")
    result = await ai_service.process_audio_claim(
        audio_bytes, content_type, language, existing_fields=claim.get("fields"), asked=asked
    )

    ai_ok = bool(result.get("ai_state"))
    if ai_ok:
        claim["transcript"] = result.get("transcript") or claim.get("transcript")
        claim["fields"] = result.get("fields", claim.get("fields"))
        claim["missing_fields"] = result.get("missing_fields", [])
        claim["follow_up_questions"] = result.get("follow_up_questions", [])
        if claim["fields"].get("disaster_type"):
            claim["disaster_type"] = claim["fields"]["disaster_type"]
        _recalculate_claim(claim)
        interview.advance(claim, "answer")
        claim["ai_unavailable"] = False
    else:
        # The AI could not be reached, so the recording could not be understood. Do NOT count it as an
        # answer (the same question stays) and tell the person to type instead of repeating themselves.
        claim["ai_unavailable"] = True
    claim["recordings"].append({
        "id": len(claim["recordings"]) + 1,
        "uploaded_at": datetime.now(timezone.utc).isoformat(),
        "status": "processed" if ai_ok else "not_understood_ai_unavailable",
    })

    db.save_claim(claim_id, claim)
    db.log_audit(claim_id, "audio_processed", actor="claimant", bytes=len(audio_bytes))
    return claim


@router.post("/{claim_id}/text")
async def send_text(
    claim_id: str,
    body: ClaimText,
    x_claim_token: Optional[str] = Header(None),
):
    claim = _get_claim_with_auth(claim_id, x_claim_token)
    if claim.get("status") != "Draft":
        raise HTTPException(409, "Claim has already been submitted")

    language = claim.get("language", "en")
    iv = claim.get("interview") or {}
    result = await ai_service.process_text_claim(
        body.text, language, existing_fields=claim.get("fields"), asked=iv.get("question")
    )
    if not result.get("ai_state"):  # AI unavailable: still use simple typed answers (name, phone, date, place)
        result["fields"] = interview.fallback_fill(dict(result.get("fields") or {}), iv.get("current"), body.text)
    claim["ai_unavailable"] = not result.get("ai_state")

    prior = claim.get("transcript", "")
    claim["transcript"] = f"{prior}\n{body.text}".strip() if prior else body.text
    claim["fields"] = result.get("fields", claim.get("fields"))
    claim["missing_fields"] = result.get("missing_fields", [])
    claim["follow_up_questions"] = result.get("follow_up_questions", [])
    if claim["fields"].get("disaster_type"):
        claim["disaster_type"] = claim["fields"]["disaster_type"]

    _recalculate_claim(claim)
    interview.advance(claim, "answer")
    db.save_claim(claim_id, claim)
    db.log_audit(claim_id, "text_processed", actor="claimant", chars=len(body.text))
    return claim


@router.get("/{claim_id}/photo-nonce")
def photo_nonce(claim_id: str, x_claim_token: Optional[str] = Header(None)):
    """One-time code the app camera puts into the next photo's signed proof. A photo carrying it
    was certainly taken after this moment, so its time is server-verified."""
    _get_claim_with_auth(claim_id, x_claim_token)
    return capture_proof.issue_nonce(claim_id)


@router.post("/{claim_id}/photos")
async def upload_photo(
    claim_id: str,
    photo: UploadFile = File(...),
    capture_proof_json: Optional[str] = Form(None, alias="capture_proof"),
    capture_sig: Optional[str] = Form(None),
    x_claim_token: Optional[str] = Header(None),
):
    """Damage photos are accepted only from the in-app camera: each carries a proof signed on the
    phone (photo fingerprint + GPS + time). Gallery files, old photos and edited copies are refused.
    GPS and time come only from that proof, never from form fields or the file's EXIF."""
    claim = _get_claim_with_auth(claim_id, x_claim_token)
    if claim.get("status") != "Draft":
        raise HTTPException(409, "Claim has already been submitted")

    photo_bytes = await photo.read()
    digest = vision_service.hash_photo(photo_bytes)

    # Check for duplicate within claim
    for p in claim.get("photos", []):
        if p.get("sha256") == digest:
            return claim

    try:
        capture = capture_proof.check(photo_bytes, capture_proof_json, capture_sig, claim)
    except capture_proof.ProofError as e:
        db.log_audit(claim_id, "photo_rejected", actor="claimant", reason=str(e))
        raise HTTPException(422, str(e))

    # Check cross-claim duplicate
    dup_claim = db.find_duplicate_photo(digest, current_claim_id=claim_id)

    # Save image (Cloudinary or local)
    url, path = await image_storage.storage_service.save_image(
        photo_bytes, photo.filename or "photo.jpg", photo.content_type or "image/jpeg"
    )

    # AI checks, at the same time: damage + genuineness (edited / AI / photo of a screen) + fits the
    # disaster, and the family's own before photo vs. this one (when a before photo is saved)
    disaster = (claim.get("fields") or {}).get("disaster_type") or claim.get("disaster_type") or "disaster"
    where = {"lat": capture["lat"], "lon": capture["lon"], "accuracy_m": capture["accuracy_m"]}
    verification, before_after = await asyncio.gather(
        vision_service.verify_damage_photo(photo_bytes, photo.content_type or "image/jpeg", disaster_type=disaster),
        evidence.compare_with_baseline(claim, where, photo_bytes) if claim.get("household_id") else asyncio.sleep(0),
    )
    verification["duplicate"] = dup_claim is not None
    if before_after:
        verification["before_after"] = before_after

    photo_record = {
        "id": len(claim.get("photos", [])) + 1,
        "sha256": digest,
        "url": url,
        "path": path,
        "duplicate_of_claim_id": dup_claim,
        "verification": verification,
    }
    capture_proof.apply(photo_record, capture)

    claim["photos"].append(photo_record)
    db.save_claim(claim_id, claim)
    db.index_photo(digest, claim_id)
    db.log_audit(
        claim_id, "photo_uploaded", actor="claimant", photo_id=photo_record["id"], damage=verification.get("damage_level"),
        time_source=capture["time_source"], flags=capture["flags"],
    )
    return claim


@router.post("/{claim_id}/photos/{photo_id}/reverify")
async def reverify_photo(
    claim_id: str,
    photo_id: int,
    x_claim_token: Optional[str] = Header(None),
):
    claim = _get_claim_with_auth(claim_id, x_claim_token)
    photo = next((p for p in claim.get("photos", []) if p.get("id") == photo_id), None)
    if not photo:
        raise HTTPException(404, "Photo not found")

    photo_bytes = await image_storage.storage_service.read_file(photo.get("path"), photo.get("url"))
    disaster = (claim.get("fields") or {}).get("disaster_type") or claim.get("disaster_type") or "disaster"
    verification = await vision_service.verify_damage_photo(photo_bytes, disaster_type=disaster)
    photo["verification"].update(verification)  # "status" is set by the check itself (never faked)
    before_after = await evidence.compare_with_baseline(claim, photo, photo_bytes)
    if before_after:
        photo["verification"]["before_after"] = before_after

    db.save_claim(claim_id, claim)
    return claim


@router.post("/{claim_id}/household")
async def link_household(
    claim_id: str,
    body: HouseholdLink,
    x_claim_token: Optional[str] = Header(None),
    x_household_token: Optional[str] = Header(None),
):
    claim = _get_claim_with_auth(claim_id, x_claim_token)
    # Using a family vault also needs that vault's own token, so nobody can pull in another family's papers.
    from .vault import _get_household_with_auth
    household = _get_household_with_auth(body.household_id, x_household_token)

    claim["household_id"] = household.get("household_id")
    claim["fields"]["household_id"] = household.get("household_id")
    claim["documents_in_vault"] = [
        {"document": d.get("doc_type"), "source": d.get("source")}
        for d in household.get("documents", [])
    ]

    # Before / after: every damage photo already on the claim vs. the family's before photo
    await evidence.ensure_before_after(claim)

    _recalculate_claim(claim)
    db.save_claim(claim_id, claim)
    db.log_audit(claim_id, "household_linked", actor="claimant", household_id=body.household_id)
    return claim


@router.patch("/{claim_id}")
async def update_fields(
    claim_id: str,
    body: ClaimFieldsUpdate,
    x_claim_token: Optional[str] = Header(None),
):
    claim = _get_claim_with_auth(claim_id, x_claim_token)
    if claim.get("status") != "Draft":
        raise HTTPException(409, "Claim has already been submitted")

    updates = body.fields.model_dump(exclude_unset=True)
    claim["fields"].update(updates)
    claim["missing_fields"] = [m for m in claim.get("missing_fields", []) if claim["fields"].get(m) in (None, "", [])]

    if claim["fields"].get("disaster_type"):
        claim["disaster_type"] = claim["fields"]["disaster_type"]

    _recalculate_claim(claim)
    if claim.get("interview"):
        interview.advance(claim, "edit")
    db.save_claim(claim_id, claim)
    db.log_audit(claim_id, "fields_updated", actor="claimant", fields=list(updates.keys()))
    return claim


@router.post("/{claim_id}/interview/skip")
async def skip_question(claim_id: str, x_claim_token: Optional[str] = Header(None)):
    """'Skip / I don't know': leaves this question for the officer and asks the next one."""
    claim = _get_claim_with_auth(claim_id, x_claim_token)
    if claim.get("status") != "Draft":
        raise HTTPException(409, "Claim has already been submitted")
    skipped = (claim.get("interview") or {}).get("current")
    interview.advance(claim, "skip")
    db.save_claim(claim_id, claim)
    db.log_audit(claim_id, "question_skipped", actor="claimant", topic=skipped)
    return claim


@router.post("/{claim_id}/interview/start")
async def start_interview(claim_id: str, x_claim_token: Optional[str] = Header(None)):
    """Starts (or resumes) the guided interview: returns the first question still needed."""
    claim = _get_claim_with_auth(claim_id, x_claim_token)
    if claim.get("status") != "Draft":
        raise HTTPException(409, "Claim has already been submitted")
    interview.advance(claim, "edit")
    db.save_claim(claim_id, claim)
    return claim


@router.post("/{claim_id}/submit")
async def submit_claim(
    claim_id: str,
    request: Request,
    x_claim_token: Optional[str] = Header(None),
):
    lock = _submit_locks.setdefault(claim_id, asyncio.Lock())
    async with lock:  # two taps at once: the second waits, then sees the claim is already submitted
        return await _submit(claim_id, request, x_claim_token)


_submit_locks: Dict[str, asyncio.Lock] = {}


async def _submit(claim_id: str, request: Request, x_claim_token: Optional[str]):
    claim = _get_claim_with_auth(claim_id, x_claim_token)
    if claim.get("status") != "Draft":
        return claim

    # Official documents straight from the family's DigiLocker (if they connected it once).
    household = db.get_household(claim["household_id"]) if claim.get("household_id") else None
    await doc_fetch.attach_from_digilocker(claim, household, doc_fetch.server_base(request), reason="claim submitted")

    now_iso = datetime.now(timezone.utc).isoformat()
    claim["status"] = "Submitted"
    claim["submitted_at"] = now_iso
    claim["history"].append({"status": "Submitted", "note": "Claim submitted with digital declaration", "at": now_iso})

    _recalculate_claim(claim)

    # Is each photo's location inside a live disaster area (SACHET, GDACS, USGS, FIRMS, satellite)?
    await disaster_areas.safe_check_claim(claim)
    # Quick checks now (ownership from documents already read, duplicates, trust score); the slow
    # ones (satellite before/after, reading documents with AI, before photo) run right after submit.
    await trust.run_checks(claim, slow=False)

    # Generate official PDF
    try:
        pdf_bytes = await asyncio.to_thread(pdf_generator.generate_claim_pdf, claim)  # may download photos
        pdf_path = config.STORAGE_DIR / f"relief-claim-{claim_id}.pdf"
        pdf_path.write_bytes(pdf_bytes)
        claim["pdf_url"] = f"/claims/{claim_id}/pdf"
        claim["pdf_path"] = str(pdf_path)
    except Exception as e:
        log.error("PDF generation failed: %s", e)

    db.save_claim(claim_id, claim)
    db.log_audit(claim_id, "claim_submitted", actor="claimant", relief_total=claim.get("relief", {}).get("total", 0))
    trust.run_in_background(claim_id)  # satellite before/after, AI document reading, before photo
    return claim


@router.post("/{claim_id}/attest-link")
async def attest_link(claim_id: str, request: Request, x_claim_token: Optional[str] = Header(None)):
    """A link the family shares (e.g. on WhatsApp) with a neighbour or panchayat member, who can
    confirm the claim from their own phone. Valid 30 days."""
    claim = _get_claim_with_auth(claim_id, x_claim_token)
    if claim.get("status") == "Draft":
        raise HTTPException(409, "Submit the claim first")
    tok = evidence.attest_token(claim_id)
    base = (config.PUBLIC_BASE_URL or doc_fetch.server_base(request)).rstrip("/")
    return {"url": f"{base}/confirm/{tok['token']}", "expires_at": tok["expires_at"],
            "attestations": len(claim.get("attestations") or [])}


@router.post("/{claim_id}/document-requests/{request_id}/approve")
async def approve_document_request(
    claim_id: str,
    request_id: str,
    request: Request,
    x_claim_token: Optional[str] = Header(None),
    x_household_token: Optional[str] = Header(None),
):
    """The family agrees to share a document the officer asked for: opens DigiLocker for just that one."""
    claim = _get_claim_with_auth(claim_id, x_claim_token)
    req = next((r for r in claim.get("document_requests", []) if r.get("id") == request_id), None)
    if not req:
        raise HTTPException(404, "Request not found")
    if not claim.get("household_id"):
        raise HTTPException(409, "Link your family vault to this claim first (Prepare page)")
    from .vault import _get_household_with_auth
    household = _get_household_with_auth(claim["household_id"], x_household_token)
    base = doc_fetch.server_base(request)
    st = digilocker.status(household)
    if st["linked"] and req["doc_type"] in st["consented_docs"]:
        # Already allowed: just fetch it.
        await doc_fetch.attach_from_digilocker(claim, household, base, [req["doc_type"]], reason="officer request")
        doc_fetch.fulfil_requests(claim)
        db.save_claim(claim_id, claim)
        trust.run_in_background(claim_id)  # read the new document, update the score
        return {"status": "received", "claim": claim}
    url = digilocker.start_link(household, [req["doc_type"]], base,
                                return_to=f"/track?claim={claim_id}", claim_id=claim_id)
    db.save_household(claim["household_id"], household)
    return {"status": "consent_needed", "authorize_url": url}


UPLOAD_TYPES = {"image/jpeg", "image/png", "image/webp", "image/heic", "application/pdf"}
MAX_DOC_BYTES = 10 * 1024 * 1024


@router.post("/{claim_id}/document-requests/{request_id}/upload")
async def upload_requested_document(
    claim_id: str,
    request_id: str,
    file: UploadFile = File(...),
    x_claim_token: Optional[str] = Header(None),
):
    """The family sends a photo or PDF of a document the officer asked for, when it is not in DigiLocker
    (bank passbooks and many insurance papers never are). Stored encrypted, like DigiLocker copies, and
    marked 'uploaded by the family' so the officer knows it is not straight from the issuing office."""
    claim = _get_claim_with_auth(claim_id, x_claim_token)
    req = next((r for r in claim.get("document_requests", []) if r.get("id") == request_id), None)
    if not req:
        raise HTTPException(404, "Request not found")
    ctype = (file.content_type or "").split(";")[0].lower()
    if ctype not in UPLOAD_TYPES:
        raise HTTPException(415, "Send a photo (JPG/PNG) or a PDF of the document")
    data = await file.read(MAX_DOC_BYTES + 1)
    if len(data) > MAX_DOC_BYTES:
        raise HTTPException(413, "File too large (10 MB limit). Take the photo again a little further away.")
    if not data:
        raise HTTPException(422, "Empty file")
    import secrets as _secrets
    doc_id = f"up-{_secrets.token_hex(6)}"
    url, path = await image_storage.storage_service.save_image(
        doc_fetch.encrypt_file(data, claim_id, doc_id), f"{doc_id}.bin", "application/octet-stream", folder="digilocker"
    )
    claim.setdefault("documents", []).append({
        "id": doc_id, "encrypted": True, "size": len(data), "doc_type": req["doc_type"],
        "filename": (file.filename or req["doc_type"])[:120], "content_type": ctype,
        "source": "upload", "issuer": None, "url": url, "path": path,
        "received_at": datetime.now(timezone.utc).isoformat(), "for_request": request_id,
    })
    doc_fetch.fulfil_requests(claim)
    db.save_claim(claim_id, claim)
    db.log_audit(claim_id, "document_uploaded", actor="claimant", doc_type=req["doc_type"], request_id=request_id)
    trust.run_in_background(claim_id)  # read the new document, update the score
    return {"status": "received", "claim": claim}


@router.get("/{claim_id}/documents/{doc_id}/file")
async def get_claim_document(claim_id: str, doc_id: str, x_claim_token: Optional[str] = Header(None)):
    """The claimant opens a document attached to their claim (e.g. fetched from DigiLocker)."""
    claim = _get_claim_with_auth(claim_id, x_claim_token)
    try:
        data, ctype, name = await doc_fetch.read_document(claim, doc_id)
    except LookupError as e:
        raise HTTPException(404, str(e))
    db.log_audit(claim_id, "document_opened", actor="claimant", doc_id=doc_id)
    return Response(data, media_type=ctype, headers={"Content-Disposition": f'inline; filename="{name}"',
                                                     "Cache-Control": "private, no-store"})


@router.get("/{claim_id}/pdf")
async def get_claim_pdf(claim_id: str, x_claim_token: Optional[str] = Header(None)):
    claim = _get_claim_with_auth(claim_id, x_claim_token)

    pdf_path = claim.get("pdf_path")
    if pdf_path and Path(pdf_path).exists():
        pdf_bytes = Path(pdf_path).read_bytes()
    else:
        pdf_bytes = await asyncio.to_thread(pdf_generator.generate_claim_pdf, claim)

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="relief-claim-{claim_id}.pdf"'},
    )


@router.post("/{claim_id}/documents/{doc_type}")
async def draft_document(
    claim_id: str,
    doc_type: str,
    x_claim_token: Optional[str] = Header(None),
):
    claim = _get_claim_with_auth(claim_id, x_claim_token)
    escalation = legal_templates.get_escalation_status(claim)
    draft = legal_templates.draft_legal_document(doc_type, claim, extra={"days_pending": escalation["days_pending"]})
    return draft


class Reraise(BaseModel):
    message: str = ""


@router.post("/{claim_id}/reraise")
async def reraise_claim(claim_id: str, body: Reraise, x_claim_token: Optional[str] = Header(None)):
    """'Ask the officer why it is stuck': after 14 days without a decision (or payment), the family puts
    the claim back at the top of the officer's queue, marked re-raised, with an optional message.
    Possible again 14 days later; one open request at a time. The officer's reply is shown to the family."""
    claim = _get_claim_with_auth(claim_id, x_claim_token)
    esc = legal_templates.get_escalation_status(claim)
    if not esc["can_reraise"]:
        if esc["open_reraise"]:
            raise HTTPException(409, "Your earlier request is still waiting for the officer's reply.")
        if esc["reraise_in_days"]:
            raise HTTPException(409, f"You can ask again in {esc['reraise_in_days']} day(s).")
        raise HTTPException(409, "This claim cannot be re-raised now.")
    now = datetime.now(timezone.utc).isoformat()
    entry = {"id": len(claim.get("reraises") or []) + 1, "at": now, "days_pending": esc["days_pending"],
             "status_then": claim.get("status"), "message": (body.message or "").strip()[:500], "reply": None}
    claim.setdefault("reraises", []).append(entry)
    claim["escalated"] = {"open": True, "since": now, "count": len(claim["reraises"]), "days_pending": esc["days_pending"]}
    claim.setdefault("history", []).append({
        "status": claim.get("status"), "kind": "reraise", "at": now,
        "note": f"Family asked why the claim is stuck (waiting {esc['days_pending']} days).",
    })
    claim["updated_at"] = now
    db.save_claim(claim_id, claim)
    db.log_audit(claim_id, "claim_reraised", actor="claimant", days_pending=esc["days_pending"], count=entry["id"])
    return legal_templates.get_escalation_status(claim)


@router.get("/{claim_id}/escalation")
async def get_escalation(claim_id: str, x_claim_token: Optional[str] = Header(None)):
    claim = _get_claim_with_auth(claim_id, x_claim_token)
    return legal_templates.get_escalation_status(claim)
