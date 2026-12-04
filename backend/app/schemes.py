"""
Scheme catalogue: finds the government and NGO schemes a family may also get.
The list lives in rules/scheme_catalogue.json, so new schemes need no code change.
"""
import json
import logging
import re
from functools import lru_cache
from typing import Any, Dict, Iterable, List, Optional

from . import config

log = logging.getLogger(__name__)

CATALOGUE_PATH = config.RULES_DIR / "scheme_catalogue.json"


@lru_cache(maxsize=1)
def load_catalogue() -> List[Dict[str, Any]]:
    try:
        return json.loads(CATALOGUE_PATH.read_text(encoding="utf-8")).get("schemes", [])
    except Exception as e:  # a broken file must not break claims
        log.error("Could not read scheme catalogue: %s", e)
        return []


def _norm(values: Iterable[Any]) -> set:
    return {str(v).strip().lower() for v in values if v not in (None, "")}


def _fits(when: Dict[str, Any], facts: Dict[str, set]) -> bool:
    """Every condition listed in `when` must match; one shared value per list is enough."""
    if not when:
        return False
    for key, wanted in when.items():
        if not (_norm(wanted) & facts.get(key, set())):
            return False
    return True


def _localize(scheme: Dict[str, Any], language: str, vault_docs: set, is_hilly: bool) -> Dict[str, Any]:
    benefit = scheme.get("benefit", {})
    amount = scheme.get("estimated_amount")
    if is_hilly and scheme.get("estimated_amount_hilly"):
        amount = scheme["estimated_amount_hilly"]
    docs = scheme.get("documents", [])
    return {
        "scheme_code": scheme["code"],
        "name": scheme["name"],
        "scheme_name": scheme["name"],
        "provider": scheme.get("provider", "govt_central"),
        "run_by": scheme.get("run_by", ""),
        "description": benefit.get(language) or benefit.get("en", ""),
        "estimated_amount": amount,
        "documents": docs,
        "documents_ready": [d for d in docs if d in vault_docs],
        "url": scheme.get("url", ""),
        "helpline": scheme.get("helpline", ""),
    }


def _place(v: Any) -> str:
    """'Paschim Medinipur District' -> 'paschim medinipur' (for comparing district/state names)."""
    t = re.sub(r"[^a-z ]", " ", str(v or "").lower())
    t = re.sub(r"\b(district|dist|zilla|zila|jilla|state|ut)\b", " ", t)
    return " ".join(t.split())


def _live_match(s: Dict[str, Any], facts: Dict[str, set], state: str, district: str) -> Optional[str]:
    """How an approved discovered/posted scheme fits: 'district' | 'state' | 'national' | 'nearby' | None."""
    # unknown facts (not said yet) do not rule a scheme out; known facts that differ do
    if s.get("disaster_types") and facts["disaster_types"] and not (set(s["disaster_types"]) & facts["disaster_types"]):
        return None
    if s.get("loss_categories") and facts["loss_categories"] and not (set(s["loss_categories"]) & facts["loss_categories"]):
        return None
    if s.get("loss_items") and facts["loss_items"] and not (set(s["loss_items"]) & facts["loss_items"]):
        return None
    if s.get("vulnerability") and not (set(s["vulnerability"]) & facts["vulnerability"]):
        return None
    states = {_place(x) for x in s.get("states") or []}
    districts = {_place(x) for x in s.get("districts") or []}
    if not states and not districts:
        return "national"
    if states and state not in states:
        return None
    if not districts:
        return "state"
    # district-limited scheme: the family's own district, or another district of their state
    return "district" if district and district in districts else "nearby"


def _localize_live(s: Dict[str, Any], language: str, vault_docs: set, area: str) -> Dict[str, Any]:
    summary = s.get("summary") or {}
    docs = s.get("documents") or []
    src = (s.get("sources") or [{}])[0]
    return {
        "scheme_code": s["code"],
        "name": s.get("name", ""),
        "scheme_name": s.get("name", ""),
        "provider": s.get("provider", "govt_state"),
        "run_by": s.get("run_by") or "",
        "description": summary.get(language) or summary.get("en") or s.get("who_qualifies") or "",
        "estimated_amount": s.get("amount_max") or s.get("amount_min"),
        "amount_text": s.get("amount_text"),
        "documents": docs,
        "documents_ready": [d for d in docs if d in vault_docs],
        "url": s.get("apply_url") or src.get("url", ""),
        "helpline": s.get("helpline") or "",
        "source_url": src.get("url", ""),
        "last_checked": s.get("last_checked"),
        "deadline": s.get("deadline"),
        "how_to_apply": s.get("how_to_apply"),
        "badge": s.get("badge", "checked"),
        "area_match": area,
        "districts": s.get("districts") or [],
    }


def match_schemes(
    fields: Dict[str, Any],
    language: str = "en",
    vault_docs: Optional[Iterable[str]] = None,
) -> List[Dict[str, Any]]:
    """Schemes that fit this claim: own district first, then state, then all-India; government
    before insurers and NGOs. Hand-made catalogue + schemes found or posted and approved by a person."""
    losses = fields.get("losses") or []
    facts = {
        "loss_categories": _norm(l.get("category") for l in losses),
        "loss_items": _norm(l.get("item") for l in losses),
        "states": _norm([fields.get("state")]),
        "vulnerability": _norm(fields.get("vulnerability") or []),
        "disaster_types": _norm([fields.get("disaster_type")]),
    }
    vault = set(vault_docs or [])
    is_hilly = bool(fields.get("is_hilly"))
    order = {"govt_district": 0, "govt_state": 1, "govt_central": 2, "insurer": 3, "ngo": 4, "csr": 5}
    area_rank = {"district": 0, "state": 1, "national": 2, "nearby": 3}
    found = []
    for s in load_catalogue():
        if _fits(s.get("when", {}), facts):
            item = _localize(s, language, vault, is_hilly)
            item.update(badge="catalogue", area_match="state" if s.get("when", {}).get("states") else "national")
            found.append(item)
    state, district = _place(fields.get("state")), _place(fields.get("district"))
    try:
        from . import scheme_discovery
        for s in scheme_discovery.live_schemes():
            area = _live_match(s, facts, state, district)
            if area:
                found.append(_localize_live(s, language, vault, area))
    except Exception as e:  # discovered schemes must never break a claim
        log.error("Could not add discovered schemes: %s", e)
    return sorted(found, key=lambda s: (area_rank.get(s.get("area_match"), 2), order.get(s["provider"], 6)))


def catalogue(language: str = "en") -> List[Dict[str, Any]]:
    """Every scheme, for the /schemes list: hand-made catalogue + approved discovered/posted ones."""
    out = [{**_localize(s, language, set(), False), "badge": "catalogue"} for s in load_catalogue()]
    try:
        from . import scheme_discovery
        out += [_localize_live(s, language, set(), "national" if not s.get("states") else "state")
                for s in scheme_discovery.live_schemes()]
    except Exception as e:
        log.error("Could not add discovered schemes: %s", e)
    return out
