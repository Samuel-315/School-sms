"""Parent and student portal pages, plus the staff screens that go with them.

Routes are attached by extras.register(). Helper functions from app.py reach this file through extras
(for example extras.can_see_student), because extras receives them when the app starts.
"""
import datetime
import io
import re
import secrets
import time

from flask import abort, flash, g, redirect, render_template, request, send_file, url_for
from werkzeug.security import generate_password_hash

import db
import extras as X
from db import one, q, run, settings, val
from extras import route


# ------------------------------------------------------------------ who is signed in
def portal_only(fn):
    def wrapper(*a, **k):
        if not g.user:
            return redirect(url_for("login", next=request.path))
        if g.user["role"] not in ("parent", "student"):
            return redirect(url_for("dashboard"))
        return fn(*a, **k)
    wrapper.__name__ = fn.__name__
    return wrapper


def student_only(fn):
    def wrapper(*a, **k):
        if not g.user:
            return redirect(url_for("login", next=request.path))
        if g.user["role"] != "student":
            return redirect(url_for("portal") if g.user["role"] == "parent" else url_for("dashboard"))
        return fn(*a, **k)
    wrapper.__name__ = fn.__name__
    return wrapper


def parent_only(fn):
    def wrapper(*a, **k):
        if not g.user:
            return redirect(url_for("login", next=request.path))
        if g.user["role"] != "parent":
            abort(403)
        return fn(*a, **k)
    wrapper.__name__ = fn.__name__
    return wrapper


def kids():
    u = g.user
    base = ("SELECT s.*, c.name || ' ' || c.section AS cls, c.class_teacher_id FROM students s "
            "LEFT JOIN classes c ON c.id=s.class_id WHERE ")
    if u["role"] == "student":
        return q(base + "s.id=?", (u["student_id"],))
    return q(base + "s.parent_id=? AND s.status='Active' ORDER BY s.full_name", (u["parent_id"],))


def pick():
    ks = kids()
    sid = request.values.get("sid", type=int)
    return ks, next((k for k in ks if k["id"] == sid), ks[0] if ks else None)


def fees_visible():
    return g.user["role"] != "student" or settings()["students_see_fees"] == "1"


def d(s):
    try:
        return datetime.date.fromisoformat(s).strftime("%d %b %Y")
    except (TypeError, ValueError):
        return s or ""


# ------------------------------------------------------------------ alerts on the portal home page
def alerts_for(st):
    out = []
    today = datetime.date.today()
    week = (today - datetime.timedelta(days=7)).isoformat()
    n = val("SELECT COUNT(*) FROM attendance WHERE student_id=? AND status='A' AND date>=?", (st["id"], week))
    if n:
        out.append(dict(kind="warn", text=f"{st['full_name']} was marked absent {n} time{'s' if n != 1 else ''} in the last 7 days."))
    if g.user["role"] == "parent":
        ex = one("SELECT name, end_date FROM exams WHERE class_id=? AND status='Published' ORDER BY id DESC LIMIT 1", (st["class_id"],))
        if ex and one("SELECT 1 FROM marks m JOIN exams e ON e.id=m.exam_id WHERE e.name=? AND m.student_id=? LIMIT 1", (ex["name"], st["id"])):
            out.append(dict(kind="ok", text=f"Results are out: {ex['name']}.", url=url_for("student_profile", sid=st["id"])))
    if fees_visible():
        bal = val("SELECT student_balance(?)", (st["id"],))
        if bal > 0:
            out.append(dict(kind="warn", text=f"{st['full_name']} owes {settings()['currency']} {X.money(bal)}. Please pay at the head teacher's office.",
                            url=url_for("statement", sid=st["id"])))
    soon = (today + datetime.timedelta(days=3)).isoformat()
    n = val("SELECT COUNT(*) FROM homework WHERE class_id=? AND due_date BETWEEN ? AND ?", (st["class_id"], today.isoformat(), soon)) if g.user["role"] == "student" else 0
    if n:
        out.append(dict(kind="info", text=f"{n} homework task{'s' if n != 1 else ''} due in the next 3 days.", url=url_for("homework_portal", sid=st["id"])))
    if g.user["role"] == "parent":
        n = val("SELECT COUNT(*) FROM discipline WHERE student_id=? AND ack_on=''", (st["id"],))
        if n:
            out.append(dict(kind="warn", text=f"{n} conduct note{'s' if n != 1 else ''} for {st['full_name']} need{'s' if n == 1 else ''} your acknowledgement.",
                            url=url_for("student_profile", sid=st["id"])))
        for r in q("SELECT title, status FROM complaints WHERE created_by=? AND status!='Pending' AND date>=?", (g.user["id"], (today - datetime.timedelta(days=30)).isoformat())):
            out.append(dict(kind="info", text=f"Your complaint \"{r['title']}\" is now: {r['status']}.", url=url_for("portal_complaints")))
        for r in q("SELECT doc_type FROM doc_requests WHERE student_id=? AND status='Ready' AND file!=''", (st["id"],)):
            out.append(dict(kind="ok", text=f"Your {r['doc_type'].lower()} is ready to download.", url=url_for("portal_requests", sid=st["id"])))
    return out


def unread_messages():
    role = g.user["role"]
    if role == "teacher":
        return val("SELECT COUNT(*) FROM pmessages WHERE sender='Parent' AND seen=0 AND teacher_id=?", (g.user["id"],))
    if role == "admin":
        return val("SELECT COUNT(*) FROM pmessages WHERE sender='Parent' AND seen=0 AND teacher_id=0")
    if role != "parent":
        return 0
    ids = [k["id"] for k in kids()]
    if not ids:
        return 0
    return val(f"SELECT COUNT(*) FROM pmessages WHERE sender='Teacher' AND seen=0 AND student_id IN ({','.join('?' * len(ids))})", ids)


# ------------------------------------------------------------------ progress chart (own average against the class average)
def progress(sid):
    st = one("SELECT class_id FROM students WHERE id=?", (sid,))
    if not st:
        return None
    pts = []
    exams = q("SELECT DISTINCT e.* FROM exams e JOIN marks m ON m.exam_id=e.id WHERE m.student_id=?" +
              (" AND e.status='Published'" if g.user["role"] not in ("admin", "clerk", "teacher", "supervisor") else "") + " ORDER BY e.id", (sid,))
    for e in exams:
        out = X.compute_results(e)
        if not out:
            continue
        res = out[0]
        mx = (e["class_max"] + e["exam_max"]) or 100
        avgs = {}
        for r in res:
            ps = [x["total"] * 100 / mx for x in r["rows"] if x["total"] is not None]
            if ps:
                avgs[r["student"]["id"]] = sum(ps) / len(ps)
        if sid in avgs:
            pts.append(dict(name=e["name"], me=round(avgs[sid], 1), cls=round(sum(avgs.values()) / len(avgs), 1)))
    if not pts:
        return None
    w, h, l, r_, t, b = 560, 200, 36, 12, 14, 34
    step = (w - l - r_) / max(len(pts) - 1, 1)
    for i, p in enumerate(pts):
        p["x"] = round(l + (i * step if len(pts) > 1 else (w - l - r_) / 2), 1)
        p["ym"] = round(t + (h - t - b) * (1 - p["me"] / 100), 1)
        p["yc"] = round(t + (h - t - b) * (1 - p["cls"] / 100), 1)
    return dict(pts=pts, w=w, h=h, base=h - b, left=l,
                me=" ".join(f"{p['x']},{p['ym']}" for p in pts), cls=" ".join(f"{p['x']},{p['yc']}" for p in pts),
                grid=[dict(y=round(t + (h - t - b) * (1 - v / 100), 1), label=v) for v in (0, 25, 50, 75, 100)])


# ------------------------------------------------------------------ report card, statement
@route("/portal/report/<int:eid>/<int:sid>", roles=parent_only)
def parent_report(eid, sid):
    if not X.can_see_student(sid):
        abort(403)
    if settings()["parents_download_report"] != "1":
        flash("The school has not allowed report card downloads yet.")
        return redirect(url_for("student_profile", sid=sid))
    e = one("SELECT * FROM exams WHERE id=? AND status='Published'", (eid,)) or abort(404)
    out = X.compute_results(e)
    if not out or not out[0]:
        abort(404)
    results_, cls, _ = out
    mine = [r for r in results_ if r["student"]["id"] == sid]
    if not mine:
        abort(404)
    pdf = X.build_pdf(cls, mine, len(results_), lambda st: X.photo_path(st))
    return send_file(io.BytesIO(pdf), mimetype="application/pdf", download_name=f"report-card-{e['id']}.pdf")


@route("/portal/statement/<int:sid>", roles="login")
def statement(sid):
    if not X.can_see_student(sid):
        abort(403)
    if not (g.user["role"] != "student" or settings()["students_see_fees"] == "1"):
        abort(403)
    st = one("SELECT s.*, c.name || ' ' || c.section AS cls FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.id=?", (sid,)) or abort(404)
    s = settings()
    items = q("SELECT * FROM fee_structure WHERE class_id IS NULL OR class_id=? ORDER BY name", (st["class_id"],))
    paid = q("SELECT p.*, f.name AS fee FROM payments p LEFT JOIN fee_structure f ON f.id=p.fee_id WHERE p.student_id=? ORDER BY p.date, p.id", (sid,))
    bal = val("SELECT student_balance(?)", (sid,))
    if request.args.get("pdf"):
        rows = [[i["name"], i["term"], X.money(i["amount"])] for i in items]
        if st["arrears"]:
            rows.append(["Arrears brought forward", "", X.money(st["arrears"])])
        rows.append(["", "", ""])
        rows += [[f"Paid {d(p['date'])} ({p['receipt_no']})", p["method"], "-" + X.money(p["amount"])] for p in paid]
        return X.pdf_response(f"Fee statement: {st['full_name']} ({st['cls'] or ''})", ["Item", "Term / method", f"Amount ({s['currency']})"], rows,
                              ["Balance owing", "", X.money(bal)], note=f"{s['academic_year']}, {s['term']}. Pay at the head teacher's office.", name="statement")
    return render_template("statement.html", st=st, items=items, paid=paid, bal=bal)


# ------------------------------------------------------------------ homework, timetable
@route("/homework", roles=student_only)
def homework_portal():
    ks, kid = pick()
    rows = []
    if kid and kid["class_id"]:
        rows = q("SELECT h.*, s.name AS subject, u.full_name AS teacher FROM homework h LEFT JOIN subjects s ON s.id=h.subject_id "
                 "LEFT JOIN users u ON u.id=h.created_by WHERE h.class_id=? AND h.due_date>=? ORDER BY h.due_date",
                 (kid["class_id"], (datetime.date.today() - datetime.timedelta(days=14)).isoformat()))
    return render_template("homework_portal.html", ks=ks, kid=kid, rows=rows)


@route("/portal/timetable", roles=portal_only)
def portal_timetable():
    ks, kid = pick()
    grid, exams = {}, []
    if kid and kid["class_id"]:
        for r in q("SELECT tt.day, tt.period, tt.room, s.name AS subject, u.full_name AS teacher FROM timetable tt "
                   "JOIN subjects s ON s.id=tt.subject_id LEFT JOIN users u ON u.id=tt.teacher_id WHERE tt.class_id=?", (kid["class_id"],)):
            grid[(r["day"], r["period"])] = r
        exams = q("SELECT es.*, e.name AS exam, s.name AS subject FROM exam_schedule es JOIN exams e ON e.id=es.exam_id "
                  "JOIN subjects s ON s.id=es.subject_id WHERE e.class_id=? AND es.date>=? ORDER BY es.date, es.start_time",
                  (kid["class_id"], datetime.date.today().isoformat()))
    return render_template("portal_timetable.html", ks=ks, kid=kid, grid=grid, exams=exams, days=X.school_days(), periods=X.periods_list())


# ------------------------------------------------------------------ messages with teachers
HEAD = dict(id=0, full_name="Head teacher / Proprietor", what="School admin")


def inbox_view(fn):
    """Parents, teachers and the admin. The admin only handles messages sent to the head teacher."""
    def wrapper(*a, **k):
        if not g.user:
            return redirect(url_for("login", next=request.path))
        if g.user["role"] not in ("parent", "teacher", "admin"):
            abort(403)
        return fn(*a, **k)
    wrapper.__name__ = fn.__name__
    return wrapper


def teachers_of(st):
    rows = q("SELECT DISTINCT u.id, u.full_name, CASE WHEN u.id=c.class_teacher_id THEN 'Class teacher' ELSE 'Subject teacher' END AS what "
             "FROM users u JOIN classes c ON c.id=? WHERE u.status='Active' AND (u.id=c.class_teacher_id OR u.id=c.assistant_teacher_id "
             "OR u.id IN (SELECT teacher_id FROM subjects WHERE class_id=c.id AND teacher_id IS NOT NULL)) ORDER BY what, u.full_name", (st["class_id"],))
    return [HEAD] + [dict(r) for r in rows]


@route("/inbox", roles=inbox_view)
def inbox():
    role = g.user["role"]
    if role == "parent":
        ks = kids()
        ids = [k["id"] for k in ks]
        threads = q("SELECT m.student_id, m.teacher_id, s.full_name AS pupil, COALESCE(u.full_name, ?) AS other, MAX(m.id) AS last_id, "
                    "SUM(m.sender='Teacher' AND m.seen=0) AS unread, MAX(m.status) AS status FROM pmessages m JOIN students s ON s.id=m.student_id "
                    "LEFT JOIN users u ON u.id=m.teacher_id "
                    f"WHERE m.student_id IN ({','.join('?' * len(ids)) or 'NULL'}) GROUP BY m.student_id, m.teacher_id ORDER BY last_id DESC",
                    [HEAD["full_name"]] + ids) if ids else []
        who = {k["id"]: teachers_of(k) for k in ks}
        return render_template("inbox.html", threads=threads, ks=ks, who=who, mode="parent", activity=[])
    mine = g.user["id"] if role == "teacher" else 0
    threads = q("SELECT m.student_id, m.teacher_id, s.full_name AS pupil, s.parent_name AS other, MAX(m.id) AS last_id, "
                "SUM(m.sender='Parent' AND m.seen=0) AS unread, MAX(m.status) AS status FROM pmessages m JOIN students s ON s.id=m.student_id "
                "WHERE m.teacher_id=? GROUP BY m.student_id, m.teacher_id ORDER BY last_id DESC", (mine,))
    activity = []
    if role == "admin":
        # who wrote to which teacher, and when. The messages themselves stay between the parent and the teacher.
        activity = q("SELECT s.full_name AS pupil, s.parent_name AS parent, u.full_name AS teacher, COUNT(*) AS n, MAX(m.created) AS last "
                     "FROM pmessages m JOIN students s ON s.id=m.student_id JOIN users u ON u.id=m.teacher_id "
                     "WHERE m.sender='Parent' AND m.teacher_id!=0 GROUP BY m.student_id, m.teacher_id ORDER BY last DESC LIMIT 50")
    return render_template("inbox.html", threads=threads, ks=[], who={}, mode=role, activity=activity)


def thread_access(sid, tid):
    role = g.user["role"]
    if role == "parent":
        st = next((k for k in kids() if k["id"] == sid), None)
        if not st or tid not in {t["id"] for t in teachers_of(st)}:
            abort(403)
        return "Parent", "Teacher"
    if (role == "teacher" and tid == g.user["id"]) or (role == "admin" and tid == 0):
        return "Teacher", "Parent"
    abort(403)


@route("/inbox/<int:sid>/<int:tid>", roles=inbox_view, methods=["GET", "POST"])
def thread(sid, tid):
    me, other = thread_access(sid, tid)
    st = one("SELECT s.*, c.name || ' ' || c.section AS cls FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.id=?", (sid,)) or abort(404)
    teacher = HEAD if tid == 0 else (one("SELECT id, full_name FROM users WHERE id=?", (tid,)) or abort(404))
    if request.method == "POST" and request.form.get("act") == "status":
        if g.user["role"] != "admin" or tid != 0:
            abort(403)  # only the admin can change the status of a message to the head teacher
        new = request.form.get("status")
        if new in ("Open", "Pending", "Resolved", "Rejected"):
            run("UPDATE pmessages SET status=? WHERE student_id=? AND teacher_id=0", (new, sid))
            X.log("Message status", f"{st['full_name']}: {new}")
            flash(f"Marked as {new.lower()}. The parent can see this.")
        return redirect(url_for("thread", sid=sid, tid=tid))
    if request.method == "POST":
        body = request.form.get("body", "").strip()[:2000]
        kind = "Meeting request" if request.form.get("kind") == "Meeting request" and me == "Parent" else "Message"
        pd = request.form.get("preferred_date", "")
        pd = pd if re.fullmatch(r"\d{4}-\d{2}-\d{2}", pd) else ""
        if not body:
            flash("Write a message first.")
        else:
            cur = one("SELECT status FROM pmessages WHERE student_id=? AND teacher_id=? ORDER BY id DESC LIMIT 1", (sid, tid))
            run("INSERT INTO pmessages(student_id, teacher_id, sender, kind, body, preferred_date, created, seen, created_by, status) VALUES(?,?,?,?,?,?,?,0,?,?)",
                (sid, tid, me, kind, body, pd, datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), g.user["id"], cur["status"] if cur else "Open"))
            if tid == 0 and me == "Parent":
                run("UPDATE pmessages SET status='Open' WHERE student_id=? AND teacher_id=0", (sid,))
            flash("Message sent.")
        return redirect(url_for("thread", sid=sid, tid=tid))
    run("UPDATE pmessages SET seen=1 WHERE student_id=? AND teacher_id=? AND sender=?", (sid, tid, other))
    msgs = q("SELECT * FROM pmessages WHERE student_id=? AND teacher_id=? ORDER BY id", (sid, tid))
    return render_template("thread.html", st=st, teacher=teacher, msgs=msgs, me=me, tid=tid,
                           status=(msgs[-1]["status"] if msgs and tid == 0 else None))


@route("/inbox/start", roles=parent_only, methods=["POST"])
def inbox_start():
    sid, tid = request.form.get("sid", type=int), request.form.get("tid", type=int)
    thread_access(sid or 0, tid if tid is not None else -1)
    return redirect(url_for("thread", sid=sid, tid=tid))


# ------------------------------------------------------------------ leave requests
@route("/leave", roles=parent_only, methods=["GET", "POST"])
def leave():
    ks = kids()
    if request.method == "POST":
        f = request.form
        sid = f.get("sid", type=int)
        a, b, why = f.get("from_date", ""), f.get("to_date", ""), f.get("reason", "").strip()[:1000]
        if sid not in {k["id"] for k in ks}:
            abort(403)
        if not (re.fullmatch(r"\d{4}-\d{2}-\d{2}", a) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", b)) or b < a:
            flash("Please give a valid start date and an end date that is not earlier.")
        elif not why:
            flash("Please say why your child will be away.")
        else:
            run("INSERT INTO leave_requests(student_id, from_date, to_date, reason, status, reply, created_by) VALUES(?,?,?,?,?,?,?)",
                (sid, a, b, why, "Pending", "", g.user["id"]))
            flash("Your request was sent to the school.")
            return redirect(url_for("leave"))
    ids = [k["id"] for k in ks]
    rows = q(f"SELECT l.*, s.full_name FROM leave_requests l JOIN students s ON s.id=l.student_id WHERE l.student_id IN ({','.join('?' * len(ids)) or 'NULL'}) "
             "ORDER BY l.id DESC", ids) if ids else []
    return render_template("leave.html", ks=ks, rows=rows)


def leaves_on(date, class_id):
    """Approved or pending leave covering a day, by pupil, for the attendance page."""
    return {r["student_id"]: r["status"] for r in q(
        "SELECT l.student_id, l.status FROM leave_requests l JOIN students s ON s.id=l.student_id "
        "WHERE s.class_id=? AND l.status!='Declined' AND ? BETWEEN l.from_date AND l.to_date", (class_id, date))}


# ------------------------------------------------------------------ contact details changes
@route("/portal/contact", roles=parent_only, methods=["GET", "POST"])
def portal_contact():
    ks, kid = pick()
    if request.method == "POST" and kid:
        f = request.form
        if f.get("new_parent_phone") and not X.norm_phone(f["new_parent_phone"]):
            flash("That phone number does not look right. Example: 0244123456.")
        else:
            run("INSERT INTO contact_changes(student_id, new_parent_phone, new_parent_email, new_address, new_phone, status, created_by) VALUES(?,?,?,?,?,?,?)",
                (kid["id"], f.get("new_parent_phone", "").strip()[:30], f.get("new_parent_email", "").strip()[:100],
                 f.get("new_address", "").strip()[:200], f.get("new_phone", "").strip()[:30], "Pending", g.user["id"]))
            flash("Thank you. The office will check and update your details.")
            return redirect(url_for("portal_contact", sid=kid["id"]))
    pending = val("SELECT COUNT(*) FROM contact_changes WHERE student_id=? AND status='Pending'", (kid["id"],)) if kid else 0
    return render_template("portal_contact.html", ks=ks, kid=kid, pending=pending)


@route("/contact-changes", roles=("admin", "clerk"), methods=["GET", "POST"])
def contact_changes():
    if request.method == "POST":
        row = one("SELECT * FROM contact_changes WHERE id=? AND status='Pending'", (request.form.get("id", type=int),))
        act = request.form.get("act")
        if row and act in ("approve", "decline"):
            if act == "approve":
                st = one("SELECT * FROM students WHERE id=?", (row["student_id"],))
                for col, new in (("parent_phone", row["new_parent_phone"]), ("parent_email", row["new_parent_email"]),
                                 ("address", row["new_address"]), ("phone", row["new_phone"])):
                    if new:
                        run(f"UPDATE students SET {col}=? WHERE id=?", (new, st["id"]))
                if st["parent_id"]:
                    for col, new in (("phone", row["new_parent_phone"]), ("email", row["new_parent_email"]), ("address", row["new_address"])):
                        if new:
                            run(f"UPDATE parents SET {col}=? WHERE id=?", (new, st["parent_id"]))
            run("UPDATE contact_changes SET status=? WHERE id=?", ("Approved" if act == "approve" else "Declined", row["id"]))
            X.log("Contact change " + act + "d")
            flash("Done.")
        return redirect(url_for("contact_changes"))
    rows = q("SELECT c.*, s.full_name, s.parent_phone, s.parent_email, s.address FROM contact_changes c JOIN students s ON s.id=c.student_id "
             "ORDER BY (c.status='Pending') DESC, c.id DESC LIMIT 200")
    return render_template("contact_changes.html", rows=rows)


# ------------------------------------------------------------------ document requests
@route("/portal/requests", roles=parent_only, methods=["GET", "POST"])
def portal_requests():
    ks, kid = pick()
    if request.method == "POST" and kid:
        t = request.form.get("doc_type")
        if t not in ("Admission letter", "Transfer letter", "Testimonial", "Fee clearance", "Other"):
            flash("Choose a document.")
        else:
            run("INSERT INTO doc_requests(student_id, doc_type, note, status, reply, created_by) VALUES(?,?,?,?,?,?)",
                (kid["id"], t, request.form.get("note", "").strip()[:500], "Pending", "", g.user["id"]))
            flash("Request sent. You will see it here when it is ready.")
            return redirect(url_for("portal_requests", sid=kid["id"]))
    ids = [k["id"] for k in ks]
    rows = q(f"SELECT r.*, s.full_name FROM doc_requests r JOIN students s ON s.id=r.student_id WHERE r.student_id IN ({','.join('?' * len(ids)) or 'NULL'}) ORDER BY r.id DESC", ids) if ids else []
    return render_template("portal_requests.html", ks=ks, kid=kid, rows=rows)


# ------------------------------------------------------------------ parent acknowledges a conduct note
@route("/portal/ack/<int:did>", roles=parent_only, methods=["POST"])
def ack(did):
    row = one("SELECT * FROM discipline WHERE id=?", (did,)) or abort(404)
    if not X.can_see_student(row["student_id"]):
        abort(403)
    run("UPDATE discipline SET ack_on=? WHERE id=? AND ack_on=''", (X.TODAY(), did))
    flash("Thank you. The school can see you have read this.")
    return redirect(url_for("student_profile", sid=row["student_id"]))


# ------------------------------------------------------------------ forgotten passwords
RESET_HITS = {}


@route("/forgot", roles=None, methods=["GET", "POST"])
def forgot():
    schools = X.active_schools()
    done = False
    if request.method == "POST":
        now = time.time()
        hits = [t for t in RESET_HITS.get(X._ip(), []) if now - t < 3600]
        RESET_HITS[X._ip()] = hits
        code = (request.form.get("school") or (schools[0]["code"] if len(schools) == 1 else "")).strip().lower()
        row = db.rone("SELECT * FROM schools WHERE code=? AND status='Active'", (code,))
        if len(hits) < 5 and row:
            RESET_HITS[X._ip()].append(now)
            db.use_school(row)
            un, ph = request.form.get("username", "").strip(), X.norm_phone(request.form.get("phone"))
            u = one("SELECT * FROM users WHERE lower(username)=lower(?) AND role IN ('parent','student')", (un,))
            if u and ph:
                phones = [r[0] for r in q(
                    "SELECT mobile FROM users WHERE id=? UNION SELECT phone FROM parents WHERE id=? UNION SELECT parent_phone FROM students WHERE id=? "
                    "OR parent_id=? UNION SELECT phone FROM students WHERE id=?", (u["id"], u["parent_id"], u["student_id"], u["parent_id"], u["student_id"]))]
                if ph in {X.norm_phone(p) for p in phones if p} and not one("SELECT 1 FROM reset_requests WHERE user_id=? AND status='Pending'", (u["id"],)):
                    run("INSERT INTO reset_requests(username, phone, user_id, created, status) VALUES(?,?,?,?,'Pending')",
                        (u["username"], request.form.get("phone", "")[:30], u["id"], datetime.datetime.now().strftime("%Y-%m-%d %H:%M")))
        done = True
    return render_template("forgot.html", schools=schools, done=done)


@route("/resets", roles=("admin", "clerk"), methods=["GET", "POST"])
def resets():
    if request.method == "POST":
        r = one("SELECT * FROM reset_requests WHERE id=? AND status='Pending'", (request.form.get("id", type=int),))
        u = one("SELECT * FROM users WHERE id=?", (r["user_id"],)) if r else None
        if u and u["role"] in ("parent", "student"):
            pw = secrets.token_urlsafe(6)[:8]
            run("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(pw), u["id"]))
            run("UPDATE reset_requests SET status='Done' WHERE id=?", (r["id"],))
            X.notify(u["full_name"], r["phone"], f"Your new password for {settings()['school_name']} is {pw}. Please change it after you sign in.")
            X.log("Reset a password", u["username"])
            flash(f"New password for {u['username']}: {pw}  (shown once. If SMS is live it was also texted to {r['phone']}.)")
        return redirect(url_for("resets"))
    return render_template("resets.html", rows=q("SELECT r.*, u.full_name FROM reset_requests r LEFT JOIN users u ON u.id=r.user_id "
                                                 "ORDER BY (r.status='Pending') DESC, r.id DESC LIMIT 100"))


# ------------------------------------------------------------------ installable web page
@route("/manifest.webmanifest", roles=None)
def manifest():
    import json
    name = (g.get("school") or {}).get("name") or "School Records"
    body = json.dumps({"name": name, "short_name": name[:12], "start_url": "/", "display": "standalone", "background_color": "#f4f7fb",
                       "theme_color": "#0f2a4f", "icons": [{"src": "/static/icon-192.png", "sizes": "192x192", "type": "image/png"},
                                                           {"src": "/static/icon-512.png", "sizes": "512x512", "type": "image/png"}]})
    return body, 200, {"Content-Type": "application/manifest+json"}


@route("/sw.js", roles=None)
def service_worker():
    js = ("const C='static-v1';\n"
          "self.addEventListener('install',e=>self.skipWaiting());\n"
          "self.addEventListener('activate',e=>e.waitUntil(clients.claim()));\n"
          "self.addEventListener('fetch',e=>{const u=new URL(e.request.url);\n"
          " if(e.request.method!=='GET'||u.origin!==location.origin||!u.pathname.startsWith('/static/'))return;\n"
          " e.respondWith(caches.open(C).then(c=>fetch(e.request).then(r=>{c.put(e.request,r.clone());return r;}).catch(()=>c.match(e.request))));});\n")
    return js, 200, {"Content-Type": "application/javascript", "Cache-Control": "no-cache"}


# ------------------------------------------------------------------ complaints (parents send, only the admin answers)
@route("/portal/complaints", roles=parent_only, methods=["GET", "POST"])
def portal_complaints():
    ks, kid = pick()
    if request.method == "POST":
        f = request.form
        title, body = f.get("title", "").strip()[:150], f.get("description", "").strip()[:2000]
        kind = f.get("kind") if f.get("kind") in ("Student", "Teacher", "Parent", "Facilities", "Fees", "Other") else "Other"
        sid = f.get("sid", type=int)
        if sid not in {k["id"] for k in ks}:
            sid = None
        if not title or not body:
            flash("Please give a short title and describe what happened.")
        else:
            run("INSERT INTO complaints(title, kind, complainant, student_id, date, description, status, resolution, created_by) VALUES(?,?,?,?,?,?,?,?,?)",
                (title, kind, g.user["full_name"], sid, X.TODAY(), body, "Pending", "", g.user["id"]))
            flash("Your complaint was sent to the head teacher. You will see the answer here.")
            return redirect(url_for("portal_complaints"))
    rows = q("SELECT * FROM complaints WHERE created_by=? ORDER BY id DESC", (g.user["id"],))
    return render_template("portal_complaints.html", ks=ks, kid=kid, rows=rows)


# ------------------------------------------------------------------ publish results (admin)
def notify_published(exam_name, class_id):
    n = 0
    for st in q("SELECT parent_name, parent_phone FROM students WHERE class_id=? AND status='Active' AND parent_phone!=''", (class_id,)):
        if n >= 150:
            break
        X.notify(st["parent_name"] or "Parent", st["parent_phone"],
                 f"Dear {st['parent_name'] or 'Parent'}, the results for {exam_name} are now on the parent portal. {settings()['school_name']}")
        n += 1
    return n


@route("/publish", roles=("admin",), methods=["GET", "POST"])
def publish():
    if request.method == "POST":
        e = one("SELECT * FROM exams WHERE id=?", (request.form.get("id", type=int),)) or abort(404)
        if request.form.get("act") == "publish":
            run("UPDATE exams SET status='Published' WHERE id=?", (e["id"],))
            msg = f"{e['name']} is now visible to parents."
            if request.form.get("sms") and e["status"] != "Published":
                msg += f" {notify_published(e['name'], e['class_id'])} parents were texted."
            X.log("Published results", e["name"])
            flash(msg)
        else:
            run("UPDATE exams SET status='Completed' WHERE id=?", (e["id"],))
            X.log("Hid results", e["name"])
            flash(f"{e['name']} is hidden from parents again.")
        return redirect(url_for("publish"))
    rows = q("SELECT e.*, c.name || ' ' || c.section AS cls, "
             "(SELECT COUNT(DISTINCT student_id) FROM marks m WHERE m.exam_id=e.id) AS scored, "
             "(SELECT COUNT(*) FROM students s WHERE s.class_id=e.class_id AND s.status='Active') AS pupils "
             "FROM exams e LEFT JOIN classes c ON c.id=e.class_id ORDER BY e.id DESC")
    return render_template("publish.html", rows=rows)


@route("/settings/report-preview", roles=("admin",))
def report_preview():
    import report_pdf
    s = settings()
    cls = {"school": s["school_name"], "year": s["academic_year"], "term": s["term"], "term_ending": s["term_end"], "next_term": s["next_term"],
           "name": "Class 6 A", "class_max": int(s["class_max"]), "exam_max": int(s["exam_max"]), "days_open": 60, "bands": s["bands"],
           "case": {k: s[k] for k in s if k.startswith("rc_")}}
    cm, em = int(s["class_max"]), int(s["exam_max"])
    rows = [dict(subject=n, **{"class": round(cm * f), "exam": round(em * f), "total": round(cm * f) + round(em * f), "pos": p, "remark": r})
            for n, f, p, r in (("English Language", .8, 2, "Advance"), ("Mathematics", .9, 1, "Advance"), ("Integrated Science", .65, 4, "Proficient"), ("Social Studies", .55, 6, "Approaching"))]
    res = {"student": {"name": "Ama Mensah", "attendance": 54, "attendance_total": 60, "promoted_to": "Class 7", "conduct": "Respectful and helpful",
                       "interest": "Reading and football", "teacher_remark": "A hard-working pupil. Keep it up.", "head_remark": "Well done.", "photo": ""},
           "rows": rows, "class_total": sum(r["class"] for r in rows), "exam_total": sum(r["exam"] for r in rows), "total": sum(r["total"] for r in rows), "position": 2}
    pdf = report_pdf.build_pdf(cls, [res], 40, lambda st: "")
    return send_file(io.BytesIO(pdf), mimetype="application/pdf", download_name="sample-report-card.pdf")


# ------------------------------------------------------------------ report card setup (term dates, letter case, publishing)
@route("/report-setup", roles=("admin",), methods=["GET", "POST"])
def report_setup():
    import report_pdf
    if request.method == "POST":
        f = request.form
        for k in ("term_start", "term_end", "next_term"):
            v = f.get(k, "").strip()
            db.set_setting(k, v if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v) else "")
        if f.get("term") in ("Term 1", "Term 2", "Term 3"):
            db.set_setting("term", f["term"])
        if re.fullmatch(r"\d{4}/\d{4}", f.get("academic_year", "").strip()):
            db.set_setting("academic_year", f["academic_year"].strip())
        for k in ["rc_all"] + [k for k, _ in report_pdf.CASE_GROUPS]:
            if f.get(k) in ("default", "upper", "lower", "title"):
                db.set_setting(k, f[k])
        X.log("Changed report card setup")
        flash("Saved. The next report card you print will use these.")
        return redirect(url_for("report_setup"))
    return render_template("report_setup.html", case_groups=report_pdf.CASE_GROUPS, terms=["Term 1", "Term 2", "Term 3"])
