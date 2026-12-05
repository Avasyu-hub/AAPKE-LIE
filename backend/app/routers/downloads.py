"""One-time download links, for the Android app.

The app's built-in browser (WebView) cannot save files, so "Download PDF" did nothing on phones.
Instead the app asks for a short-lived link and opens it in the phone's normal browser (Chrome),
which downloads the file as usual.

- A link works ONCE and only for 10 minutes; the code is long and random.
- The relief-form PDF link needs the claim's own token (same check as the PDF itself).
- Other files the app made itself (ready-to-sign letters, a document it already opened) are
  handed over as the file; limited to 15 MB, and 40 per hour from one network.
"""
import secrets
import time
from typing import Dict, Optional

from fastapi import APIRouter, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import Response

router = APIRouter(tags=["downloads"])

TTL_S = 600
MAX_BYTES = 15 * 1024 * 1024
MAX_TOTAL = 150 * 1024 * 1024
PER_HOUR = 40
_links: Dict[str, dict] = {}
_hits: Dict[str, list] = {}


def _clean() -> None:
    now = time.time()
    for k in [k for k, v in _links.items() if v["exp"] < now]:
        _links.pop(k, None)
    total = sum(len(v["data"]) for v in _links.values())
    for k in sorted(_links, key=lambda k: _links[k]["exp"]):  # oldest out if memory is full
        if total <= MAX_TOTAL:
            break
        total -= len(_links.pop(k)["data"])


def _safe_name(name: str) -> str:
    keep = "".join(c for c in (name or "file") if c.isalnum() or c in "-_.")[:100]
    return keep or "file"


def make_link(data: bytes, filename: str, mime: str) -> dict:
    _clean()
    code = secrets.token_urlsafe(24)
    _links[code] = {"data": data, "name": _safe_name(filename), "mime": mime or "application/octet-stream",
                    "exp": time.time() + TTL_S}
    return {"path": f"/dl/{code}", "expires_in": TTL_S}


def _limit(request: Request) -> None:
    ip = (request.headers.get("x-forwarded-for") or (request.client.host if request.client else "")).split(",")[0].strip()
    now = time.time()
    hits = [t for t in _hits.get(ip, []) if now - t < 3600]
    if len(hits) >= PER_HOUR:
        raise HTTPException(429, "Too many downloads from this network. Try again in an hour.")
    hits.append(now)
    _hits[ip] = hits


@router.post("/claims/{claim_id}/pdf/link")
async def pdf_link(claim_id: str, request: Request, x_claim_token: Optional[str] = Header(None)):
    from .claims import get_claim_pdf  # same access check and same PDF as the normal download
    _limit(request)
    resp = await get_claim_pdf(claim_id, x_claim_token)
    return make_link(resp.body, f"relief-claim-{claim_id}.pdf", "application/pdf")


@router.post("/downloads")
async def file_link(request: Request, file: UploadFile = File(...), filename: str = Form("file")):
    _limit(request)
    data = await file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "File too large to download this way (15 MB limit).")
    return make_link(data, filename, file.content_type or "application/octet-stream")


@router.get("/dl/{code}")
async def download(code: str):
    _clean()
    item = _links.pop(code, None)  # works once
    if not item:
        raise HTTPException(404, "This download link has expired or was already used. Tap Download again in the app.")
    return Response(item["data"], media_type=item["mime"],
                    headers={"Content-Disposition": f'attachment; filename="{item["name"]}"',
                             "Cache-Control": "private, no-store"})
