"""
Legal Document Drafting & Escalation Framework for Aapke Liye
Generates RTI Applications, Reissue Requests, Grievance Petitions & Insurance Intimations.
"""
import logging
import re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import config

log = logging.getLogger(__name__)

TITLES = {
    "aadhaar_reissue": "Request for reprint of lost Aadhaar card",
    "ration_card_reissue": "Application for duplicate ration card",
    "land_record_reissue": "Application for certified copy of land records",
    "insurance_home": "Home insurance claim intimation",
    "insurance_vehicle": "Motor insurance claim intimation",
    "insurance_crop": "Crop loss intimation (PMFBY / crop insurance)",
    "followup_letter": "Follow-up on pending relief claim",
    "grievance": "Grievance petition: delay in disaster relief disbursement",
    "rti_application": "Application under Section 6(1) of the Right to Information Act, 2005",
}

# What to write in a blank the app could not fill (shown in the letter, so in plain words)
BLANK_LABELS = {
    "name": "your full name", "phone": "your mobile number", "address": "your full address",
    "village": "village", "district": "district", "state": "state", "incident_date": "date of the disaster",
    "incident_narrative": "describe in your own words what happened and what was lost",
    "aadhaar_last4": "last 4 digits of Aadhaar", "bank_last4": "last 4 digits of bank account",
    "bank_account": "bank account number and IFSC", "ration_card_no": "ration card number",
    "ration_card_category": "ration card type (AAY / PHH / other)", "fps_name": "name of your ration shop",
    "survey_no": "plot / dag / khatian number", "land_area": "land area", "season": "crop season",
    "policy_no": "insurance policy number", "insurer_name": "insurance company name",
    "vehicle_reg_no": "vehicle number", "vehicle_location": "where the vehicle was",
    "office_name": "name of the office", "office_address": "address of the office",
    "family_members": "names and ages of family members", "total_loss": "estimated loss in rupees",
    "followup_date": "date of your earlier letter", "rti_fee_details": "how you paid the Rs 10 RTI fee",
    "claim_id": "claim number",
}

PLACEHOLDER = re.compile(r"\{\{\s*(\w+)\s*\}\}")


def draft_legal_document(doc_type: str, claim: Dict[str, Any], extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    template_file = config.TEMPLATES_DIR / f"{doc_type}.en.txt"
    if not template_file.exists():
        template_text = f"TO THE COMPETENT RELIEF OFFICER\nRef: Claim {claim.get('id', '')}\nApplicant: {claim.get('fields', {}).get('name', '')}\nLoss suffered in disaster. Please process relief promptly.\nDate: {date.today().strftime('%d-%m-%Y')}"
    else:
        template_text = template_file.read_text(encoding="utf-8")

    fields = claim.get("fields", {})
    relief = claim.get("relief", {})
    extra_data = extra or {}

    total_relief = relief.get("total", 0)
    losses = fields.get("losses", [])
    losses_text = "\n".join([f"  - {l.get('category')}: {l.get('item', '').replace('_', ' ')} (Qty: {l.get('quantity', 1)})" for l in losses]) or "Property loss"

    place = ", ".join(str(x) for x in (fields.get("village"), fields.get("district"), fields.get("state")) if x)
    disaster_word = (fields.get("disaster_type") or claim.get("disaster_type") or "disaster")
    told = (fields.get("incident_description") or "").strip()
    if told:
        narrative = told
    elif fields.get("date_of_incident") or place:
        narrative = (f"On {fields.get('date_of_incident') or 'the date of the calamity'}, a {disaster_word} struck "
                     f"{place or 'our area'}. Our household suffered the following losses:\n{losses_text}")
    else:
        narrative = ""
    members = fields.get("family_size") or fields.get("household_size")

    replacements = {
        "address": place,
        "incident_narrative": narrative,
        "application_date": date.today().strftime("%d-%m-%Y"),
        "family_members": str(members) if members else "",
        "name": fields.get("name") or "[TO FILL: Name]",
        "phone": fields.get("phone") or "[TO FILL: Phone]",
        "village": fields.get("village") or "[TO FILL: Village]",
        "district": fields.get("district") or "[TO FILL: District]",
        "state": fields.get("state") or "[TO FILL: State]",
        "disaster": (fields.get("disaster_type") or claim.get("disaster_type") or "disaster").title(),
        "incident_date": fields.get("date_of_incident") or "[TO FILL: Date of Incident]",
        "today": date.today().strftime("%d-%m-%Y"),
        "losses_table": losses_text,
        "total_loss": f"₹{total_relief:,.2f}" if total_relief > 0 else "[TO FILL: Estimated Loss]",
        "documents_lost": ", ".join(fields.get("documents_lost", [])) or "Identity and land records",
        "claim_id": claim.get("id") or "[TO FILL: Claim ID]",
        "days_pending": str(extra_data.get("days_pending", 30)),
    }
    replacements.update(extra_data)

    missing: list = []

    def _replace(match):
        key = match.group(1)
        val = replacements.get(key)
        if val and not str(val).startswith("[TO FILL"):
            return str(val)
        # Not known: leave a clear blank the family can fill by hand, in plain words (not a code name)
        missing.append(key)
        return f"________________ ({BLANK_LABELS.get(key, key.replace('_', ' '))})"

    rendered = PLACEHOLDER.sub(_replace, template_text)

    return {
        "doc_type": doc_type,
        "title": TITLES.get(doc_type, doc_type.replace("_", " ").title()),
        "text": rendered,
        "missing_fields": list(set(missing)),
    }


# One set of day limits, used by the app and the server (the app reads them from here).
ESCALATION_DAYS = {"reraise": 14, "followup_letter": 14, "grievance": 30, "rti_application": 45}
REREAISE_GAP_DAYS = 14  # after one re-raise, the next one is possible 14 days later
OPEN_STATUSES = {"Submitted", "Under Review", "Verified", "Approved", "Rejected"}  # Rejected: ask why


def _days_since(iso: Optional[str]) -> Optional[int]:
    if not iso:
        return None
    try:
        when = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        return max(0, (datetime.now(timezone.utc) - when).days)
    except Exception:
        return None


def get_escalation_status(claim: Dict[str, Any]) -> Dict[str, Any]:
    """Where a submitted claim stands on waiting time: which letter fits now, and whether the family
    can ask the officer why it is stuck ("re-raise")."""
    days_pending = _days_since(claim.get("submitted_at"))
    days = days_pending or 0
    status = claim.get("status", "Draft")
    reraises = claim.get("reraises") or []
    last = reraises[-1] if reraises else None
    open_reraise = bool(last and not last.get("reply"))

    if status not in OPEN_STATUSES or days_pending is None:
        next_step, reason = None, "No follow-up needed for this claim now."
    elif days < ESCALATION_DAYS["followup_letter"]:
        next_step, reason = None, "Claim is within the normal verification time."
    elif status == "Approved":
        next_step, reason = "followup_letter", "Approved but the money has not been paid yet."
    elif days < ESCALATION_DAYS["grievance"]:
        next_step, reason = "followup_letter", "Claim is under field verification for more than 14 days."
    elif days < ESCALATION_DAYS["rti_application"]:
        next_step, reason = "grievance", "Verification delayed beyond the standard 30-day citizen charter."
    else:
        next_step, reason = "rti_application", "Disbursement overdue. Citizen entitled to seek survey report and sanction order via RTI."

    # re-raise: 14 days after submitting, then 14 days after the last re-raise, one open at a time
    wait = 0
    if status in OPEN_STATUSES and days_pending is not None:
        wait = max(0, ESCALATION_DAYS["reraise"] - days)
        if last:
            wait = max(wait, REREAISE_GAP_DAYS - (_days_since(last.get("at")) or 0))
    can_reraise = status in OPEN_STATUSES and days_pending is not None and wait == 0 and not open_reraise

    return {
        "days_pending": max(1, days) if days_pending is not None else 0,
        "next_step": next_step,
        "reason": reason,
        "steps_done": claim.get("escalation_steps_done", []),
        "limits": ESCALATION_DAYS,
        "can_reraise": can_reraise,
        "reraise_in_days": None if can_reraise or open_reraise or status not in OPEN_STATUSES else wait,
        "open_reraise": open_reraise,
        "reraises": [{k: r.get(k) for k in ("id", "at", "days_pending", "message", "reply")} for r in reraises],
    }
