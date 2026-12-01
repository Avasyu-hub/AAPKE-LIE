"""One trust score per claim (0-100), with every reason shown, and the action it suggests:

    75-100  Fast-track       - evidence agrees; approve after a quick look
    50-74   Officer review   - some checks missing or mixed
     0-49   Field visit      - evidence contradicts the claim, or a hard warning

The score is advice for the officer, never an automatic rejection.

Signals (each scored -1..+1 with a weight; only checks that actually ran count):
  photo capture (in-app, server/satellite time) | live disaster area | satellite change at the spot |
  photo genuine (not edited / AI / screen) | damage fits the disaster | no signs of deliberate damage |
  family's before photo vs. after | ownership / residence documents | duplicates in other claims |
  neighbour / panchayat confirmations | officer field visit

Hard warnings (cap the score at 35): edited / AI-generated / photo-of-a-screen picture, a different
property from the before photo, the same photo / plot / person in another claim, field visit says no.

run_checks() runs every automatic check on a claim and saves only the evidence it produced, merged
into the freshest copy of the claim, so it never overwrites an officer's change made meanwhile.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from . import disaster_areas, evidence, patterns, satellite_change
from .db import db

log = logging.getLogger("aapke-liye.trust")

HARD_CAP = 35
REVIEW_CAP = 65
BANDS = [(75, "high", "Fast-track: evidence agrees"), (50, "medium", "Officer review"), (0, "low", "Field visit before approval")]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse(s):
    return evidence._parse(s)


def _photos(claim):
    return claim.get("photos") or []


def compute(claim: Dict[str, Any]) -> Dict[str, Any]:
    reasons: List[Dict[str, Any]] = []
    total_w = 0.0
    total = 0.0
    hard: List[str] = []
    review: List[str] = []  # serious but explainable (e.g. land in a parent's name): at most "Officer review"

    def add(signal: str, score: Optional[float], weight: float, text: str, hard_warning: bool = False,
            needs_review: bool = False):
        nonlocal total_w, total
        if score is None:
            reasons.append({"signal": signal, "effect": "not_checked", "text": text})
            return
        total_w += weight
        total += weight * max(-1.0, min(1.0, score))
        reasons.append({"signal": signal, "effect": "plus" if score > 0.15 else "minus" if score < -0.15 else "neutral",
                        "text": text, "weight": weight, "score": round(score, 2)})
        if hard_warning:
            hard.append(text)
        elif needs_review:
            review.append(text)

    photos = _photos(claim)
    if not photos:
        add("photos", None, 0, "No damage photos yet")

    # 1. capture
    caps = [p.get("capture") for p in photos if p.get("capture")]
    if caps:
        flags = {f for c in caps for f in c.get("flags", [])}
        best = max(caps, key=lambda c: {"server": 2, "satellite": 2, "phone": 1}.get(c.get("time_source"), 0))
        s = 1.0 if best.get("time_source") in ("server", "satellite") else 0.4
        text = {"server": "Photos taken live in the app; time verified by the server",
                "satellite": "Photos taken live in the app; time from GPS satellites",
                "phone": "Photos taken live in the app; time from the phone only"}.get(best.get("time_source"), "Photos taken in the app")
        if "fake_gps_app" in flags:
            s, text = -1.0, "A fake-GPS app was used on the phone"
        elif "phone_clock_changed" in flags:
            s = min(s, 0.0)
            text += " (but the phone's clock had been changed)"
        add("capture", s, 2, text, hard_warning="fake_gps_app" in flags)
    elif photos:
        add("capture", -0.5, 2, "Photos without the in-app camera proof")

    # 1b. phone sensors at the click (focus distance, shake, tilt)
    sens = [set(c.get("flags", [])) for c in caps if c.get("sensors")]
    if sens:
        if any({"no_motion_sensors"} & f for f in sens):
            add("sensors", -0.8, 1.5, "A photo was taken on a device without motion sensors (computer or emulator)", needs_review=True)
        elif any("perfectly_still" in f for f in sens):
            add("sensors", -0.6, 1.5, "The phone was perfectly still at a click (mounted, or not hand-held)", needs_review=True)
        elif all({"close_focus", "pointing_down"} <= f for f in sens):
            add("sensors", -0.7, 1.5, "Every photo was focused within arm's reach with the camera pointing down (possible photo of a screen or paper)",
                needs_review=True)
        else:
            add("sensors", 0.4, 1.5, "Phone sensors fit a hand-held photo of the property")

    # 2. live disaster area
    area = (claim.get("area_check") or {}).get("status")
    m = ((claim.get("area_check") or {}).get("matches") or [{}])[0]
    add("area", {"inside": 1.0, "near": 0.6, "outside": -1.0}.get(area),
        2, {"inside": f"Inside a live disaster area ({m.get('source', '')})",
            "near": f"Within {m.get('distance_km', 2)} km of a live disaster area",
            "outside": "Outside every live disaster area for this disaster type"}.get(
            area, "Live disaster area: waiting for a live map" if area in ("pending", "no_live_data") else "Live disaster area not checked yet"))

    # 3. satellite change at the spot
    sat = claim.get("satellite") or {}
    st = sat.get("status")
    add("satellite", {"changed": 1.0, "no_change": -0.6}.get(st), 2,
        sat.get("summary") or "Satellite before/after not checked yet")

    # 4-6. AI photo checks
    vers = [p.get("verification") or {} for p in photos]
    done = [v for v in vers if v.get("status") == "complete"]
    if done:
        sus = [v for v in done if (v.get("authenticity") or {}).get("verdict") == "suspicious"]
        if sus:
            why = ", ".join(sorted({f for v in sus for f in v["authenticity"].get("flags", [])})).replace("_", " ")
            add("authenticity", -1.0, 2, f"A photo looks {why}", hard_warning=True)
        else:
            add("authenticity", 0.5, 2, "Photos look genuine (no editing, AI or photo-of-a-screen signs)")
        fits = [v.get("matches_disaster") for v in done if v.get("matches_disaster") is not None]
        if fits:
            add("fits_disaster", 0.6 if all(fits) else -0.8, 1.5,
                "Damage looks like the reported disaster" if all(fits)
                else "Damage in some photos does not look like the reported disaster")
        if any(v.get("deliberate_damage_signs") for v in done):
            add("deliberate", -1.0, 1.5, "Signs the damage may have been caused on purpose")
        else:
            add("deliberate", 0.3, 1.5, "No signs of deliberate damage")
    elif photos:
        add("authenticity", None, 0, "AI photo checks not available yet")

    # 7. before / after
    bas = [(p.get("verification") or {}).get("before_after") for p in photos]
    bas = [b for b in bas if b and b.get("status") == "complete"]
    late = [b for b in bas if b.get("baseline_after_event")]
    bas = [b for b in bas if not b.get("baseline_after_event")]
    if late and not bas:
        add("before_after", None, 0, "The family's before photo was taken after the disaster, so it cannot show the house was fine before")
    elif bas:
        if any(b.get("same_property") is False for b in bas):
            add("before_after", -1.0, 2.5, "A damage photo is not the same property as the family's before photo", hard_warning=True)
        elif any(b.get("before_already_damaged") for b in bas):
            add("before_after", -1.0, 2.5, "The damage was already there in the family's before photo")
        elif any(b.get("same_spot") is False for b in bas):
            far = max(b.get("distance_m") or 0 for b in bas)
            add("before_after", -0.7, 2.5, f"Damage photo taken {far} m from where the before photo was taken", needs_review=True)
        elif any(b.get("damage_detected") for b in bas):
            add("before_after", 1.0, 2.5, "New damage compared with the family's before photo of the same property")
        else:
            add("before_after", -0.3, 2.5, "No new damage visible compared with the before photo")
    elif not late:
        add("before_after", None, 0, "No before photo of the property saved (or comparison not done)")

    # 8. ownership / residence
    own = claim.get("ownership") or {}
    add("ownership", {"owner_verified": 1.0, "resident_verified": 0.4, "name_mismatch": -0.8,
                      "place_mismatch": -0.6, "not_verified": -0.3}.get(own.get("status")), 2,
        (own.get("summary") or "Ownership documents not checked yet") + (" (sandbox sample documents)" if own.get("sandbox") else ""),
        needs_review=own.get("status") in ("name_mismatch", "place_mismatch"))

    # 9. duplicates
    # (one phone filing many claims is counted under village patterns, not twice)
    dups = [d for d in (claim.get("duplicates") or {}).get("items") or [] if d.get("type") != "many_claims_one_phone"]
    if claim.get("duplicates") is not None:
        high = [d for d in dups if d.get("severity") == "high"]
        if high:
            add("duplicates", -1.0, 2, high[0]["detail"], hard_warning=True)
        elif dups:
            add("duplicates", -0.6, 2, dups[0]["detail"], needs_review=True)
        else:
            add("duplicates", 0.4, 2, "No overlap with other claims (photo, spot, plot, person, phone)")

    # 9b. village patterns (organised fraud shows across claims)
    pat = (claim.get("patterns") or {}).get("alerts") or []
    if claim.get("patterns") is not None:
        if pat:
            add("patterns", -0.6, 1.5, pat[0]["detail"] + (f" (+{len(pat) - 1} more)" if len(pat) > 1 else ""), needs_review=True)
        else:
            add("patterns", 0.2, 1.5, "Nothing unusual compared with other claims in the village")

    # 10. attestations (only confirmations that pass the witness checks count)
    att = claim.get("attestations") or []
    if att:
        wc = {x["index"]: x for x in (claim.get("witness_checks") or {}).get("items", [])}
        good = [a for i, a in enumerate(att) if wc.get(i, {"ok": True})["ok"]]
        bad = [wc[i] for i in range(len(att)) if i in wc and not wc[i]["ok"]]
        if good:
            s = min(1.0, sum(0.8 if a.get("role") in ("panchayat_member", "ward_member") else 0.5 for a in good))
            add("attestations", s, 2, f"{len(good)} confirmation(s) from neighbours / panchayat"
                + (f" ({len(bad)} more not counted)" if bad else ""))
        if bad:
            add("witnesses", -0.6, 1.5, f"Doubtful confirmation: {bad[0]['name']} {bad[0]['flags'][0]}", needs_review=True)

    # 11. field visit (officer)
    fv = claim.get("field_visit") or {}
    if fv.get("result"):
        add("field_visit", {"confirmed": 1.0, "partly": 0.3, "not_confirmed": -1.0}.get(fv["result"], 0), 4,
            f"Field visit: {fv['result'].replace('_', ' ')}" + (f" — {fv.get('note')}" if fv.get("note") else ""),
            hard_warning=fv["result"] == "not_confirmed")

    score = 50 if total_w == 0 else round(50 + 50 * total / total_w)
    if hard:
        score = min(score, HARD_CAP)
    elif review:
        score = min(score, REVIEW_CAP)
    if fv.get("result") == "confirmed" and not hard:
        score = max(score, 80)
    band, action = next((b, a) for lim, b, a in BANDS if score >= lim)
    checked = sum(1 for r in reasons if r["effect"] != "not_checked")
    return {"score": int(score), "band": band, "action": action, "hard_warnings": hard, "review_warnings": review, "reasons": reasons,
            "checks_done": checked, "computed_at": _now()}


# ----------------------------------------------------------------------------- running the checks
EVIDENCE_KEYS = ("area_check", "satellite", "ownership", "duplicates", "witness_checks", "patterns", "trust")
PHOTO_KEYS = ("area_check",)


def _event_start(claim) -> Optional[datetime]:
    m = ((claim.get("area_check") or {}).get("matches") or [{}])[0]
    return _parse(m.get("start"))


async def run_checks(claim: Dict[str, Any], slow: bool = True, force: bool = False) -> Dict[str, Any]:
    """Every automatic check. slow=False skips the ones that read satellite images or call the AI."""
    tasks = []
    if slow:
        tasks.append(disaster_areas.safe_check_claim(claim, timeout=25, force=force))
        tasks.append(_guard(evidence.ensure_before_after(claim, force=force), 60))
        tasks.append(_guard(evidence.read_claim_documents(claim, force=force), 60))
        await asyncio.gather(*tasks)
        await _guard(_satellite(claim, force=force), 60)
    others = db.list_claims(limit=1000)
    claim["ownership"] = evidence.ownership_check(claim)
    claim["duplicates"] = evidence.duplicate_check(claim, others)
    claim["witness_checks"] = evidence.witness_check(claim, others)
    claim["patterns"] = patterns.claim_patterns(claim, others)
    claim["trust"] = compute(claim)
    return claim["trust"]


async def _guard(coro, timeout):
    try:
        return await asyncio.wait_for(coro, timeout=timeout)
    except Exception as e:
        log.warning("Check skipped: %s", e)
        return None


async def _satellite(claim: Dict[str, Any], force: bool = False):
    prev = claim.get("satellite") or {}
    if not force and prev.get("status") in ("changed", "no_change", "not_applicable"):
        return
    photo = next((p for p in _photos(claim) if evidence._has_gps(p)), None)
    if not photo:
        return
    at = _parse((photo.get("capture") or {}).get("captured_at") or photo.get("taken_at")) or datetime.now(timezone.utc)
    dt = (claim.get("fields") or {}).get("disaster_type") or claim.get("disaster_type")
    claim["satellite"] = await satellite_change.check_spot(photo["lat"], photo["lon"], at, _event_start(claim), dt)


def save_evidence(claim_id: str, worked: Dict[str, Any]):
    """Writes the evidence from `worked` into the freshest stored copy of the claim (so an officer's
    status change made while the checks ran is kept)."""
    fresh = db.get_claim(claim_id)
    if not fresh:
        return
    for k in EVIDENCE_KEYS:
        if k in worked:
            fresh[k] = worked[k]
    by_id = {p.get("id"): p for p in worked.get("photos", [])}
    for p in fresh.get("photos", []):
        w = by_id.get(p.get("id"))
        if not w:
            continue
        for k in PHOTO_KEYS:
            if k in w:
                p[k] = w[k]
        if (w.get("verification") or {}).get("before_after"):
            p.setdefault("verification", {})["before_after"] = w["verification"]["before_after"]
    wdocs = {d.get("id"): d for d in worked.get("documents", [])}
    for d in fresh.get("documents", []):
        if d.get("id") in wdocs and wdocs[d["id"]].get("extracted"):
            d["extracted"] = wdocs[d["id"]]["extracted"]
    fresh["trust"] = compute(fresh)
    db.save_claim(claim_id, fresh)


_running: Dict[str, asyncio.Task] = {}


def run_in_background(claim_id: str, force: bool = False):
    """Starts all checks for a claim without making the user wait (one run per claim at a time)."""
    t = _running.get(claim_id)
    if t and not t.done():
        return

    async def job():
        claim = db.get_claim(claim_id)
        if not claim:
            return
        try:
            await run_checks(claim, slow=True, force=force)
            save_evidence(claim_id, claim)
        except Exception as e:
            log.warning("Background checks failed for %s: %s", claim_id, e)

    _running[claim_id] = asyncio.create_task(job())
