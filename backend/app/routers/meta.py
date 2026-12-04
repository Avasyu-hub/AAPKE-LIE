"""
System Health and Meta Information Router
"""
from app import image_storage
import logging
import os
from fastapi import APIRouter
from .. import config, entitlement, proofs, schemes
from ..db import db
log = logging.getLogger(__name__)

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


# ---------------------------------------------------------------- service self-check
import asyncio as _asyncio
import json as _json
import re as _re
import time as _time
import urllib.error as _uerr
import urllib.request as _ureq

_svc_cache = {"at": 0.0, "data": None}


def _scrub(text: str) -> str:
    """Removes anything secret from an error message before it is shown publicly."""
    text = str(text)
    m = _re.match(r"\s*(?:CLOUDINARY_URL=)?cloudinary://([^:]+):([^@]+)@", config.CLOUDINARY_URL or "")
    for secret in ((m.group(1) if m else ""), (m.group(2) if m else ""), config.GEMINI_API_KEY, config.AI_RELAY_SECRET, config.CLOUDINARY_URL, getattr(config, "CLOUDINARY_API_SECRET", ""),
                   getattr(config, "CLOUDINARY_API_KEY", "")):
        if secret and len(secret) > 6:
            text = text.replace(secret, "***")
    text = _re.sub(r"key=[^&\s]+", "key=***", text)
    text = _re.sub(r"AIza[0-9A-Za-z_\-]{10,}", "***", text)
    text = _re.sub(r"cloudinary://[^\s]+", "cloudinary://***", text)
    text = _re.sub(r"\b\d{12,}\b", "***", text)  # Cloudinary API key numbers
    return text[:300]


def _check_gemini():
    if not config.AI_ENABLED:
        return {"ok": False, "error": "GEMINI_API_KEY (or AI_RELAY_URL + AI_RELAY_SECRET) is not set"}
    out = {}
    for model in config.GEMINI_MODELS:
        url, headers, relay_timeout = config.gemini_request(model)
        body = {"contents": [{"parts": [{"text": "Reply with the single word OK"}]}]}
        req = _ureq.Request(url, data=_json.dumps(body).encode(), headers=headers)
        try:
            with _ureq.urlopen(req, timeout=relay_timeout or 20) as r:
                r.read()
            out[model] = "ok"
        except _uerr.HTTPError as e:
            try:
                err = _json.loads(e.read().decode()).get("error", {})
                out[model] = _scrub(f"HTTP {e.code} {err.get('status', '')}: {err.get('message', '')}")
            except Exception:
                out[model] = _scrub(f"HTTP {e.code}")
        except Exception as e:
            out[model] = _scrub(f"{type(e).__name__}: {e}")
    return {"ok": any(v == "ok" for v in out.values()), "models": out,
            "via": "AI helper " + config.AI_RELAY_URL if config.AI_RELAY_URL and config.AI_RELAY_SECRET else "direct"}


def _check_cloudinary():
    if not image_storage.CLOUDINARY_AVAILABLE:
        return {"ok": False, "error": "CLOUDINARY_URL missing or incomplete (needs cloudinary://API_KEY:API_SECRET@CLOUD_NAME)"}
    try:
        import cloudinary
        import cloudinary.api
        import cloudinary.uploader
        out = {"cloud": cloudinary.config().cloud_name}
        try:
            out["login"] = "ok" if cloudinary.api.ping().get("status") == "ok" else "failed"
        except Exception as e:
            out["login"] = _scrub(f"{type(e).__name__}: {e}")
        try:  # a real tiny upload, deleted straight away
            res = cloudinary.uploader.upload(b"aapke-liye self-check", resource_type="raw",
                                             folder="aapke-liye/selfcheck", public_id="selfcheck", overwrite=True)
            out["upload"] = "ok" if res.get("secure_url") else "no URL returned"
            try:
                cloudinary.uploader.destroy(res.get("public_id"), resource_type="raw", invalidate=True)
            except Exception:
                pass
        except Exception as e:
            out["upload"] = _scrub(f"{type(e).__name__}: {e}")
        last = image_storage.LAST_UPLOAD_ERROR
        if last.get("error"):
            out["last_app_upload_error"] = _scrub(last["error"])
            out["last_app_upload_error_at"] = last.get("at")
        out["ok"] = out.get("upload") == "ok"
        return out
    except Exception as e:
        return {"ok": False, "error": _scrub(f"{type(e).__name__}: {e}")}


def _check_firestore():
    client = db.get_client()
    if not client:
        return {"ok": False, "error": "no Google credentials (GOOGLE_CREDENTIALS_JSON)"}
    try:
        client.collection("meta").document("disaster_feeds").get()
        return {"ok": True, "project": config.PROJECT_ID}
    except Exception as e:
        return {"ok": False, "error": _scrub(f"{type(e).__name__}: {e}")}


@router.get("/health/services")
async def services_check():
    """Actually tries Gemini, Cloudinary and Firestore and says which work, with the reason when one
    does not (no secrets shown). Result is reused for 10 minutes so it cannot be used to run up costs."""
    if _svc_cache["data"] and _time.time() - _svc_cache["at"] < 600:
        return {**_svc_cache["data"], "cached": True}
    gem, cld, fs = await _asyncio.gather(
        _asyncio.to_thread(_check_gemini), _asyncio.to_thread(_check_cloudinary), _asyncio.to_thread(_check_firestore)
    )
    data = {"gemini": gem, "cloudinary": cld, "firestore": fs, "checked_at": _time.strftime("%Y-%m-%dT%H:%M:%SZ", _time.gmtime())}
    _svc_cache.update(at=_time.time(), data=data)
    return data


# ---------------------------------------------------------------- Android app self-update
_app_cache = {"at": 0.0, "data": None}
APP_MANIFEST_URL = os.getenv(
    "APP_MANIFEST_URL",
    f"https://github.com/{os.getenv('APP_RELEASES_REPO', 'Avasyu-hub/AAPKE-LIE')}/releases/download/app-latest/app-manifest.json",
)
_MANIFEST_KEYS = ("versionCode", "nativeFp", "bundleId", "bundleUrl", "checksum", "apkUrl", "notes", "builtAt")


def _read_app_manifest():
    with _ureq.urlopen(_ureq.Request(APP_MANIFEST_URL, headers={"User-Agent": "aapke-liye-server"}), timeout=15) as r:
        m = _json.loads(r.read().decode("utf-8"))
    out = {k: m.get(k) for k in _MANIFEST_KEYS}
    ok = (isinstance(out["versionCode"], int) and out["bundleId"] and out["nativeFp"]
          and str(out["bundleUrl"] or "").startswith("https://") and str(out["apkUrl"] or "").startswith("https://")
          and _re.fullmatch(r"[0-9a-f]{64}", str(out["checksum"] or "")))
    if not ok:
        raise ValueError("app manifest is incomplete")
    return {"available": True, **out}


@router.get("/app/latest")
async def app_latest():
    """Newest Android app published by the GitHub build (APK + live-update screens), for the app's
    self-update. Re-read from GitHub at most every 5 minutes. Last good answer kept if GitHub fails."""
    if _app_cache["data"] and _time.time() - _app_cache["at"] < 300:
        return _app_cache["data"]
    try:
        data = await _asyncio.to_thread(_read_app_manifest)
    except Exception as e:
        log.info("App manifest not available: %s", e)
        data = _app_cache["data"] or {"available": False}
    _app_cache.update(at=_time.time(), data=data)
    return data
