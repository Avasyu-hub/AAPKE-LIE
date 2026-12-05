"""
Scheme discovery: finds new relief schemes by itself, so families see help that is announced after
the app was built.

Once a day (GitHub Actions calls POST /schemes/discover/run):
  1. Fetch: a fixed list of trusted sources (rules/scheme_sources.json + sources the team adds) and
     the pages a Google search finds for fresh announcements (Gemini "grounding with Google Search").
     Each site's robots.txt is respected, one request at a time with pauses, only new or changed
     pages are read again (text fingerprint).
  2. Read: Gemini turns each new/changed page or PDF (English, Hindi, Bengali..., scanned too) into
     scheme cards in the same shape as the hand-made catalogue.
  3. Check: expired deadlines dropped, duplicates merged (sources kept), official source
     (.gov.in / .nic.in) or not, scam warning signs, changed amounts/deadlines of known schemes.
  4. Queue: everything goes to a review queue. NOTHING reaches families until a person approves it
     (routers/schemes.py, officer screen). Approvals are written to the tamper-proof log.

Also here: schemes posted by providers and relief reported by the community (same queue).
"""
from __future__ import annotations

import asyncio
import base64
import difflib
import hashlib
import html
import io
import json
import logging
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from datetime import date, datetime, timezone
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Tuple

from . import config
from .db import db

log = logging.getLogger(__name__)

SOURCES_PATH = config.RULES_DIR / "scheme_sources.json"
USER_AGENT = "AapkeLiyeSchemeFinder/1.0 (+https://aapke-liye.onrender.com; disaster relief helper)"

LIVE = "schemes"                 # approved schemes families can see
QUEUE = "scheme_candidates"      # review queue (pending / approved / rejected / expired)
PAGES = "scheme_pages"           # what was fetched: fingerprint, last check, result

MAX_PAGES_PER_RUN = 60           # whole run, all sources together
MAX_LINKS_PER_SOURCE = 8         # promising links followed from one listing page per run
MAX_BYTES = 8 * 1024 * 1024
PAUSE_S = 3.0                    # between requests to the same site
SEARCHES_PER_RUN = 4
MAX_SITE_SEARCHES = 8          # unreachable sources checked through Google search per run
RUN_EVERY_S = 20 * 3600          # at most one run per ~day, whoever calls

DISASTERS = ["flood", "cyclone", "earthquake", "fire", "landslide", "drought", "hail"]
LOSS_CATEGORIES = ["house", "crop", "livestock", "household", "ex_gratia"]
LOSS_ITEMS = ["fully_damaged_plain", "fully_damaged_hilly", "partially_damaged_pucca", "partially_damaged_kutcha",
              "hut_damaged", "cattle_shed", "rainfed", "irrigated", "perennial", "milch_large", "milch_small",
              "draught_large", "draught_small", "poultry", "clothing", "utensils", "death"]
VULNERABILITY = ["widow", "elderly", "disabled", "small_marginal_farmer", "child_headed_household"]
DOCUMENTS = ["aadhaar", "ration_card", "land_record", "bank_passbook", "voter_id", "death_certificate",
             "damage_photo", "fir_or_report", "crop_insurance_policy"]
PROVIDERS = ["govt_central", "govt_state", "govt_district", "insurer", "ngo", "csr"]
LANGS = ["en", "hi", "bn", "mr", "ta", "te"]

KEYWORDS = re.compile(
    r"relief|ex[\s-]?gratia|compensation|assistance|sahayata|sahayta|anudan|yojana|scheme|"
    r"flood|cyclone|earthquake|landslide|drought|cloudburst|hailstorm|fire|disaster|calamit|"
    r"crop\s+loss|house\s+damage|rehabilitat|insurance|claim|ত্রাণ|क्षतिपूर्ति|राहत|अनुग्रह",
    re.I,
)
# News pages are full of disaster stories; only follow ones about MONEY or HELP being announced.
NEWS_RELIEF = re.compile(
    r"ex[\s-]?gratia|compensation|relief\s+(package|fund|amount|money|assistance|scheme|measures)|"
    r"financial\s+(aid|assistance|help)|announc\w*.{0,60}(lakh|crore|₹|rs\.?\s?\d)|"
    r"(lakh|crore).{0,40}(relief|aid|assistance|compensation|affected)|crop\s+(loss|damage).{0,40}(compensat|relief|insurance|claim)|"
    r"pmfby|fasal\s+bima|awas\s+yojana|rehabilitation\s+(package|scheme)|"
    r"অনুদান|ক্ষতিপূরণ|ত্রাণ|मुआवजा|मुआवज़ा|अनुग्रह|राहत\s+राशि|आर्थिक\s+सहायता",
    re.I,
)
MAX_NEWS_LINKS = 5               # articles followed per news feed per run

SCAM_SIGNS = [
    (r"\b(registration|processing|application|service)\s+(fee|charge)s?\b", "asks for a fee to apply"),
    (r"\b(pay|deposit|transfer)\s+(rs\.?|₹|inr)\s*\d", "asks the family to pay money"),
    (r"\botp\b|\bone[\s-]time\s+password\b", "mentions sharing an OTP"),
    (r"\b(atm\s+)?pin\b|\bcvv\b", "mentions a card PIN or CVV"),
    (r"@(gmail|yahoo|outlook|hotmail|rediffmail)\.com", "contact is a personal email, not an office"),
    (r"\bwhats\s?app\b.{0,40}\b\d{10}\b|\b\d{10}\b.{0,40}\bwhats\s?app\b", "asks to apply over WhatsApp"),
    (r"\b(lottery|lucky\s+draw|prize|reward\s+money)\b", "talks of a lottery or prize"),
    (r"\bupi\b.{0,30}\b(pay|send)\b|\b(pay|send)\b.{0,30}\bupi\b", "asks for a UPI payment"),
]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _today() -> date:
    return datetime.now(timezone.utc).date()


def is_official(url: str) -> bool:
    host = (urllib.parse.urlparse(url or "").hostname or "").lower()
    return host == "gov.in" or host.endswith(".gov.in") or host == "nic.in" or host.endswith(".nic.in")


def scam_flags(text: str) -> List[str]:
    t = (text or "")[:200_000]
    return sorted({why for pat, why in SCAM_SIGNS if re.search(pat, t, re.I | re.S)})


# ------------------------------------------------------------------------------------------ sources
def load_sources() -> List[Dict[str, Any]]:
    """Starter list from the repo, plus sources the team added on the review screen."""
    out: Dict[str, Dict[str, Any]] = {}
    try:
        for s in json.loads(SOURCES_PATH.read_text(encoding="utf-8")).get("sources", []):
            if s.get("url"):
                out[s["url"]] = {"follow_links": True, **s}
    except Exception as e:
        log.error("Could not read scheme sources: %s", e)
    for s in db.list_docs("scheme_sources"):
        if s.get("url") and not s.get("disabled"):
            out[s["url"]] = {"follow_links": True, **s}
        elif s.get("url") and s.get("disabled"):
            out.pop(s["url"], None)
    return list(out.values())


# ------------------------------------------------------------------------------------------ fetching
_robots: Dict[str, Tuple[float, Optional[urllib.robotparser.RobotFileParser]]] = {}
_no_answer: Dict[str, str] = {}  # sites that did not answer at all in this run
_last_hit: Dict[str, float] = {}


def _robots_allows(url: str) -> bool:
    p = urllib.parse.urlparse(url)
    base = f"{p.scheme}://{p.netloc}"
    cached = _robots.get(base)
    if not cached or time.time() - cached[0] > 24 * 3600:
        rp: Optional[urllib.robotparser.RobotFileParser] = urllib.robotparser.RobotFileParser()
        try:
            req = urllib.request.Request(base + "/robots.txt", headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=12) as r:
                rp.parse(r.read(200_000).decode("utf-8", "replace").splitlines())
        except urllib.error.HTTPError as e:
            # 401/403: site forbids robots entirely; 404 etc.: no rules, allowed
            if e.code in (401, 403):
                rp.parse(["User-agent: *", "Disallow: /"])
            else:
                rp = None
        except (TimeoutError, OSError, urllib.error.URLError) as e:
            # the site does not answer us at all: remember it, so the page itself is not tried for 30 s
            _no_answer[base] = f"{type(getattr(e, 'reason', e)).__name__}: {str(getattr(e, 'reason', e))[:120]}"
            rp = None
        except Exception:
            rp = None  # could not read rules: treated as no rules (like browsers and search engines)
        _robots[base] = (time.time(), rp)
        cached = _robots[base]
    rp = cached[1]
    return True if rp is None else rp.can_fetch(USER_AGENT, url)


def fetch(url: str) -> Dict[str, Any]:
    """Downloads one page/PDF politely. Returns {ok, url (after redirects), type, data | error}."""
    if not url.lower().startswith(("http://", "https://")):
        return {"ok": False, "error": "not a web address"}
    if not _robots_allows(url):
        return {"ok": False, "error": "blocked by the site's rules for automatic visitors (robots.txt)"}
    p = urllib.parse.urlparse(url)
    if f"{p.scheme}://{p.netloc}" in _no_answer:
        return {"ok": False, "error": "site did not answer our server (many Indian government sites do not answer "
                                      "visitors from outside India). "
                                      f"Detail: {_no_answer[p.scheme + '://' + p.netloc]}"}
    host = p.netloc
    wait = PAUSE_S - (time.time() - _last_hit.get(host, 0))
    if wait > 0:
        time.sleep(wait)
    _last_hit[host] = time.time()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Language": "en-IN,en;q=0.9,hi;q=0.8"})
        with urllib.request.urlopen(req, timeout=20) as r:
            data = r.read(MAX_BYTES + 1)
            ctype = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            final = r.geturl()
        if len(data) > MAX_BYTES:
            return {"ok": False, "error": "file too large"}
        if final != url and not _robots_allows(final):
            return {"ok": False, "error": "blocked by the site's rules for automatic visitors (robots.txt)"}
        if data[:4] == b"%PDF":
            ctype = "application/pdf"
        return {"ok": True, "url": final, "type": ctype or "text/html", "data": data}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:150]}"}


class _Page(HTMLParser):
    """Visible text and links of an HTML page (no external libraries)."""

    def __init__(self, base: str):
        super().__init__(convert_charrefs=True)
        self.base, self.text, self.links, self._skip, self._a = base, [], [], 0, None
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "svg"):
            self._skip += 1
        elif tag == "a":
            href = dict(attrs).get("href")
            self._a = [urllib.parse.urljoin(self.base, href), []] if href else None
        elif tag == "title":
            self._in_title = True
        elif tag in ("p", "br", "li", "tr", "h1", "h2", "h3", "h4", "div"):
            self.text.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg") and self._skip:
            self._skip -= 1
        elif tag == "a" and self._a:
            self.links.append((self._a[0], " ".join(self._a[1]).strip()))
            self._a = None
        elif tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._skip:
            return
        if self._in_title:
            self.title += data
        self.text.append(data)
        if self._a is not None:
            self._a[1].append(data.strip())


def page_text(res: Dict[str, Any]) -> Tuple[str, List[Tuple[str, str]], str]:
    """(text, links, title) of a fetched page. Links only for HTML; text of PDFs via pypdf."""
    data, ctype = res["data"], res.get("type", "")
    if ctype == "application/pdf":
        try:
            from pypdf import PdfReader
            text = "\n".join((pg.extract_text() or "") for pg in PdfReader(io.BytesIO(data)).pages[:15])
        except Exception:
            text = ""
        return text, [], ""
    raw = data.decode("utf-8", "replace")
    if "xml" in ctype or raw.lstrip().startswith("<?xml") or "<rss" in raw[:500]:
        items = re.findall(r"<item>(.*?)</item>", raw, re.S | re.I)
        links, parts = [], []
        for it in items[:60]:
            t = html.unescape(re.sub(r"<[^>]+>|<!\[CDATA\[|\]\]>", "", (re.search(r"<title>(.*?)</title>", it, re.S) or [None, ""])[1]))
            l = html.unescape(re.sub(r"<!\[CDATA\[|\]\]>", "", (re.search(r"<link>(.*?)</link>", it, re.S) or [None, ""])[1])).strip()
            parts.append(t.strip())
            if l:
                links.append((l, t.strip()))
        return "\n".join(parts), links, "RSS"
    p = _Page(res.get("url", ""))
    try:
        p.feed(raw)
    except Exception:
        pass
    text = re.sub(r"[ \t\r\f\v]+", " ", "".join(p.text))
    text = re.sub(r"\n\s*\n+", "\n", text).strip()
    return text, p.links, p.title.strip()


def fingerprint(text: str) -> str:
    return hashlib.sha256(re.sub(r"\s+", " ", text or "").strip().lower().encode("utf-8")).hexdigest()


def promising_links(links: List[Tuple[str, str]], source_url: str, limit: int,
                    pattern: "re.Pattern[str]" = KEYWORDS) -> List[str]:
    """Links worth reading: relief words in the link text or address, same site or another .gov.in."""
    src_host = urllib.parse.urlparse(source_url).hostname or ""
    root = ".".join(src_host.split(".")[-3:])
    seen, out = set(), []
    for href, label in links:
        href = href.split("#")[0]
        h = urllib.parse.urlparse(href).hostname or ""
        if not href.startswith(("http://", "https://")) or href in seen:
            continue
        if not (h.endswith(root) or is_official(href)):
            continue
        if not pattern.search(label + " " + urllib.parse.unquote(href)):
            continue
        seen.add(href)
        out.append(href)
        if len(out) >= limit:
            break
    return out


# ------------------------------------------------------------------------------------------ Gemini
def _gemini(parts: List[Dict[str, Any]], json_out: bool = True, search: bool = False) -> Tuple[Optional[str], List[str]]:
    """One Gemini call (through the AI helper when set). Returns (text, web sources from search)."""
    if not config.AI_ENABLED:
        return None, []
    for model in config.GEMINI_MODELS:
        url, headers, relay_timeout = config.gemini_request(model)
        body: Dict[str, Any] = {"contents": [{"parts": parts}], "generationConfig": {"temperature": 0.1}}
        if json_out and not search:
            body["generationConfig"]["response_mime_type"] = "application/json"
        if search:
            body["tools"] = [{"google_search": {}}]
        try:
            req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers)
            with urllib.request.urlopen(req, timeout=relay_timeout or 60) as r:
                res = json.loads(r.read().decode("utf-8"))
            cand = (res.get("candidates") or [{}])[0]
            text = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts", []))
            chunks = ((cand.get("groundingMetadata") or {}).get("groundingChunks")) or []
            webs = [c["web"]["uri"] for c in chunks if (c.get("web") or {}).get("uri")]
            if text or webs:
                return text, webs
        except Exception as e:
            log.warning("Scheme discovery: Gemini %s failed: %s", model, str(e)[:200])
    return None, []


_search_blocked: Optional[str] = None  # set when every model refused search for quota, reset each run


def _gemini_search(prompt: str) -> Tuple[Optional[str], List[Dict[str, str]], Optional[str]]:
    """Gemini with Google Search (grounding). Returns (answer text, [{uri, title}] of the web pages
    Google used, error). The error is kept so the officer screen can show WHY a search did not work
    (e.g. Google search not available for this key)."""
    if not config.AI_ENABLED:
        return None, [], "AI is off (no Gemini key / AI helper)"
    if _search_blocked:
        return None, [], _search_blocked
    last_err = None
    models = list(dict.fromkeys(config.GEMINI_SEARCH_MODELS + config.GEMINI_MODELS))
    quota_refusals = 0  # 429 (quota / not allowed on this plan), 403, 404 (model not offered to this key)
    for model in models:
        url, headers, relay_timeout = config.gemini_request(model)
        body = {"contents": [{"parts": [{"text": prompt}]}], "tools": [{"google_search": {}}],
                "generationConfig": {"temperature": 0.1}}
        try:
            req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers)
            with urllib.request.urlopen(req, timeout=relay_timeout or 90) as r:
                res = json.loads(r.read().decode("utf-8"))
            cand = (res.get("candidates") or [{}])[0]
            text = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts", []))
            chunks = [{"uri": c["web"]["uri"], "title": c["web"].get("title", "")}
                      for c in ((cand.get("groundingMetadata") or {}).get("groundingChunks") or [])
                      if (c.get("web") or {}).get("uri")]
            if text:
                return text, chunks, None if chunks else "answered without Google results"
            last_err = "empty answer"
        except urllib.error.HTTPError as e:
            try:
                msg = json.loads(e.read().decode("utf-8")).get("error", {}).get("message", "")
            except Exception:
                msg = ""
            last_err = f"{model}: HTTP {e.code} {msg[:140]}".strip()
            if e.code in (403, 404, 429):
                quota_refusals += 1
        except Exception as e:
            last_err = f"{model}: {type(e).__name__}: {str(e)[:140]}"
        log.warning("Scheme discovery: Google search via %s failed: %s", model, last_err)
    if quota_refusals == len(models):
        # every model refused for quota: don't spend the rest of this run's searches on the same refusal
        blocked = ("Google search not allowed or used up for this Gemini key today "
                   f"(all models refused: {last_err})")
        globals()["_search_blocked"] = blocked
        return None, [], blocked
    return None, [], last_err


GROUNDED_PROMPT = """Use Google Search to find RELIEF SCHEMES for families hit by disasters in India: {query}
Today is {today}. Only schemes that are real and currently open or recently announced (ex-gratia, house damage
relief, crop loss compensation, livestock loss, rebuilding grants, disaster insurance payouts).
Return ONLY JSON (no other text): {{"schemes": [ ... ]}}, an empty list if you find none. Each scheme, values in
English, null when the sources do not say it:
{{"name": "...", "run_by": "...", "provider": one of {providers}, "disaster_types": subset of {disasters},
 "loss_categories": subset of {categories}, "states": [], "districts": [], "amount_min": null, "amount_max": null,
 "amount_text": "...", "who_qualifies": "...", "how_to_apply": "...", "documents": subset of {documents},
 "deadline": "YYYY-MM-DD" or null, "announced": "YYYY-MM-DD" or null, "helpline": null, "apply_url": null,
 "source_url": "the exact web address of the official page that states this scheme",
 "summary": {{"en": "one simple sentence", "hi": "...", "bn": "...", "mr": "...", "ta": "...", "te": "..."}}}}
Never invent amounts, dates, phone numbers or web addresses: only what the search results say."""


def _host(u: str) -> str:
    return (urllib.parse.urlparse(u or "").hostname or "").lower().removeprefix("www.")


def grounded_schemes(query: str) -> Tuple[List[Tuple[Dict[str, Any], Dict[str, Any]]], Dict[str, Any]]:
    """Asks Google (through Gemini) instead of visiting the site ourselves. Used for sites our server
    cannot reach (many Indian government sites do not answer visitors from abroad) and for fresh
    announcements. Each scheme keeps the web page Google found it on; a source counts as official only
    when that page really was among Google's results (so the AI cannot invent an official address)."""
    text, chunks, err = _gemini_search(GROUNDED_PROMPT.format(
        query=query, today=_today().isoformat(), providers=PROVIDERS, disasters=DISASTERS,
        categories=LOSS_CATEGORIES, documents=DOCUMENTS))
    status = {"query": query, "at": _now(), "ok": bool(text) and not (err and not chunks), "error": err,
              "google_results": len(chunks), "found": 0}
    got = _json_from(text)
    items = got.get("schemes") if isinstance(got, dict) else None
    hosts = {}
    for c in chunks:  # Google's own result list: title is usually the site's domain
        t = (c.get("title") or "").strip().lower()
        h = _host(t if "://" in t else "//" + t) if "." in t and " " not in t else ""
        if h:
            hosts.setdefault(h, c)
    out = []
    for s in items or []:
        if not isinstance(s, dict) or not s.get("name"):
            continue
        claimed = str(s.get("source_url") or "")
        ch = _host(claimed)
        match = next((c for h, c in hosts.items() if ch and (ch == h or ch.endswith("." + h) or h.endswith("." + ch))), None)
        if match:  # the page Google really used
            src = {"url": claimed if claimed.startswith("http") else match["uri"], "title": match["title"],
                   "via": "google_search", "fetched_at": _now()}
        elif chunks:
            src = {"url": chunks[0]["uri"], "title": (chunks[0].get("title") or "Google search result"),
                   "via": "google_search", "fetched_at": _now(), "official_unconfirmed": True}
        else:
            continue  # no Google results behind it: not trusted at all
        out.append((clean_scheme(s), src))
    status["found"] = len(out)
    return out, status


def _json_from(text: Optional[str]) -> Any:
    if not text:
        return None
    try:
        return json.loads(text)
    except Exception:
        m = re.search(r"\{.*\}", text, re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except Exception:
                return None
    return None


EXTRACT_PROMPT = """You read Indian government, insurer and NGO web pages and documents to find RELIEF SCHEMES
for families hit by a disaster (flood, cyclone, earthquake, fire, landslide, drought, hail).
Today is {today}. The page is from: {url}

A relief scheme = money, materials, insurance payout or rebuilding help that a disaster-affected family
can apply for or will receive (ex-gratia, house damage relief, crop loss compensation, livestock loss,
free rations, rebuilding grants, insurance claims). NOT: general news, tenders, job notices, rescue
updates, warnings, meeting minutes, or schemes unrelated to disasters.

Return ONLY JSON: {{"schemes": [ ... ]}} with an empty list when the page has no such scheme.
Each scheme, every value in English (translate if the page is in another language), null when not stated:
{{
 "name": "short official name",
 "run_by": "department / organisation",
 "provider": one of {providers},
 "disaster_types": subset of {disasters} (empty = any disaster),
 "loss_categories": subset of {categories} (what kind of loss it pays for),
 "loss_items": subset of {items} (only if the page is specific),
 "vulnerability": subset of {vulnerability} (only if limited to these groups),
 "states": ["Indian state names"] (empty = all India),
 "districts": ["district names"] (empty = whole state),
 "amount_min": number in rupees or null, "amount_max": number in rupees or null,
 "amount_text": "e.g. Rs 1,20,000 for a fully damaged house; Rs 6,500 partly damaged",
 "who_qualifies": "one or two plain sentences",
 "how_to_apply": "one or two plain sentences",
 "documents": subset of {documents},
 "deadline": "YYYY-MM-DD" or null, "announced": "YYYY-MM-DD" or null,
 "helpline": "phone" or null, "apply_url": "web address" or null,
 "summary": {{"en": "one simple sentence for a villager", "hi": "...", "bn": "...", "mr": "...", "ta": "...", "te": "..."}}
}}
Never invent amounts, dates or phone numbers: only what the page says.
"""


def extract_schemes(text: str, url: str, pdf: Optional[bytes] = None) -> List[Dict[str, Any]]:
    prompt = EXTRACT_PROMPT.format(
        today=_today().isoformat(), url=url, providers=PROVIDERS, disasters=DISASTERS, categories=LOSS_CATEGORIES,
        items=LOSS_ITEMS, vulnerability=VULNERABILITY, documents=DOCUMENTS,
    )
    parts: List[Dict[str, Any]] = [{"text": prompt}]
    if pdf is not None and len((text or "").strip()) < 300 and len(pdf) < 15_000_000:
        parts.append({"inline_data": {"mime_type": "application/pdf", "data": base64.b64encode(pdf).decode()}})
    else:
        parts.append({"text": "PAGE TEXT:\n" + (text or "")[:30_000]})
    got = _json_from(_gemini(parts)[0])
    items = got.get("schemes") if isinstance(got, dict) else None
    return [clean_scheme(s) for s in (items or []) if isinstance(s, dict) and s.get("name")]


def _pick(values: Any, allowed: List[str]) -> List[str]:
    vals = values if isinstance(values, list) else []
    return [v for v in (str(x).strip().lower() for x in vals) if v in allowed]


def _num(v: Any) -> Optional[int]:
    try:
        n = int(float(str(v).replace(",", "").replace("₹", "").replace("Rs", "").strip()))
        return n if 0 < n < 100_000_000 else None
    except Exception:
        return None


def _iso_date(v: Any) -> Optional[str]:
    try:
        return date.fromisoformat(str(v)[:10]).isoformat()
    except Exception:
        return None


def clean_scheme(s: Dict[str, Any]) -> Dict[str, Any]:
    """Keeps only known fields and words, so AI output can never inject odd values."""
    def txt(k, n=400):
        v = s.get(k)
        return str(v).strip()[:n] if v not in (None, "") else None

    summary = s.get("summary") if isinstance(s.get("summary"), dict) else {}
    out = {
        "name": txt("name", 200),
        "run_by": txt("run_by", 200),
        "provider": s.get("provider") if s.get("provider") in PROVIDERS else "govt_state",
        "disaster_types": _pick(s.get("disaster_types"), DISASTERS),
        "loss_categories": _pick(s.get("loss_categories"), LOSS_CATEGORIES),
        "loss_items": _pick(s.get("loss_items"), LOSS_ITEMS),
        "vulnerability": _pick(s.get("vulnerability"), VULNERABILITY),
        "states": [str(x).strip()[:60] for x in (s.get("states") or []) if str(x).strip()][:40],
        "districts": [str(x).strip()[:60] for x in (s.get("districts") or []) if str(x).strip()][:80],
        "amount_min": _num(s.get("amount_min")),
        "amount_max": _num(s.get("amount_max")),
        "amount_text": txt("amount_text"),
        "who_qualifies": txt("who_qualifies", 600),
        "how_to_apply": txt("how_to_apply", 600),
        "documents": _pick(s.get("documents"), DOCUMENTS),
        "deadline": _iso_date(s.get("deadline")),
        "announced": _iso_date(s.get("announced")),
        "helpline": txt("helpline", 40),
        "apply_url": txt("apply_url", 300) if str(s.get("apply_url") or "").startswith(("http://", "https://")) else None,
        "summary": {l: str(summary.get(l)).strip()[:300] for l in LANGS if summary.get(l)},
    }
    if out["amount_min"] and out["amount_max"] and out["amount_min"] > out["amount_max"]:
        out["amount_min"], out["amount_max"] = out["amount_max"], out["amount_min"]
    return out


# ------------------------------------------------------------------------------------------ checks / queue
def is_expired(s: Dict[str, Any]) -> bool:
    d = s.get("deadline")
    try:
        return bool(d) and date.fromisoformat(d) < _today()
    except Exception:
        return False


def _key(name: str) -> str:
    stop = {"scheme", "yojana", "the", "of", "for", "and", "relief", "assistance", "programme", "program"}
    words = re.findall(r"[a-z0-9]+", (name or "").lower())
    return " ".join(w for w in words if w not in stop)


def _same(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    ka, kb = _key(a.get("name", "")), _key(b.get("name", ""))
    if not ka or not kb:
        return False
    sa = {x.lower() for x in a.get("states") or []}
    sb = {x.lower() for x in b.get("states") or []}
    if sa and sb and not (sa & sb):
        return False
    return ka == kb or difflib.SequenceMatcher(None, ka, kb).ratio() >= 0.85


WATCHED = ("amount_min", "amount_max", "amount_text", "deadline", "districts", "who_qualifies", "documents")


def _diff(old: Dict[str, Any], new: Dict[str, Any]) -> Dict[str, List[Any]]:
    out = {}
    for k in WATCHED:
        if new.get(k) not in (None, "", []) and new.get(k) != old.get(k):
            out[k] = [old.get(k), new.get(k)]
    return out


def queue_candidate(scheme: Dict[str, Any], source: Dict[str, Any], origin: str = "discovered",
                    extra: Optional[Dict[str, Any]] = None, page_text_for_flags: str = "") -> Dict[str, Any]:
    """Adds a found/posted/reported scheme to the review queue, merging duplicates.
    Returns {"action": "queued" | "merged" | "refreshed" | "expired", "id": ...}."""
    now = _now()
    flags = scam_flags(page_text_for_flags + "\n" + json.dumps(scheme, ensure_ascii=False))
    official_src = is_official(source.get("url", "")) and not source.get("official_unconfirmed")
    trust = ("provider" if origin == "provider" else "community" if origin == "community"
             else "official" if official_src else "news" if source.get("kind") == "news" else "unverified")
    src = {**source, "trusted": official_src, "seen_at": now}

    if is_expired(scheme) and origin == "discovered":
        return {"action": "expired"}

    # 1. A scheme families can already see: refresh it, or queue the change for review
    for live in db.list_docs(LIVE):
        if live.get("status") == "closed" or not _same(live, scheme):
            continue
        sources = live.get("sources") or []
        if src.get("url") and src["url"] not in {x.get("url") for x in sources}:
            sources = (sources + [src])[-10:]
        live.update(sources=sources, last_checked=now)
        db.save_doc(LIVE, live["code"], live)
        change = _diff(live, scheme)
        if not change or origin == "community":
            return {"action": "refreshed", "id": live["code"]}
        cid = f"upd-{live['code']}-{fingerprint(json.dumps(change, sort_keys=True))[:8]}"
        if db.get_doc(QUEUE, cid):
            return {"action": "merged", "id": cid}
        cand = {"id": cid, "kind": "update", "origin": origin, "status": "pending", "scheme": scheme,
                "live_code": live["code"], "diff": change, "sources": [src], "trust": trust, "flags": flags,
                "reports": 1, "created_at": now, "updated_at": now, **(extra or {})}
        db.save_doc(QUEUE, cid, cand)
        return {"action": "queued", "id": cid}

    # 2. Already waiting in the queue: merge (more sources / more community reports)
    for cand in db.list_docs(QUEUE, "status", "pending"):
        if cand.get("kind") == "new" and _same(cand.get("scheme", {}), scheme):
            urls = {x.get("url") for x in cand.get("sources", [])}
            if src.get("url") and src["url"] not in urls:
                cand["sources"] = (cand.get("sources", []) + [src])[-10:]
            if origin == "community":
                cand["reports"] = int(cand.get("reports", 1)) + 1
            if trust == "official" and cand.get("trust") in ("unverified", "community"):
                cand["trust"] = "official"
            cand["flags"] = sorted(set(cand.get("flags", [])) | set(flags))
            for k, v in scheme.items():  # fill gaps the first source did not have
                if cand["scheme"].get(k) in (None, "", [], {}) and v not in (None, "", [], {}):
                    cand["scheme"][k] = v
            cand["updated_at"] = now
            db.save_doc(QUEUE, cand["id"], cand)
            return {"action": "merged", "id": cand["id"]}

    # 3. New
    cid = f"{origin[:3]}-{secrets.token_hex(5)}"
    cand = {"id": cid, "kind": "new", "origin": origin, "status": "pending", "scheme": scheme, "sources": [src],
            "trust": trust, "flags": flags, "reports": 1, "created_at": now, "updated_at": now, **(extra or {})}
    db.save_doc(QUEUE, cid, cand)
    return {"action": "queued", "id": cid}


# ------------------------------------------------------------------------------------------ one run
def search_queries() -> List[str]:
    """Searches for fresh announcements, aimed at states with live disaster alerts right now."""
    month = _today().strftime("%B %Y")
    qs: List[str] = []
    try:  # nearest state centre to each live area (rough, only to aim the search)
        cents = {k: v for k, v in json.loads((config.RULES_DIR / "state_centroids.json").read_text("utf-8")).items()
                 if not k.startswith("_")}
        now = _now()
        states: Dict[str, str] = {}
        for a in db.list_disaster_areas():
            if a.get("end") and a["end"] < now:
                continue
            b = a.get("bbox") or []
            if len(b) != 4:
                continue
            lat, lon = (b[1] + b[3]) / 2, (b[0] + b[2]) / 2
            st, d2 = min(((k, (v[0] - lat) ** 2 + (v[1] - lon) ** 2) for k, v in cents.items()), key=lambda x: x[1])
            if d2 < 9:  # within ~3 degrees of a state centre, i.e. inside India
                states.setdefault(st.title(), (a.get("hazards") or ["disaster"])[0])
        for st, hz in list(states.items())[:2]:
            qs.append(f"{hz} relief ex-gratia compensation announced {st} {month}")
    except Exception:
        pass
    qs += [f"ex-gratia relief announced for flood cyclone affected families India {month}",
           f"crop loss compensation announced disaster affected farmers India {month}",
           f"house damage relief assistance announced disaster India {month}"]
    return qs[:SEARCHES_PER_RUN]


def _read_page(url: str, title: str, budget: List[int], stats: Dict[str, int], follow: bool,
               source_name: str = "", kind: str = "", extract: bool = True) -> List[str]:
    """Fetches one page if the budget allows, reads it if new/changed. Returns links worth following."""
    if budget[0] <= 0:
        return []
    budget[0] -= 1
    state = db.get_doc(PAGES, url) or {"url": url}
    res = fetch(url)
    state["last_try"] = _now()
    if not res["ok"]:
        state.update(status="error", error=res["error"])
        db.save_doc(PAGES, url, state)
        stats["errors"] += 1
        return []
    text, links, page_title = page_text(res)
    fp = fingerprint(text) if text.strip() else hashlib.sha256(res["data"]).hexdigest()
    changed = fp != state.get("fingerprint")
    state.update(status="ok", error=None, fingerprint=fp, final_url=res["url"], title=(page_title or title)[:200])
    if changed:
        state["changed_at"] = _now()
        stats["changed"] += 1
    if changed and extract:
        found = extract_schemes(text, res["url"], res["data"] if res["type"] == "application/pdf" else None)
        state["schemes_found"] = len(found)
        for s in found:
            src_info = {"url": res["url"], "title": (page_title or title or source_name)[:200], "fetched_at": _now()}
            if kind == "news":
                src_info.update(kind="news", outlet=source_name)
            r = queue_candidate(s, src_info, page_text_for_flags=text)
            stats[r["action"]] = stats.get(r["action"], 0) + 1
    db.save_doc(PAGES, url, state)
    if follow and kind == "news":
        return promising_links(links, res["url"], MAX_NEWS_LINKS, NEWS_RELIEF)
    if follow:
        return promising_links(links, res["url"], MAX_LINKS_PER_SOURCE)
    return []


def run_discovery(force: bool = False) -> Dict[str, Any]:
    """One full run (blocking, run in a thread). At most once per ~day unless forced."""
    meta = db.get_meta("scheme_discovery")
    if not force and meta.get("last_run") and time.time() - meta.get("last_run_ts", 0) < RUN_EVERY_S:
        return {**meta, "skipped": "ran recently"}
    meta.update(running_since=_now())
    db.set_meta("scheme_discovery", meta)
    stats: Dict[str, int] = {"pages": 0, "changed": 0, "errors": 0, "queued": 0, "merged": 0, "refreshed": 0,
                             "expired": 0}
    budget = [MAX_PAGES_PER_RUN]
    started = time.time()
    _no_answer.clear()
    globals()["_search_blocked"] = None
    try:
        recheck: List[Tuple[str, str, str]] = []
        for src in load_sources():
            kind = src.get("kind", "")
            links = _read_page(src["url"], src.get("name", ""), budget, stats, src.get("follow_links", True),
                               src.get("name", ""), kind=kind, extract=kind != "news")
            for link in links:
                known = db.get_doc(PAGES, link)
                if not known or src.get("recheck_links"):
                    _read_page(link, "", budget, stats, False, src.get("name", ""), kind=kind)
                elif kind == "news":
                    continue  # a news article does not change; read once
                else:  # already seen: re-read later (oldest first) so changed amounts/deadlines are noticed
                    recheck.append((known.get("last_try") or "", link, src.get("name", "")))
        for _, link, name in sorted(recheck):
            _read_page(link, "", budget, stats, False, name)
        # Sites our server could not read (no answer from abroad, address problems, robots rules):
        # ask Google what they have announced instead of visiting them. Then fresh announcements.
        searches: List[Dict[str, Any]] = []
        failed = [src for src in load_sources()
                  if (db.get_doc(PAGES, src["url"]) or {}).get("status") == "error"]
        mode = config.SCHEME_GOOGLE_SEARCH
        until = meta.get("search_blocked_until_ts", 0)
        skip_why = None
        if mode == "off":
            skip_why = "switched off in the server settings (SCHEME_GOOGLE_SEARCH=off)"
        elif mode == "auto" and time.time() < until:
            skip_why = ("not available on this Gemini key (free plan) - skipped; tries again on "
                        f"{datetime.fromtimestamp(until, timezone.utc).date().isoformat()}")
        if skip_why:
            failed, searches = [], [{"query": "Google search", "at": _now(), "ok": False, "skipped": True,
                                     "error": skip_why, "google_results": 0, "found": 0}]
        queries = [(f"site:{_host(src['url'])} relief OR ex-gratia OR compensation OR scheme for disaster affected families",
                    src) for src in failed[:MAX_SITE_SEARCHES]]
        if not skip_why:
            queries += [(q, None) for q in search_queries()]
        for q, src in queries:
            found, st = grounded_schemes(q)
            searches.append(st)
            for scheme, source in found:
                r = queue_candidate(scheme, source)
                stats[r["action"]] = stats.get(r["action"], 0) + 1
            if src is not None:
                page = db.get_doc(PAGES, src["url"]) or {"url": src["url"]}
                page["via_search"] = {k: st[k] for k in ("at", "ok", "error", "google_results", "found")}
                db.save_doc(PAGES, src["url"], page)
        searched = 0 if skip_why else len(searches)
        if not skip_why and mode == "auto" and _search_blocked:
            meta["search_blocked_until_ts"] = time.time() + 7 * 86400  # free key: don't retry every day
        stats["searches"] = searched
    finally:
        stats["pages"] = MAX_PAGES_PER_RUN - budget[0]
        meta = {"last_run": _now(), "last_run_ts": time.time(), "seconds": round(time.time() - started),
                "stats": stats, "running_since": None, "ai": config.AI_ENABLED,
                "searches": locals().get("searches", []),
                "search_blocked_until_ts": meta.get("search_blocked_until_ts", 0)}
        db.set_meta("scheme_discovery", meta)
    log.info("Scheme discovery finished: %s", stats)
    return meta


_task: Optional[asyncio.Task] = None


def start_background(force: bool = False) -> bool:
    """Starts a run in the background unless one is running. Returns True when started."""
    global _task
    if _task and not _task.done():
        return False
    _task = asyncio.get_event_loop().create_task(asyncio.to_thread(run_discovery, force))
    return True


def is_running() -> bool:
    return bool(_task and not _task.done())


# ------------------------------------------------------------------------------------------ approve / reject
def _code() -> str:
    return "D-" + secrets.token_hex(4).upper()


def to_live(scheme: Dict[str, Any], origin: str, trust: str, sources: List[Dict[str, Any]], reviewer: str,
            code: Optional[str] = None, provider_id: Optional[str] = None) -> Dict[str, Any]:
    now = _now()
    badge = ("provider" if origin == "provider" else "official" if trust == "official"
             else "community" if origin == "community" else "checked")
    live = {
        "code": code or _code(), "origin": origin, "badge": badge, "status": "active",
        **{k: scheme.get(k) for k in ("name", "run_by", "provider", "disaster_types", "loss_categories", "loss_items",
                                       "vulnerability", "states", "districts", "amount_min", "amount_max",
                                       "amount_text", "who_qualifies", "how_to_apply", "documents", "deadline",
                                       "announced", "helpline", "apply_url", "summary")},
        "sources": sources[-10:], "last_checked": now, "approved_by": reviewer, "approved_at": now,
    }
    if provider_id:
        live["provider_id"] = provider_id
    return live


def approve(cid: str, reviewer: str, edits: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    cand = db.get_doc(QUEUE, cid)
    if not cand or cand.get("status") != "pending":
        raise KeyError("not pending")
    scheme = clean_scheme({**cand["scheme"], **(edits or {})}) if edits else cand["scheme"]
    if cand.get("origin") in ("community", "discovered") and not (scheme.get("states") or scheme.get("districts")) \
            and (scheme.get("provider") not in ("govt_central",)):
        # a village report with no area would be shown to every family in India
        raise ValueError("Set the state or district first (Edit then approve): local relief must not be shown all over India.")
    if cand.get("kind") == "update" and cand.get("live_code"):
        live = db.get_doc(LIVE, cand["live_code"]) or {}
        merged = {**live, **{k: v for k, v in scheme.items() if v not in (None, "", [], {})}}
        live = to_live(merged, live.get("origin", cand["origin"]), cand.get("trust", "unverified"),
                       (live.get("sources") or []) + cand.get("sources", []), reviewer, code=cand["live_code"],
                       provider_id=live.get("provider_id"))
    else:
        live = to_live(scheme, cand["origin"], cand.get("trust", "unverified"), cand.get("sources", []), reviewer,
                       provider_id=cand.get("provider_id"))
    db.save_doc(LIVE, live["code"], live)
    cand.update(status="approved", reviewed_by=reviewer, reviewed_at=_now(), live_code=live["code"], scheme=scheme)
    db.save_doc(QUEUE, cid, cand)
    if cand.get("provider_id"):
        p = db.get_doc("scheme_providers", cand["provider_id"])
        if p:
            p["live_code"] = live["code"]
            db.save_doc("scheme_providers", cand["provider_id"], p)
    db.log_audit(None, "scheme_approved", actor=reviewer, scheme=live["code"], candidate=cid, name=live.get("name"))
    _live_cache["at"] = 0
    return live


def reject(cid: str, reviewer: str, reason: str) -> Dict[str, Any]:
    cand = db.get_doc(QUEUE, cid)
    if not cand or cand.get("status") != "pending":
        raise KeyError("not pending")
    cand.update(status="rejected", reviewed_by=reviewer, reviewed_at=_now(), reason=(reason or "")[:300])
    db.save_doc(QUEUE, cid, cand)
    db.log_audit(None, "scheme_rejected", actor=reviewer, candidate=cid, reason=cand["reason"])
    return cand


# ------------------------------------------------------------------------------------------ for families
_live_cache: Dict[str, Any] = {"at": 0.0, "data": []}


def live_schemes() -> List[Dict[str, Any]]:
    """Approved, still-open schemes (cached 5 minutes)."""
    if time.time() - _live_cache["at"] > 300:
        try:
            _live_cache["data"] = [s for s in db.list_docs(LIVE) if s.get("status") == "active" and not is_expired(s)]
        except Exception as e:
            log.error("Could not read approved schemes: %s", e)
        _live_cache["at"] = time.time()
    return list(_live_cache["data"])
