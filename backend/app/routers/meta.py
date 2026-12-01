"""
System Health and Meta Information Router
"""
from app import image_storage
from fastapi import APIRouter
from .. import config, entitlement, proofs, schemes
from ..db import db

router = APIRouter(tags=["meta"])


@router.get("/health")
async def health_check():
    client = db.get_client()
    return {
        "ok": True,
        "database": "firebase-firestore" if client else "memory-cache",
        "file_storage": "cloudinary" if image_storage.CLOUDINARY_AVAILABLE else "local-disk (lost on restart)",
        "mesh_keys": "persistent" if (config.MESH_PRIVATE_KEY and config.MESH_RECEIPT_KEY) else "temporary (change on restart)",
        "project_id": config.PROJECT_ID,
        "project_number": config.PROJECT_NUMBER,
        "ai_engine": "AI language model",
        "speech_stt": "AI multilingual speech",
        "speech_tts": "gTTS Regional",
        "vision_engine": "AI photo check",
        "languages": config.SUPPORTED_LANGUAGES,
        "mesh_relay": "Active (RSA-OAEP-256 + AES-256-GCM + Ed25519)",
    }


@router.get("/rules/sdrf")
async def get_sdrf_rules():
    return entitlement.load_sdrf_rules()


@router.get("/rules/proofs")
async def get_proof_rules():
    return proofs.load_proof_rules()


@router.get("/schemes")
async def list_schemes(lang: str = "en"):
    """Every government and NGO scheme the app knows about."""
    return schemes.catalogue(lang if lang in config.SUPPORTED_LANGUAGES else "en")


@router.get("/audit/head")
async def audit_head():
    """Newest entry of the tamper-proof audit log: its number and hash only (no data). Recorded
    outside the server every 30 minutes, so the server cannot quietly rewrite its history."""
    from ..db import db as _db
    h = _db._audit_head()
    return {"seq": h.get("seq"), "hash": h.get("hash"), "at": h.get("at")}
