"""
Official Disaster Relief Claim PDF Generator for Aapke Liye
Built with ReportLab for production-grade Government Relief Forms.
"""
import io
import logging
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import (
    HRFlowable, Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
)

from . import config

log = logging.getLogger(__name__)
IST = timezone(timedelta(hours=5, minutes=30))


def generate_claim_pdf(claim: Dict[str, Any], photo_files: Optional[List[bytes]] = None) -> bytes:
    """
    Generates an official Government Relief Claim PDF.
    """
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=letter,
        leftMargin=36,
        rightMargin=36,
        topMargin=36,
        bottomMargin=36,
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "GovTitle",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=15,
        leading=18,
        alignment=1, # Center
        textColor=colors.HexColor("#1e3a8a"),
    )
    subtitle_style = ParagraphStyle(
        "GovSubtitle",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=10,
        leading=13,
        alignment=1,
        textColor=colors.HexColor("#475569"),
    )
    heading_style = ParagraphStyle(
        "SectionHeading",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=11,
        leading=15,
        textColor=colors.HexColor("#0f172a"),
        spaceBefore=10,
        spaceAfter=4,
    )
    cell_style = ParagraphStyle(
        "CellText",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9,
        leading=12,
    )
    cell_bold = ParagraphStyle(
        "CellBold",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=9,
        leading=12,
    )

    story = []

    # 1. Header Banner
    story.append(Paragraph("DISASTER RELIEF APPLICATION & DAMAGE INTIMATION", title_style))
    story.append(Paragraph("Under the Disaster Management Act, 2005 & SDRF Assistance Norms 2022-26", subtitle_style))
    story.append(Paragraph("Government of India / State Disaster Management Authority (SDMA)", subtitle_style))
    story.append(Spacer(1, 8))
    story.append(HRFlowable(width="100%", thickness=1.5, color=colors.HexColor("#1e3a8a"), spaceAfter=10))

    # 2. Meta Info Box
    claim_id = claim.get("id", "AL-2026-UNKNOWN")
    submitted_at = claim.get("submitted_at") or claim.get("created_at") or datetime.now().isoformat()
    try:
        dt = datetime.fromisoformat(submitted_at.replace("Z", "+00:00")).astimezone(IST)
        formatted_date = dt.strftime("%d-%m-%Y %I:%M %p IST")
    except Exception:
        formatted_date = str(submitted_at)

    fields = claim.get("fields", {})
    relief = claim.get("relief", {})
    status = claim.get("status", "Submitted")

    meta_data = [
        [
            Paragraph(f"<b>Claim Reference:</b> {claim_id}", cell_style),
            Paragraph(f"<b>Status:</b> <font color='#16a34a'><b>{status.upper()}</b></font>", cell_style),
        ],
        [
            Paragraph(f"<b>Filing Date:</b> {formatted_date}", cell_style),
            Paragraph(f"<b>Language:</b> {claim.get('language', 'en').upper()}", cell_style),
        ],
    ]
    meta_table = Table(meta_data, colWidths=[270, 270])
    meta_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f1f5f9")),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("PADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(meta_table)
    story.append(Spacer(1, 10))

    # 3. Claimant Details
    _sec = [0]

    def _n() -> str:  # section numbers follow what is actually in the PDF
        _sec[0] += 1
        return f"{_sec[0]}. "

    story.append(Paragraph(_n() + "APPLICANT IDENTIFICATION & INCIDENT LOCATION", heading_style))
    applicant_data = [
        [Paragraph("Applicant Name", cell_bold), Paragraph(str(fields.get("name") or "—"), cell_style),
         Paragraph("Mobile Contact", cell_bold), Paragraph(str(fields.get("phone") or "—"), cell_style)],
        [Paragraph("Village / Ward", cell_bold), Paragraph(str(fields.get("village") or "—"), cell_style),
         Paragraph("District", cell_bold), Paragraph(str(fields.get("district") or "—"), cell_style)],
        [Paragraph("State", cell_bold), Paragraph(str(fields.get("state") or "—"), cell_style),
         Paragraph("Disaster Type", cell_bold), Paragraph(str(fields.get("disaster_type") or claim.get("disaster_type") or "—").capitalize(), cell_style)],
        [Paragraph("Date of Calamity", cell_bold), Paragraph(str(fields.get("date_of_incident") or "—"), cell_style),
         Paragraph("Bank A/c Available", cell_bold), Paragraph("Yes" if fields.get("bank_account_available") else ("No (can be opened under PMJDY)" if fields.get("bank_account_available") is False else "Not stated"), cell_style)],
    ]
    app_table = Table(applicant_data, colWidths=[120, 150, 120, 150])
    app_table.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f8fafc")),
        ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#f8fafc")),
        ("PADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(app_table)
    story.append(Spacer(1, 10))

    # 4. Schedule of Damages & SDRF Entitlement
    story.append(Paragraph(_n() + "DAMAGE ASSESSMENT & SDRF NORMATIVE RELIEF ESTIMATE", heading_style))
    lines = relief.get("lines", [])
    damage_rows = [
        [
            Paragraph("Category", cell_bold),
            Paragraph("Damage Particulars", cell_bold),
            Paragraph("Qty / Extent", cell_bold),
            Paragraph("Norm Rate (Rs.)", cell_bold),
            Paragraph("Total Amount (Rs.)", cell_bold),
        ]
    ]

    for item in lines:
        damage_rows.append([
            Paragraph(item.get("category", "").title(), cell_style),
            Paragraph(item.get("item", "").replace("_", " ").title(), cell_style),
            Paragraph(str(item.get("quantity", 1)), cell_style),
            Paragraph(f"Rs. {float(item.get('rate', 0)):,.2f}", cell_style),
            Paragraph(f"Rs. {float(item.get('amount', 0)):,.2f}", cell_bold),
        ])

    if not lines:
        damage_rows.append([Paragraph("No verified damage line items recorded.", cell_style), "", "", "", ""])

    # Total row
    total_val = float(relief.get("total", 0.0))
    damage_rows.append([
        Paragraph("<b>TOTAL ESTIMATED RELIEF</b>", cell_bold),
        "", "", "",
        Paragraph(f"<b>Rs. {total_val:,.2f}</b>", cell_bold),
    ])

    dmg_table = Table(damage_rows, colWidths=[90, 180, 80, 90, 100])
    dmg_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2e8f0")),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#fef08a")),
        ("SPAN", (0, -1), (3, -1)),
        ("PADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(dmg_table)
    story.append(Spacer(1, 10))

    # 5. Lost Documents and Section 12 Statutory Substitution
    lost_docs = fields.get("documents_lost", [])
    if lost_docs:
        story.append(Paragraph(_n() + "STATUTORY PROOF SUBSTITUTION (SECTION 12 DM ACT 2005)", heading_style))
        doc_note = f"The claimant has reported loss/destruction of: <b>{', '.join(lost_docs)}</b>. Under Section 12 norms, the following substitute proofs are admissible in lieu of destroyed physical papers:"
        story.append(Paragraph(doc_note, cell_style))
        for p in claim.get("proof_suggestions", []):
            d_name = p.get("document", "").replace("_", " ").title()
            alts = "; ".join(p.get("suggestions", p.get("alternatives", []))[:2])
            story.append(Paragraph(f"• <b>{d_name}:</b> {alts}", cell_style))
        story.append(Spacer(1, 10))

    # Other schemes the family may apply for (separate applications)
    other_schemes = (claim.get("relief") or {}).get("may_also_qualify") or []
    if other_schemes:
        story.append(Paragraph(_n() + "OTHER SCHEMES THE FAMILY MAY APPLY FOR (SEPARATE APPLICATIONS)", heading_style))
        for s in other_schemes:
            amt = s.get("estimated_amount")
            amt_txt = f" - about Rs. {int(amt):,}" if amt else ""
            where = " | ".join(x for x in [s.get("url", ""), s.get("helpline", "")] if x)
            docs = ", ".join(d.replace("_", " ") for d in s.get("documents", []))
            line = f"• <b>{s.get('name') or s.get('scheme_code')}</b> ({s.get('run_by', '')}){amt_txt}"
            if docs:
                line += f"<br/>&nbsp;&nbsp;Papers: {docs}"
            if where:
                line += f"<br/>&nbsp;&nbsp;Apply / ask: {where}"
            story.append(Paragraph(line, cell_style))
        story.append(Spacer(1, 10))

    # 6. Attached photos: every photo as a picture, with where/when it was taken, the automatic
    # checks, its fingerprint and a QR code that opens the full-size original.
    photos = claim.get("photos", [])
    if photos:
        story.append(Paragraph(_n() + "FIELD SURVEY PHOTOGRAPHIC EVIDENCE (GEO-TAGGED)", heading_style))
        story.append(Paragraph(
            f"{len(photos)} photo(s), taken in the Aapke Liye camera. Scan a QR code to open the full-size original; "
            "its SHA-256 fingerprint must match the one printed here.", cell_style))
        story.append(Spacer(1, 6))
        for i, p in enumerate(photos, 1):
            story.append(_photo_block(i, p, photo_files[i - 1] if photo_files and i - 1 < len(photo_files) else None,
                                      cell_style))
            story.append(Spacer(1, 8))
        story.append(Spacer(1, 4))

    # 7. Declaration & Signatures
    story.append(Paragraph(_n() + "STATUTORY DECLARATION & VERIFICATION STAMP", heading_style))
    decl_text = """I hereby solemnly state and affirm that the particulars furnished above regarding the loss and damage sustained by my household during the natural calamity are true, accurate and complete to the best of my knowledge and belief. I have not submitted any duplicate claim for this damage."""
    story.append(Paragraph(decl_text, cell_style))
    story.append(Spacer(1, 15))

    sign_data = [
        [
            Paragraph("<b>Applicant Signature / Thumb Impression:</b><br/><br/>___________________________________", cell_style),
            Paragraph(_stamp(claim), cell_style),
        ]
    ]
    sign_table = Table(sign_data, colWidths=[270, 270])
    sign_table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("PADDING", (0, 0), (-1, -1), 8),
    ]))
    story.append(sign_table)

    doc.build(story)
    return buf.getvalue()


# ---------------------------------------------------------------------------------- photos
MAX_PHOTO_BYTES = 15 * 1024 * 1024


def _photo_url(p: Dict[str, Any]) -> str:
    url = str(p.get("url") or "")
    if url.startswith("/"):
        url = f"{config.PUBLIC_BASE_URL}{url}" if config.PUBLIC_BASE_URL else ""
    return url if url.startswith(("http://", "https://")) else ""


def photo_bytes(p: Dict[str, Any]) -> Optional[bytes]:
    """The photo file: from this server's disk, else downloaded from its storage link."""
    path = p.get("path")
    try:
        if path and Path(path).exists():
            return Path(path).read_bytes()
    except Exception:
        pass
    url = _photo_url(p)
    if url:
        try:
            import urllib.request
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "aapke-liye-pdf"}), timeout=15) as r:
                data = r.read(MAX_PHOTO_BYTES + 1)
            return data if len(data) <= MAX_PHOTO_BYTES else None
        except Exception as e:
            log.warning("Could not load photo %s for the PDF: %s", p.get("id"), e)
    return None


def _thumb(data: bytes, max_w: float, max_h: float) -> Optional[Image]:
    """Small JPEG copy for the PDF (keeps the file light), turned the right way up."""
    try:
        from PIL import Image as PILImage, ImageOps
        im = ImageOps.exif_transpose(PILImage.open(io.BytesIO(data))).convert("RGB")
        im.thumbnail((900, 900))
        out = io.BytesIO()
        im.save(out, "JPEG", quality=72)
        w, h = im.size
        scale = min(max_w / w, max_h / h)
        out.seek(0)
        return Image(out, width=w * scale, height=h * scale)
    except Exception as e:
        log.warning("Photo could not be drawn in the PDF: %s", e)
        return None


def _qr(url: str, size: float = 74):
    from reportlab.graphics.barcode import qr
    from reportlab.graphics.shapes import Drawing
    w = qr.QrCodeWidget(url)
    x1, y1, x2, y2 = w.getBounds()
    d = Drawing(size, size, transform=[size / (x2 - x1), 0, 0, size / (y2 - y1), 0, 0])
    d.add(w)
    return d


def _fmt_time(iso: Optional[str]) -> str:
    if not iso:
        return "not recorded"
    try:
        t = datetime.fromisoformat(str(iso).replace("Z", "+00:00")).astimezone(timezone(timedelta(hours=5, minutes=30)))
        return t.strftime("%d %b %Y, %I:%M %p IST")
    except Exception:
        return str(iso)[:19]


def _photo_block(i: int, p: Dict[str, Any], data: Optional[bytes], cell_style) -> Any:
    ver = p.get("verification") or {}
    if data is None:
        data = photo_bytes(p)
    pic = _thumb(data, 2.35 * 72, 2.35 * 72) if data else None
    small = ParagraphStyle("PhotoSmall", parent=cell_style, fontSize=8.2, leading=10.4)

    lines = [f"<b>Photo #{i}</b>"]
    lines.append(f"<b>Taken:</b> {_fmt_time(p.get('taken_at'))}"
                 + (f" (time from {ver.get('time_source')})" if ver.get("time_source") else ""))
    if p.get("lat") is not None and p.get("lon") is not None:
        acc = f" ± {round(float(p['accuracy_m']))} m" if p.get("accuracy_m") else ""
        lines.append(f"<b>GPS:</b> {float(p['lat']):.5f}, {float(p['lon']):.5f}{acc}")
    else:
        lines.append("<b>GPS:</b> not recorded")
    checks = []
    if ver.get("captured_in_app"):
        checks.append("taken in the app camera")
    if ver.get("gps_ok") is False:
        checks.append("GPS doubtful")
    if ver.get("timestamp_ok") is False:
        checks.append("time doubtful")
    if checks:
        lines.append("<b>Camera proof:</b> " + ", ".join(checks))
    area = p.get("area_check") or {}
    if area.get("status"):
        lines.append(f"<b>Disaster area:</b> {str(area['status']).replace('_', ' ')}")
    if ver.get("status") == "complete" and ver.get("damage_level"):
        lines.append(f"<b>Damage (AI):</b> {str(ver['damage_level']).title()} ({round(float(ver.get('damage_score') or 0) * 100)}%)")
        auth = (ver.get("authenticity") or {}).get("verdict")
        if auth and auth != "unknown":
            lines.append(f"<b>Photo genuine (AI):</b> {auth}")
    else:
        lines.append("<b>Damage:</b> to be assessed by the officer")
    ba = ver.get("before_after") or {}
    if ba.get("status") == "complete":
        lines.append(f"<b>Before vs after:</b> damage {ba.get('damage_score', '?')}/100"
                     + ("; same spot" if ba.get("same_spot") else ""))
    if ver.get("duplicate") or p.get("duplicate_of_claim_id"):
        lines.append(f"<font color='#b91c1c'><b>Same photo in claim {p.get('duplicate_of_claim_id') or '?'}</b></font>")
    if p.get("sha256"):
        lines.append(f"<b>SHA-256:</b> <font name='Courier' size='7'>{p['sha256'][:32]}<br/>{p['sha256'][32:]}</font>")
    info = Paragraph("<br/>".join(lines), small)

    url = _photo_url(p)
    qr_cell: Any = Paragraph("<i>Original link not available on this copy</i>", small)
    if url:
        try:
            qr_cell = Table([[_qr(url)], [Paragraph("Scan to open the original", small)]],
                            style=TableStyle([("ALIGN", (0, 0), (-1, -1), "CENTER"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
        except Exception as e:
            log.warning("QR code failed: %s", e)
    left: Any = pic or Paragraph("<i>Photo could not be loaded into this PDF. Open it with the QR code.</i>", small)
    t = Table([[left, info, qr_cell]], colWidths=[2.45 * 72, 3.1 * 72, 1.45 * 72])
    t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#cbd5e1")),
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
        ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    return KeepTogether([t])


def _stamp(claim: Dict[str, Any]) -> str:
    """What Aapke Liye actually checked, in plain words (no claims it did not make)."""
    photos = claim.get("photos") or []
    in_app = sum(1 for p in photos if (p.get("verification") or {}).get("captured_in_app"))
    lines = ["<b>Aapke Liye automatic checks (advice for the officer):</b>"]
    if photos:
        lines.append(f"- {in_app} of {len(photos)} photo(s) taken in the app camera with signed GPS and time")
    area = claim.get("area_check") or {}
    if area.get("status"):
        lines.append(f"- Location vs live disaster areas: {str(area['status']).replace('_', ' ')}")
    tr = claim.get("trust") or {}
    if tr.get("score") is not None:
        lines.append(f"- Trust score {tr['score']}/100 ({tr.get('band', '')}); reasons in the officer dashboard")
    if any((d.get("source") == "digilocker") for d in claim.get("documents") or []):
        lines.append("- Documents fetched from DigiLocker")
    lines.append("- Every officer action is kept in a tamper-proof log")
    lines.append("<i>Final decision: the verifying officer.</i>")
    return "<br/>".join(lines)
