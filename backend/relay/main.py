"""Aapke Liye AI helper (relay).

Google refuses Gemini requests from some server locations (our main server runs in Render
Singapore). This tiny server runs in a supported region (Render Oregon) and passes the main
server's Gemini requests on to Google, then returns Google's answer unchanged.

Only the main server can use it: every request must carry the shared secret (AI_RELAY_SECRET).
It only forwards Gemini "generateContent" calls, nothing else.

Settings (Render -> Environment):
  GEMINI_API_KEY   the Gemini key (lives only here)
  AI_RELAY_SECRET  long random password, the same value as on the main server
"""
import hmac
import os
import re

import httpx
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import Response

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
AI_RELAY_SECRET = os.getenv("AI_RELAY_SECRET", "").strip()
MAX_BODY = 25 * 1024 * 1024  # photos and documents are sent inside the request
MODEL_ACTION = re.compile(r"^(gemini-[a-z0-9.\-]+):generateContent$")

app = FastAPI(title="Aapke Liye AI helper", docs_url=None, redoc_url=None, openapi_url=None)
client = httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=10.0))


@app.get("/")
@app.get("/ping")
async def ping():
    """Health check, also used by the main server to wake this helper up."""
    return {"ok": True, "ready": bool(GEMINI_API_KEY and AI_RELAY_SECRET)}


@app.post("/v1beta/models/{model_action}")
async def generate(model_action: str, request: Request, x_relay_secret: str = Header(None)):
    if not AI_RELAY_SECRET or not x_relay_secret or not hmac.compare_digest(x_relay_secret, AI_RELAY_SECRET):
        raise HTTPException(401, "wrong or missing relay secret")
    if not GEMINI_API_KEY:
        raise HTTPException(503, "GEMINI_API_KEY is not set on the AI helper")
    m = MODEL_ACTION.match(model_action)
    if not m:
        raise HTTPException(400, "only gemini-*:generateContent is allowed")
    body = await request.body()
    if len(body) > MAX_BODY:
        raise HTTPException(413, "request too large")
    try:
        r = await client.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{m.group(1)}:generateContent",
            params={"key": GEMINI_API_KEY}, content=body, headers={"Content-Type": "application/json"},
        )
    except httpx.HTTPError as e:
        raise HTTPException(502, f"could not reach Gemini: {type(e).__name__}")
    return Response(content=r.content, status_code=r.status_code, media_type="application/json")
