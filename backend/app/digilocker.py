"""
DigiLocker: consent-based document fetch ("consent once, fetch when the claim arrives").

1. Once, while online, the family taps "Connect DigiLocker". DigiLocker's own page asks them to
   allow Aapke Liye to read specific documents (Aadhaar, ration card, land record, ...) for relief
   claims. We never see their login or OTP.
2. DigiLocker gives OUR SERVER an access token. It is kept encrypted, on the server only - never on
   phones or inside mesh packages - and stops working after DIGILOCKER_CONSENT_DAYS or when the
   family disconnects.
3. When a claim arrives (online or through the phone-to-phone relay), the server fetches only the
   documents the family allowed and attaches them to the claim.

Modes (config.DIGILOCKER_MODE):
  simulator - built-in sandbox that speaks the same OAuth 2.0 + PKCE API as DigiLocker
              (mounted at /digilocker-sim). Default when no client ID is set.
  live      - DigiLocker / MeriPehchaan with the client ID + secret from API Setu.
The same code path is used for both; only the base URL and credentials change.
"""
import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote, urlencode

import httpx
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from . import config, mesh_crypto

log = logging.getLogger(__name__)

# ---------------------------------------------------------------- documents a relief claim may need

RELIEF_DOCS: Dict[str, Dict[str, Any]] = {
    "aadhaar": {"label": "Aadhaar", "codes": ["ADHAR"], "words": ["aadhaar", "aadhar"]},
    "ration_card": {"label": "Ration card", "codes": ["RATCR", "RTCRD"], "words": ["ration"]},
    "land_record": {"label": "Land record", "codes": ["LRREC", "ROR"],
                    "words": ["land", "khatian", "khasra", "khatauni", "jamabandi", "7/12", "record of rights", "patta", "porcha", "ror"]},
    "income_certificate": {"label": "Income certificate", "codes": ["INCER"], "words": ["income"]},
    "caste_certificate": {"label": "Caste certificate", "codes": ["CASTE", "CSTCR"], "words": ["caste"]},
    "bank_passbook": {"label": "Bank passbook", "codes": [], "words": ["passbook", "bank account"]},
    "crop_insurance": {"label": "Crop insurance", "codes": [], "words": ["crop", "fasal", "pmfby"]},
    "driving_licence": {"label": "Driving licence", "codes": ["DRVLC"], "words": ["driving"]},
    "pan": {"label": "PAN card", "codes": ["PANCR"], "words": ["pan card", "permanent account"]},
}
DEFAULT_DOCS = ["aadhaar", "ration_card", "land_record", "income_certificate"]
MAX_FILE_BYTES = 5 * 1024 * 1024
PENDING_TTL = 15 * 60  # seconds a "Connect DigiLocker" attempt stays valid


def clean_doc_types(doc_types: Optional[List[str]]) -> List[str]:
    out = [d for d in (doc_types or []) if d in RELIEF_DOCS]
    return list(dict.fromkeys(out)) or list(DEFAULT_DOCS)


def match_doc_type(item: Dict[str, Any]) -> Optional[str]:
    """Which of our document types a DigiLocker 'issued document' is (code first, then words)."""
    code = str(item.get("doctype") or "").upper()
    text = f"{item.get('name', '')} {item.get('description', '')}".lower()
    for key, rule in RELIEF_DOCS.items():
        if code and code in rule["codes"]:
            return key
    for key, rule in RELIEF_DOCS.items():
        if any(w in text for w in rule["words"]):
            return key
    return None


# ---------------------------------------------------------------- token encryption (server only)

def _aes() -> AESGCM:
    return AESGCM(mesh_crypto.mesh_engine.derive_secret("digilocker-token-v1"))


def seal_tokens(tokens: Dict[str, Any], household_id: str) -> str:
    iv = secrets.token_bytes(12)
    ct = _aes().encrypt(iv, json.dumps(tokens).encode(), household_id.encode())
    return base64.b64encode(iv + ct).decode()


def open_tokens(blob: str, household_id: str) -> Dict[str, Any]:
    raw = base64.b64decode(blob)
    return json.loads(_aes().decrypt(raw[:12], raw[12:], household_id.encode()))


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parse(v: str) -> datetime:
    return datetime.fromisoformat(str(v).replace("Z", "+00:00"))


# ---------------------------------------------------------------- the OAuth client (live + simulator)

def mode() -> str:
    return "live" if config.DIGILOCKER_MODE == "live" and config.DIGILOCKER_CLIENT_ID else "simulator"


def _sim_secret() -> str:
    return base64.urlsafe_b64encode(mesh_crypto.mesh_engine.derive_secret("digilocker-sim-client", 24)).decode()


SIM_CLIENT_ID = "aapke-liye-simulator"


def _base(server_base: str) -> str:
    return config.DIGILOCKER_BASE_URL if mode() == "live" else f"{server_base}/digilocker-sim"


def _client_creds() -> Tuple[str, str]:
    if mode() == "live":
        return config.DIGILOCKER_CLIENT_ID, config.DIGILOCKER_CLIENT_SECRET
    return SIM_CLIENT_ID, _sim_secret()


def redirect_uri(server_base: str) -> str:
    return config.DIGILOCKER_REDIRECT_URI or f"{server_base}/digilocker/callback"


def _pkce() -> Tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    return verifier, challenge


async def _token_call(server_base: str, data: Dict[str, str]) -> Dict[str, Any]:
    cid, secret = _client_creds()
    async with httpx.AsyncClient(timeout=30) as http:
        r = await http.post(_base(server_base) + config.DIGILOCKER_TOKEN_PATH,
                            data={**data, "client_id": cid, "client_secret": secret},
                            headers={"Content-Type": "application/x-www-form-urlencoded"})
    if r.status_code != 200:
        raise PermissionError(f"DigiLocker refused the token request ({r.status_code})")
    tok = r.json()
    if not tok.get("access_token"):
        raise PermissionError("DigiLocker returned no access token")
    return tok


def _store_token(tokens: Dict[str, Any]) -> Dict[str, Any]:
    expires_in = int(tokens.get("expires_in") or 3600)
    return {
        "access_token": tokens["access_token"],
        "refresh_token": tokens.get("refresh_token"),
        "access_expires_at": _iso(_now() + timedelta(seconds=max(60, expires_in - 60))),
    }


# ---------------------------------------------------------------- linking a family (consent once)

def start_link(household: Dict[str, Any], doc_types: List[str], server_base: str,
               return_to: str = "/prepare", claim_id: Optional[str] = None) -> str:
    """Returns the DigiLocker page to open. Saves a one-time PKCE attempt on the household."""
    hid = household["household_id"]
    verifier, challenge = _pkce()
    nonce = secrets.token_urlsafe(18)
    pending = {k: v for k, v in (household.get("digilocker_pending") or {}).items() if v.get("expires", 0) > time.time()}
    pending[nonce] = {
        "verifier": verifier,
        "doc_types": clean_doc_types(doc_types),
        "return_to": return_to if return_to.startswith("/") and not return_to.startswith("//") else "/prepare",
        "claim_id": claim_id,
        "expires": time.time() + PENDING_TTL,
    }
    household["digilocker_pending"] = pending
    cid, _ = _client_creds()
    params = {
        "response_type": "code",
        "client_id": cid,
        "redirect_uri": redirect_uri(server_base),
        "state": f"{hid}.{nonce}",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    if config.DIGILOCKER_SCOPE:
        params["scope"] = config.DIGILOCKER_SCOPE
    if mode() == "simulator":
        params["docs"] = ",".join(pending[nonce]["doc_types"])  # only the simulator shows what is asked
    return f"{_base(server_base)}{config.DIGILOCKER_AUTHORIZE_PATH}?{urlencode(params)}"


def parse_state(state: str) -> Tuple[str, str]:
    if not state or "." not in state:
        raise PermissionError("Invalid DigiLocker response")
    hid, nonce = state.rsplit(".", 1)
    return hid, nonce


async def finish_link(household: Dict[str, Any], nonce: str, code: str, server_base: str) -> Dict[str, Any]:
    """Exchanges the code, stores the encrypted token and the list of documents found."""
    attempt = (household.get("digilocker_pending") or {}).pop(nonce, None)
    if not attempt or attempt.get("expires", 0) < time.time():
        raise PermissionError("This DigiLocker link expired. Please start again from the app.")
    tokens = await _token_call(server_base, {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri(server_base),
        "code_verifier": attempt["verifier"],
    })
    hid = household["household_id"]
    prev = household.get("digilocker") or {}
    allowed = list(dict.fromkeys((prev.get("consented_docs") or []) + attempt["doc_types"]))
    now = _now()
    info = {
        "linked": True,
        "mode": mode(),
        "consented_docs": allowed,
        "consented_at": _iso(now),
        "expires_at": _iso(now + timedelta(days=config.DIGILOCKER_CONSENT_DAYS)),
        "token": seal_tokens(_store_token(tokens), hid),
    }
    household["digilocker"] = info
    try:
        info["available"] = await list_available(household, server_base)
    except Exception as e:
        log.warning("DigiLocker list after linking failed: %s", e)
        info["available"] = []
    return attempt


def status(household: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """What the app and the officer may see (never the token)."""
    info = (household or {}).get("digilocker") or {}
    linked = bool(info.get("linked") and info.get("token"))
    expired = linked and _parse(info["expires_at"]) < _now()
    return {
        "linked": linked and not expired,
        "expired": bool(expired),
        "mode": info.get("mode", mode()),
        "consented_docs": info.get("consented_docs", []),
        "consented_at": info.get("consented_at"),
        "expires_at": info.get("expires_at"),
        "available": [{k: d.get(k) for k in ("doc_type", "name", "issuer", "date")} for d in info.get("available", [])],
    }


def unlink(household: Dict[str, Any]) -> None:
    household["digilocker"] = {"linked": False, "unlinked_at": _iso(_now())}
    household.pop("digilocker_pending", None)


# ---------------------------------------------------------------- reading documents

async def _access_token(household: Dict[str, Any], server_base: str) -> str:
    info = household.get("digilocker") or {}
    if not info.get("linked") or not info.get("token"):
        raise LookupError("not_linked")
    if _parse(info["expires_at"]) < _now():
        raise LookupError("consent_expired")
    hid = household["household_id"]
    tok = open_tokens(info["token"], hid)
    if _parse(tok["access_expires_at"]) > _now():
        return tok["access_token"]
    if not tok.get("refresh_token"):
        raise LookupError("consent_expired")
    fresh = await _token_call(server_base, {"grant_type": "refresh_token", "refresh_token": tok["refresh_token"]})
    stored = _store_token(fresh)
    stored["refresh_token"] = stored.get("refresh_token") or tok["refresh_token"]
    info["token"] = seal_tokens(stored, hid)
    return stored["access_token"]


async def list_available(household: Dict[str, Any], server_base: str) -> List[Dict[str, Any]]:
    """Issued documents in the family's DigiLocker that match a relief document type."""
    access = await _access_token(household, server_base)
    async with httpx.AsyncClient(timeout=30) as http:
        r = await http.get(_base(server_base) + config.DIGILOCKER_ISSUED_PATH,
                           headers={"Authorization": f"Bearer {access}"})
    if r.status_code == 401:
        raise LookupError("consent_expired")
    r.raise_for_status()
    body = r.json()
    items = body.get("items") if isinstance(body, dict) else body
    out = []
    for it in items or []:
        dt = match_doc_type(it)
        if dt and it.get("uri"):
            out.append({"doc_type": dt, "name": it.get("name"), "uri": it["uri"],
                        "issuer": it.get("issuer"), "date": it.get("date"), "mime": it.get("mime")})
    return out


async def fetch_documents(household: Dict[str, Any], doc_types: List[str], server_base: str) -> Dict[str, Any]:
    """Downloads the requested documents the family allowed. Returns
    {"files": [(doc_type, name, bytes, content_type, meta)], "missing": [...], "not_allowed": [...], "error": str|None}"""
    allowed = set((household.get("digilocker") or {}).get("consented_docs") or [])
    wanted = clean_doc_types(doc_types)
    result: Dict[str, Any] = {"files": [], "missing": [], "not_allowed": [d for d in wanted if d not in allowed], "error": None}
    wanted = [d for d in wanted if d in allowed]
    if not wanted:
        return result
    try:
        available = await list_available(household, server_base)
        access = await _access_token(household, server_base)
    except LookupError as e:
        result["error"] = str(e)
        result["missing"] = wanted
        return result
    except Exception as e:
        log.warning("DigiLocker unreachable: %s", e)
        result["error"] = "digilocker_unreachable"
        result["missing"] = wanted
        return result
    household.setdefault("digilocker", {})["available"] = available
    async with httpx.AsyncClient(timeout=60) as http:
        for dt in wanted:
            item = next((a for a in available if a["doc_type"] == dt), None)
            if not item:
                result["missing"].append(dt)
                continue
            url = _base(server_base) + config.DIGILOCKER_FILE_PATH.replace("{uri}", quote(item["uri"], safe=""))
            r = await http.get(url, headers={"Authorization": f"Bearer {access}"})
            if r.status_code != 200 or not r.content or len(r.content) > MAX_FILE_BYTES:
                result["missing"].append(dt)
                continue
            ctype = (r.headers.get("content-type") or item.get("mime") or "application/pdf").split(";")[0]
            result["files"].append((dt, item.get("name") or RELIEF_DOCS[dt]["label"], r.content, ctype, item))
    return result


# ================================================================ built-in sandbox simulator
# Same endpoints, parameters and responses as DigiLocker's Authorized Partner / MeriPehchaan API,
# so switching to the real service only changes DIGILOCKER_* settings. Stateless (signed codes),
# so it keeps working across server restarts. Every page and file is marked SANDBOX.

from fastapi import APIRouter, Form, Header, HTTPException, Query  # noqa: E402
from fastapi.responses import HTMLResponse, RedirectResponse, Response  # noqa: E402

sim = APIRouter(prefix="/digilocker-sim", tags=["digilocker-sandbox"])

SIM_DOCS = [
    {"doc_type": "aadhaar", "doctype": "ADHAR", "name": "Aadhaar Card", "issuer": "UIDAI"},
    {"doc_type": "ration_card", "doctype": "RATCR", "name": "Ration Card (NFSA)", "issuer": "Food & Supplies Department"},
    {"doc_type": "land_record", "doctype": "LRREC", "name": "Land Record (Record of Rights)", "issuer": "Land & Land Reforms Department"},
    {"doc_type": "income_certificate", "doctype": "INCER", "name": "Income Certificate", "issuer": "Revenue Department"},
]


def _sign(payload: Dict[str, Any]) -> str:
    body = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode().rstrip("=")
    mac = hmac.new(mesh_crypto.mesh_engine.derive_secret("digilocker-sim-sign"), body.encode(), hashlib.sha256).hexdigest()[:32]
    return f"{body}.{mac}"


def _verify(token: str, kind: str) -> Dict[str, Any]:
    try:
        body, mac = token.rsplit(".", 1)
        good = hmac.new(mesh_crypto.mesh_engine.derive_secret("digilocker-sim-sign"), body.encode(), hashlib.sha256).hexdigest()[:32]
        if not hmac.compare_digest(mac, good):
            raise ValueError
        data = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    except Exception:
        raise HTTPException(401, "invalid_token")
    if data.get("k") != kind or data.get("exp", 0) < time.time():
        raise HTTPException(401, "expired_token")
    return data


def _bearer(authorization: Optional[str]) -> Dict[str, Any]:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "missing_token")
    return _verify(authorization.split(" ", 1)[1], "access")


def _labels(docs: List[str]) -> str:
    return "".join(f"<li>{RELIEF_DOCS[d]['label']}</li>" for d in docs if d in RELIEF_DOCS)


@sim.get("/public/oauth2/1/authorize", response_class=HTMLResponse)
async def sim_authorize(response_type: str = "code", client_id: str = "", redirect_uri: str = "", state: str = "",
                        code_challenge: str = "", code_challenge_method: str = "S256", docs: str = "", scope: str = ""):
    if response_type != "code" or client_id != SIM_CLIENT_ID or code_challenge_method != "S256" or not code_challenge:
        raise HTTPException(400, "invalid_request")
    # Only ever send people back to this app's own callback (no open redirects).
    if not re.match(r"^https?://[^/?#]+/digilocker/callback$", redirect_uri) or (
        config.DIGILOCKER_REDIRECT_URI and redirect_uri != config.DIGILOCKER_REDIRECT_URI
    ):
        raise HTTPException(400, "invalid redirect_uri")
    wanted = clean_doc_types(docs.split(","))
    deny = f"{redirect_uri}?{urlencode({'error': 'access_denied', 'state': state})}"
    esc = lambda v: str(v).replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;")
    hidden = "".join(
        f'<input type="hidden" name="{k}" value="{esc(v)}">'
        for k, v in {"redirect_uri": redirect_uri, "state": state, "code_challenge": code_challenge}.items()
    )
    return HTMLResponse(f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>DigiLocker (sandbox)</title>
<style>body{{font-family:system-ui,sans-serif;background:#f1f5f9;margin:0;padding:24px;display:flex;justify-content:center}}
.c{{background:#fff;max-width:440px;width:100%;border-radius:12px;padding:24px;box-shadow:0 4px 16px #0002}}
.b{{background:#fef3c7;color:#92400e;padding:6px 10px;border-radius:6px;font-size:13px;font-weight:700}}
h1{{font-size:20px;margin:16px 0 4px}}p,li{{color:#334155;line-height:1.5}}
label{{display:block;font-size:13px;font-weight:700;color:#334155;margin-top:8px}}
input{{width:100%;box-sizing:border-box;padding:9px;border:1px solid #cbd5e1;border-radius:6px;font-size:15px}}
button,a{{display:block;width:100%;text-align:center;padding:12px;border-radius:8px;font-weight:700;text-decoration:none;margin-top:10px;font-size:15px;border:0;cursor:pointer}}
.y{{background:#1d4ed8;color:#fff}}.n{{background:#e2e8f0;color:#0f172a}}
details{{margin-top:10px;background:#f8fafc;border-radius:8px;padding:8px 10px}}summary{{font-weight:700;cursor:pointer}}</style></head><body><div class="c">
<span class="b">SANDBOX SIMULATOR - not the real DigiLocker</span>
<h1>Share documents with Aapke Liye</h1>
<p>Signed in as <b>Sandbox Citizen</b> (in the real DigiLocker you sign in with your Aadhaar-linked mobile and OTP).</p>
<p><b>Aapke Liye</b> asks to read these documents for <b>disaster relief claims</b>:</p><ul>{_labels(wanted)}</ul>
<p>Valid for {config.DIGILOCKER_CONSENT_DAYS} days. You can withdraw any time from the app.</p>
<form method="get" action="/digilocker-sim/public/oauth2/1/authorize/allow">{hidden}
<details><summary>Sandbox: details to print on the sample documents</summary>
<p style="font-size:13px">The real DigiLocker returns your actual documents. Here you can choose what the sample documents say, to test the ownership check.</p>
<label>Name<input name="name" maxlength="80" placeholder="e.g. Rina Das"></label>
<label>Father's / husband's name<input name="guardian" maxlength="80"></label>
<label>Village<input name="village" maxlength="60"></label>
<label>District<input name="district" maxlength="60"></label>
<label>State<input name="st" maxlength="40" value="West Bengal"></label>
<label>Plot (dag/khasra/survey) number<input name="plot" maxlength="30"></label>
</details>
<button class="y" type="submit">Allow</button></form><a class="n" href="{deny}">Deny</a></div></body></html>""")


@sim.get("/public/oauth2/1/authorize/allow")
async def sim_authorize_allow(redirect_uri: str, state: str, code_challenge: str, name: str = "", guardian: str = "",
                              village: str = "", district: str = "", st: str = "", plot: str = ""):
    if not re.match(r"^https?://[^/?#]+/digilocker/callback$", redirect_uri) or (
        config.DIGILOCKER_REDIRECT_URI and redirect_uri != config.DIGILOCKER_REDIRECT_URI
    ):
        raise HTTPException(400, "invalid redirect_uri")
    profile = {k: v.strip()[:80] for k, v in {"name": name, "guardian": guardian, "village": village,
                                             "district": district, "state": st, "plot": plot}.items() if v.strip()}
    code = _sign({"k": "code", "c": code_challenge, "r": redirect_uri, "p": profile, "exp": time.time() + 300})
    return RedirectResponse(f"{redirect_uri}?{urlencode({'code': code, 'state': state})}", status_code=302)


@sim.post("/public/oauth2/1/token")
async def sim_token(grant_type: str = Form(...), client_id: str = Form(...), client_secret: str = Form(...),
                    code: str = Form(None), code_verifier: str = Form(None), redirect_uri: str = Form(None),
                    refresh_token: str = Form(None)):
    if client_id != SIM_CLIENT_ID or not hmac.compare_digest(client_secret, _sim_secret()):
        raise HTTPException(401, "invalid_client")
    if grant_type == "authorization_code":
        c = _verify(code or "", "code")
        challenge = base64.urlsafe_b64encode(hashlib.sha256((code_verifier or "").encode()).digest()).decode().rstrip("=")
        if not hmac.compare_digest(challenge, c["c"]) or redirect_uri != c["r"]:
            raise HTTPException(400, "invalid_grant")
        user = "sandbox-" + c["c"][:12]
        profile = c.get("p") or {}
    elif grant_type == "refresh_token":
        r = _verify(refresh_token or "", "refresh")
        user, profile = r["u"], r.get("p") or {}
    else:
        raise HTTPException(400, "unsupported_grant_type")
    return {
        "access_token": _sign({"k": "access", "u": user, "p": profile, "exp": time.time() + 3600}),
        "expires_in": 3600,
        "token_type": "Bearer",
        "refresh_token": _sign({"k": "refresh", "u": user, "p": profile, "exp": time.time() + 400 * 86400}),
        "digilockerid": user,
        "name": profile.get("name") or "Sandbox Citizen",
    }


@sim.get("/public/oauth2/2/files/issued")
async def sim_issued(authorization: Optional[str] = Header(None)):
    _bearer(authorization)
    return {"items": [{"name": d["name"], "type": "file", "size": "", "date": "01-06-2026", "parent": "",
                       "mime": ["application/pdf"], "uri": f"in.gov.sandbox-{d['doctype']}-0001",
                       "doctype": d["doctype"], "description": d["name"], "issuerid": "in.gov.sandbox",
                       "issuer": d["issuer"]} for d in SIM_DOCS]}


def _sim_doc_lines(doc_type: str, p: Dict[str, str]) -> List[tuple]:
    """What a sample document says: the details typed on the sandbox consent page."""
    name, guardian = p.get("name", "Sandbox Citizen"), p.get("guardian", "")
    place = [x for x in (p.get("village"), p.get("district"), p.get("state")) if x]
    lines = [("Name", name)]
    if guardian:
        lines.append(("Father/Husband", guardian))
    if doc_type == "aadhaar":
        lines += [("Aadhaar No.", "XXXX XXXX 4821"), ("Address", ", ".join(place) or "-")]
    elif doc_type == "land_record":
        lines = [("Owner (Raiyat)", name)] + lines[1:] + [
            ("Village (Mouza)", p.get("village", "-")), ("District", p.get("district", "-")), ("State", p.get("state", "-")),
            ("Plot (Dag) No.", p.get("plot", "-")), ("Khatian No.", "112"), ("Area", "0.12 acre"),
        ]
    elif doc_type in ("ration_card", "income_certificate"):
        lines += [("Address", ", ".join(place) or "-")]
    return lines


@sim.get("/public/oauth2/1/file/{uri:path}")
async def sim_file(uri: str, authorization: Optional[str] = Header(None)):
    profile = _bearer(authorization).get("p") or {}
    doc = next((d for d in SIM_DOCS if f"in.gov.sandbox-{d['doctype']}-0001" == uri), None)
    if not doc:
        raise HTTPException(404, "file_not_found")
    from io import BytesIO
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    buf = BytesIO()
    pdf = canvas.Canvas(buf, pagesize=A4)
    pdf.setFont("Helvetica-Bold", 20)
    pdf.drawString(60, 770, doc["name"])
    pdf.setFont("Helvetica", 12)
    pdf.drawString(60, 745, f"Issued by: {doc['issuer']}  |  URI: {uri}")
    lines = _sim_doc_lines(doc["doc_type"], profile)
    y = 715
    for label, value in lines:
        pdf.drawString(60, y, f"{label}: {value}")
        y -= 20
    pdf.setFillColorRGB(0.8, 0.1, 0.1)
    pdf.setFont("Helvetica-Bold", 28)
    pdf.drawString(60, 640, "SANDBOX SAMPLE - NOT A REAL DOCUMENT")
    pdf.save()
    return Response(buf.getvalue(), media_type="application/pdf")
