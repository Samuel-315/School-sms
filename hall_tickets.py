"""Builds exam hall tickets: two per A4 page, with the pupil's exam timetable."""
import io
import os
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from grading import pretty_date

W = 180 * mm


def P(txt, size=9.5, bold=False, align=0, color=colors.black):
    return Paragraph(txt, ParagraphStyle("p", fontName="Helvetica-Bold" if bold else "Helvetica", fontSize=size,
                                         leading=size + 3, alignment=align, textColor=color))


def _ticket(school, exam, st, klass, papers, photo_path):
    photo = Image(photo_path, 22 * mm, 28 * mm) if photo_path and os.path.exists(photo_path) else ""
    head = Table([[P(escape(school.upper()), 15, True, 1), ""],
                  [P("EXAMINATION HALL TICKET", 11, True, 1), ""]], colWidths=[W, 0])
    head.setStyle(TableStyle([("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]))
    who = Table([[P(f"<b>Name:</b> {escape(st['full_name'])}", 11), photo],
                 [P(f"<b>Admission no.:</b> {escape(st['admission_no'])} &nbsp;&nbsp; <b>Class:</b> {escape(klass)}", 10), ""],
                 [P(f"<b>Exam:</b> {escape(exam['name'])} &nbsp;&nbsp; <b>Term:</b> {escape(exam['term'])} "
                    f"&nbsp;&nbsp; <b>Year:</b> {escape(exam['academic_year'])}", 10), ""]],
                colWidths=[W - 30 * mm, 30 * mm])
    who.setStyle(TableStyle([("SPAN", (1, 0), (1, 2)), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                             ("ALIGN", (1, 0), (1, 0), "RIGHT")]))
    rows = [[P("DATE", 8.5, True, 1), P("SUBJECT", 8.5, True, 1), P("TIME", 8.5, True, 1), P("ROOM", 8.5, True, 1)]]
    for p in papers:
        t = f"{p['start_time']} - {p['end_time']}".strip(" -")
        rows.append([P(escape(pretty_date(p["date"])), 9), P(escape(p["subject"]), 9, True), P(t, 9, False, 1),
                     P(escape(p["room"] or ""), 9, False, 1)])
    if len(rows) == 1:
        rows.append([P("Timetable not yet published", 9), "", "", ""])
    tt = Table(rows, colWidths=[48 * mm, 70 * mm, 36 * mm, 26 * mm])
    tt.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.6, colors.black),
                            ("BACKGROUND", (0, 0), (-1, 0), colors.Color(0.9, 0.93, 1)),
                            ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
    sig = Table([[P("Candidate's signature", 8.5, True), P("Invigilator", 8.5, True, 1),
                  P("Headmaster / Exams officer", 8.5, True, 2)]], colWidths=[60 * mm, 60 * mm, 60 * mm])
    sig.setStyle(TableStyle([("LINEABOVE", (0, 0), (-1, -1), 0.5, colors.black)]))
    box = Table([[head], [who], [Spacer(1, 2 * mm)], [tt], [Spacer(1, 9 * mm)], [sig]], colWidths=[W])
    box.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 1.2, colors.black), ("LEFTPADDING", (0, 0), (-1, -1), 6),
                             ("RIGHTPADDING", (0, 0), (-1, -1), 6)]))
    return KeepTogether([box, Spacer(1, 7 * mm)])


def build_hall_tickets(school, exam, klass, students, papers, photo_path_for):
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=12 * mm,
                            bottomMargin=10 * mm, title="Hall tickets")
    doc.build([_ticket(school, exam, s, klass, papers, photo_path_for(s)) for s in students])
    return buf.getvalue()
