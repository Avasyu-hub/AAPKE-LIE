"""Village pattern alerts: organised fraud shows up as patterns across claims, not in one claim.

  * amount_outlier     - relief asked is far above the other claims in the same village
  * helper_cluster     - one phone took the photos for many claims (a "helper" filing for others)
  * filing_burst       - many claims submitted within an hour by the same phone
  * odd_one_out        - this claim's photos are outside the live disaster area while most of the
                         village's claims are inside it (wrong place, or a photo from elsewhere)
  * witness_ring       - the same witness confirms many claims in the village

Each alert is a reason for the officer to look, never proof on its own.
"""
from __future__ import annotations

import re
import statistics
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple

from . import evidence

MIN_VILLAGE = 4          # claims needed in a village before comparing amounts
OUTLIER_X = 3.0          # times the village median
OUTLIER_MIN_RS = 50_000  # and at least this much
HELPER_CLAIMS = 3        # one phone took photos for this many claims or more
BURST_CLAIMS = 5         # submitted within BURST_MINUTES by one phone
BURST_MINUTES = 60
WITNESS_RING = 5


def _key(c: Dict[str, Any]) -> Tuple[str, str]:
    f = c.get("fields") or {}
    norm = lambda s: re.sub(r"[^a-z0-9]+", " ", str(s or "").lower()).strip()
    return norm(f.get("district")), norm(f.get("village"))


def _total(c) -> float:
    return float((c.get("relief") or {}).get("total") or 0)


def _devices(c) -> set:
    return {(p.get("capture") or {}).get("device") for p in c.get("photos", [])} - {None}


def _submitted(c):
    return evidence._parse(c.get("submitted_at"))


def claim_patterns(claim: Dict[str, Any], others: List[Dict[str, Any]]) -> Dict[str, Any]:
    pool = [o for o in others if o.get("status") != "Draft" and o.get("id") != claim.get("id")]
    village = [o for o in pool if _key(o) == _key(claim) and all(_key(claim))]
    alerts: List[Dict[str, Any]] = []

    amounts = [_total(o) for o in village if _total(o) > 0]
    mine = _total(claim)
    if len(amounts) + 1 >= MIN_VILLAGE and mine >= OUTLIER_MIN_RS:
        med = statistics.median(amounts)
        if med > 0 and mine > OUTLIER_X * med:
            alerts.append({"type": "amount_outlier", "detail": f"Relief asked (Rs. {int(mine):,}) is {mine / med:.1f}x the village median (Rs. {int(med):,})"})

    devs = _devices(claim)
    for d in devs:
        ids = sorted({o["id"] for o in pool if d in _devices(o)})
        if len(ids) + 1 >= HELPER_CLAIMS:
            alerts.append({"type": "helper_cluster", "detail": f"The same phone took photos for {len(ids) + 1} claims", "claims": ids[:10]})
        t = _submitted(claim)
        if t:
            near = [o for o in pool if d in _devices(o) and _submitted(o) and abs((_submitted(o) - t).total_seconds()) <= BURST_MINUTES * 60]
            if len(near) + 1 >= BURST_CLAIMS:
                alerts.append({"type": "filing_burst", "detail": f"{len(near) + 1} claims filed from one phone within {BURST_MINUTES} minutes"})

    status = (claim.get("area_check") or {}).get("status")
    peers = [(o.get("area_check") or {}).get("status") for o in village]
    inside = sum(1 for s in peers if s == "inside")
    if status == "outside" and inside >= 2 and inside >= len(peers) / 2:
        alerts.append({"type": "odd_one_out", "detail": f"Photos are outside the disaster area while {inside} of {len(peers)} other claims in this village are inside it"})

    for a in claim.get("attestations") or []:
        n = sum(1 for o in village for b in (o.get("attestations") or []) if b.get("phone_hash") == a.get("phone_hash"))
        if n + 1 >= WITNESS_RING:
            alerts.append({"type": "witness_ring", "detail": f"{a.get('name')} confirmed {n + 1} claims in this village"})
            break
    return {"alerts": alerts, "village_claims": len(village) + 1,
            "checked_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")}


def village_report(claims: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Officer overview: each village with its claims, amounts and the alerts found there."""
    claims = [c for c in claims if c.get("status") != "Draft"]
    groups: Dict[Tuple[str, str], List[Dict[str, Any]]] = defaultdict(list)
    for c in claims:
        groups[_key(c)].append(c)
    villages = []
    for (district, village), cs in groups.items():
        alerts = []
        for c in cs:
            for a in claim_patterns(c, claims)["alerts"]:
                alerts.append({**a, "claim_id": c["id"], "name": (c.get("fields") or {}).get("name")})
        amounts = [_total(c) for c in cs if _total(c) > 0]
        bands = defaultdict(int)
        for c in cs:
            bands[(c.get("trust") or {}).get("band") or "unchecked"] += 1
        names = [(c.get("fields") or {}) for c in cs]
        villages.append({
            "village": (names[0].get("village") or village or "—"), "district": names[0].get("district") or district or "—",
            "claims": len(cs), "median_relief": int(statistics.median(amounts)) if amounts else 0,
            "total_relief": int(sum(amounts)), "trust": dict(bands),
            "inside_area": sum(1 for c in cs if (c.get("area_check") or {}).get("status") == "inside"),
            "alerts": alerts,
        })
    villages.sort(key=lambda v: (-len(v["alerts"]), -v["claims"]))
    return {"villages": villages, "alerts": sum(len(v["alerts"]) for v in villages),
            "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")}
