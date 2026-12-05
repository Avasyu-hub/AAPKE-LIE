"""
Relief scheme discovery, provider posting, community reports and the officer review queue.
Nothing found, posted or reported reaches families until an officer approves it.
"""
import asyncio
import base64
import hashlib
import hmac
import json
import logging
import secrets
import time
from collections import defaultdict, deque
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, File, Form, Header, HTTPException, Request, UploadFile
from pydantic import BaseModel

from .. import config, scheme_discovery as sd
from ..db import db
from ..image_storage import storage_service
from .status import _verify_staff

log = logging.getLogger(__name__)
router = APIRouter(tags=["schemes"])

PROVIDERS_COL = "scheme_providers"
_hits: Dict[str, deque] = defaultdict(deque)


def _limit(request: Request, bucket: str, per_hour: int):
    """Simple per-network limit so the public forms cannot be flooded."""
    ip = request.client.host if request.client else "?"
    q = _hits[f"{bucket}:{ip}"]
    now = time.time()
    while q and now - q[0] > 3600:
        q.popleft()
    if len(q) >= per_hour:
        raise HTTPException(429, "Too many submissions from this network. Please try again later.")
    q.append(now)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# ------------------------------------------------------------------------------------------ discovery
@router.post("/schemes/discover/run")
async def discover_run():
    """Starts the daily scheme search (called by GitHub Actions). Runs at most once per ~20 hours,
    so calling it more often costs nothing."""
    meta = db.get_meta("scheme_discovery")
    if sd.is_running():
        return {"started": False, "reason": "already running", **_public(meta)}
    if meta.get("last_run_ts") and time.time() - meta["last_run_ts"] < sd.RUN_EVERY_S:
        return {"started": False, "reason": "ran recently", **_public(meta)}
    sd.start_background()
    return {"started": True, **_public(meta)}


def _public(meta: Dict[str, Any]) -> Dict[str, Any]:
    return {k: meta.get(k) for k in ("last_run", "seconds", "stats", "running_since")}


@router.get("/schemes/discover/status")
async def discover_status():
    meta = db.get_meta("scheme_discovery")
    pending = len(db.list_docs(sd.QUEUE, "status", "pending"))
    return {**_public(meta), "running": sd.is_running(), "pending_review": pending,
            "approved": len(sd.live_schemes())}


# ------------------------------------------------------------------------------------------ providers
PROVIDER_FIELDS = ("name", "run_by", "provider", "disaster_types", "loss_categories", "loss_items", "vulnerability",
                   "states", "districts", "amount_min", "amount_max", "amount_text", "who_qualifies",
                   "how_to_apply", "documents", "deadline", "helpline", "apply_url", "summary")


@router.post("/schemes/provider", status_code=201)
async def provider_post(request: Request, payload: str = Form(...), file: Optional[UploadFile] = File(None)):
    """A government office, insurer, NGO or company posts its own scheme. Goes to review; after
    approval it shows 'Verified by provider'. Returns a private edit code to change or close it later."""
    _limit(request, "provider", 5)
    try:
        p = json.loads(payload)
    except Exception:
        raise HTTPException(400, "payload must be JSON")
    org = str(p.get("organisation") or "").strip()[:200]
    contact = {k: str(p.get(k) or "").strip()[:120] for k in ("contact_name", "contact_phone", "contact_email", "designation")}
    if not org or not p.get("name") or not (contact["contact_phone"] or contact["contact_email"]):
        raise HTTPException(400, "organisation, scheme name and a phone or email are required")
    scheme = sd.clean_scheme({**{k: p.get(k) for k in PROVIDER_FIELDS}, "run_by": p.get("run_by") or org})
    if not scheme["summary"].get("en") and scheme.get("who_qualifies"):
        scheme["summary"] = {**scheme["summary"], "en": scheme["who_qualifies"][:300]}
    proof = None
    if file is not None:
        data = await file.read()
        if len(data) > 10 * 1024 * 1024:
            raise HTTPException(413, "official order must be under 10 MB")
        if data:
            url, _ = await storage_service.save_image(data, file.filename or "order.pdf",
                                                      file.content_type or "application/pdf", folder="scheme_orders")
            proof = {"url": url, "name": (file.filename or "order")[:120], "type": file.content_type}
    pid = "PRV-" + secrets.token_hex(4).upper()
    token = secrets.token_urlsafe(18)
    source = {"url": str(p.get("official_url") or proof and proof["url"] or "")[:300], "title": f"Posted by {org}",
              "fetched_at": sd._now()}
    res = sd.queue_candidate(scheme, source, origin="provider",
                             extra={"provider_id": pid, "organisation": org, "contact": contact, "proof": proof})
    db.save_doc(PROVIDERS_COL, pid, {"id": pid, "organisation": org, "contact": contact, "token_hash": _token_hash(token),
                                     "candidate_id": res.get("id"), "created_at": sd._now()})
    db.log_audit(None, "scheme_posted_by_provider", actor=org[:60], provider=pid, candidate=res.get("id"))
    return {"provider_id": pid, "edit_code": token, "candidate_id": res.get("id"), "status": "pending_review"}


def _provider(pid: str, token: Optional[str]) -> Dict[str, Any]:
    p = db.get_doc(PROVIDERS_COL, pid)
    if not p or not token or not hmac.compare_digest(p.get("token_hash", ""), _token_hash(token)):
        raise HTTPException(403, "wrong provider id or edit code")
    return p


@router.get("/schemes/provider/{pid}")
async def provider_get(pid: str, x_provider_code: Optional[str] = Header(None)):
    p = _provider(pid, x_provider_code)
    cand = db.get_doc(sd.QUEUE, p.get("candidate_id") or "") or {}
    live = db.get_doc(sd.LIVE, p.get("live_code") or cand.get("live_code") or "") or None
    return {"provider_id": pid, "organisation": p["organisation"], "review_status": cand.get("status"),
            "reason": cand.get("reason"), "live": live}


class ProviderChange(BaseModel):
    changes: Dict[str, Any]


@router.post("/schemes/provider/{pid}/update")
async def provider_update(pid: str, body: ProviderChange, x_provider_code: Optional[str] = Header(None)):
    """Change or extend a posted scheme. Changes are reviewed before families see them."""
    p = _provider(pid, x_provider_code)
    code = p.get("live_code")
    live = db.get_doc(sd.LIVE, code) if code else None
    if not live:
        raise HTTPException(409, "the scheme is not approved yet; it can be changed after approval")
    new = sd.clean_scheme({**live, **{k: v for k, v in body.changes.items() if k in PROVIDER_FIELDS}})
    change = sd._diff(live, new)
    if not change:
        return {"status": "no change"}
    cid = f"upd-{code}-{sd.fingerprint(json.dumps(change, sort_keys=True))[:8]}"
    db.save_doc(sd.QUEUE, cid, {"id": cid, "kind": "update", "origin": "provider", "status": "pending", "scheme": new,
                                "live_code": code, "diff": change, "sources": live.get("sources", []),
                                "trust": "provider", "flags": sd.scam_flags(json.dumps(new, ensure_ascii=False)),
                                "reports": 1, "provider_id": pid, "organisation": p["organisation"],
                                "created_at": sd._now(), "updated_at": sd._now()})
    db.log_audit(None, "scheme_change_by_provider", actor=p["organisation"][:60], scheme=code, candidate=cid)
    return {"status": "pending_review", "candidate_id": cid}


@router.post("/schemes/provider/{pid}/close")
async def provider_close(pid: str, x_provider_code: Optional[str] = Header(None)):
    """Closes the scheme straight away (e.g. funds used up). Closing is safe, so no review."""
    p = _provider(pid, x_provider_code)
    live = db.get_doc(sd.LIVE, p.get("live_code") or "")
    if not live:
        raise HTTPException(409, "no approved scheme to close")
    live.update(status="closed", closed_at=sd._now(), closed_by=p["organisation"])
    db.save_doc(sd.LIVE, live["code"], live)
    sd._live_cache["at"] = 0
    db.log_audit(None, "scheme_closed_by_provider", actor=p["organisation"][:60], scheme=live["code"])
    return {"status": "closed"}


# ------------------------------------------------------------------------------------------ community
REPORT_PROMPT = """A villager in India is telling us about disaster relief they heard of (for example from the
panchayat, the block office, a notice board or an NGO camp). It may be speech, text and/or a photo of a notice,
in any Indian language. Write it as ONE draft relief scheme, values in English, null when not said.
Return ONLY JSON: {{"schemes": [ {{ "name": "...", "run_by": "...", "provider": one of {providers},
"disaster_types": subset of {disasters}, "loss_categories": subset of {categories}, "states": [], "districts": [],
"amount_min": null, "amount_max": null, "amount_text": "...", "who_qualifies": "...", "how_to_apply": "...",
"documents": [], "deadline": null, "helpline": null,
"summary": {{"en": "...", "hi": "...", "bn": "...", "mr": "...", "ta": "...", "te": "..."}} }} ],
"transcript": "what they said, in English"}}
Use an empty schemes list if it is not about relief for disaster-affected people. Never invent numbers.
Where they are: state {state}, district {district}."""


@router.post("/schemes/report", status_code=201)
async def community_report(
    request: Request,
    text: str = Form(""),
    language: str = Form("en"),
    state: str = Form(""),
    district: str = Form(""),
    audio: Optional[UploadFile] = File(None),
    photo: Optional[UploadFile] = File(None),
):
    """'Tell us about a relief': a villager reports relief they heard about. Hidden from families until
    an officer checks it against an official source. Several reports of the same relief raise its priority."""
    _limit(request, "report", 10)
    parts: List[Dict[str, Any]] = [{"text": REPORT_PROMPT.format(
        providers=sd.PROVIDERS, disasters=sd.DISASTERS, categories=sd.LOSS_CATEGORIES,
        state=state[:60] or "unknown", district=district[:60] or "unknown")}]
    if text.strip():
        parts.append({"text": "THEY WROTE: " + text.strip()[:3000]})
    photo_url = None
    for f, kind in ((audio, "audio"), (photo, "image")):
        if f is None:
            continue
        data = await f.read()
        if not data:
            continue
        if len(data) > 10 * 1024 * 1024:
            raise HTTPException(413, f"{kind} must be under 10 MB")
        mime = (f.content_type or ("audio/webm" if kind == "audio" else "image/jpeg")).split(";")[0]
        parts.append({"inline_data": {"mime_type": mime, "data": base64.b64encode(data).decode()}})
        if kind == "image":
            photo_url, _ = await storage_service.save_image(data, f.filename or "notice.jpg", mime, folder="scheme_reports")
    if len(parts) == 1:
        raise HTTPException(400, "say, type or photograph something about the relief")
    raw, _ = await asyncio.to_thread(sd._gemini, parts)
    got = sd._json_from(raw) or {}
    drafts = [sd.clean_scheme(s) for s in (got.get("schemes") or []) if isinstance(s, dict) and s.get("name")]
    if not drafts:
        # keep it anyway (AI off, or unclear): an officer can still read it
        drafts = [sd.clean_scheme({"name": "Relief reported by community", "who_qualifies": text[:600] or None,
                                   "states": [state] if state else [], "districts": [district] if district else []})]
    results = []
    for d in drafts[:3]:
        if state and not d["states"]:
            d["states"] = [state[:60]]
        src = {"url": photo_url or "", "title": "Reported by community", "fetched_at": sd._now()}
        r = sd.queue_candidate(d, src, origin="community", extra={
            "report": {"transcript": str(got.get("transcript") or text)[:2000], "language": language[:5],
                       "photo": photo_url, "state": state[:60], "district": district[:60]}})
        results.append(r)
    return {"status": "thank you: a person will check this before anyone is told about it",
            "received": [r.get("id") for r in results]}


# ------------------------------------------------------------------------------------------ officers
@router.get("/staff/schemes/queue")
async def staff_queue(status: str = "pending", x_staff_key: Optional[str] = Header(None)):
    _verify_staff(x_staff_key)
    items = db.list_docs(sd.QUEUE, "status", status)
    trust_rank = {"official": 0, "provider": 1, "unverified": 2, "community": 3}
    # many community reports of the same relief first, then official sources, newest first within a group
    items.sort(key=lambda c: c.get("updated_at") or c.get("created_at") or "", reverse=True)
    items.sort(key=lambda c: (-int(c.get("reports", 1)) if c.get("trust") == "community" and int(c.get("reports", 1)) > 1 else 0,
                              trust_rank.get(c.get("trust"), 4)))
    return {"items": items[:300], "count": len(items)}


class Approve(BaseModel):
    edits: Optional[Dict[str, Any]] = None


@router.post("/staff/schemes/{cid}/approve")
async def staff_approve(cid: str, body: Approve, x_staff_key: Optional[str] = Header(None)):
    who = _verify_staff(x_staff_key)
    try:
        return {"status": "approved", "scheme": sd.approve(cid, who, body.edits)}
    except KeyError:
        raise HTTPException(409, "this item is not waiting for review")
    except ValueError as e:
        raise HTTPException(422, str(e))


class Reject(BaseModel):
    reason: str = ""


@router.post("/staff/schemes/{cid}/reject")
async def staff_reject(cid: str, body: Reject, x_staff_key: Optional[str] = Header(None)):
    who = _verify_staff(x_staff_key)
    if not body.reason.strip():
        raise HTTPException(400, "a reason is required")
    try:
        sd.reject(cid, who, body.reason)
    except KeyError:
        raise HTTPException(409, "this item is not waiting for review")
    return {"status": "rejected"}


@router.get("/staff/schemes/live")
async def staff_live(x_staff_key: Optional[str] = Header(None)):
    _verify_staff(x_staff_key)
    return {"items": sorted(db.list_docs(sd.LIVE), key=lambda s: s.get("approved_at", ""), reverse=True)}


@router.post("/staff/schemes/live/{code}/close")
async def staff_close(code: str, body: Reject, x_staff_key: Optional[str] = Header(None)):
    who = _verify_staff(x_staff_key)
    live = db.get_doc(sd.LIVE, code)
    if not live:
        raise HTTPException(404, "not found")
    live.update(status="closed", closed_at=sd._now(), closed_by=who, close_reason=body.reason[:300])
    db.save_doc(sd.LIVE, code, live)
    sd._live_cache["at"] = 0
    db.log_audit(None, "scheme_closed", actor=who, scheme=code, reason=body.reason[:300])
    return {"status": "closed"}


@router.get("/staff/schemes/sources")
async def staff_sources(x_staff_key: Optional[str] = Header(None)):
    _verify_staff(x_staff_key)
    pages = {p.get("url"): p for p in db.list_docs(sd.PAGES)}
    srcs = []
    for s in sd.load_sources():
        st = pages.get(s["url"], {})
        srcs.append({**s, "official": sd.is_official(s["url"]), "status": st.get("status"), "error": st.get("error"),
                     "last_try": st.get("last_try"), "changed_at": st.get("changed_at"),
                     "schemes_found": st.get("schemes_found"), "via_search": st.get("via_search")})
    return {"sources": srcs, "run": db.get_meta("scheme_discovery"), "running": sd.is_running()}


class Source(BaseModel):
    url: str
    name: str = ""
    states: List[str] = []
    disabled: bool = False


@router.post("/staff/schemes/sources")
async def staff_add_source(body: Source, x_staff_key: Optional[str] = Header(None)):
    who = _verify_staff(x_staff_key)
    if not body.url.startswith(("http://", "https://")):
        raise HTTPException(400, "a web address starting with https:// is needed")
    doc = {"url": body.url.strip()[:300], "name": body.name.strip()[:120] or body.url[:120],
           "states": [s[:60] for s in body.states][:10], "disabled": body.disabled, "added_by": who, "added_at": sd._now()}
    db.save_doc("scheme_sources", doc["url"], doc)
    db.log_audit(None, "scheme_source_" + ("disabled" if body.disabled else "added"), actor=who, url=doc["url"])
    return doc


@router.post("/staff/schemes/discover/run")
async def staff_run(x_staff_key: Optional[str] = Header(None)):
    """Run the search now (ignores the once-a-day limit)."""
    _verify_staff(x_staff_key)
    return {"started": sd.start_background(force=True), "running": True}
