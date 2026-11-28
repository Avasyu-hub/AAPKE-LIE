"""
Scheme catalogue: finds the government and NGO schemes a family may also get.
The list lives in rules/scheme_catalogue.json, so new schemes need no code change.
"""
import json
import logging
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


def match_schemes(
    fields: Dict[str, Any],
    language: str = "en",
    vault_docs: Optional[Iterable[str]] = None,
) -> List[Dict[str, Any]]:
    """Schemes that fit this claim, government first, then NGOs."""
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
    order = {"govt_central": 0, "govt_state": 1, "ngo": 2}
    found = [
        _localize(s, language, vault, is_hilly)
        for s in load_catalogue()
        if _fits(s.get("when", {}), facts)
    ]
    return sorted(found, key=lambda s: order.get(s["provider"], 3))


def catalogue(language: str = "en") -> List[Dict[str, Any]]:
    """Every scheme, for the /schemes list."""
    return [_localize(s, language, set(), False) for s in load_catalogue()]
