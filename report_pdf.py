"""Builds the 'ACADEMIC REPORT' PDF, one page per pupil, in the school's layout."""
import io
import os
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import (Image, PageBreak, Paragraph, SimpleDocTemplate,
                                Spacer, Table, TableStyle)
from grading import ordinal, pretty_date

W = 180 * mm  # usable width
P = lambda txt, size=10, bold=False, align=0, lead=None: Paragraph(
    txt, ParagraphStyle("p", fontName="Helvetica-Bold" if bold else "Helvetica",
                        fontSize=size, leading=lead or size + 3, alignment=align))
B = lambda t: f"<b>{escape(str(t))}</b>"
UL = lambda t, pad=3: "<u>" + "&nbsp;" * pad + escape(str(t if t is not None else "")) + "&nbsp;" * pad + "</u>"


CASE_GROUPS = [
    ("rc_title", "Title (ACADEMIC REPORT)"), ("rc_school", "School name on the page"), ("rc_name", "Pupil's name"),
    ("rc_labels", "Labels (NAME, YEAR, TERM, CLASS, Attendance…)"), ("rc_details", "Details beside the labels (term, class, dates)"),
    ("rc_headings", "Table headings (SUBJECTS, TOTAL SCORE…)"), ("rc_subjects", "Subject names"), ("rc_remarks", "Remarks column"),
    ("rc_sections", "Section titles (PERSONALITY DEVELOPMENT…)"), ("rc_comments", "Teacher and head teacher comments"),
]


def C(cls, group, text, dflt=None):
    """Applies the school's letter-case choice for one part of the card. 'default' keeps the original design."""
    case = cls.get("case") or {}
    mode = case.get(group) or "default"
    if mode == "default":
        mode = case.get("rc_all") or "default"
    if mode == "default":
        mode = dflt or "as is"
    text = str(text if text is not None else "")
    return {"upper": text.upper(), "lower": text.lower(), "title": text.title()}.get(mode, text)


def _decorate(school):
    def draw(canvas, doc):
        canvas.saveState()
        canvas.setStrokeColor(colors.grey)
        canvas.setDash(2, 2)
        canvas.rect(8 * mm, 8 * mm, A4[0] - 16 * mm, A4[1] - 16 * mm)
        canvas.setDash()
        if school:  # faint school-name watermark in the middle of the page
            size = min(46, 150 * mm / max(stringWidth(school, "Helvetica-Bold", 1), 1))
            canvas.setFillColor(colors.Color(0.92, 0.92, 0.92))
            canvas.setFont("Helvetica-Bold", size)
            canvas.translate(A4[0] / 2, A4[1] / 2)
            canvas.rotate(35)
            canvas.drawCentredString(0, 0, school)
        canvas.restoreState()
    return draw


def _box(data, widths, extra=(), heights=None):
    t = Table(data, colWidths=widths, rowHeights=heights)
    t.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 1.2, colors.black),
                           ("ROUNDEDCORNERS", [6, 6, 6, 6]),
                           ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
                           ("TOPPADDING", (0, 0), (-1, -1), 5),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 5), *extra]))
    return t


def _page(cls, res, n_on_roll, photo_path, row_h=7 * mm, k=1.0):
    gap = lambda n: Spacer(1, n * mm * k)
    st = res["student"]
    pct = lambda m: f"{m}%" if cls["class_max"] + cls["exam_max"] == 100 else f"/{m}"
    c = lambda grp, t, d=None: C(cls, grp, t, d)
    out = [P(c("rc_title", "ACADEMIC REPORT"), 34, True, 1, 38), gap(4)]

    photo = ""
    if photo_path and os.path.exists(photo_path):
        photo = Image(photo_path, 24 * mm, 32 * mm)
    name = Table([[P(f"{B(c('rc_labels', 'NAME:'))} {UL(c('rc_name', st['name']), 6)}", 16, lead=20), photo]],
                 colWidths=[W - 30 * mm, 30 * mm])
    name.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("ALIGN", (1, 0), (1, 0), "RIGHT")]))
    out += [name, gap(3)]

    cell = lambda k, v: P(f"{B(c('rc_labels', k))} {B(c('rc_details', v))}", 9.5) if k else ""
    out += [_box([[cell("YEAR :", cls["year"]), cell("VACATION DATE:", pretty_date(cls["term_ending"])),
                   cell("NO. ON ROLL", n_on_roll), cell("CLASS:", cls["name"])],
                  [cell("TERM :", cls["term"]), cell("RESUMPTION DATE:", pretty_date(cls["next_term"])),
                   cell("POSITION:", ordinal(res["position"])), ""]],
                 [36 * mm, 72 * mm, 34 * mm, 38 * mm]), gap(4)]

    hd = lambda *w: "<br/>".join(c("rc_headings", x) for x in w)
    head = [P(h, 8.5, True, 1) for h in
            [hd("SUBJECTS"), f"{hd('CLASS', 'SCORE')}<br/>{pct(cls['class_max'])}", f"{hd('EXAM', 'SCORE')}<br/>{pct(cls['exam_max'])}",
             f"{hd('TOTAL', 'SCORE')}<br/>{pct(cls['class_max'] + cls['exam_max'])}", hd("POSITION"), hd("REMARKS")]]
    show = lambda v: "" if v is None else f"{v:g}"
    rows = [head] + [[P(escape(c("rc_subjects", r["subject"], "upper")), 9, True), P(show(r["class"]), 10, False, 1),
                      P(show(r["exam"]), 10, False, 1), P(show(r["total"]), 10, False, 1),
                      P(ordinal(r["pos"]), 9.5, False, 1), P(escape(c("rc_remarks", r["remark"], "upper")), 9)] for r in res["rows"]]
    rows.append([P(c("rc_headings", "TOTAL"), 10, True), P(f"{res['class_total']:g}", 10, True, 1),
                 P(f"{res['exam_total']:g}", 10, True, 1), P(f"{res['total']:g}", 10, True, 1),
                 P(ordinal(res["position"]), 10, True, 1), ""])
    t = Table(rows, colWidths=[44 * mm, 22 * mm, 22 * mm, 24 * mm, 24 * mm, 44 * mm], repeatRows=1,
              rowHeights=[None] + [row_h] * (len(rows) - 1))
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.7, colors.black),
                           ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                           ("TOPPADDING", (0, 1), (-1, -1), 1), ("BOTTOMPADDING", (0, 1), (-1, -1), 1)]))
    out += [t, gap(6)]

    att = "" if st["attendance"] is None else st["attendance"]
    total = st["attendance_total"] if st["attendance_total"] is not None else (cls["days_open"] or "")
    out += [P(f"{B(c('rc_labels', 'Attendance'))} {UL(att, 8)} {B(c('rc_labels', 'out of'))} {UL(total, 8)}"
              f" &nbsp;&nbsp; {B(c('rc_labels', 'promoted to'))} {UL(c('rc_details', st['promoted_to']), 12)}", 10.5), gap(5),
            P(c("rc_sections", "PERSONALITY DEVELOPMENT"), 12, True, 1), gap(1.5)]
    line = [("LINEBELOW", (1, 0), (1, 1), 0.6, colors.black)]
    out += [_box([[P(B(c("rc_labels", "Conduct/Character")), 9), P(escape(c("rc_comments", st["conduct"])), 11)],
                  [P(B(c("rc_labels", "Interest")), 9), P(escape(c("rc_comments", st["interest"])), 11)], ["", ""]],
                 [38 * mm, 142 * mm], line, [None, None, 2 * mm]),
            gap(5), P(c("rc_sections", "GENERAL REMARKS"), 12, True, 1), gap(1.5)]

    sig = Table([[P(c("rc_labels", "Class Teacher's signature"), 9, True), "", P(c("rc_labels", "Headmaster's signature"), 9, True, 2)]],
                colWidths=[65 * mm, 45 * mm, 65 * mm])
    sig.setStyle(TableStyle([("LINEABOVE", (0, 0), (0, 0), 0.6, colors.black),
                             ("LINEABOVE", (2, 0), (2, 0), 0.6, colors.black)]))
    out.append(_box([[P(B(c("rc_labels", "Class Teacher's Remarks")), 9), P(escape(c("rc_comments", st["teacher_remark"])), 11)],
                     [P(B(c("rc_labels", "Headmaster's Remarks")), 9), P(escape(c("rc_comments", st["head_remark"])), 11)],
                     ["", ""], [sig, ""]],
                    [38 * mm, 142 * mm],
                    [("LINEBELOW", (1, 0), (1, 1), 0.6, colors.black), ("SPAN", (0, 3), (1, 3)),
                     ("VALIGN", (0, 0), (-1, -1), "BOTTOM")], [None, None, 12 * mm * k, None]))
    return out


def _fit(cls, res, n_on_roll, photo):
    """Stretches the subject rows and the gaps so the card fills the page (and shrinks them for long subject lists)."""
    target = A4[1] - 28 * mm - 12 - 3 * mm  # frame height minus a small safety margin
    height = lambda rh, k: sum(f.wrap(W, 10000)[1] for f in _page(cls, res, n_on_roll, photo, rh, k))
    rh = 5 * mm
    rh = max(4.2 * mm, min(15 * mm, rh + (target - height(rh, 1)) / (len(res["rows"]) + 1)))
    h = height(rh, 1)
    gaps = height(rh, 2) - h
    k = 1.0
    if gaps and h < target:
        k = 1 + (target - h) / gaps
    elif gaps and h > target:
        k = max(0.15, 1 - (h - target) / gaps)
    return _page(cls, res, n_on_roll, photo, rh, k)


def build_pdf(cls, results, n_on_roll, photo_path_for):
    """results: from grading.build_results. photo_path_for(student) -> file path or ''."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm,
                            topMargin=14 * mm, bottomMargin=14 * mm, title="Academic Report")
    story = []
    for i, res in enumerate(results):
        if i:
            story.append(PageBreak())
        story += _fit(cls, res, n_on_roll, photo_path_for(res["student"]))
    deco = _decorate(C(cls, "rc_school", cls["school"], "upper"))
    doc.build(story, onFirstPage=deco, onLaterPages=deco)
    return buf.getvalue()
