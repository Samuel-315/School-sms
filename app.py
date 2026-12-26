"""School Management System: one Flask app, role-based (admin, clerk, teacher, supervisor, parent, student).

    python app.py            start the website at http://127.0.0.1:5000
    python app.py seed       fill an empty database with demo data
"""
import calendar as pycal
import csv
import datetime
import io
import os
import re
import secrets
import sys
import time
from functools import wraps

from flask import (Flask, abort, flash, g, jsonify, redirect, render_template, request, send_file,
                   send_from_directory, session, url_for)
from markupsafe import Markup, escape
from werkzeug.security import check_password_hash, generate_password_hash

import db
import grading
from db import q, one, run, val, settings
from hall_tickets import build_hall_tickets
from modules import GROUPS, MODULES, REFS
from pdf_tables import build_table_pdf
import report_pdf as rpt
from report_pdf import build_pdf

BASE = db.BASE
DATA_DIR = db.DATA_DIR
UPLOADS = os.path.join(DATA_DIR, "uploads")
LEGACY_UPLOADS = os.path.join(BASE, "uploads")
os.makedirs(UPLOADS, exist_ok=True)
TODAY = lambda: datetime.date.today().isoformat()
ALLOWED_UPLOADS = {"jpg", "jpeg", "png", "gif", "webp", "pdf", "doc", "docx", "ppt", "pptx", "xls", "xlsx"}
STAFF = ("admin", "clerk", "teacher", "supervisor")
PRODUCTION = bool(os.environ.get("PRODUCTION"))


def _secret():
    if os.environ.get("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    if PRODUCTION:
        raise SystemExit("Set the SECRET_KEY environment variable before running in production "
                         "(for example: python -c \"import secrets; print(secrets.token_hex(32))\").")
    path = os.path.join(DATA_DIR, ".secret_key")
    if not os.path.exists(path):
        with open(path, "w") as f:
            f.write(secrets.token_hex(32))
    return open(path).read().strip()


app = Flask(__name__)
app.config.update(SECRET_KEY=_secret(), MAX_CONTENT_LENGTH=25 * 1024 * 1024, SESSION_COOKIE_HTTPONLY=True,
                  SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_SECURE=PRODUCTION,
                  PERMANENT_SESSION_LIFETIME=datetime.timedelta(days=14))
if PRODUCTION:
    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
app.teardown_appcontext(db.close_db)


# ------------------------------------------------------------------ formatting helpers
def money(x):
    return f"{(x or 0):,.2f}"


def short_date(s):
    try:
        d = datetime.date.fromisoformat(s)
        return f"{d.day} {d.strftime('%b %Y')}"
    except (TypeError, ValueError):
        return s or ""


app.jinja_env.filters.update(money=money, money0=lambda x: f"{(x or 0):,.0f}", d=short_date,
                             pretty_date=grading.pretty_date)

GOOD = {"active", "approved", "verified", "resolved", "completed", "published", "taught", "good", "new", "in use",
        "enrolled", "closed", "income", "in", "teacher", "low", "in stock"}
WARN = {"pending", "scheduled", "ongoing", "draft", "submitted", "in progress", "medium", "minor", "fair",
        "assigned", "under review", "partly taught", "on leave", "in store", "moderate", "open", "supervisor", "clerk"}
BAD = {"rejected", "inactive", "suspended", "serious", "poor", "urgent", "high", "expense", "out", "not taught",
       "cancelled", "disposed", "under repair", "low stock"}


def badge_class(v):
    v = (str(v) or "").lower()
    return "g" if v in GOOD else "a" if v in WARN else "r" if v in BAD else "b" if v in ("admin", "passed out", "transferred") else "n"


# ------------------------------------------------------------------ security
@app.before_request
def load_user_and_check_csrf():
    g.user, g.school, g.db_path = None, None, None
    if request.endpoint == "static":
        return
    code = session.get("school")
    if code:
        row = db.rone("SELECT * FROM schools WHERE code=?", (code,))
        if row and row["status"] == "Active":
            db.use_school(row)
            if "uid" in session:
                g.user = one("SELECT * FROM users WHERE id=? AND status!='Inactive'", (session["uid"],))
                if not g.user:
                    session.pop("uid", None)
        else:
            session.pop("school", None)
            session.pop("uid", None)
    if request.method == "POST":
        sent, real = request.form.get("_csrf", ""), session.get("_csrf", "")
        if not real or not secrets.compare_digest(sent, real):
            abort(400)


@app.after_request
def headers(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "SAMEORIGIN"
    resp.headers["Referrer-Policy"] = "same-origin"
    resp.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' data: blob:; style-src 'self'; frame-src 'self'"
    return resp


def login_required(fn):
    @wraps(fn)
    def wrapper(*a, **k):
        if not g.user:
            if not db.rone("SELECT 1 FROM schools"):
                return redirect(url_for("setup"))
            return redirect(url_for("login", next=request.path))
        return fn(*a, **k)
    return wrapper


def staff_only(fn):
    @wraps(fn)
    @login_required
    def wrapper(*a, **k):
        if g.user["role"] not in STAFF:
            return redirect(url_for("portal"))
        return fn(*a, **k)
    return wrapper


def roles_required(*roles):
    def deco(fn):
        @wraps(fn)
        @staff_only
        def wrapper(*a, **k):
            if g.user["role"] not in roles:
                abort(403)
            return fn(*a, **k)
        return wrapper
    return deco


def perm(key):
    """'rw', 'r' or None for the signed-in user on a module."""
    return MODULES[key]["roles"].get(g.user["role"]) if g.user else None


def log(action, detail=""):
    run("INSERT INTO activity_log(user_id, action, detail) VALUES(?,?,?)", (g.user["id"] if g.user else None, action, detail))


def csrf_input():
    session.setdefault("_csrf", secrets.token_hex(16))
    return Markup(f'<input type="hidden" name="_csrf" value="{session["_csrf"]}">')


def safe_next(default):
    n = request.values.get("next") or ""
    return n if n.startswith("/") and not n.startswith("//") else default


# ------------------------------------------------------------------ navigation
NAV = [
    ("overview", "Dashboard", dict(ep="dashboard"), "home", STAFF),
    ("overview", "Reports", dict(ep="reports"), "chart", ("admin", "clerk", "supervisor")),
    ("records", "Admissions", dict(mod="admissions"), "clipboard", None),
    ("records", "Students", dict(mod="students"), "users", None),
    ("records", "Classes & Sections", dict(mod="classes"), "school", None),
    ("records", "Parents", dict(mod="parents"), "heart", None),
    ("records", "Assets", dict(mod="assets"), "box", None),
    ("records", "Stock / Inventory", dict(mod="stock_items"), "package", None),
    ("records", "Subjects", dict(mod="subjects"), "book", None),
    ("records", "Teachers", dict(mod="teachers"), "user-check", None),
    ("academic", "Timetable", dict(ep="timetable"), "clock", STAFF),
    ("academic", "Attendance", dict(ep="attendance"), "check-square", STAFF),
    ("academic", "Substitutes", dict(mod="substitutes"), "repeat", None),
    ("academic", "Messages (SMS)", dict(ep="sms"), "message", ("admin", "clerk", "supervisor")),
    ("academic", "Digital Library", dict(ep="library"), "book-open", STAFF),
    ("academic", "Homework", dict(mod="homework"), "notebook", None),
    ("academic", "Messages from parents", dict(ep="inbox"), "message", ("admin", "teacher")),
    ("academic", "Leave requests", dict(mod="leave_requests"), "calendar", None),
    ("academic", "Periods & times", dict(mod="periods"), "clock", None),
    ("academic", "School Notices", dict(mod="notices"), "megaphone", None),
    ("academic", "PTM", dict(mod="ptm"), "message", None),
    ("academic", "Calendar", dict(ep="calendar"), "calendar", STAFF),
    ("academic", "Lesson Planning", dict(mod="lesson_plans"), "file-text", None),
    ("academic", "Teaching Logbook", dict(mod="logbook"), "notebook", None),
    ("exams", "Exams", dict(mod="exams"), "award", None),
    ("exams", "Results / Marks", dict(ep="results"), "edit", STAFF),
    ("exams", "Report card setup", dict(ep="report_setup"), "settings", ("admin",)),
    ("exams", "Publish results", dict(ep="publish"), "send", ("admin",)),
    ("exams", "Aggregates (BECE/WASSCE)", dict(ep="aggregates"), "award", ("admin", "clerk", "supervisor", "teacher")),
    ("exams", "Insights", dict(ep="insights"), "chart", ("admin", "supervisor", "teacher")),
    ("exams", "Hall Tickets", dict(ep="halltickets"), "ticket", ("admin", "clerk", "supervisor", "teacher")),
    ("exams", "Discipline", dict(mod="discipline"), "alert", None),
    ("exams", "Activities", dict(mod="activities"), "trophy", None),
    ("finance", "Fee Collection", dict(mod="payments"), "wallet", None),
    ("finance", "Daily Accounts", dict(ep="accounts"), "book-open", ("admin", "clerk", "supervisor")),
    ("finance", "Payroll", dict(ep="payroll"), "dollar", ("admin", "supervisor")),
    ("finance", "Fee Structure", dict(mod="fee_structure"), "tag", None),
    ("support", "Document requests", dict(mod="doc_requests"), "folder", None),
    ("support", "Contact changes", dict(ep="contact_changes"), "user", ("admin", "clerk")),
    ("support", "Transport", dict(mod="transport_routes"), "bus", None),
    ("support", "Helpdesk", dict(mod="helpdesk"), "life-buoy", None),
    ("support", "Complaints", dict(mod="complaints"), "flag", None),
    ("support", "Documents", dict(mod="documents"), "folder", None),
    ("admin", "Users & Staff", dict(mod="users"), "shield", None),
    ("admin", "Password requests", dict(ep="resets"), "key", ("admin", "clerk")),
    ("admin", "Activity log", dict(ep="activity"), "activity", ("admin",)),
    ("admin", "Settings", dict(ep="settings_page"), "settings", ("admin",)),
    ("admin", "My Account", dict(ep="account"), "user", STAFF),
]
PORTAL_NAV = [
    ("My school", "portal", "home", ("parent", "student")),
    ("Timetable", "portal_timetable", "clock", ("parent", "student")),
    ("Homework", "homework_portal", "notebook", ("student",)),
    ("Library", "library", "book-open", ("student",)),
    ("Messages", "inbox", "message", ("parent",)),
    ("Leave request", "leave", "calendar", ("parent",)),
    ("Document requests", "portal_requests", "folder", ("parent",)),
    ("Complaints and feedback", "portal_complaints", "flag", ("parent",)),
    ("My details", "portal_contact", "user", ("parent",)),
    ("Password and account", "account", "key", ("parent", "student")),
]
BADGES = {
    "leave_requests": "SELECT COUNT(*) FROM leave_requests WHERE status='Pending'",
    "doc_requests": "SELECT COUNT(*) FROM doc_requests WHERE status='Pending'",
    "admissions": "SELECT COUNT(*) FROM admissions WHERE status='Pending'",
    "documents": "SELECT COUNT(*) FROM documents WHERE status='Pending'",
    "helpdesk": "SELECT COUNT(*) FROM helpdesk WHERE status IN ('Open','In progress')",
    "complaints": "SELECT COUNT(*) FROM complaints WHERE status IN ('Pending','Under review')",
    "stock_items": "SELECT COUNT(*) FROM stock_items WHERE quantity<=min_level",
    "discipline": "SELECT COUNT(*) FROM discipline WHERE status='Open'",
}


def build_nav():
    if not g.user:
        return []
    if g.user["role"] not in STAFF:
        items = []
        for label, ep, icon_, who in PORTAL_NAV:
            if g.user["role"] in who:
                items.append(dict(label=label, url=url_for(ep), icon=icon_, active=request.endpoint == ep,
                                  badge=extras.portalx.unread_messages() if ep == "inbox" else 0))
        return [("My school", items)]
    out = {}
    for grp, label, target, icon, who in NAV:
        if "mod" in target:
            if not perm(target["mod"]):
                continue
            url = url_for("mod_list", key=target["mod"])
            badge = val(BADGES[target["mod"]]) if target["mod"] in BADGES else 0
            active = request.view_args and request.view_args.get("key") in (target["mod"], {
                "stock_items": "stock_txn", "assets": "asset_maintenance"}.get(target["mod"], target["mod"]))
        else:
            if g.user["role"] not in who:
                continue
            url = url_for(target["ep"])
            badge = extras.portalx.unread_messages() if target["ep"] == "inbox" else 0
            active = request.endpoint == target["ep"]
        out.setdefault(grp, []).append(dict(label=label, url=url, icon=icon, badge=badge, active=bool(active)))
    return [(label, out[g_]) for g_, label in GROUPS if g_ in out]


def crumb_group(nav):
    for label, items in nav:
        if any(i["active"] for i in items):
            return label
    return {"student_profile": "Records", "marks": "Exams", "results": "Exams", "report_view": "Reports"}.get(request.endpoint or "", "")


@app.context_processor
def inject():
    nav_ = build_nav()
    return dict(csrf_input=csrf_input, user=g.get("user"), S=settings(), school=g.get("school"),
                nav=nav_, crumb_group=crumb_group(nav_) if nav_ and g.get("user") and g.user["role"] in STAFF else "", badge_class=badge_class, today=TODAY(), ordinal=grading.ordinal,
                can=lambda k: perm(k) if g.get("user") else None,
                pw=lambda k: bool(g.get("user") and "w" in (perm(k) or "")))


# ------------------------------------------------------------------ schools, sign in, first-run setup
def slugify(text):
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:30]


def create_school(name, code, full_name, username, password, demo=False):
    """Makes a new school with its own database and an admin account. Raises ValueError with a friendly message."""
    name, full_name, username = (name or "").strip(), (full_name or "").strip(), (username or "").strip()
    code = slugify(code or name)
    if not name or not full_name:
        raise ValueError("Please fill in the school name and the admin's name.")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,29}", code):
        raise ValueError("School code: 2 to 30 lowercase letters, numbers or dashes.")
    if not re.fullmatch(r"[A-Za-z0-9._-]{3,30}", username):
        raise ValueError("Username: 3 to 30 letters, numbers, dots, dashes or underscores.")
    if len(password or "") < 6:
        raise ValueError("Choose a password of at least 6 characters.")
    if db.rone("SELECT 1 FROM schools WHERE code=?", (code,)):
        raise ValueError(f"The school code '{code}' is already taken. Try another.")
    rid = db.rrun("INSERT INTO schools(code, name, db_file) VALUES(?,?,?)", (code, name, f"schools/{code}.db"))
    row = db.rone("SELECT * FROM schools WHERE id=?", (rid,))
    path = db.school_path(row)
    db.init_db(path)
    con = db.connect(path)
    con.execute("INSERT INTO settings(key,value) VALUES('school_name',?)", (name,))
    con.execute("INSERT INTO users(full_name, username, password_hash, role, status) VALUES(?,?,?,?,?)",
                (full_name, username, generate_password_hash(password), "admin", "Active"))
    con.commit()
    if demo:
        import seed
        seed.load(con)
    con.close()
    return row


FAILS = {}


def _ip():
    return request.remote_addr or "?"


def blocked():
    now = time.time()
    FAILS[_ip()] = [t for t in FAILS.get(_ip(), []) if now - t < 600]
    return len(FAILS[_ip()]) >= 10


def active_schools():
    return db.rq("SELECT code, name FROM schools WHERE status='Active' ORDER BY name")


@app.route("/")
def home():
    if not db.rone("SELECT 1 FROM schools"):
        return redirect(url_for("setup"))
    return redirect(url_for("dashboard") if g.user else url_for("login"))


@app.route("/setup", methods=["GET", "POST"])
def setup():
    if db.rone("SELECT 1 FROM schools"):
        return redirect(url_for("login"))
    err = ""
    if request.method == "POST":
        f = request.form
        try:
            row = create_school(f.get("school"), f.get("code"), f.get("full_name"), f.get("username"), f.get("password", ""), bool(f.get("demo")))
            if not db.rone("SELECT 1 FROM platform_admins"):
                db.rrun("INSERT INTO platform_admins(username, password_hash) VALUES(?,?)",
                        (f["username"].strip(), generate_password_hash(f["password"])))
            flash("Your school is ready. Sign in with the account you just made.")
            resp = redirect(url_for("login"))
            resp.set_cookie("school_code", row["code"], max_age=60 * 60 * 24 * 365, samesite="Lax")
            return resp
        except ValueError as e:
            err = str(e)
    return render_template("setup.html", err=err)


@app.route("/login", methods=["GET", "POST"])
def login():
    if not db.rone("SELECT 1 FROM schools"):
        return redirect(url_for("setup"))
    schools = active_schools()
    code = (request.form.get("school") or request.args.get("school") or request.cookies.get("school_code") or "").strip().lower()
    if len(schools) == 1:
        code = schools[0]["code"]
    err = ""
    row = db.rone("SELECT * FROM schools WHERE code=? AND status='Active'", (code,)) if code else None
    if request.method == "POST":
        if blocked():
            err = "Too many failed attempts. Please wait 10 minutes and try again."
        else:
            u = None
            if row:
                db.use_school(row)
                u = one("SELECT * FROM users WHERE lower(username)=lower(?)", (request.form.get("username", "").strip(),))
            if u and u["status"] != "Inactive" and check_password_hash(u["password_hash"], request.form.get("password", "")):
                session.clear()
                session["school"], session["uid"] = row["code"], u["id"]
                session.permanent = True
                run("UPDATE users SET last_login=? WHERE id=?", (datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), u["id"]))
                g.user = u
                log("Signed in")
                FAILS.pop(_ip(), None)
                resp = redirect(safe_next(url_for("dashboard")))
                resp.set_cookie("school_code", row["code"], max_age=60 * 60 * 24 * 365, samesite="Lax")
                return resp
            FAILS.setdefault(_ip(), []).append(time.time())
            err = "That school code, username and password do not match."
    elif row:
        db.use_school(row)
    return render_template("login.html", err=err, schools=schools, code=code)


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("login"))


# ------------------------------------------------------------------ generic modules
def default_for(f):
    d = f["default"]
    s = settings()
    return {"today": TODAY(), "year": s["academic_year"], "term": s["term"], "class_max": s["class_max"],
            "exam_max": s["exam_max"], "me": g.user["id"] if g.user else ""}.get(d, "" if d is None else d)


def ref_options(refname, current=None):
    table, label, where, order = REFS[refname]
    rows = q(f"SELECT id, {label} AS label FROM {table} WHERE {where} ORDER BY {order}")
    opts = [(r["id"], r["label"]) for r in rows]
    if current and int(current) not in {o[0] for o in opts}:
        r = one(f"SELECT id, {label} AS label FROM {table} WHERE id=?", (current,))
        if r:
            opts.append((r["id"], r["label"]))
    return opts


def ref_labels(refname, ids):
    ids = [i for i in set(ids) if i]
    if not ids:
        return {}
    table, label, _, _ = REFS[refname]
    rows = q(f"SELECT id, {label} AS label FROM {table} WHERE id IN ({','.join('?' * len(ids))})", ids)
    return {r["id"]: r["label"] for r in rows}


def visible_fields(m):
    return [f for f in m["fields"] if f["sec"] != "hidden"]


def need(key, level="r"):
    m = MODULES.get(key) or abort(404)
    p = perm(key)
    if not p or (level == "w" and "w" not in p):
        abort(403)
    return m


def own_clause(m):
    """Teachers only see and change their own rows in modules that have an 'own' column."""
    if m.get("own") and g.user["role"] == "teacher":
        return f" AND t.{m['own']}={int(g.user['id'])}"
    return ""


def my_class_ids():
    """Classes a teacher may add pupils and subjects to: the ones they lead or already teach in."""
    if "my_classes" not in g:
        me = g.user["id"]
        g.my_classes = {r[0] for r in q(
            "SELECT id FROM classes WHERE class_teacher_id=? OR assistant_teacher_id=? "
            "UNION SELECT class_id FROM subjects WHERE teacher_id=? UNION SELECT class_id FROM timetable WHERE teacher_id=?", (me,) * 4)}
    return g.my_classes


def scoped(m):
    return bool(m.get("scope")) and g.user["role"] == "teacher"


def row_ok(m, row):
    return not scoped(m) or row[m["scope"]] in my_class_ids()


REF_MODULE = {"classes": "classes", "all_classes": "classes", "students": "students", "all_students": "students",
              "teachers": "teachers", "subjects": "subjects", "parents": "parents", "assets": "assets",
              "stock_items": "stock_items", "exams": "exams", "fee_structure": "fee_structure"}
REF_NOUN = {"classes": "class", "all_classes": "class", "students": "student", "all_students": "student", "teachers": "teacher",
            "subjects": "subject", "parents": "parent", "assets": "asset", "stock_items": "stock item", "exams": "exam",
            "fee_structure": "fee item", "users": "user", "staff": "staff member"}


TAB_EXPR = {"stock_state": "CASE WHEN t.quantity<=t.min_level THEN 'Low stock' ELSE 'In stock' END"}
EXTRA_HEAD = {"fee_balance": ("Fee balance", "money"), "strength": ("Students", "strength"), "classes": ("Classes", "int"),
              "subjects": ("Subjects", "int"), "children": ("Children", "int"), "riders": ("Pupils", "int")}


def module_query(key, m, args, with_tab=True):
    where, params = [m.get("base_where") or "1=1"], []
    for f in m["fields"]:
        v = args.get(f["name"])
        if v not in (None, "") and f["kind"] in ("ref", "select", "int", "text", "bool"):
            where.append(f"t.{f['name']}=?")
            params.append(v)
    qs = (args.get("q") or "").strip()
    if qs:
        cols = [f["name"] for f in m["fields"] if f["search"]]
        if cols:
            where.append("(" + " OR ".join(f"t.{c} LIKE ?" for c in cols) + ")")
            params += [f"%{qs}%"] * len(cols)
    where_no_tab, params_no_tab = list(where), list(params)
    tab = args.get("tab")
    tabcol = m.get("tabs")
    if tabcol and tab and with_tab:
        where.append(f"{TAB_EXPR.get(tabcol, 't.' + tabcol)}=?")
        params.append(tab)
    own = own_clause(m)
    return (" AND ".join(where) + own, params, " AND ".join(where_no_tab) + own, params_no_tab)


def build_rows(key, m, rows):
    cols = [f for f in m["fields"] if f["list"] and f["kind"] != "password"]
    maps = {f["name"]: ref_labels(f["ref"], [r[f["name"]] for r in rows]) for f in cols if f["kind"] == "ref"}
    out = []
    for r in rows:
        cells = []
        for f in cols:
            v, k = r[f["name"]], f["kind"]
            c = {"badge": ""}
            if k == "ref":
                c["t"] = maps[f["name"]].get(v, "")
            elif k == "money":
                c["t"] = money(v)
            elif k == "date":
                c["t"] = short_date(v)
            elif k == "bool":
                c["t"] = "Yes" if v else "No"
            elif k == "file":
                c["t"], c["href"] = ("View", url_for("upload", name=v)) if v else ("", "")
            else:
                c["t"] = "" if v is None else str(v)
            if f["badge"]:
                c["badge"] = badge_class(v)
            cells.append(c)
        for name in m.get("extra_cols", {}):
            kind = EXTRA_HEAD[name][1]
            v = r[name]
            if kind == "strength":
                cells.append({"t": f"{v} / {r['capacity']}", "badge": "a" if v >= r["capacity"] else ""})
            elif kind == "money":
                cells.append({"t": money(v), "badge": "r" if v > 0 else "g"})
            else:
                cells.append({"t": str(v), "badge": ""})
        out.append({"id": r["id"], "cells": cells, "raw": r, "w": row_ok(m, r),
                    "wd": row_ok(m, r) and g.user["role"] not in m.get("no_delete", ())})
    heads = [f["label"] for f in cols] + [EXTRA_HEAD[n][0] for n in m.get("extra_cols", {})]
    return heads, out


def row_links(key, row):
    """Extra per-row actions. ('link', url) opens a page; ('post', None) is a button."""
    r = row["raw"]
    L = {
        ("teachers", "schedule"): url_for("timetable", teacher_id=r["id"]),
        ("assets", "maint"): url_for("mod_list", key="asset_maintenance", asset_id=r["id"]),
        ("stock_items", "moves"): url_for("mod_list", key="stock_txn", item_id=r["id"]),
        ("exams", "schedule"): url_for("mod_list", key="exam_schedule", exam_id=r["id"]),
        ("exams", "marks"): url_for("exam_marks", eid=r["id"]),
        ("exams", "results"): url_for("exam_results", eid=r["id"]),
        ("payments", "receipt"): url_for("receipt", pid=r["id"]),
    }
    return L


@app.route("/m/<key>")
@staff_only
def mod_list(key):
    m = need(key)
    where, params, where_nt, params_nt = module_query(key, m, request.args)
    extra = "".join(f", {sql} AS {name}" for name, sql in m.get("extra_cols", {}).items())
    per = request.args.get("per", type=int) or 10
    per = per if per in (10, 25, 50, 100) else 10
    page = max(1, request.args.get("page", type=int) or 1)
    total = val(f"SELECT COUNT(*) FROM {m['table']} t WHERE {where}", params)
    pages = max(1, -(-total // per))
    page = min(page, pages)
    rows = q(f"SELECT t.*{extra} FROM {m['table']} t WHERE {where} ORDER BY {m['order']} LIMIT ? OFFSET ?",
             params + [per, (page - 1) * per])
    if request.args.get("csv"):
        return export_csv(key, m, where, params, extra)
    if request.args.get("pdf"):
        return export_pdf(key, m, where, params, extra)
    heads, view = build_rows(key, m, rows)
    tabs = []
    if m.get("tabs"):
        expr = TAB_EXPR.get(m["tabs"], "t." + m["tabs"])
        counts = {r[0]: r[1] for r in q(f"SELECT {expr}, COUNT(*) FROM {m['table']} t WHERE {where_nt} GROUP BY 1", params_nt)}
        order = next((f["opts"] for f in m["fields"] if f["name"] == m["tabs"] and f["opts"]), None) or sorted(counts)
        if m["tabs"] == "stock_state":
            order = ["In stock", "Low stock"]
        tabs = [("", "All", sum(counts.values()))] + [(o, o, counts.get(o, 0)) for o in order]
    filters = []
    for f in m["fields"]:
        if f["filter"] and f["kind"] in ("ref", "select"):
            opts = ref_options(f["ref"], request.args.get(f["name"])) if f["kind"] == "ref" else [(o, o) for o in f["opts"]]
            filters.append(dict(name=f["name"], label=f["label"], opts=opts, value=request.args.get(f["name"], "")))
    keep = {k: v for k, v in request.args.items() if k not in ("page", "per", "tab", "q", "csv", "pdf") and v}
    return render_template("list.html", m=m, key=key, heads=heads, rows=view, tabs=tabs, filters=filters, page=page,
                           pages=pages, per=per, total=total, tab=request.args.get("tab", ""), qs=request.args.get("q", ""),
                           keep=keep, row_links=row_links, w="w" in perm(key), add_ok="w" in perm(key) and not m.get("no_add"),
                           first_link="profile" if m.get("profile") else None)


def export_csv(key, m, where, params, extra):
    rows = q(f"SELECT t.*{extra} FROM {m['table']} t WHERE {where} ORDER BY {m['order']}", params)
    heads, view = build_rows(key, m, rows)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(heads)
    for r in view:
        w.writerow([c["t"] for c in r["cells"]])
    log("Exported", m["title"])
    return send_file(io.BytesIO(("\ufeff" + buf.getvalue()).encode("utf-8")), mimetype="text/csv", as_attachment=True,
                     download_name=f"{key}-{TODAY()}.csv")


def export_pdf(key, m, where, params, extra):
    rows = q(f"SELECT t.*{extra} FROM {m['table']} t WHERE {where} ORDER BY {m['order']}", params)
    heads, view = build_rows(key, m, rows)
    log("Downloaded PDF", m["title"])
    return pdf_response(m["title"], heads, [[c["t"] for c in r["cells"]] for r in view], note=f"{len(view)} records", name=key)


def pdf_response(title, heads, rows, totals=None, note="", name="report"):
    data = build_table_pdf(settings()["school_name"], title, heads, rows, totals, note)
    return send_file(io.BytesIO(data), mimetype="application/pdf", download_name=f"{name}-{TODAY()}.pdf")


# ---- forms
def school_uploads():
    d = os.path.join(UPLOADS, g.school["code"])
    os.makedirs(d, exist_ok=True)
    return d


def find_upload(name):
    if not name:
        return ""
    for folder in (school_uploads(), LEGACY_UPLOADS if g.school["code"] == "main" else None):
        if folder and os.path.exists(os.path.join(folder, name)):
            return os.path.join(folder, name)
    return ""


def save_upload(file):
    if not file or not file.filename:
        return ""
    ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
    if ext not in ALLOWED_UPLOADS:
        raise ValueError("That file type is not allowed. Use PDF, Word, PowerPoint, Excel or an image.")
    name = secrets.token_hex(16) + "." + ext
    file.save(os.path.join(school_uploads(), name))
    return name


def parse_form(m, form, files, row):
    data, errors = {}, []
    for f in visible_fields(m):
        n, k, label = f["name"], f["kind"], f["label"]
        raw = (form.get(n) or "").strip()
        if k == "file":
            try:
                up = save_upload(files.get(n))
            except ValueError as e:
                errors.append(str(e))
                up = ""
            data[n] = up or (row[n] if row else "")
            if f["req"] and not data[n]:
                errors.append(f"{label} is required.")
            continue
        if k == "password":
            if raw:
                if len(raw) < 6:
                    errors.append("Password must be at least 6 characters.")
                data["password_hash"] = generate_password_hash(raw)
            elif not row:
                errors.append("Password is required.")
            continue
        if k == "bool":
            data[n] = 1 if form.get(n) else 0
            continue
        if f["req"] and not raw:
            errors.append(f"{label} is required.")
        if k in ("text", "tel", "email"):
            data[n] = raw[:300]
        elif k == "textarea":
            data[n] = raw[:4000]
        elif k == "select":
            if raw and raw not in f["opts"]:
                errors.append(f"{label}: choose one of the options.")
                raw = ""
            data[n] = raw
        elif k == "date":
            if raw and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
                errors.append(f"{label} is not a valid date.")
                raw = ""
            data[n] = raw
        elif k == "time":
            data[n] = raw if re.fullmatch(r"\d{2}:\d{2}", raw) else ""
        elif k in ("int", "ref"):
            try:
                data[n] = int(raw) if raw else None
            except ValueError:
                errors.append(f"{label} must be a whole number.")
                data[n] = None
        elif k == "money":
            try:
                data[n] = round(float(raw.replace(",", "")), 2) if raw else 0
                if data[n] < 0:
                    raise ValueError
            except ValueError:
                errors.append(f"{label} must be an amount.")
                data[n] = 0
        else:
            data[n] = raw
        if k == "email" and raw and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", raw):
            errors.append(f"{label} is not a valid email address.")
    return data, errors


# ---- per-module rules
def v_users(key, m, data, row):
    e = []
    u = data.get("username", "")
    if u and not re.fullmatch(r"[A-Za-z0-9._-]{3,30}", u):
        e.append("Username: 3-30 letters, numbers, dots, dashes or underscores.")
    if u and one("SELECT 1 FROM users WHERE lower(username)=lower(?) AND id!=?", (u, row["id"] if row else 0)):
        e.append("That username is already taken.")
    if row and row["id"] == g.user["id"] and (data.get("role", "admin") != "admin" or data.get("status") == "Inactive"):
        e.append("You cannot remove your own admin access.")
    return e


def v_classes(key, m, data, row):
    if one("SELECT 1 FROM classes WHERE lower(name)=lower(?) AND lower(section)=lower(?) AND academic_year=? AND id!=?",
           (data["name"], data["section"], data["academic_year"], row["id"] if row else 0)):
        return ["Class name + section + academic year must be unique."]
    return []


def v_subjects(key, m, data, row):
    if one("SELECT 1 FROM subjects WHERE class_id=? AND lower(code)=lower(?) AND id!=?",
           (data["class_id"], data["code"], row["id"] if row else 0)):
        return ["That subject code is already used in this class."]
    return []


def v_timetable(key, m, data, row):
    me = row["id"] if row else 0
    e = []
    p = one("SELECT kind FROM periods WHERE number=?", (data["period"],))
    if not p or p["kind"] != "Lesson":
        return ["Pick a lesson period that exists. Edit the school periods to add or change them."]
    if one("SELECT 1 FROM timetable WHERE class_id=? AND day=? AND period=? AND id!=?",
           (data["class_id"], data["day"], data["period"], me)):
        e.append("That class already has a lesson in this period.")
    if data.get("teacher_id") and one("SELECT 1 FROM timetable WHERE teacher_id=? AND day=? AND period=? AND id!=?",
                                      (data["teacher_id"], data["day"], data["period"], me)):
        e.append("That teacher is already teaching another class in this period.")
    return e


def v_stock(key, m, data, row):
    if data.get("kind") == "OUT":
        have = val("SELECT quantity FROM stock_items WHERE id=?", (data["item_id"],))
        if (data.get("quantity") or 0) > have:
            return [f"Only {have} in stock."]
    if (data.get("quantity") or 0) <= 0:
        return ["Quantity must be more than zero."]
    return []


def v_payments(key, m, data, row):
    return ["Amount must be more than zero."] if not data.get("amount") else []


VALIDATE = {"users": v_users, "teachers": v_users, "classes": v_classes, "subjects": v_subjects,
            "timetable": v_timetable, "stock_txn": v_stock, "payments": v_payments}


def ensure_parent(sid):
    s = one("SELECT * FROM students WHERE id=?", (sid,))
    if not s or not s["parent_phone"]:
        return
    p = one("SELECT id FROM parents WHERE phone=?", (s["parent_phone"],))
    vals = (s["parent_name"], s["parent_relationship"], s["parent_phone"], s["parent_email"], s["parent_occupation"], s["address"])
    if p:
        run("UPDATE parents SET name=?, relationship=COALESCE(NULLIF(?,''),relationship), email=COALESCE(NULLIF(?,''),email) WHERE id=?",
            (s["parent_name"], s["parent_relationship"], s["parent_email"], p["id"]))
        pid = p["id"]
    else:
        pid = run("INSERT INTO parents(name, relationship, phone, email, occupation, address) VALUES(?,?,?,?,?,?)",
                  (vals[0], vals[1], vals[2], vals[3], vals[4], vals[5]))
    run("UPDATE students SET parent_id=? WHERE id=?", (pid, sid))


def after_save(key, m, rid, is_new, data):
    t = m["table"]
    if key == "students":
        if not data.get("admission_no"):
            n = val("SELECT COUNT(*) FROM students") + 1
            code = f"ADM{datetime.date.today().year}{n:04d}"
            while one("SELECT 1 FROM students WHERE admission_no=?", (code,)):
                n += 1
                code = f"ADM{datetime.date.today().year}{n:04d}"
            run("UPDATE students SET admission_no=? WHERE id=?", (code, rid))
        ensure_parent(rid)
    elif key == "classes" and not data.get("code"):
        run("UPDATE classes SET code=? WHERE id=?", (re.sub(r"[^A-Za-z0-9]", "", data["name"] + data["section"]).upper(), rid))
    elif key == "assets" and not data.get("asset_tag"):
        run("UPDATE assets SET asset_tag=? WHERE id=?", (f"AST-{rid:04d}", rid))
    elif key == "payments" and not data.get("receipt_no"):
        run("UPDATE payments SET receipt_no=? WHERE id=?", (f"RCP-{rid:06d}", rid))
    elif key == "stock_txn" and is_new:
        sign = 1 if data["kind"] == "IN" else -1
        run("UPDATE stock_items SET quantity=quantity+? WHERE id=?", (sign * data["quantity"], data["item_id"]))


def load_row(m, rid):
    r = one(f"SELECT * FROM {m['table']} t WHERE id=? AND {m.get('base_where') or '1=1'}{own_clause(m)}", (rid,))
    return r or abort(404)


def mod_form(key, rid):
    m = need(key, "w")
    row = load_row(m, rid) if rid else None
    if m.get("no_edit") and row:
        abort(403)
    if (row and not row_ok(m, row)) or (not row and m.get("no_add")):
        abort(403)
    fetch = request.headers.get("X-Fetch") == "1"
    errors, values = [], {}
    if request.method == "POST":
        data, errors = parse_form(m, request.form, request.files, row)
        if m.get("own") and g.user["role"] == "teacher":
            data[m["own"]] = g.user["id"]
        if scoped(m) and data.get(m["scope"]) not in my_class_ids():
            errors.append("You can only do this for classes you teach. Ask the admin to make you the class teacher or give you a subject there.")
        if key == "subjects" and g.user["role"] == "teacher" and not data.get("teacher_id"):
            data["teacher_id"] = g.user["id"]
        if not errors and key in VALIDATE:
            errors = VALIDATE[key](key, m, {**(dict(row) if row else {}), **data}, row)
        if not errors:
            data.update(m.get("base_defaults", {}) if not row else {})
            if row:
                sets = ", ".join(f"{c}=?" for c in data)
                run(f"UPDATE {m['table']} SET {sets} WHERE id=?", list(data.values()) + [rid])
                rid_, is_new = rid, False
            else:
                data["created_by"] = g.user["id"]
                cols = ", ".join(data)
                rid_ = run(f"INSERT INTO {m['table']}({cols}) VALUES({','.join('?' * len(data))})", list(data.values()))
                is_new = True
            after_save(key, m, rid_, is_new, data)
            if key == "exams" and data.get("status") == "Published" and (not row or row["status"] != "Published") and settings()["alert_results"] == "1":
                extras.portalx.notify_published(data["name"], data["class_id"])
            label = next((str(data.get(f['name'])) for f in m["fields"] if f["list"] and data.get(f["name"]) and f["kind"] in ("text", "textarea")), "")
            log(("Added " if is_new else "Edited ") + m["singular"], f"{m['title']}: {label}"[:150])
            dest = url_for("receipt", pid=rid_) if key == "payments" and is_new else safe_next(url_for("mod_list", key=key))
            flash(f"{m['singular'].capitalize()} {'added' if is_new else 'saved'}.")
            if fetch:
                return jsonify(ok=True, next=dest, msg=f"{m['singular'].capitalize()} {'added' if is_new else 'saved'}.")
            return redirect(dest)
        values = {f["name"]: request.form.get(f["name"], "") for f in m["fields"]}
    elif row:
        values = {f["name"]: row[f["name"]] if f["kind"] != "password" else "" for f in m["fields"]}
    else:
        values = {f["name"]: request.args.get(f["name"], default_for(f)) for f in m["fields"]}
    sections, cur = [], None
    for f in visible_fields(m):
        if f["sec"] or cur is None:
            cur = [f["sec"] or "Details", []]
            sections.append(cur)
        opts, empty = None, None
        if f["kind"] == "ref":
            opts = ref_options(f["ref"], values.get(f["name"]))
            if scoped(m) and f["name"] == m["scope"]:
                opts = [o for o in opts if o[0] in my_class_ids()]
            if not opts and f["req"]:
                mk = REF_MODULE.get(f["ref"])
                canadd = bool(mk and "w" in (perm(mk) or "") and not scoped(m))
                empty = dict(noun=REF_NOUN.get(f["ref"], f["label"].lower()), teacher=scoped(m),
                             url=url_for("mod_new", key=mk, next=request.args.get("next") or "") if canadd else "")
        if key == "timetable" and f["name"] == "day":
            opts = school_days()
        if key == "timetable" and f["name"] == "period":
            f = dict(f, kind="ref")
            opts = [(p["number"], f'{p["label"]} ({p["start_time"]}-{p["end_time"]})') for p in periods_list() if p["kind"] == "Lesson"]
        cur[1].append(dict(f, opts=opts if opts is not None else f["opts"], value=values.get(f["name"], ""), empty=empty))
    ctx = dict(m=m, key=key, sections=sections, errors=errors, row=row, next=request.args.get("next") or request.form.get("next") or "",
               action=url_for("mod_edit", key=key, rid=rid) if rid else url_for("mod_new", key=key))
    if fetch:
        html = render_template("_form.html", **ctx)
        return (jsonify(ok=False, html=html), 422) if request.method == "POST" else html
    return render_template("form_page.html", **ctx)


@app.route("/m/<key>/new", methods=["GET", "POST"])
@staff_only
def mod_new(key):
    return mod_form(key, None)


@app.route("/m/<key>/<int:rid>/edit", methods=["GET", "POST"])
@staff_only
def mod_edit(key, rid):
    return mod_form(key, rid)


@app.route("/m/<key>/<int:rid>/delete", methods=["POST"])
@staff_only
def mod_delete(key, rid):
    m = need(key, "w")
    row = load_row(m, rid)
    if g.user["role"] in m.get("no_delete", ()) or not row_ok(m, row):
        abort(403)
    for table, col, label in m.get("deps", []):
        n = val(f"SELECT COUNT(*) FROM {table} WHERE {col}=?", (rid,))
        if n:
            flash(f"Cannot delete: it still has {n} {label}. Remove or move them first.")
            return redirect(safe_next(url_for("mod_list", key=key)))
    if key in ("users", "teachers") and rid == g.user["id"]:
        flash("You cannot delete your own account.")
        return redirect(safe_next(url_for("mod_list", key=key)))
    if key == "students":
        for t in ("attendance", "report_remarks", "discipline", "activities", "documents"):
            run(f"DELETE FROM {t} WHERE student_id=?", (rid,))
        run("DELETE FROM users WHERE student_id=?", (rid,))
    if key == "stock_txn":
        sign = -1 if row["kind"] == "IN" else 1
        run("UPDATE stock_items SET quantity=quantity+? WHERE id=?", (sign * row["quantity"], row["item_id"]))
    run(f"DELETE FROM {m['table']} WHERE id=?", (rid,))
    log("Deleted " + m["singular"], m["title"])
    flash(f"{m['singular'].capitalize()} deleted.")
    return redirect(safe_next(url_for("mod_list", key=key)))


def new_login(role, ref_col, ref_id, username, full_name):
    pw = secrets.token_urlsafe(6)[:8]
    u = one(f"SELECT id FROM users WHERE {ref_col}=?", (ref_id,))
    if u:
        run("UPDATE users SET password_hash=?, status='Active' WHERE id=?", (generate_password_hash(pw), u["id"]))
        username = one("SELECT username FROM users WHERE id=?", (u["id"],))["username"]
    else:
        base, n = re.sub(r"[^A-Za-z0-9._-]", "", username.lower()) or role, 0
        un = base
        while one("SELECT 1 FROM users WHERE lower(username)=lower(?)", (un,)):
            n += 1
            un = f"{base}{n}"
        username = un
        run(f"INSERT INTO users(full_name, username, password_hash, role, status, {ref_col}) VALUES(?,?,?,?,?,?)",
            (full_name, username, generate_password_hash(pw), role, "Active", ref_id))
    return username, pw


@app.route("/m/<key>/<int:rid>/do/<action>", methods=["POST"])
@staff_only
def mod_action(key, rid, action):
    m = need(key, "w")
    row = load_row(m, rid)
    back = safe_next(url_for("mod_list", key=key))
    if key == "students" and action == "make_login":
        un, pw = new_login("student", "student_id", rid, row["admission_no"], row["full_name"])
        flash(f"Student login ready. Username: {un}  Password: {pw}  (shown once, please write it down)")
    elif key == "parents" and action == "make_login":
        un, pw = new_login("parent", "parent_id", rid, re.sub(r"\D", "", row["phone"]) or "parent", row["name"])
        flash(f"Parent login ready. Username: {un}  Password: {pw}  (shown once, please write it down)")
    elif key == "admissions" and action == "enrol":
        if row["status"] == "Enrolled":
            flash("Already enrolled.")
        else:
            sid = run("INSERT INTO students(full_name, gender, dob, class_id, previous_school, address, parent_name, parent_phone,"
                      " parent_email, status, admission_date, created_by) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                      (row["applicant_name"], row["gender"], row["dob"], row["class_id"], row["previous_school"], row["address"],
                       row["guardian_name"], row["guardian_phone"], row["email"], "Active", TODAY(), g.user["id"]))
            after_save("students", MODULES["students"], sid, True, {})
            run("UPDATE admissions SET status='Enrolled', student_id=? WHERE id=?", (sid, rid))
            log("Enrolled student", row["applicant_name"])
            flash(f"{row['applicant_name']} is now a student.")
            return redirect(url_for("mod_edit", key="students", rid=sid))
    elif key == "lesson_plans" and action == "approve":
        if g.user["role"] not in ("admin", "supervisor"):
            abort(403)
        run("UPDATE lesson_plans SET status='Approved' WHERE id=?", (rid,))
        flash("Lesson plan approved.")
    elif key == "documents" and action in ("verify", "reject"):
        run("UPDATE documents SET status=? WHERE id=?", ("Verified" if action == "verify" else "Rejected", rid))
        log(action.capitalize() + "ed document", row["title"])
        flash("Document " + ("verified." if action == "verify" else "rejected."))
    else:
        abort(404)
    return redirect(back)


@app.route("/uploads/<name>")
@login_required
def upload(name):
    if not re.fullmatch(r"[0-9a-f]{32}\.[a-z]{3,4}", name):
        abort(404)
    path = find_upload(name)
    if not path:
        abort(404)
    return send_file(path)


# ------------------------------------------------------------------ dashboards
def bars(data, w=560, h=150, color="g1"):
    """Server-drawn SVG bar chart: data = [(label, value)]."""
    top = max([v for _, v in data] + [1])
    n = max(len(data), 1)
    bw = w / n
    out = []
    for i, (lab, v) in enumerate(data):
        bh = (h - 22) * v / top
        out.append(dict(x=round(i * bw + bw * 0.15, 1), y=round(h - 18 - bh, 1), w=round(bw * 0.7, 1), h=round(max(bh, 0.5), 1),
                        cx=round(i * bw + bw / 2, 1), label=lab, v=v))
    return dict(w=w, h=h, bars=out, top=top, color=color)


def attendance_pct(start, end, class_id=None):
    sql = "SELECT COUNT(*), SUM(CASE WHEN status IN ('P','L') THEN 1 WHEN status='H' THEN 0.5 ELSE 0 END) FROM attendance WHERE date BETWEEN ? AND ?"
    args = [start, end]
    if class_id:
        sql += " AND class_id=?"
        args.append(class_id)
    r = one(sql, args)
    return round(100 * (r[1] or 0) / r[0], 1) if r[0] else None


@app.route("/dashboard")
@staff_only
def dashboard():
    t = TODAY()
    s = settings()
    me = g.user
    if me["role"] == "teacher":
        mine = q("SELECT c.*, (SELECT COUNT(*) FROM students s WHERE s.class_id=c.id AND s.status='Active') n FROM classes c "
                 "WHERE class_teacher_id=? OR assistant_teacher_id=? ORDER BY name", (me["id"], me["id"]))
        day = datetime.date.today().strftime("%A")
        lessons = q("SELECT tt.*, c.name || ' ' || c.section AS cls, s.name AS subject FROM timetable tt JOIN classes c ON c.id=tt.class_id "
                    "JOIN subjects s ON s.id=tt.subject_id WHERE tt.teacher_id=? AND tt.day=? ORDER BY tt.period", (me["id"], day))
        unmarked = [c for c in mine if not val("SELECT COUNT(*) FROM attendance WHERE class_id=? AND date=?", (c["id"], t))]
        plans = q("SELECT lp.*, c.name AS cls FROM lesson_plans lp JOIN classes c ON c.id=lp.class_id WHERE lp.teacher_id=? "
                  "AND lp.status IN ('Draft','Submitted') ORDER BY date LIMIT 5", (me["id"],))
        return render_template("dashboard_teacher.html", mine=mine, lessons=lessons, unmarked=unmarked, plans=plans,
                               periods={p["number"]: p for p in periods_list()}, exams=upcoming_exams(), notices=current_notices("Teachers"))
    kpi = dict(
        students=val("SELECT COUNT(*) FROM students WHERE status='Active'"),
        staff=val("SELECT COUNT(*) FROM users WHERE role='teacher' AND status='Active'"),
        classes=val("SELECT COUNT(*) FROM classes WHERE active=1"), subjects=val("SELECT COUNT(*) FROM subjects"),
        parents=val("SELECT COUNT(*) FROM parents"),
        today=val("SELECT SUM(amount) FROM payments WHERE date=?", (t,)),
        today_n=val("SELECT COUNT(*) FROM payments WHERE date=?", (t,)),
        outstanding=val("SELECT SUM(MAX(student_balance(id),0)) FROM students WHERE status='Active'"),
        owing=val("SELECT COUNT(*) FROM students WHERE status='Active' AND student_balance(id)>0"),
        att=attendance_pct(t, t), exams=val("SELECT COUNT(*) FROM exams WHERE status IN ('Scheduled','Ongoing')"),
        incidents=val("SELECT COUNT(*) FROM discipline WHERE status='Open'"))
    inc = val("SELECT SUM(amount) FROM payments WHERE date=?", (t,)) + val("SELECT SUM(amount) FROM transactions WHERE date=? AND kind='Income'", (t,))
    exp = val("SELECT SUM(amount) FROM transactions WHERE date=? AND kind='Expense'", (t,))
    items = [
        ("Overdue fees", kpi["owing"], "pupils owe fees", url_for("report_view", name="outstanding"), "r"),
        ("Pending admissions", val("SELECT COUNT(*) FROM admissions WHERE status='Pending'"), "to review", url_for("mod_list", key="admissions", tab="Pending"), "a"),
        ("Documents to verify", val("SELECT COUNT(*) FROM documents WHERE status='Pending'"), "pending", url_for("mod_list", key="documents", tab="Pending"), "a"),
        ("Low stock items", val("SELECT COUNT(*) FROM stock_items WHERE quantity<=min_level"), "to re-order", url_for("mod_list", key="stock_items", tab="Low stock"), "r"),
        ("Open complaints", val("SELECT COUNT(*) FROM complaints WHERE status IN ('Open','Under review')"), "to handle", url_for("mod_list", key="complaints"), "a"),
        ("Helpdesk tickets", val("SELECT COUNT(*) FROM helpdesk WHERE status IN ('Open','In progress')"), "open", url_for("mod_list", key="helpdesk"), "a"),
    ]
    days = [(datetime.date.today() - datetime.timedelta(days=i)).isoformat() for i in range(29, -1, -1)]
    paid = {r[0]: r[1] for r in q("SELECT date, SUM(amount) FROM payments WHERE date>=? GROUP BY date", (days[0],))}
    fee_chart = bars([(d[8:], paid.get(d, 0)) for d in days], 640, 160)
    d7 = [(datetime.date.today() - datetime.timedelta(days=i)) for i in range(6, -1, -1)]
    att_chart = bars([(d.strftime("%a"), attendance_pct(d.isoformat(), d.isoformat()) or 0) for d in d7], 360, 160, "g2")
    return render_template("dashboard.html", kpi=kpi, inc=inc, exp=exp, items=items, fee_chart=fee_chart, att_chart=att_chart,
                           notices=current_notices(), events=upcoming_events(), exams=upcoming_exams(),
                           recent=q("SELECT a.*, u.full_name FROM activity_log a LEFT JOIN users u ON u.id=a.user_id ORDER BY a.id DESC LIMIT 8"),
                           s=s)


def current_notices(aud=None):
    sql = "SELECT * FROM notices WHERE (expires='' OR expires>=?)"
    args = [TODAY()]
    if aud:
        sql += " AND audience IN ('Everyone', ?)"
        args.append(aud)
    return q(sql + " ORDER BY pinned DESC, date DESC, id DESC LIMIT 5", args)


def upcoming_events():
    return q("SELECT * FROM events WHERE COALESCE(NULLIF(end_date,''), start_date)>=? ORDER BY start_date LIMIT 6", (TODAY(),))


def upcoming_exams():
    return q("SELECT e.*, c.name AS cls FROM exams e LEFT JOIN classes c ON c.id=e.class_id "
             "WHERE e.status IN ('Scheduled','Ongoing') ORDER BY e.start_date LIMIT 5")


def periods_list():
    return q("SELECT * FROM periods ORDER BY number")


def school_days():
    days = [d for d in settings()["school_days"].split(",") if d in ALL_DAYS]
    return days or ALL_DAYS[:5]


# ------------------------------------------------------------------ attendance
ALL_DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
CODES = [("P", "Present"), ("A", "Absent"), ("L", "Late"), ("H", "Half day")]


def can_mark(cid):
    if g.user["role"] in ("admin", "clerk", "supervisor"):
        return True
    return bool(one("SELECT 1 FROM classes WHERE id=? AND (class_teacher_id=? OR assistant_teacher_id=?)", (cid, g.user["id"], g.user["id"]))
                or one("SELECT 1 FROM subjects WHERE class_id=? AND teacher_id=?", (cid, g.user["id"]))
                or one("SELECT 1 FROM timetable WHERE class_id=? AND teacher_id=?", (cid, g.user["id"])))


@app.route("/attendance", methods=["GET", "POST"])
@staff_only
def attendance():
    classes = q("SELECT id, name || ' ' || section AS label FROM classes WHERE active=1 ORDER BY name, section")
    cid = request.values.get("class_id", type=int) or (classes[0]["id"] if classes else None)
    date = request.values.get("date") or TODAY()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        date = TODAY()
    students = q("SELECT id, full_name, admission_no, roll_no FROM students WHERE class_id=? AND status='Active' ORDER BY full_name", (cid,)) if cid else []
    writable = bool(cid) and can_mark(cid)
    if request.method == "POST":
        if not writable:
            abort(403)
        before = {r["student_id"]: r["status"] for r in q("SELECT student_id, status FROM attendance WHERE class_id=? AND date=?", (cid, date))}
        on_leave = extras.leaves_on(date, cid)
        sent = 0
        for st in students:
            code = request.form.get(f"s{st['id']}")
            if code == "A" and before.get(st["id"]) != "A" and settings()["alert_absent"] == "1" and date == TODAY() and sent < 40 \
                    and on_leave.get(st["id"]) != "Approved":
                p = one("SELECT parent_name, parent_phone, full_name FROM students WHERE id=?", (st["id"],))
                if p["parent_phone"]:
                    extras.notify(p["parent_name"] or "Parent", p["parent_phone"],
                                  f"Dear {p['parent_name'] or 'Parent'}, {p['full_name']} was marked absent from school today. "
                                  f"If this is a mistake please call the school. {settings()['school_name']}")
                    sent += 1
            if code in dict(CODES):
                run("INSERT INTO attendance(student_id, class_id, date, status, remark, marked_by) VALUES(?,?,?,?,?,?) "
                    "ON CONFLICT(student_id, date) DO UPDATE SET status=excluded.status, remark=excluded.remark, class_id=excluded.class_id, marked_by=excluded.marked_by",
                    (st["id"], cid, date, code, request.form.get(f"r{st['id']}", "")[:120], g.user["id"]))
        log("Marked attendance", f"class {cid} on {date}")
        flash("Attendance saved.")
        return redirect(url_for("attendance", class_id=cid, date=date))
    marks = {r["student_id"]: r for r in q("SELECT * FROM attendance WHERE class_id=? AND date=?", (cid, date))}
    prev_date = val("SELECT MAX(date) FROM attendance WHERE class_id=? AND date<?", (cid, date), "")
    prev = {r["student_id"]: r["status"] for r in q("SELECT student_id, status FROM attendance WHERE class_id=? AND date=?", (cid, prev_date))} if prev_date else {}
    counts = {c: sum(1 for m_ in marks.values() if m_["status"] == c) for c, _ in CODES}
    return render_template("attendance.html", classes=classes, cid=cid, date=date, students=students, marks=marks, prev=prev,
                           prev_date=prev_date, counts=counts, codes=CODES, writable=writable, leaves=extras.leaves_on(date, cid) if cid else {})


@app.route("/attendance/report")
@staff_only
def attendance_report():
    classes = q("SELECT id, name || ' ' || section AS label FROM classes ORDER BY name, section")
    cid = request.args.get("class_id", type=int) or (classes[0]["id"] if classes else None)
    start = request.args.get("from") or (datetime.date.today() - datetime.timedelta(days=30)).isoformat()
    end = request.args.get("to") or TODAY()
    rows = q("SELECT s.id, s.full_name, s.admission_no, "
             "SUM(a.status='P') p, SUM(a.status='A') a, SUM(a.status='L') l, SUM(a.status='H') h, COUNT(a.id) n "
             "FROM students s LEFT JOIN attendance a ON a.student_id=s.id AND a.date BETWEEN ? AND ? "
             "WHERE s.class_id=? AND s.status='Active' GROUP BY s.id ORDER BY s.full_name", (start, end, cid))
    view = []
    for r in rows:
        pct = round(100 * ((r["p"] or 0) + (r["l"] or 0) + 0.5 * (r["h"] or 0)) / r["n"], 1) if r["n"] else None
        view.append(dict(r=r, pct=pct))
    if request.args.get("pdf"):
        cname = next((c["label"] for c in classes if c["id"] == cid), "")
        return pdf_response(f"Attendance {cname}: {start} to {end}", ["Pupil", "Present", "Absent", "Late", "Half day", "Days marked", "Attendance"],
                            [[x["r"]["full_name"], x["r"]["p"] or 0, x["r"]["a"] or 0, x["r"]["l"] or 0, x["r"]["h"] or 0, x["r"]["n"],
                              f"{x['pct']}%" if x["pct"] is not None else "-"] for x in view], name="attendance")
    return render_template("attendance_report.html", classes=classes, cid=cid, start=start, end=end, rows=view)


# ------------------------------------------------------------------ timetable
@app.route("/timetable")
@staff_only
def timetable():
    classes = q("SELECT id, name || ' ' || section AS label FROM classes WHERE active=1 ORDER BY name, section")
    teachers = q("SELECT id, full_name FROM users WHERE role='teacher' AND status='Active' ORDER BY full_name")
    tid = request.args.get("teacher_id", type=int)
    cid = None if tid else (request.args.get("class_id", type=int) or (classes[0]["id"] if classes else None))
    where, arg = ("tt.teacher_id=?", tid) if tid else ("tt.class_id=?", cid)
    rows = q("SELECT tt.*, s.name AS subject, u.full_name AS teacher, c.name || ' ' || c.section AS cls FROM timetable tt "
             "JOIN subjects s ON s.id=tt.subject_id LEFT JOIN users u ON u.id=tt.teacher_id JOIN classes c ON c.id=tt.class_id "
             f"WHERE {where}", (arg,))
    grid = {(r["day"], r["period"]): r for r in rows}
    return render_template("timetable.html", classes=classes, teachers=teachers, cid=cid, tid=tid, grid=grid, days=school_days(),
                           periods=periods_list(), w=bool(perm("timetable") and "w" in perm("timetable")),
                           pw=bool(perm("periods") and "w" in perm("periods")))


# ------------------------------------------------------------------ calendar
@app.route("/calendar")
@staff_only
def calendar():
    ym = request.args.get("month") or TODAY()[:7]
    try:
        y, mo = int(ym[:4]), int(ym[5:7])
        first = datetime.date(y, mo, 1)
    except (ValueError, IndexError):
        first = datetime.date.today().replace(day=1)
        y, mo = first.year, first.month
    last = datetime.date(y, mo, pycal.monthrange(y, mo)[1])
    items = []
    for e in q("SELECT * FROM events WHERE start_date<=? AND COALESCE(NULLIF(end_date,''), start_date)>=?", (last.isoformat(), first.isoformat())):
        items.append((e["start_date"], e["end_date"] or e["start_date"], e["title"], e["kind"], e["id"]))
    for e in q("SELECT * FROM exams WHERE start_date!='' AND start_date<=? AND COALESCE(NULLIF(end_date,''), start_date)>=?", (last.isoformat(), first.isoformat())):
        items.append((e["start_date"], e["end_date"] or e["start_date"], e["name"], "Exam", None))
    for e in q("SELECT * FROM ptm WHERE date BETWEEN ? AND ?", (first.isoformat(), last.isoformat())):
        items.append((e["date"], e["date"], e["title"], "Meeting", None))
    weeks = []
    for wk in pycal.Calendar(firstweekday=0).monthdatescalendar(y, mo):
        row = []
        for d in wk:
            iso = d.isoformat()
            row.append(dict(d=d, in_month=d.month == mo, today=iso == TODAY(),
                            items=[dict(title=i[2], kind=i[3], id=i[4]) for i in items if i[0] <= iso <= i[1]]))
        weeks.append(row)
    prev = (first - datetime.timedelta(days=1)).strftime("%Y-%m")
    nxt = (last + datetime.timedelta(days=1)).strftime("%Y-%m")
    return render_template("calendar.html", weeks=weeks, title=first.strftime("%B %Y"), prev=prev, nxt=nxt,
                           upcoming=upcoming_events(), w=bool(perm("events") and "w" in perm("events")))


# ------------------------------------------------------------------ finance
@app.route("/payments/<int:pid>/receipt")
@login_required
def receipt(pid):
    p = one("SELECT p.*, s.full_name, s.admission_no, c.name || ' ' || c.section AS cls, f.name AS fee, u.full_name AS clerk "
            "FROM payments p JOIN students s ON s.id=p.student_id LEFT JOIN classes c ON c.id=s.class_id "
            "LEFT JOIN fee_structure f ON f.id=p.fee_id LEFT JOIN users u ON u.id=p.created_by WHERE p.id=?", (pid,)) or abort(404)
    if g.user["role"] in STAFF:
        need("payments")
    elif not can_see_student(p["student_id"]) or (g.user["role"] == "student" and settings()["students_see_fees"] != "1"):
        abort(403)
    bal = val("SELECT student_balance(?)", (p["student_id"],))
    return render_template("receipt.html", p=p, balance=bal)


@app.route("/accounts")
@roles_required("admin", "clerk", "supervisor")
def accounts():
    start = request.args.get("from") or TODAY()
    end = request.args.get("to") or start
    pays = q("SELECT p.date, 'Income' AS kind, 'Fees' AS category, s.full_name || ' - ' || COALESCE(f.name,'Fees') AS description, "
             "p.amount, p.receipt_no AS reference, 'payment' AS src, p.id FROM payments p JOIN students s ON s.id=p.student_id "
             "LEFT JOIN fee_structure f ON f.id=p.fee_id WHERE p.date BETWEEN ? AND ?", (start, end))
    tx = q("SELECT date, kind, category, description, amount, reference, 'tx' AS src, id FROM transactions WHERE date BETWEEN ? AND ?", (start, end))
    entries = sorted([*pays, *tx], key=lambda r: (r["date"], r["id"]), reverse=True)
    inc = sum(r["amount"] for r in entries if r["kind"] == "Income")
    exp = sum(r["amount"] for r in entries if r["kind"] == "Expense")
    daily = {}
    for r in entries:
        d = daily.setdefault(r["date"], [0, 0])
        d[0 if r["kind"] == "Income" else 1] += r["amount"]
    if request.args.get("pdf"):
        cur = settings()["currency"]
        return pdf_response(f"Daily accounts {start} to {end}", ["Date", "Type", "Category", "Description", "Amount", "Reference"],
                            [[short_date(r["date"]), r["kind"], r["category"], r["description"], money(r["amount"]), r["reference"] or ""] for r in entries],
                            ["", "", "", f"Income {cur} {money(inc)}  ·  Expenses {cur} {money(exp)}", f"Net {money(inc - exp)}", ""], name="accounts")
    if request.args.get("csv"):
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["Date", "Type", "Category", "Description", "Amount", "Reference"])
        for r in entries:
            w.writerow([r["date"], r["kind"], r["category"], r["description"], r["amount"], r["reference"]])
        return send_file(io.BytesIO(("\ufeff" + buf.getvalue()).encode()), mimetype="text/csv", as_attachment=True, download_name=f"accounts-{start}-{end}.csv")
    return render_template("accounts.html", start=start, end=end, entries=entries, inc=inc, exp=exp, daily=sorted(daily.items(), reverse=True),
                           w=bool(perm("transactions") and "w" in perm("transactions")))


# ------------------------------------------------------------------ students: profile and portal
def can_see_student(sid):
    r = g.user["role"]
    if r in STAFF:
        return True
    if r == "student":
        return g.user["student_id"] == sid
    if r == "parent":
        return bool(one("SELECT 1 FROM students WHERE id=? AND parent_id=?", (sid, g.user["parent_id"])))
    return False


def student_results(sid):
    out = []
    pub = ""
    if g.user["role"] not in STAFF:
        if g.user["role"] == "student" and settings()["students_see_results"] != "1":
            return []
        pub = " AND e.status='Published'"
    for e in q("SELECT DISTINCT e.* FROM exams e JOIN marks m ON m.exam_id=e.id WHERE m.student_id=?" + pub + " ORDER BY e.id DESC", (sid,)):
        res = compute_results(e, sid)
        if res:
            out.append(dict(exam=e, res=res[0], n=res[1]))
    return out


@app.route("/students/<int:sid>")
@login_required
def student_profile(sid):
    if not can_see_student(sid):
        abort(403)
    st = one("SELECT s.*, c.name || ' ' || c.section AS cls, c.class_teacher_id, u.full_name AS class_teacher FROM students s "
             "LEFT JOIN classes c ON c.id=s.class_id LEFT JOIN users u ON u.id=c.class_teacher_id WHERE s.id=?", (sid,)) or abort(404)
    since = (datetime.date.today() - datetime.timedelta(days=60)).isoformat()
    att = q("SELECT date, status FROM attendance WHERE student_id=? AND date>=? ORDER BY date DESC", (sid, since))
    n = len(att)
    pct = round(100 * sum(1 if a["status"] in "PL" else 0.5 if a["status"] == "H" else 0 for a in att) / n, 1) if n else None
    s = settings()
    paid = q("SELECT p.*, f.name AS fee FROM payments p LEFT JOIN fee_structure f ON f.id=p.fee_id WHERE p.student_id=? ORDER BY p.date DESC, p.id DESC", (sid,))
    n_t = {"Term 1": 1, "Term 2": 2, "Term 3": 3}.get(s["term"], 1)
    items = q("SELECT * FROM fee_structure WHERE class_id IS NULL OR class_id=? ORDER BY name", (st["class_id"],))
    role = g.user["role"]
    route_ = one("SELECT * FROM transport_routes WHERE id=?", (st["transport_id"],)) if st["transport_id"] else None
    return render_template("student.html", route=route_, prog=extras.progress(sid), role=role,
                           show_fees=role != "student" or s["students_see_fees"] == "1",
                           show_remarks=role != "student" or s["students_see_remarks"] == "1",
                           can_dl=role == "parent" and s["parents_download_report"] == "1",
                           st=st, att=att[:30], pct=pct, n_att=n, paid=paid, results=student_results(sid),
                           balance=val("SELECT student_balance(?)", (sid,)), items=items, n_terms=n_t,
                           disc=q("SELECT * FROM discipline WHERE student_id=? ORDER BY date DESC", (sid,)),
                           acts=q("SELECT * FROM activities WHERE student_id=? ORDER BY date DESC", (sid,)),
                           docs=q("SELECT * FROM documents WHERE student_id=? ORDER BY id DESC", (sid,)),
                           staff=g.user["role"] in STAFF, w=bool(g.user["role"] in STAFF and perm("students") and "w" in perm("students")),
                           tt_url=url_for("timetable", class_id=st["class_id"]) if g.user["role"] in STAFF else "")


@app.route("/portal")
@login_required
def portal():
    r = g.user["role"]
    if r in STAFF:
        return redirect(url_for("dashboard"))
    if r == "student":
        kids = q("SELECT id FROM students WHERE id=?", (g.user["student_id"],))
    else:
        kids = q("SELECT id FROM students WHERE parent_id=? AND status='Active'", (g.user["parent_id"],))
    cards = []
    for k in kids:
        st = one("SELECT s.*, c.name || ' ' || c.section AS cls FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.id=?", (k["id"],))
        since = (datetime.date.today() - datetime.timedelta(days=60)).isoformat()
        res = student_results(st["id"])
        cards.append(dict(st=st, att=attendance_pct_student(st["id"], since), balance=val("SELECT student_balance(?)", (st["id"],)),
                          last=res[0] if res else None))
    for c in cards:
        c["alerts"] = extras.portal_alerts(c["st"])
        if r == "student" and settings()["students_see_fees"] != "1":
            c["balance"] = None
    aud = "Students" if r == "student" else "Parents"
    return render_template("portal.html", cards=cards, notices=current_notices(aud), events=upcoming_events())


def attendance_pct_student(sid, since):
    r = one("SELECT COUNT(*), SUM(CASE WHEN status IN ('P','L') THEN 1 WHEN status='H' THEN 0.5 ELSE 0 END) FROM attendance "
            "WHERE student_id=? AND date>=?", (sid, since))
    return round(100 * (r[1] or 0) / r[0], 1) if r[0] else None


# ------------------------------------------------------------------ exams, marks, results, report cards
def exam_students(e):
    return q("SELECT * FROM students WHERE class_id=? AND status='Active' ORDER BY full_name", (e["class_id"],))


def exam_subjects(e):
    return q("SELECT * FROM subjects WHERE class_id=? ORDER BY name", (e["class_id"],))


def cls_for_report(e):
    s = settings()
    c = one("SELECT * FROM classes WHERE id=?", (e["class_id"],))
    return {"school": s["school_name"], "year": e["academic_year"], "term": e["term"], "term_ending": e["term_end"] or s["term_end"],
            "next_term": e["next_term"] or s["next_term"],
            "case": {k: s[k] for k in s if k.startswith("rc_")}, "name": (c["name"] + " " + c["section"]).strip() if c else "", "class_max": e["class_max"],
            "exam_max": e["exam_max"], "days_open": 0, "bands": s["bands"]}


def compute_results(e, only_sid=None):
    """Returns (result dict for only_sid, count) or the full list when only_sid is None."""
    students, subjects = exam_students(e), exam_subjects(e)
    marks = {(r["student_id"], r["subject_id"]): (r["class_score"], r["exam_score"]) for r in q("SELECT * FROM marks WHERE exam_id=?", (e["id"],))}
    s = settings()
    rem = {r["student_id"]: r for r in q("SELECT * FROM report_remarks WHERE exam_id=?", (e["id"],))}
    start, end = s["term_start"] or "0000-00-00", s["term_end"] or "9999-12-31"
    att = {r["student_id"]: (r["p"], r["n"]) for r in q(
        "SELECT student_id, SUM(CASE WHEN status IN ('P','L') THEN 1 WHEN status='H' THEN 0.5 ELSE 0 END) p, COUNT(*) n FROM attendance "
        "WHERE class_id=? AND date BETWEEN ? AND ? GROUP BY student_id", (e["class_id"], start, end))}
    sts = []
    for st in students:
        r = rem.get(st["id"])
        a = att.get(st["id"], (None, None))
        sts.append({"id": st["id"], "name": st["full_name"], "photo": st["photo"], "admission_no": st["admission_no"],
                    "attendance": int(a[0]) if a[0] is not None else None, "attendance_total": a[1],
                    "conduct": r["conduct"] if r else "", "interest": r["interest"] if r else "",
                    "teacher_remark": r["teacher_remark"] if r else "", "head_remark": r["head_remark"] if r else "",
                    "promoted_to": r["promoted_to"] if r else ""})
    cls = cls_for_report(e)
    results = grading.build_results(cls, sts, subjects, marks) if sts and subjects else []
    if only_sid:
        for r in results:
            if r["student"]["id"] == only_sid:
                return r, len(results)
        return None
    return results, cls, subjects


@app.route("/results")
@staff_only
def results():
    return render_template("exam_pick.html", mode="results", exams=q("SELECT e.*, c.name || ' ' || c.section AS cls FROM exams e LEFT JOIN classes c ON c.id=e.class_id ORDER BY e.id DESC"))


@app.route("/halltickets")
@roles_required("admin", "clerk", "supervisor", "teacher")
def halltickets():
    return render_template("exam_pick.html", mode="hall", exams=q("SELECT e.*, c.name || ' ' || c.section AS cls FROM exams e LEFT JOIN classes c ON c.id=e.class_id ORDER BY e.id DESC"))


def teacher_subjects_ok(sub):
    if g.user["role"] in ("admin", "supervisor"):
        return True
    return sub["teacher_id"] == g.user["id"] or bool(one("SELECT 1 FROM classes WHERE id=? AND (class_teacher_id=? OR assistant_teacher_id=?)",
                                                       (sub["class_id"], g.user["id"], g.user["id"])))


@app.route("/exams/<int:eid>/marks", methods=["GET", "POST"])
@staff_only
def exam_marks(eid):
    need("exams")
    e = one("SELECT * FROM exams WHERE id=?", (eid,)) or abort(404)
    subjects = exam_subjects(e)
    sid = request.values.get("subject_id", type=int) or (subjects[0]["id"] if subjects else None)
    sub = next((x for x in subjects if x["id"] == sid), None)
    students = exam_students(e)
    writable = bool(sub) and teacher_subjects_ok(sub) and g.user["role"] != "clerk" and e["status"] != "Published"
    if request.method == "POST":
        if not writable:
            abort(403)
        bad = []
        for st in students:
            vals = []
            for field, mx in (("c", e["class_max"]), ("e", e["exam_max"])):
                raw = (request.form.get(f"{field}{st['id']}") or "").strip()
                if raw == "":
                    vals.append(None)
                    continue
                try:
                    v = float(raw)
                    if not 0 <= v <= mx:
                        raise ValueError
                    vals.append(v)
                except ValueError:
                    bad.append(st["full_name"])
                    vals.append(None)
            if vals[0] is None and vals[1] is None:
                run("DELETE FROM marks WHERE exam_id=? AND student_id=? AND subject_id=?", (eid, st["id"], sid))
            else:
                run("INSERT INTO marks(exam_id, student_id, subject_id, class_score, exam_score) VALUES(?,?,?,?,?) "
                    "ON CONFLICT(exam_id, student_id, subject_id) DO UPDATE SET class_score=excluded.class_score, exam_score=excluded.exam_score",
                    (eid, st["id"], sid, vals[0], vals[1]))
        log("Entered marks", f"{e['name']} / {sub['name']}")
        flash("Marks saved." + (f" Some scores were out of range and were skipped: {', '.join(bad[:4])}." if bad else ""))
        return redirect(url_for("exam_marks", eid=eid, subject_id=sid))
    got = {r["student_id"]: r for r in q("SELECT * FROM marks WHERE exam_id=? AND subject_id=?", (eid, sid))}
    return render_template("marks.html", e=e, subjects=subjects, sub=sub, students=students, got=got, writable=writable)


@app.route("/exams/<int:eid>/results")
@staff_only
def exam_results(eid):
    need("exams")
    e = one("SELECT e.*, c.name || ' ' || c.section AS cls FROM exams e LEFT JOIN classes c ON c.id=e.class_id WHERE e.id=?", (eid,)) or abort(404)
    out = compute_results(e)
    if not out:
        return render_template("results.html", e=e, results=[], subjects=[], cls={}, fail={}, avg={})
    results_, cls, subjects = out
    pass_pct = {s_["id"]: s_["pass_marks"] for s_ in subjects}
    mx = (e["class_max"] + e["exam_max"]) or 100
    avg = {}
    for s_ in subjects:
        vals = [r["rows"][i]["total"] for r in results_ for i, x in enumerate(subjects) if x["id"] == s_["id"] and r["rows"][i]["total"] is not None]
        avg[s_["id"]] = round(sum(vals) / len(vals), 1) if vals else None
    return render_template("results.html", e=e, results=sorted(results_, key=lambda r: r["position"]), subjects=subjects, cls=cls,
                           pass_pct=pass_pct, mx=mx, avg=avg, can_edit=g.user["role"] in ("admin", "supervisor", "teacher"))


@app.route("/exams/<int:eid>/remarks", methods=["GET", "POST"])
@roles_required("admin", "supervisor", "teacher")
def exam_remarks(eid):
    need("exams")
    e = one("SELECT e.*, c.name || ' ' || c.section AS cls FROM exams e LEFT JOIN classes c ON c.id=e.class_id WHERE e.id=?", (eid,)) or abort(404)
    students = exam_students(e)
    if request.method == "POST":
        for st in students:
            f = request.form
            vals = [f.get(f"{k}{st['id']}", "").strip()[:300] for k in ("conduct", "interest", "teacher_remark", "head_remark", "promoted_to")]
            run("INSERT INTO report_remarks(exam_id, student_id, conduct, interest, teacher_remark, head_remark, promoted_to) VALUES(?,?,?,?,?,?,?) "
                "ON CONFLICT(exam_id, student_id) DO UPDATE SET conduct=excluded.conduct, interest=excluded.interest, "
                "teacher_remark=excluded.teacher_remark, head_remark=excluded.head_remark, promoted_to=excluded.promoted_to", (eid, st["id"], *vals))
        flash("Report card remarks saved.")
        return redirect(url_for("exam_remarks", eid=eid))
    rem = {r["student_id"]: r for r in q("SELECT * FROM report_remarks WHERE exam_id=?", (eid,))}
    bands, avgs = {}, {}
    out = compute_results(e)
    if out:
        mx = (e["class_max"] + e["exam_max"]) or 100
        for r in out[0]:
            ps = [x["total"] * 100 / mx for x in r["rows"] if x["total"] is not None]
            if ps:
                v = sum(ps) / len(ps)
                avgs[r["student"]["id"]] = round(v, 1)
                bands[r["student"]["id"]] = ("Excellent (80% and above)" if v >= 80 else "Good (60 to 79%)" if v >= 60
                                             else "Average (45 to 59%)" if v >= 45 else "Needs help (below 45%)")
    bank = {}
    for b in q("SELECT kind, band, text FROM remark_bank ORDER BY id"):
        bank.setdefault(b["kind"], {}).setdefault(b["band"], []).append(b["text"])
    return render_template("remarks.html", e=e, students=students, rem=rem, bands=bands, avgs=avgs, bank=bank, can_bank=perm("remark_bank") == "rw")


def photo_path(st):
    p = st["photo"] if st["photo"] else ""
    return find_upload(p) if p and p.rsplit(".", 1)[-1] in ("jpg", "jpeg", "png", "gif", "webp") else ""


@app.route("/exams/<int:eid>/report.pdf")
@staff_only
def report_pdf(eid):
    need("exams")
    e = one("SELECT * FROM exams WHERE id=?", (eid,)) or abort(404)
    out = compute_results(e)
    if not out:
        flash("Enter marks first: this exam has no results yet.")
        return redirect(url_for("exam_results", eid=eid))
    results_, cls, _ = out
    if not results_:
        flash("Enter marks first: this exam has no results yet.")
        return redirect(url_for("exam_results", eid=eid))
    only = request.args.get("student_id", type=int)
    if only:
        results_ = [r for r in results_ if r["student"]["id"] == only]
    results_ = sorted(results_, key=lambda r: r["student"]["name"])
    pdf = build_pdf(cls, results_, len(out[0]), lambda st: photo_path(st))
    log("Printed report cards", e["name"])
    return send_file(io.BytesIO(pdf), mimetype="application/pdf", download_name=f"report-cards-{e['id']}.pdf")


@app.route("/exams/<int:eid>/hall.pdf")
@roles_required("admin", "clerk", "supervisor", "teacher")
def hall_pdf(eid):
    need("exams")
    e = one("SELECT * FROM exams WHERE id=?", (eid,)) or abort(404)
    studs = exam_students(e)
    only = request.args.get("student_id", type=int)
    if only:
        studs = [s_ for s_ in studs if s_["id"] == only]
    papers = q("SELECT x.*, s.name AS subject FROM exam_schedule x JOIN subjects s ON s.id=x.subject_id WHERE x.exam_id=? ORDER BY x.date, x.start_time", (eid,))
    if not studs:
        flash("This class has no active students yet.")
        return redirect(url_for("halltickets"))
    c = one("SELECT name || ' ' || section AS n FROM classes WHERE id=?", (e["class_id"],))
    pdf = build_hall_tickets(settings()["school_name"], e, c["n"] if c else "", studs, papers, lambda st: photo_path(st))
    log("Printed hall tickets", e["name"])
    return send_file(io.BytesIO(pdf), mimetype="application/pdf", download_name=f"hall-tickets-{e['id']}.pdf")


# ------------------------------------------------------------------ reports
REPORTS = [("fees", "Fee collection", "wallet", "Payments received between two dates, by class and method."),
           ("outstanding", "Outstanding fees", "alert", "Every pupil who owes fees, with the amount."),
           ("strength", "Class strength", "school", "Pupils per class, boys and girls, against capacity."),
           ("attendance", "Attendance", "check-square", "Attendance percentage per pupil for a class."),
           ("performance", "Exam performance", "award", "Class averages and top pupils for an exam.")]


@app.route("/reports")
@roles_required("admin", "clerk", "supervisor")
def reports():
    return render_template("reports.html", reports=REPORTS)


@app.route("/reports/<name>")
@roles_required("admin", "clerk", "supervisor")
def report_view(name):
    a = request.args
    cls_opts = [(c["id"], c["label"]) for c in q("SELECT id, name || ' ' || section AS label FROM classes ORDER BY name, section")]
    filters, heads, rows, totals, title, note = [], [], [], None, dict((r[0], r[1]) for r in REPORTS).get(name) or abort(404), ""
    if name == "attendance":
        return redirect(url_for("attendance_report"))
    if name == "fees":
        start = a.get("from") or (datetime.date.today() - datetime.timedelta(days=30)).isoformat()
        end = a.get("to") or TODAY()
        cid = a.get("class_id", type=int)
        filters = [dict(name="from", label="From", kind="date", value=start), dict(name="to", label="To", kind="date", value=end),
                   dict(name="class_id", label="Class", kind="select", opts=cls_opts, value=cid or "")]
        sql = ("SELECT p.date, p.receipt_no, s.full_name, c.name || ' ' || c.section AS cls, COALESCE(f.name,'') AS fee, p.method, p.amount "
               "FROM payments p JOIN students s ON s.id=p.student_id LEFT JOIN classes c ON c.id=s.class_id LEFT JOIN fee_structure f ON f.id=p.fee_id "
               "WHERE p.date BETWEEN ? AND ?" + (" AND s.class_id=?" if cid else "") + " ORDER BY p.date DESC, p.id DESC")
        data = q(sql, [start, end] + ([cid] if cid else []))
        heads = ["Date", "Receipt", "Pupil", "Class", "Fee", "Method", "Amount"]
        rows = [[short_date(r["date"]), r["receipt_no"], r["full_name"], r["cls"], r["fee"], r["method"], money(r["amount"])] for r in data]
        by = {}
        for r in data:
            by[r["method"]] = by.get(r["method"], 0) + r["amount"]
        note = "  ·  ".join(f"{k}: {settings()['currency']} {money(v)}" for k, v in sorted(by.items()))
        totals = ["", "", "", "", "", "Total", money(sum(r["amount"] for r in data))]
    elif name == "outstanding":
        cid = a.get("class_id", type=int)
        filters = [dict(name="class_id", label="Class", kind="select", opts=cls_opts, value=cid or "")]
        data = q("SELECT s.full_name, s.admission_no, c.name || ' ' || c.section AS cls, s.parent_name, s.parent_phone, student_balance(s.id) AS bal "
                 "FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.status='Active'" + (" AND s.class_id=?" if cid else "") +
                 " AND student_balance(s.id)>0 ORDER BY bal DESC", [cid] if cid else [])
        heads = ["Pupil", "Admission no.", "Class", "Parent", "Phone", "Balance"]
        rows = [[r["full_name"], r["admission_no"], r["cls"], r["parent_name"], r["parent_phone"], money(r["bal"])] for r in data]
        totals = ["", "", "", "", "Total", money(sum(r["bal"] for r in data))]
    elif name == "strength":
        data = q("SELECT c.name || ' ' || c.section AS cls, c.capacity, u.full_name AS teacher, "
                 "SUM(s.gender='Male') b, SUM(s.gender='Female') gl, COUNT(s.id) n FROM classes c LEFT JOIN students s ON s.class_id=c.id AND s.status='Active' "
                 "LEFT JOIN users u ON u.id=c.class_teacher_id GROUP BY c.id ORDER BY c.name, c.section")
        heads = ["Class", "Class teacher", "Boys", "Girls", "Total", "Capacity"]
        rows = [[r["cls"], r["teacher"] or "", r["b"] or 0, r["gl"] or 0, r["n"], r["capacity"]] for r in data]
        totals = ["Total", "", sum(r[2] for r in rows), sum(r[3] for r in rows), sum(r[4] for r in rows), sum(r[5] or 0 for r in rows)]
    elif name == "performance":
        exams = q("SELECT id, name FROM exams ORDER BY id DESC")
        eid = a.get("exam_id", type=int) or (exams[0]["id"] if exams else None)
        filters = [dict(name="exam_id", label="Exam", kind="select", opts=[(x["id"], x["name"]) for x in exams], value=eid or "")]
        e = one("SELECT * FROM exams WHERE id=?", (eid,)) if eid else None
        out = compute_results(e) if e else None
        if out:
            res, _, subjects = out
            heads = ["Position", "Pupil", "Class score", "Exam score", "Total"]
            rows = [[ordinal_(r["position"]), r["student"]["name"], f"{r['class_total']:g}", f"{r['exam_total']:g}", f"{r['total']:g}"] for r in sorted(res, key=lambda r: r["position"])]
            note = f"{len(res)} pupils, {len(subjects)} subjects"
    if a.get("pdf") and heads:
        return pdf_response(title, heads, rows, totals, note, name)
    if a.get("csv"):
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(heads)
        w.writerows(rows)
        if totals:
            w.writerow(totals)
        return send_file(io.BytesIO(("\ufeff" + buf.getvalue()).encode()), mimetype="text/csv", as_attachment=True, download_name=f"{name}-{TODAY()}.csv")
    return render_template("report.html", name=name, title=title, filters=filters, heads=heads, rows=rows, totals=totals, note=note,
                           s=settings())


ordinal_ = grading.ordinal


# ------------------------------------------------------------------ settings, account, activity log
SETTING_FIELDS = [
    ("School", [("school_name", "School name", "text"), ("address", "Address", "text"), ("phone", "Phone", "text"),
                ("email", "Email", "text"), ("motto", "Motto", "text")]),
    ("Academic calendar", [("academic_year", "Academic year (e.g. 2026/2027)", "text"), ("term", "Current term", "select"),
                           ("term_start", "Term begins", "date"), ("term_end", "Vacation date (term ends)", "date"),
                           ("next_term", "Resumption date (next term begins)", "date")]),
    ("Money and grading", [("currency", "Currency symbol", "text"), ("class_max", "Class score out of", "int"),
                           ("exam_max", "Exam score out of", "int")]),
]


@app.route("/settings", methods=["GET", "POST"])
@roles_required("admin")
def settings_page():
    s = settings()
    if request.method == "POST":
        f = request.form
        for _, fields in SETTING_FIELDS:
            for k, _, kind in fields:
                v = (f.get(k) or "").strip()[:200]
                if kind == "int":
                    v = v if v.isdigit() and 0 < int(v) <= 200 else s[k]
                if kind == "date" and v and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
                    v = ""
                if kind == "select" and v not in ("Term 1", "Term 2", "Term 3"):
                    v = s[k]
                db.set_setting(k, v)
        bands = f.get("bands", "")
        if grading.parse_bands(bands):
            db.set_setting("bands", bands[:1000])
        days = [d for d in ALL_DAYS if d in f.getlist("school_days")]
        if days:
            db.set_setting("school_days", ",".join(days))
        db.set_setting("online_admissions", "1" if f.get("online_admissions") else "0")
        for k in ("rc_all", "rc_title", "rc_school", "rc_name", "rc_labels", "rc_details", "rc_headings", "rc_subjects", "rc_remarks", "rc_sections", "rc_comments"):
            if f.get(k) in ("default", "upper", "lower", "title"):
                db.set_setting(k, f[k])
        for k in ("students_see_results", "students_see_remarks", "students_see_fees", "parents_download_report", "alert_absent", "alert_results"):
            db.set_setting(k, "1" if f.get(k) else "0")
        if f.get("sms_provider") in ("test", "arkesel"):
            db.set_setting("sms_provider", f["sms_provider"])
        for k in ("sms_key", "sms_sender"):
            db.set_setting(k, f.get(k, "").strip()[:100])
        for k in ("ssnit_employee", "ssnit_employer"):
            try:
                db.set_setting(k, str(min(max(float(f.get(k, "")), 0), 50)))
            except ValueError:
                pass
        db.set_setting("core_keywords", f.get("core_keywords", "")[:200])
        import extras
        for k, lim in (("paye_bands", 1000), ("bece_bands", 600), ("wassce_bands", 600)):
            txt = f.get(k, "")
            if k == "paye_bands" or extras.parse_grade_bands(txt):
                db.set_setting(k, txt[:lim])
        log("Changed settings")
        flash("Settings saved.")
        return redirect(url_for("settings_page"))
    return render_template("settings.html", groups=SETTING_FIELDS, terms=["Term 1", "Term 2", "Term 3"], all_days=ALL_DAYS, case_groups=rpt.CASE_GROUPS)


@app.route("/account", methods=["GET", "POST"])
@login_required
def account():
    err = ""
    if request.method == "POST":
        f = request.form
        if f.get("new_password"):
            if not check_password_hash(g.user["password_hash"], f.get("current_password", "")):
                err = "Your current password is not correct."
            elif len(f["new_password"]) < 6:
                err = "The new password needs at least 6 characters."
            else:
                run("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(f["new_password"]), g.user["id"]))
        if not err:
            run("UPDATE users SET full_name=?, email=?, mobile=? WHERE id=?",
                (f.get("full_name", "").strip() or g.user["full_name"], f.get("email", "").strip()[:100], f.get("mobile", "").strip()[:30], g.user["id"]))
            flash("Your account was updated.")
            return redirect(url_for("account"))
    return render_template("account.html", err=err)


@app.route("/activity")
@roles_required("admin")
def activity():
    qs = request.args.get("q", "").strip()
    rows = q("SELECT a.*, u.full_name FROM activity_log a LEFT JOIN users u ON u.id=a.user_id WHERE a.action LIKE ? OR a.detail LIKE ? OR u.full_name LIKE ? "
             "ORDER BY a.id DESC LIMIT 300", (f"%{qs}%",) * 3)
    return render_template("activity.html", rows=rows, qs=qs)


# ------------------------------------------------------------------ errors
@app.errorhandler(403)
def forbidden(_e):
    return render_template("error.html", code=403, msg="You do not have access to this page."), 403


@app.errorhandler(404)
def missing(_e):
    return render_template("error.html", code=404, msg="That page does not exist."), 404


@app.errorhandler(400)
def bad(_e):
    return render_template("error.html", code=400, msg="That form expired. Go back, refresh and try again."), 400


@app.errorhandler(413)
def too_big(_e):
    return render_template("error.html", code=413, msg="That file is too large (8 MB maximum)."), 413

import extras  # noqa: E402  (needs the helpers above)
extras.register(app, dict(staff_only=staff_only, login_required=login_required, roles_required=roles_required, TODAY=TODAY, log=log,
                          compute_results=compute_results, pdf_response=pdf_response, money=money, _ip=_ip, FAILS=FAILS, blocked=blocked,
                          create_school=create_school, active_schools=active_schools, MODULES=MODULES, can_see_student=can_see_student, build_pdf=build_pdf,
                          photo_path=photo_path, school_days=school_days, periods_list=periods_list,
                          perm=perm, my_class_ids=my_class_ids))

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "seed":
        import seed
        con = db._connect()
        seed.load(con)
        print("Demo data loaded. Sign in as admin / admin123")
    else:
        app.run(debug=bool(os.environ.get("DEBUG")), port=int(os.environ.get("PORT", 5000)))
