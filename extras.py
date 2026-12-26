"""Bigger features that are more than a list and a form: SMS, insights, BECE/WASSCE aggregates, payroll,
online admissions, the library page, the platform (many schools) page and backups.

Routes are collected here and attached to the app by register(), which also receives the app's helpers.
"""
import csv
import datetime
import io
import os
import re
import secrets
import sqlite3
import tempfile
import time
import urllib.parse
import urllib.request

from flask import abort, flash, g, redirect, render_template, request, send_file, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

import db
from db import one, q, run, settings, val

ROUTES = []


def route(path, roles="staff", **kw):
    """roles: None (public), 'login', 'staff' or a tuple of role names."""
    def deco(fn):
        ROUTES.append((path, fn, roles, kw))
        return fn
    return deco


def register(app, helpers):
    globals().update(helpers)
    for path, fn, roles, kw in ROUTES:
        view = fn
        if roles == "staff":
            view = staff_only(fn)
        elif roles == "login":
            view = login_required(fn)
        elif isinstance(roles, tuple):
            view = roles_required(*roles)(fn)
        elif callable(roles):
            view = roles(fn)
        app.add_url_rule(path, endpoint=fn.__name__, view_func=view, **kw)


def pct_of(total, e):
    mx = (e["class_max"] + e["exam_max"]) or 100
    return None if total is None else round(100 * total / mx, 1)


# ================================================================== SMS
def norm_phone(p):
    d = re.sub(r"\D", "", p or "")
    if d.startswith("233") and len(d) == 12:
        return d
    if d.startswith("0") and len(d) == 10:
        return "233" + d[1:]
    if len(d) == 9:
        return "233" + d
    return ""


def send_sms(phone, message):
    """Returns (status, detail). Status is Sent, Failed or Test."""
    s = settings()
    p = norm_phone(phone)
    if not p:
        return "Failed", "Not a valid Ghana phone number"
    if s["sms_provider"] == "test" or not s["sms_key"]:
        return "Test", "Test mode: nothing was sent to a phone. Add a provider and key in Settings."
    if s["sms_provider"] == "arkesel":
        url = "https://sms.arkesel.com/sms/api?" + urllib.parse.urlencode(
            {"action": "send-sms", "api_key": s["sms_key"], "to": p, "from": (s["sms_sender"] or s["school_name"])[:11], "sms": message})
        try:
            body = urllib.request.urlopen(url, timeout=15).read().decode("utf-8", "replace")[:300]
        except Exception as e:  # network down, bad key, etc.
            return "Failed", str(e)[:200]
        return ("Sent" if '"ok"' in body.lower() or "success" in body.lower() else "Failed"), body
    return "Failed", "Unknown SMS provider"


def notify(name, phone, text):
    """Send one message and write it to the history. Never raises."""
    try:
        st, detail = send_sms(phone, text)
        run("INSERT INTO sms_log(created, to_name, phone, message, status, detail, created_by) VALUES(?,?,?,?,?,?,?)",
            (datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), name, phone, text, st, detail, g.user["id"] if g.get("user") else None))
        return st
    except Exception:
        return "Failed"


def sms_audience(kind, f):
    """Returns [(name, phone, vars)] for the chosen audience."""
    out = []
    base = ("SELECT s.id, s.full_name, s.parent_name, s.parent_phone, c.name || ' ' || c.section AS cls, student_balance(s.id) AS bal "
            "FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.status='Active'")
    rows = []
    if kind == "class":
        rows = q(base + " AND s.class_id=?", (f.get("class_id", type=int) or 0,))
    elif kind == "owing":
        rows = [r for r in q(base) if r["bal"] > 0]
    elif kind == "absent":
        d = f.get("date") or TODAY()
        rows = q(base + " AND s.id IN (SELECT student_id FROM attendance WHERE date=? AND status='A')", (d,))
    elif kind == "all":
        rows = q(base)
    elif kind == "staff":
        for u in q("SELECT full_name, mobile FROM users WHERE role IN ('teacher','clerk','supervisor','admin') AND status='Active' AND mobile!=''"):
            out.append((u["full_name"], u["mobile"], {"parent": u["full_name"], "student": "", "balance": "", "class": ""}))
        return out
    elif kind == "one":
        return [(f.get("number", "").strip(), f.get("number", "").strip(), {"parent": "", "student": "", "balance": "", "class": ""})]
    for r in rows:
        out.append((r["parent_name"] or "Parent", r["parent_phone"],
                    {"parent": r["parent_name"] or "Parent", "student": r["full_name"], "balance": f"{settings()['currency']} {r['bal']:,.2f}", "class": r["cls"] or ""}))
    return out


def fill(msg, v):
    for k, x in v.items():
        msg = msg.replace("{" + k + "}", str(x))
    return msg.replace("{school}", settings()["school_name"])


@route("/sms", roles=("admin", "clerk", "supervisor"), methods=["GET", "POST"])
def sms():
    classes = q("SELECT id, name || ' ' || section AS label FROM classes ORDER BY name, section")
    f = request.form if request.method == "POST" else request.args
    preset = request.args.get("preset") if request.method == "GET" else ""
    kind = f.get("audience") or {"fees": "owing", "absent": "absent"}.get(preset, "class")
    msg = (f.get("message") or "").strip() or {
        "fees": "Dear {parent}, {student} ({class}) has a fee balance of {balance}. Please pay at the head teacher's office. Thank you. {school}",
        "absent": "Dear {parent}, {student} was absent from school on " + TODAY() + ". Please let the class teacher know the reason. {school}"}.get(preset, "")
    audience = sms_audience(kind, f) if (request.method == "POST" or f.get("audience") or preset) else []
    result = None
    if request.method == "POST" and f.get("go") == "send":
        if g.user["role"] == "supervisor":
            abort(403)
        if not msg:
            flash("Write a message first.")
        elif not audience:
            flash("There is nobody to send to for that choice.")
        elif len(audience) > 300:
            flash("Please send to 300 people or fewer at a time.")
        else:
            counts = {}
            seen = set()
            for name, phone, v in audience:
                text = fill(msg, v)
                if (phone, text) in seen:
                    continue
                seen.add((phone, text))
                st, detail = send_sms(phone, text)
                counts[st] = counts.get(st, 0) + 1
                run("INSERT INTO sms_log(created, to_name, phone, message, status, detail, created_by) VALUES(?,?,?,?,?,?,?)",
                    (datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), name, phone, text, st, detail, g.user["id"]))
            log("Sent SMS", f"{sum(counts.values())} messages")
            flash("Done: " + ", ".join(f"{n} {k.lower()}" for k, n in counts.items()) + ". See the message history for details.")
            return redirect(url_for("sms"))
    sample = fill(msg, audience[0][2]) if audience and msg else ""
    return render_template("sms.html", classes=classes, kind=kind, msg=msg, audience=audience, sample=sample, f=f,
                           provider=settings()["sms_provider"], keyed=bool(settings()["sms_key"]),
                           sent_today=val("SELECT COUNT(*) FROM sms_log WHERE created LIKE ?", (TODAY() + "%",)),
                           can_send=g.user["role"] != "supervisor")


# ================================================================== insights (rules and statistics, no AI service)
def class_insights(cid, eid=None):
    exams = q("SELECT DISTINCT e.* FROM exams e JOIN marks m ON m.exam_id=e.id WHERE e.class_id=? ORDER BY e.id DESC", (cid,))
    if not exams:
        return None
    e = next((x for x in exams if x["id"] == eid), exams[0])
    prev = next((x for x in exams if x["id"] < e["id"]), None)
    res, cls, subjects = compute_results(e)
    if not res:
        return None
    mx = (e["class_max"] + e["exam_max"]) or 100
    pass_pct = {s["name"]: s["pass_marks"] for s in subjects}
    prev_avg = {}
    if prev:
        pres, _, _ = compute_results(prev)
        for r in pres:
            ps = [x["total"] * 100 / ((prev["class_max"] + prev["exam_max"]) or 100) for x in r["rows"] if x["total"] is not None]
            if ps:
                prev_avg[r["student"]["id"]] = sum(ps) / len(ps)
    since = (datetime.date.today() - datetime.timedelta(days=30)).isoformat()
    att = {r["student_id"]: r["p"] for r in q(
        "SELECT student_id, 100.0*SUM(CASE WHEN status IN ('P','L') THEN 1 WHEN status='H' THEN 0.5 ELSE 0 END)/COUNT(*) p "
        "FROM attendance WHERE class_id=? AND date>=? GROUP BY student_id", (cid, since))}
    people, sub_sum = [], {s["name"]: [] for s in subjects}
    for r in res:
        ps = {x["subject"]: x["total"] * 100 / mx for x in r["rows"] if x["total"] is not None}
        for k, v in ps.items():
            sub_sum[k].append(v)
        if not ps:
            continue
        avg = sum(ps.values()) / len(ps)
        failing = [k for k, v in ps.items() if v < pass_pct.get(k, 40)]
        weakest = min(ps, key=ps.get)
        score, why = 0, []
        if failing:
            score += min(len(failing), 3) * 2 - (1 if len(failing) == 1 else 0)
            why.append("Below pass mark in " + ", ".join(failing))
        a = att.get(r["student"]["id"])
        if a is not None and a < 80:
            score += 2
            why.append(f"Attendance is {a:.0f}% over the last 30 days")
        elif a is not None and a < 90:
            score += 1
            why.append(f"Attendance is {a:.0f}% (watch)")
        d = avg - prev_avg[r["student"]["id"]] if r["student"]["id"] in prev_avg else None
        if d is not None and d <= -10:
            score += 2
            why.append(f"Average fell {abs(d):.0f} points since {prev['name']}")
        elif d is not None and d <= -5:
            score += 1
            why.append(f"Average fell {abs(d):.0f} points since {prev['name']}")
        people.append(dict(id=r["student"]["id"], name=r["student"]["name"], position=r["position"], avg=round(avg, 1),
                           delta=None if d is None else round(d, 1), weakest=weakest, strongest=max(ps, key=ps.get),
                           failing=failing, att=None if a is None else round(a), level="High" if score >= 4 else "Medium" if score >= 2 else "Low",
                           score=score, why=why or ["No concerns found"]))
    subs = sorted(((k, round(sum(v) / len(v), 1)) for k, v in sub_sum.items() if v), key=lambda x: x[1])
    tips = []
    if subs:
        tips.append(f"{subs[0][0]} is the weakest subject (class average {subs[0][1]}%). Consider revision lessons or a re-teach of key topics.")
        if len(subs) > 1:
            tips.append(f"{subs[-1][0]} is the strongest (average {subs[-1][1]}%). Its teacher's methods may help other subjects.")
    high = [p for p in people if p["level"] == "High"]
    if high:
        tips.append(f"{len(high)} pupil{'s' if len(high) != 1 else ''} need{'s' if len(high) == 1 else ''} support soon: " + ", ".join(p["name"] for p in high[:5]) + ". Consider meeting their parents.")
    if sum(1 for p in people if p["att"] is not None and p["att"] < 80):
        tips.append("Some pupils attend less than 80% of days. Low attendance often goes with low scores, so follow it up first.")
    avg_all = round(sum(p["avg"] for p in people) / len(people), 1) if people else 0
    return dict(exam=e, exams=exams, prev=prev, people=sorted(people, key=lambda p: (-p["score"], p["position"])), subs=subs, tips=tips,
                avg=avg_all, pass_rate=round(100 * sum(1 for p in people if not p["failing"]) / len(people)) if people else 0)


@route("/insights")
def insights():
    classes = q("SELECT id, name || ' ' || section AS label FROM classes ORDER BY name, section")
    if g.user["role"] == "teacher":
        mine = {r[0] for r in q("SELECT id FROM classes WHERE class_teacher_id=? OR assistant_teacher_id=? "
                                "UNION SELECT class_id FROM subjects WHERE teacher_id=?", (g.user["id"],) * 3)}
        classes = [c for c in classes if c["id"] in mine]
    cid = request.args.get("class_id", type=int) or (classes[0]["id"] if classes else None)
    if g.user["role"] == "teacher" and cid not in {c["id"] for c in classes}:
        abort(403)
    data = class_insights(cid, request.args.get("exam_id", type=int)) if cid else None
    return render_template("insights.html", classes=classes, cid=cid, data=data)


def student_insight(sid):
    st = one("SELECT class_id FROM students WHERE id=?", (sid,))
    if not st or not st["class_id"]:
        return None
    data = class_insights(st["class_id"])
    if not data:
        return None
    return next((p for p in data["people"] if p["id"] == sid), None)


# ================================================================== BECE / WASSCE aggregates
def parse_grade_bands(text):
    out = []
    for line in (text or "").splitlines():
        try:
            rng, label = line.split(",", 1)
            lo, hi = rng.split("-", 1)
            out.append((float(lo), float(hi), label.strip()))
        except ValueError:
            continue
    return out


def grade_of(bands, pct):
    for lo, hi, label in bands:
        if lo <= pct <= hi + 0.999:
            return label, int(re.sub(r"\D", "", label) or 9)
    return "?", 9


def is_core(name):
    keys = [k.strip().lower() for k in settings()["core_keywords"].split(",") if k.strip()]
    return any(k in name.lower() for k in keys)


def aggregate_rows(e, mode):
    res, cls, subjects = compute_results(e)
    bands = parse_grade_bands(settings()["bece_bands" if mode == "bece" else "wassce_bands"])
    need_core, need_elec = (4, 2) if mode == "bece" else (3, 3)
    out = []
    for r in res:
        core, elec = [], []
        for x in r["rows"]:
            if x["total"] is None:
                continue
            label, num = grade_of(bands, pct_of(x["total"], e))
            (core if is_core(x["subject"]) else elec).append((num, x["subject"], label, pct_of(x["total"], e)))
        core.sort()
        elec.sort()
        pick_core = core[:need_core]
        # a spare core subject can fill an elective place, as the exam bodies allow
        rest = sorted(core[need_core:] + elec)
        pick_elec = rest[:need_elec]
        ok = len(pick_core) == need_core and len(pick_elec) == need_elec
        out.append(dict(name=r["student"]["name"], core=pick_core, elec=pick_elec, ok=ok,
                        agg=sum(x[0] for x in pick_core + pick_elec) if ok else None))
    out.sort(key=lambda r: (r["agg"] is None, r["agg"] or 99, r["name"]))
    pos, last, n = 0, None, 0
    for r in out:
        n += 1
        if r["agg"] is not None:
            if r["agg"] != last:
                pos, last = n, r["agg"]
            r["pos"] = pos
        else:
            r["pos"] = None
    return out, need_core, need_elec


@route("/aggregates")
def aggregates():
    exams = q("SELECT e.*, c.name || ' ' || c.section AS cls FROM exams e LEFT JOIN classes c ON c.id=e.class_id ORDER BY e.id DESC")
    eid = request.args.get("exam_id", type=int) or (exams[0]["id"] if exams else None)
    mode = request.args.get("mode") if request.args.get("mode") in ("bece", "wassce") else "bece"
    e = one("SELECT * FROM exams WHERE id=?", (eid,)) if eid else None
    rows, nc, ne = aggregate_rows(e, mode) if e else ([], 0, 0)
    if request.args.get("pdf") and e:
        label = "BECE" if mode == "bece" else "WASSCE"
        data = [[r["pos"] or "", r["name"], ", ".join(f"{x[1]} ({x[2]})" for x in r["core"]), ", ".join(f"{x[1]} ({x[2]})" for x in r["elec"]),
                 r["agg"] if r["agg"] is not None else "Incomplete"] for r in rows]
        return pdf_response(f"{label}-style aggregates: {e['name']}", ["Pos.", "Pupil", "Core subjects", "Best other subjects", "Aggregate"], data,
                            note="Lower is better. Best possible is 6.", name="aggregates")
    return render_template("aggregates.html", exams=exams, e=e, mode=mode, rows=rows, nc=nc, ne=ne, bands=settings()["bece_bands" if mode == "bece" else "wassce_bands"])


# ================================================================== payroll
def paye_tax(taxable, text):
    tax, left = 0.0, max(taxable, 0.0)
    for line in (text or "").splitlines():
        try:
            width, rate = line.split(",", 1)
            rate = float(rate)
        except ValueError:
            continue
        take = left if not width.strip() else min(left, float(width))
        tax += take * rate / 100
        left -= take
        if left <= 0:
            break
    return round(tax, 2)


def month_arg():
    m = request.values.get("month") or TODAY()[:7]
    return m if re.fullmatch(r"\d{4}-\d{2}", m) else TODAY()[:7]


@route("/payroll", roles=("admin", "supervisor"), methods=["GET", "POST"])
def payroll():
    month = month_arg()
    s = settings()
    if request.method == "POST":
        if g.user["role"] != "admin":
            abort(403)
        act = request.form.get("act")
        if act == "generate":
            n = 0
            for sal in q("SELECT s.* FROM salaries s JOIN users u ON u.id=s.user_id WHERE s.status='Active' AND u.status!='Inactive'"):
                gross = round(sal["basic"] + sal["allowances"], 2)
                ssnit = round(sal["basic"] * float(s["ssnit_employee"]) / 100, 2)
                taxable = round(gross - ssnit, 2)
                paye = paye_tax(taxable, s["paye_bands"])
                net = round(gross - ssnit - paye - sal["other_deductions"], 2)
                employer = round(sal["basic"] * float(s["ssnit_employer"]) / 100, 2)
                ex = one("SELECT id, status FROM payslips WHERE month=? AND user_id=?", (month, sal["user_id"]))
                if ex and ex["status"] == "Paid":
                    continue
                args = (sal["basic"], sal["allowances"], gross, ssnit, taxable, paye, sal["other_deductions"], net, employer)
                if ex:
                    run("UPDATE payslips SET basic=?, allowances=?, gross=?, ssnit_employee=?, taxable=?, paye=?, other_deductions=?, net=?, ssnit_employer=? WHERE id=?", args + (ex["id"],))
                else:
                    run("INSERT INTO payslips(basic, allowances, gross, ssnit_employee, taxable, paye, other_deductions, net, ssnit_employer, month, user_id, status, created_by) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,'Draft',?)", args + (month, sal["user_id"], g.user["id"]))
                n += 1
            log("Generated payslips", f"{month}: {n}")
            flash(f"{n} payslip{'s' if n != 1 else ''} worked out for {month}." if n else "Set up staff salaries first (Salaries button).")
        elif act in ("pay", "payall"):
            where, args = ("id=?", (request.form.get("id", type=int),)) if act == "pay" else ("month=?", (month,))
            for p in q(f"SELECT p.*, u.full_name FROM payslips p JOIN users u ON u.id=p.user_id WHERE p.status='Draft' AND p.{where}", args):
                run("UPDATE payslips SET status='Paid', paid_on=? WHERE id=?", (TODAY(), p["id"]))
                run("INSERT INTO transactions(date, kind, category, description, amount, reference, created_by) VALUES(?,?,?,?,?,?,?)",
                    (TODAY(), "Expense", "Salaries", f"Salary {p['month']}: {p['full_name']}", p["net"], f"PAY-{p['id']}", g.user["id"]))
            log("Paid salaries", month)
            flash("Marked as paid and added to Daily Accounts as expenses.")
        return redirect(url_for("payroll", month=month))
    rows = q("SELECT p.*, u.full_name, u.role FROM payslips p JOIN users u ON u.id=p.user_id WHERE p.month=? ORDER BY u.full_name", (month,))
    tot = {k: round(sum(r[k] for r in rows), 2) for k in ("gross", "ssnit_employee", "paye", "net", "ssnit_employer")}
    if request.args.get("pdf"):
        data = [[r["full_name"], money(r["gross"]), money(r["ssnit_employee"]), money(r["paye"]), money(r["other_deductions"]), money(r["net"]), r["status"]] for r in rows]
        return pdf_response(f"Payroll summary {month}", ["Staff", "Gross", "SSNIT (5.5%)", "PAYE tax", "Other", "Net pay", "Status"], data,
                            [f"Total ({len(rows)})", money(tot["gross"]), money(tot["ssnit_employee"]), money(tot["paye"]), "", money(tot["net"]), ""], name="payroll")
    return render_template("payroll.html", month=month, rows=rows, tot=tot, n_sal=val("SELECT COUNT(*) FROM salaries WHERE status='Active'"),
                           can_edit=g.user["role"] == "admin")


@route("/payslip/<int:pid>", roles="login")
def payslip(pid):
    p = one("SELECT p.*, u.full_name, u.role, u.username, sa.bank, sa.account_no, sa.ssnit_no, sa.tin FROM payslips p JOIN users u ON u.id=p.user_id "
            "LEFT JOIN salaries sa ON sa.user_id=p.user_id WHERE p.id=?", (pid,)) or abort(404)
    if g.user["role"] != "admin" and p["user_id"] != g.user["id"]:
        abort(403)
    return render_template("payslip.html", p=p)


# ================================================================== digital library (everyone signed in)
@route("/library", roles="login")
def library():
    if g.user["role"] == "parent":
        abort(403)
    qs = (request.args.get("q") or "").strip()
    where, args = ["1=1"], []
    if g.user["role"] in ("parent", "student"):
        if g.user["role"] == "student":
            cls = [r[0] for r in q("SELECT class_id FROM students WHERE id=?", (g.user["student_id"],))]
        else:
            cls = [r[0] for r in q("SELECT class_id FROM students WHERE parent_id=?", (g.user["parent_id"],))]
        cls = [c for c in cls if c]
        where.append("(l.class_id IS NULL" + (f" OR l.class_id IN ({','.join('?' * len(cls))})" if cls else "") + ")")
        args += cls
    if qs:
        where.append("(title LIKE ? OR l.subject LIKE ? OR description LIKE ?)")
        args += [f"%{qs}%"] * 3
    for col in ("kind", "exam_body", "subject"):
        v = request.args.get(col)
        if v:
            where.append(f"l.{col}=?")
            args.append(v)
    items = q(f"SELECT l.*, c.name || ' ' || c.section AS cls FROM library l LEFT JOIN classes c ON c.id=l.class_id WHERE {' AND '.join(where)} ORDER BY l.exam_body, l.subject, l.year DESC, l.id DESC", args)
    groups = {}
    for i in items:
        groups.setdefault(i["exam_body"] or i["kind"] or "Other", {}).setdefault(i["subject"] or "General", []).append(i)
    return render_template("library.html", items=items, groups=groups, qs=qs, kinds=[r[0] for r in q("SELECT DISTINCT kind FROM library WHERE kind!=''")],
                           bodies=[r[0] for r in q("SELECT DISTINCT exam_body FROM library WHERE exam_body!=''")],
                           subjects=[r[0] for r in q("SELECT DISTINCT subject FROM library WHERE subject!='' ORDER BY subject")],
                           sel={k: request.args.get(k, "") for k in ("kind", "exam_body", "subject")},
                           manage="w" in (MODULES["library"]["roles"].get(g.user["role"]) or ""))


# ================================================================== online admissions (no sign-in)
APPLY_HITS = {}


def _school_or_404(code):
    row = db.rone("SELECT * FROM schools WHERE code=? AND status='Active'", ((code or "").lower(),))
    if not row:
        abort(404)
    db.use_school(row)
    return row


@route("/apply", roles=None)
def apply_index():
    rows = active_schools()
    if len(rows) == 1:
        return redirect(url_for("apply", code=rows[0]["code"]))
    return redirect(url_for("login"))


@route("/apply/<code>", roles=None, methods=["GET", "POST"])
def apply(code):
    _school_or_404(code)
    if settings()["online_admissions"] != "1":
        return render_template("apply.html", closed=True, classes=[], err="", f={}, code=code, done=None)
    classes = q("SELECT id, name || ' ' || section AS label FROM classes WHERE active=1 ORDER BY name, section")
    err, f = "", request.form
    if request.method == "POST":
        now = time.time()
        hits = [t for t in APPLY_HITS.get(_ip(), []) if now - t < 3600]
        APPLY_HITS[_ip()] = hits
        need_ = [("applicant_name", "the child's name"), ("guardian_name", "the parent's name"), ("guardian_phone", "a phone number")]
        if f.get("website"):
            abort(400)
        if len(hits) >= 5:
            err = "Too many applications from this device. Please try again later or visit the school office."
        elif next((m for k, m in need_ if not f.get(k, "").strip()), None):
            err = "Please give " + next(m for k, m in need_ if not f.get(k, "").strip()) + "."
        elif not norm_phone(f.get("guardian_phone")):
            err = "Please enter a valid phone number, like 0244123456."
        elif not f.get("class_id", type=int) or f.get("class_id", type=int) not in {c["id"] for c in classes}:
            err = "Please choose the class you are applying for."
        else:
            ref = "APP-" + secrets.token_hex(3).upper()
            dob = f.get("dob", "") if re.fullmatch(r"\d{4}-\d{2}-\d{2}", f.get("dob", "")) else ""
            run("INSERT INTO admissions(applicant_name, gender, dob, class_id, previous_school, guardian_name, guardian_phone, email, address, applied_on, status, source, ref_code) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (f["applicant_name"].strip()[:100], f.get("gender", "") if f.get("gender") in ("Male", "Female") else "", dob, f.get("class_id", type=int),
                 f.get("previous_school", "")[:100], f["guardian_name"].strip()[:100], f["guardian_phone"].strip()[:30], f.get("email", "")[:100],
                 f.get("address", "")[:200], TODAY(), "Pending", "Online", ref))
            APPLY_HITS[_ip()].append(now)
            return render_template("apply.html", closed=False, classes=classes, err="", f={}, code=code, done=ref)
    return render_template("apply.html", closed=False, classes=classes, err=err, f=f, code=code, done=None)


@route("/apply/<code>/status", roles=None, methods=["GET", "POST"])
def apply_status(code):
    _school_or_404(code)
    found, err = None, ""
    if request.method == "POST":
        ref = request.form.get("ref", "").strip().upper()
        phone = norm_phone(request.form.get("phone"))
        r = one("SELECT a.*, c.name || ' ' || c.section AS cls FROM admissions a LEFT JOIN classes c ON c.id=a.class_id WHERE a.ref_code=?", (ref,))
        if r and phone and norm_phone(r["guardian_phone"]) == phone:
            found = r
        else:
            err = "We could not find an application with that reference and phone number."
    return render_template("apply_status.html", code=code, found=found, err=err)


# ================================================================== platform: many schools in one install
@route("/platform", roles=None, methods=["GET", "POST"])
def platform():
    if not session.get("platform"):
        return redirect(url_for("platform_login"))
    created = None
    if request.method == "POST":
        act, f = request.form.get("act"), request.form
        if act == "create":
            try:
                row = create_school(f.get("name"), f.get("code"), f.get("full_name"), f.get("username"), f.get("password", ""), bool(f.get("demo")))
                flash(f"School created. Its code is '{row['code']}'. Give the admin the code, username and password.")
            except ValueError as e:
                flash(str(e))
        elif act == "toggle":
            r = db.rone("SELECT * FROM schools WHERE code=?", (f.get("code"),))
            if r:
                db.rrun("UPDATE schools SET status=? WHERE id=?", ("Suspended" if r["status"] == "Active" else "Active", r["id"]))
                flash(f"{r['name']} is now {'suspended' if r['status'] == 'Active' else 'active'}.")
        elif act == "reset":
            r = db.rone("SELECT * FROM schools WHERE code=?", (f.get("code"),))
            if r:
                pw = secrets.token_urlsafe(6)[:9]
                c = db.connect(db.school_path(r))
                c.execute("UPDATE users SET password_hash=? WHERE id=(SELECT MIN(id) FROM users WHERE role='admin')", (generate_password_hash(pw),))
                c.commit()
                un = c.execute("SELECT username FROM users WHERE role='admin' ORDER BY id LIMIT 1").fetchone()
                c.close()
                flash(f"New admin password for {r['name']}: username {un[0] if un else '?'}, password {pw} (shown once).")
        return redirect(url_for("platform"))
    schools = []
    for r in db.rq("SELECT * FROM schools ORDER BY name"):
        info = dict(r, students=0, staff=0)
        try:
            c = db.connect(db.school_path(r))
            info["students"] = c.execute("SELECT COUNT(*) FROM students WHERE status='Active'").fetchone()[0]
            info["staff"] = c.execute("SELECT COUNT(*) FROM users WHERE role IN ('teacher','clerk','supervisor','admin')").fetchone()[0]
            c.close()
        except sqlite3.Error:
            pass
        schools.append(info)
    return render_template("platform.html", schools=schools)


@route("/platform/login", roles=None, methods=["GET", "POST"])
def platform_login():
    err = ""
    if request.method == "POST":
        if blocked():
            err = "Too many failed attempts. Please wait 10 minutes."
        else:
            a = db.rone("SELECT * FROM platform_admins WHERE lower(username)=lower(?)", (request.form.get("username", "").strip(),))
            if a and check_password_hash(a["password_hash"], request.form.get("password", "")):
                session["platform"] = True
                FAILS.pop(_ip(), None)
                return redirect(url_for("platform"))
            FAILS.setdefault(_ip(), []).append(time.time())
            err = "Wrong username or password."
    return render_template("platform_login.html", err=err)


@route("/platform/logout", roles=None, methods=["POST"])
def platform_logout():
    session.pop("platform", None)
    return redirect(url_for("login"))


# ================================================================== search box in the top bar
@route("/search")
def search():
    term = (request.args.get("q") or "").strip()[:60]
    groups = []
    if len(term) >= 2:
        like = f"%{term}%"
        role = g.user["role"]
        if perm("students"):
            sql = ("SELECT s.id, s.full_name, s.admission_no, s.parent_name, s.parent_phone, c.name || ' ' || c.section AS cls FROM students s "
                   "LEFT JOIN classes c ON c.id=s.class_id WHERE (s.full_name LIKE ? OR s.admission_no LIKE ? OR s.parent_name LIKE ? OR s.parent_phone LIKE ?)")
            args = [like] * 4
            if role == "teacher":
                ids = sorted(my_class_ids()) or [0]
                sql += f" AND s.class_id IN ({','.join('?' * len(ids))})"
                args += ids
            rows = q(sql + " ORDER BY s.full_name LIMIT 15", args)
            groups.append(("Students", "user", [dict(title=r["full_name"], sub=f"{r['admission_no']} · {r['cls'] or 'No class'} · {r['parent_name'] or ''} {r['parent_phone'] or ''}",
                                                   url=url_for("student_profile", sid=r["id"])) for r in rows]))
        if perm("users"):
            rows = q("SELECT id, full_name, username, role, mobile FROM users WHERE role IN ('admin','clerk','teacher','supervisor') AND "
                     "(full_name LIKE ? OR username LIKE ? OR mobile LIKE ?) ORDER BY full_name LIMIT 10", (like,) * 3)
            groups.append(("Staff", "shield", [dict(title=r["full_name"], sub=f"{r['role'].capitalize()} · {r['username']} {r['mobile'] or ''}",
                                                  url=url_for("mod_list", key="users", q=r["full_name"])) for r in rows]))
        if perm("parents"):
            rows = q("SELECT id, name AS full_name, phone FROM parents WHERE name LIKE ? OR phone LIKE ? ORDER BY name LIMIT 10", (like,) * 2)
            groups.append(("Parents", "heart", [dict(title=r["full_name"], sub=r["phone"] or "", url=url_for("mod_list", key="parents", q=r["full_name"])) for r in rows]))
        if perm("payments"):
            rows = q("SELECT p.id, p.receipt_no, p.amount, p.date, s.full_name FROM payments p JOIN students s ON s.id=p.student_id "
                     "WHERE p.receipt_no LIKE ? OR s.full_name LIKE ? ORDER BY p.id DESC LIMIT 10", (like,) * 2)
            groups.append(("Payments and receipts", "wallet", [dict(title=f"{r['receipt_no']} · {r['full_name']}", sub=f"{settings()['currency']} {money(r['amount'])} · {r['date']}",
                                                                   url=url_for("receipt", pid=r["id"])) for r in rows]))
        if perm("fee_structure"):
            rows = q("SELECT id, name, term, amount FROM fee_structure WHERE name LIKE ? ORDER BY name LIMIT 10", (like,))
            groups.append(("Fee items", "dollar", [dict(title=r["name"], sub=f"{r['term']} · {settings()['currency']} {money(r['amount'])}",
                                                      url=url_for("mod_list", key="fee_structure", q=r["name"])) for r in rows]))
        if perm("admissions"):
            rows = q("SELECT id, applicant_name, status FROM admissions WHERE applicant_name LIKE ? OR guardian_name LIKE ? OR guardian_phone LIKE ? LIMIT 8", (like,) * 3)
            groups.append(("Admissions", "clipboard", [dict(title=r["applicant_name"], sub=r["status"], url=url_for("mod_list", key="admissions", q=r["applicant_name"])) for r in rows]))
    return render_template("search.html", term=term, groups=[x for x in groups if x[2]], short=len(term) < 2)


# ================================================================== backup
@route("/backup", roles=("admin",))
def backup():
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    try:
        dst = sqlite3.connect(tmp.name)
        db.get_db().backup(dst)
        dst.close()
        with open(tmp.name, "rb") as fh:
            data = fh.read()
    finally:
        os.unlink(tmp.name)
    log("Downloaded backup")
    return send_file(io.BytesIO(data), mimetype="application/octet-stream", as_attachment=True,
                     download_name=f"{g.school['code']}-backup-{TODAY()}.db")


import portalx  # noqa: E402,F401  (its routes are added to ROUTES when it loads)
progress, portal_alerts, leaves_on = portalx.progress, portalx.alerts_for, portalx.leaves_on
