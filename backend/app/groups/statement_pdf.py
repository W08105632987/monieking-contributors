"""The member's statement as a properly laid out PDF (MonieKing Groups).

Built from the same data as the on-screen statement and the CSV. Pure function: data in, PDF bytes out, no database.
Amounts print as "NGN" because the built-in PDF fonts have no naira sign. Everything that came from a person (names, notes)
is escaped, so a name with "&" or "<" can never break the page.
"""
from __future__ import annotations

import io
from datetime import datetime, timezone
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import BaseDocTemplate, Frame, PageTemplate, Paragraph, Spacer, Table, TableStyle

GREEN, DEEP, GOLD, SOFT = colors.HexColor("#14532d"), colors.HexColor("#052e16"), colors.HexColor("#f59e0b"), colors.HexColor("#f0fdf4")
RED, GREY = colors.HexColor("#b91c1c"), colors.HexColor("#6b7280")
MAX_ROWS = 2000


def _ngn(kobo: int) -> str:
    return f"NGN {int(kobo) / 100:,.2f}"


def _day(iso: str | None) -> str:
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).strftime("%d %b %Y")
    except Exception:
        return ""


def _words(s: str | None) -> str:
    return escape((s or "").replace("_", " ").strip().capitalize())


def build_statement_pdf(st: dict, is_test: bool = False) -> bytes:
    buf = io.BytesIO()
    made = datetime.now(timezone.utc).strftime("%d %b %Y, %H:%M UTC")
    group, member = escape(str(st.get("group", ""))), escape(str(st.get("member", "")))

    def page(canvas, doc):
        w, h = A4
        canvas.saveState()
        canvas.setFillColor(DEEP); canvas.rect(0, h - 26 * mm, w, 26 * mm, stroke=0, fill=1)
        canvas.setFillColor(GOLD); canvas.rect(0, h - 27.2 * mm, w, 1.2 * mm, stroke=0, fill=1)
        canvas.setFillColor(colors.white); canvas.setFont("Helvetica-Bold", 17); canvas.drawString(18 * mm, h - 15 * mm, "MonieKing Groups")
        canvas.setFont("Helvetica", 10); canvas.setFillColor(colors.HexColor("#bbf7d0")); canvas.drawString(18 * mm, h - 21 * mm, "Member statement")
        canvas.setFillColor(GOLD); canvas.setFont("Helvetica-Bold", 10); canvas.drawRightString(w - 18 * mm, h - 15 * mm, str(st.get("group_no", "")))
        canvas.setFillColor(GREY); canvas.setFont("Helvetica", 8)
        canvas.drawString(18 * mm, 10 * mm, f"Generated {made}. This statement lists your own entries in the group record.")
        canvas.drawRightString(w - 18 * mm, 10 * mm, f"Page {doc.page}")
        if is_test:
            canvas.setFillColor(GOLD); canvas.roundRect(w - 18 * mm - 29 * mm, h - 23 * mm, 29 * mm, 6 * mm, 3 * mm, stroke=0, fill=1)
            canvas.setFillColor(DEEP); canvas.setFont("Helvetica-Bold", 7.5); canvas.drawCentredString(w - 18 * mm - 14.5 * mm, h - 21.2 * mm, "TEST MONEY")
        canvas.restoreState()

    doc = BaseDocTemplate(buf, pagesize=A4, title=f"Statement {st.get('group_no', '')}", author="MonieKing Groups", leftMargin=18 * mm, rightMargin=18 * mm, topMargin=34 * mm, bottomMargin=18 * mm)
    doc.addPageTemplates([PageTemplate(id="p", frames=[Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="f", leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)], onPage=page)])
    base = getSampleStyleSheet()
    small = ParagraphStyle("small", parent=base["Normal"], fontSize=8.5, leading=11, textColor=GREY)
    cell = ParagraphStyle("cell", parent=base["Normal"], fontSize=8.5, leading=10.5)
    name_style = ParagraphStyle("name", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=15, leading=18, textColor=DEEP)

    el = [Paragraph(member, name_style), Paragraph(f"Member of {group}", small), Spacer(1, 8)]
    lab = ParagraphStyle("lab", parent=cell, fontSize=8, leading=10, textColor=GREY)
    big = lambda colour: ParagraphStyle("big", parent=cell, fontName="Helvetica-Bold", fontSize=15, leading=19, textColor=colour)
    owing = int(st.get("outstanding_kobo", 0) or 0)
    box = Table([[[Paragraph("I HAVE PAID IN", lab), Paragraph(_ngn(st.get("total_contributed_kobo", 0)), big(GREEN))],
                  [Paragraph("I STILL OWE", lab), Paragraph(_ngn(owing), big(RED if owing else GREEN))]]],
                colWidths=[doc.width / 2, doc.width / 2])
    box.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), SOFT), ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#bbf7d0")), ("LINEAFTER", (0, 0), (0, 0), 0.6, colors.HexColor("#bbf7d0")),
                             ("LEFTPADDING", (0, 0), (-1, -1), 12), ("TOPPADDING", (0, 0), (-1, -1), 9), ("BOTTOMPADDING", (0, 0), (-1, -1), 9)]))
    el += [box, Spacer(1, 14), Paragraph("<b>Entries</b>", ParagraphStyle("h", parent=base["Normal"], fontSize=11, textColor=DEEP)), Spacer(1, 5)]

    entries = list(st.get("entries") or [])[:MAX_ROWS]
    if not entries:
        el.append(Paragraph("There are no entries yet. Payments you make into the group will appear here.", small))
    else:
        data = [["Date", "What", "Amount", "Balance"]]
        for e in entries:
            amt = int(e.get("amount_kobo") or 0)
            ref = f"<br/><font size=7 color='#9ca3af'>{escape(str(e.get('reference') or ''))}</font>" if e.get("reference") else ""
            data.append([_day(e.get("at")), Paragraph(_words(e.get("type")) + ref, cell),
                         Paragraph(f"<font color='{'#b91c1c' if amt < 0 else '#15803d'}'><b>{'-' if amt < 0 else '+'}{_ngn(abs(amt))}</b></font>", ParagraphStyle("r", parent=cell, alignment=2)),
                         Paragraph(_ngn(e.get("balance_after_kobo") or 0), ParagraphStyle("r2", parent=cell, alignment=2))])
        t = Table(data, colWidths=[24 * mm, doc.width - 24 * mm - 36 * mm - 36 * mm, 36 * mm, 36 * mm], repeatRows=1)
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), GREEN), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                               ("ALIGN", (2, 0), (-1, 0), "RIGHT"), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, SOFT]),
                               ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#d1fae5")), ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
        el.append(t)
        if len(st.get("entries") or []) > MAX_ROWS:
            el.append(Paragraph(f"Showing the latest {MAX_ROWS} entries.", small))
    doc.build(el)
    return buf.getvalue()
