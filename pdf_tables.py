"""Turns any table (headings + rows) into a tidy PDF with the school name, a title and page numbers."""
import io
import datetime
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

NAVY = colors.HexColor("#0f2a4f")


class _Numbered(rl_canvas.Canvas):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self._saved = []

    def showPage(self):
        self._saved.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._saved)
        for st in self._saved:
            self.__dict__.update(st)
            self.setFont("Helvetica", 8)
            self.setFillColor(colors.grey)
            self.drawRightString(self._pagesize[0] - 12 * mm, 8 * mm, f"Page {self._pageNumber} of {total}")
            self.drawString(12 * mm, 8 * mm, "Printed " + datetime.date.today().strftime("%d %b %Y"))
            super().showPage()
        super().save()


def build_table_pdf(school, title, heads, rows, totals=None, note="", wide=None):
    heads = [str(h) for h in heads]
    wide = len(heads) > 6 if wide is None else wide
    size = landscape(A4) if wide else A4
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=size, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm,
                            bottomMargin=16 * mm, title=title)
    avail = size[0] - 24 * mm
    fs = 8.5 if len(heads) <= 8 else 7.5
    cell = ParagraphStyle("c", fontName="Helvetica", fontSize=fs, leading=fs + 2.5)
    hcell = ParagraphStyle("h", fontName="Helvetica-Bold", fontSize=fs - 0.5, leading=fs + 2, textColor=colors.white)
    P = lambda t, st=cell: Paragraph(escape("" if t is None else str(t)), st)
    data = [[P(h.upper(), hcell) for h in heads]] + [[P(c) for c in r] for r in rows]
    if totals:
        bold = ParagraphStyle("b", parent=cell, fontName="Helvetica-Bold")
        data.append([P(c, bold) for c in totals])
    # column widths follow the longest text in each column, within limits
    lens = []
    for i, h in enumerate(heads):
        longest = max([len(str(h))] + [min(len(str(r[i])), 40) for r in rows if i < len(r)] or [len(h)])
        lens.append(max(longest, 4))
    tot = sum(lens)
    widths = [avail * l / tot for l in lens]
    t = Table(data, colWidths=widths, repeatRows=1)
    style = [("BACKGROUND", (0, 0), (-1, 0), NAVY), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
             ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f2f5fa")]),
             ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#d5dce8")),
             ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]
    if totals:
        style += [("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#e3eaf6")), ("LINEABOVE", (0, -1), (-1, -1), 0.8, NAVY)]
    t.setStyle(TableStyle(style))
    head = [Paragraph(escape(school), ParagraphStyle("s", fontName="Helvetica-Bold", fontSize=15, textColor=NAVY, leading=18)),
            Paragraph(escape(title), ParagraphStyle("t", fontName="Helvetica-Bold", fontSize=11.5, leading=15, spaceBefore=2))]
    if note:
        head.append(Paragraph(escape(note), ParagraphStyle("n", fontName="Helvetica", fontSize=9, textColor=colors.grey, leading=12)))
    doc.build(head + [Spacer(1, 4 * mm), t], canvasmaker=_Numbered)
    return buf.getvalue()
