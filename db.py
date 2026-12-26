"""SQLite helpers. Each school has its own database file; a small registry database lists the schools.

Tables for the list-and-form modules are created (and upgraded) from modules.py.
"""
import datetime
import os
import sqlite3

from flask import g

import grading
from modules import MODULES

BASE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("DATA_DIR") or os.path.join(BASE, "data")
os.makedirs(os.path.join(DATA_DIR, "schools"), exist_ok=True)
REGISTRY_PATH = os.path.join(DATA_DIR, "registry.db")
LEGACY_DB = os.environ.get("DB_PATH") or os.path.join(BASE, "school.db")

PAYE_DEFAULT = "490,0\n110,5\n130,10\n3166.67,17.5\n16000,25\n30520.33,30\n,35"
BECE_BANDS = "90-100,1\n80-89,2\n70-79,3\n60-69,4\n50-59,5\n40-49,6\n35-39,7\n30-34,8\n0-29,9"
WASSCE_BANDS = "75-100,A1\n70-74,B2\n65-69,B3\n60-64,C4\n55-59,C5\n50-54,C6\n45-49,D7\n40-44,E8\n0-39,F9"

DEFAULT_SETTINGS = {
    "school_name": "My School", "address": "", "phone": "", "email": "", "motto": "",
    "academic_year": f"{datetime.date.today().year}/{datetime.date.today().year + 1}",
    "term": "Term 1", "term_start": "", "term_end": "", "next_term": "",
    "currency": "GH₵", "class_max": "50", "exam_max": "50", "bands": grading.DEFAULT_BANDS,
    "online_admissions": "1", "sms_provider": "test", "sms_key": "", "sms_sender": "",
    "ssnit_employee": "5.5", "ssnit_employer": "13", "paye_bands": PAYE_DEFAULT,
    "bece_bands": BECE_BANDS, "wassce_bands": WASSCE_BANDS, "core_keywords": "english,math,science,social",
    "students_see_results": "1", "students_see_remarks": "1", "students_see_fees": "1", "parents_download_report": "1",
    "alert_absent": "1", "alert_results": "1",
    "rc_all": "default", "rc_title": "default", "rc_school": "default", "rc_name": "default", "rc_labels": "default", "rc_details": "default",
    "rc_headings": "default", "rc_subjects": "default", "rc_remarks": "default", "rc_sections": "default", "rc_comments": "default",
    "school_days": "Monday,Tuesday,Wednesday,Thursday,Friday",
}

# Columns that exist on a table but are not form fields.
EXTRA_COLUMNS = {
    "users": {"role": "TEXT NOT NULL DEFAULT 'teacher'", "student_id": "INTEGER", "parent_id": "INTEGER",
              "last_login": "TEXT NOT NULL DEFAULT ''"},
}
INDEXES = [
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_users_username ON users(lower(username))",
    "CREATE INDEX IF NOT EXISTS ix_students_class ON students(class_id)",
    "CREATE INDEX IF NOT EXISTS ix_payments_student ON payments(student_id)",
    "CREATE INDEX IF NOT EXISTS ix_marks_exam ON marks(exam_id)",
    "CREATE INDEX IF NOT EXISTS ix_att_class_date ON attendance(class_id, date)",
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_payslip ON payslips(month, user_id)",
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_salary_user ON salaries(user_id)",
]

CORE_SQL = """
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS attendance(
  id INTEGER PRIMARY KEY, student_id INTEGER NOT NULL, class_id INTEGER, date TEXT NOT NULL,
  status TEXT NOT NULL, remark TEXT NOT NULL DEFAULT '', marked_by INTEGER, UNIQUE(student_id, date));
CREATE TABLE IF NOT EXISTS marks(
  id INTEGER PRIMARY KEY, exam_id INTEGER NOT NULL, student_id INTEGER NOT NULL, subject_id INTEGER NOT NULL,
  class_score REAL, exam_score REAL, UNIQUE(exam_id, student_id, subject_id));
CREATE TABLE IF NOT EXISTS report_remarks(
  id INTEGER PRIMARY KEY, exam_id INTEGER NOT NULL, student_id INTEGER NOT NULL,
  conduct TEXT NOT NULL DEFAULT '', interest TEXT NOT NULL DEFAULT '', teacher_remark TEXT NOT NULL DEFAULT '',
  head_remark TEXT NOT NULL DEFAULT '', promoted_to TEXT NOT NULL DEFAULT '', UNIQUE(exam_id, student_id));
CREATE TABLE IF NOT EXISTS activity_log(
  id INTEGER PRIMARY KEY, user_id INTEGER, action TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
"""

REGISTRY_SQL = """
CREATE TABLE IF NOT EXISTS schools(
  id INTEGER PRIMARY KEY, code TEXT NOT NULL UNIQUE, name TEXT NOT NULL, db_file TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'Active', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS platform_admins(
  id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL);
"""


# ------------------------------------------------------------------ registry (the list of schools)
def _reg():
    d = sqlite3.connect(REGISTRY_PATH)
    d.row_factory = sqlite3.Row
    return d


def rq(sql, args=()):
    d = _reg()
    try:
        return d.execute(sql, args).fetchall()
    finally:
        d.close()


def rone(sql, args=()):
    rows = rq(sql, args)
    return rows[0] if rows else None


def rrun(sql, args=()):
    d = _reg()
    try:
        cur = d.execute(sql, args)
        d.commit()
        return cur.lastrowid
    finally:
        d.close()


def init_registry():
    d = _reg()
    d.executescript(REGISTRY_SQL)
    d.commit()
    d.close()
    # An install from before schools existed: adopt its school.db as the school with code "main".
    if not rone("SELECT 1 FROM schools") and os.path.exists(LEGACY_DB):
        try:
            c = sqlite3.connect(LEGACY_DB)
            has_admin = c.execute("SELECT 1 FROM users WHERE role='admin'").fetchone()
            name = c.execute("SELECT value FROM settings WHERE key='school_name'").fetchone()
            c.close()
            if has_admin:
                rrun("INSERT INTO schools(code, name, db_file) VALUES('main', ?, ?)", (name[0] if name else "My School", LEGACY_DB))
        except sqlite3.Error:
            pass


def school_path(row):
    return os.path.join(DATA_DIR, row["db_file"])


# ------------------------------------------------------------------ a school's database
def _coltype(f):
    k = f["kind"]
    if k in ("int", "ref", "bool"):
        return "INTEGER"
    if k == "money":
        return "REAL NOT NULL DEFAULT 0"
    return "TEXT NOT NULL DEFAULT ''"


def colname(f):
    return "password_hash" if f["kind"] == "password" else f["name"]


def _tables():
    tables = {}
    for m in MODULES.values():
        cols = tables.setdefault(m["table"], {})
        for f in m["fields"]:
            cols[colname(f)] = _coltype(f)
    for t, extra in EXTRA_COLUMNS.items():
        tables.setdefault(t, {}).update(extra)
    return tables


def connect(path):
    d = sqlite3.connect(path)
    d.row_factory = sqlite3.Row
    d.create_function("student_balance", 1, lambda sid: balance_for(d, sid))
    return d


def get_settings_from(d):
    s = dict(DEFAULT_SETTINGS)
    for r in d.execute("SELECT key, value FROM settings"):
        s[r["key"]] = r["value"]
    return s


def balance_for(d, sid):
    """Fees owed by a pupil for the academic year so far (every-term items count once per term elapsed)."""
    st = d.execute("SELECT class_id, arrears FROM students WHERE id=?", (sid,)).fetchone()
    if not st:
        return 0
    s = get_settings_from(d)
    idx = {"Term 1": 1, "Term 2": 2, "Term 3": 3}
    n = idx.get(s["term"], 1)
    due = 0.0
    for r in d.execute("SELECT amount, term FROM fee_structure WHERE class_id IS NULL OR class_id=?", (st["class_id"],)):
        if r["term"] == "Every term":
            due += r["amount"] * n
        elif idx.get(r["term"], 9) <= n:
            due += r["amount"]
    paid = d.execute("SELECT COALESCE(SUM(amount),0) FROM payments WHERE student_id=? AND academic_year=?",
                     (sid, s["academic_year"])).fetchone()[0]
    return round((st["arrears"] or 0) + due - paid, 2)


_ready = set()


def init_db(path):
    if path in _ready:
        return
    d = connect(path)
    d.executescript(CORE_SQL)
    for table, cols in _tables().items():
        d.execute(f"CREATE TABLE IF NOT EXISTS {table}(id INTEGER PRIMARY KEY, "
                  f"created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, created_by INTEGER)")
        have = {r[1] for r in d.execute(f"PRAGMA table_info({table})")}
        for c, ddl in cols.items():
            if c not in have:
                d.execute(f"ALTER TABLE {table} ADD COLUMN {c} {ddl}")
    for ix in INDEXES:
        d.execute(ix)
    d.execute("UPDATE complaints SET status='Pending' WHERE status='Open'")
    if not d.execute("SELECT 1 FROM remark_bank").fetchone():
        T, H = "Class teacher's remark", "Headmaster's remark"
        E_, G_, A_, W_ = "Excellent (80% and above)", "Good (60 to 79%)", "Average (45 to 59%)", "Needs help (below 45%)"
        bank = [
            (T, E_, "An outstanding performance. Keep up the excellent work."), (T, E_, "Brilliant results and a great attitude to learning."), (T, E_, "Highly commendable. A role model to classmates."),
            (T, G_, "A good performance. With a little more effort the top is within reach."), (T, G_, "Good work this term. Keep it up."), (T, G_, "Steady progress. Aim higher next term."),
            (T, A_, "A fair result. More practice and reading at home will help."), (T, A_, "Can do better. Please spend more time on weak subjects."), (T, A_, "Shows potential. Needs to be more consistent."),
            (T, W_, "Needs close support. Please work with the teachers to improve."), (T, W_, "Below expectation. More effort and extra lessons are advised."), (T, W_, "Must take studies more seriously next term."),
            (H, E_, "Excellent. The school is proud of you."), (H, E_, "Keep flying high."), (H, G_, "Good. Keep working hard."), (H, G_, "A good result. Aim for the top."),
            (H, A_, "Fair. Work harder next term."), (H, A_, "There is room for improvement."), (H, W_, "Weak. Parents are advised to follow up closely."), (H, W_, "Much more effort is needed."),
            ("Conduct", "Any", "Excellent"), ("Conduct", "Any", "Very good"), ("Conduct", "Any", "Good"), ("Conduct", "Any", "Satisfactory"),
            ("Interest", "Any", "Reading"), ("Interest", "Any", "Football"), ("Interest", "Any", "Drawing"), ("Interest", "Any", "Music"),
        ]
        d.executemany("INSERT INTO remark_bank(kind, band, text) VALUES(?,?,?)", bank)
    if not d.execute("SELECT 1 FROM periods").fetchone():
        for n, (label, a, b, kind) in enumerate([
                ("Period 1", "08:00", "08:40", "Lesson"), ("Period 2", "08:40", "09:20", "Lesson"), ("Period 3", "09:20", "10:00", "Lesson"),
                ("Break", "10:00", "10:30", "Break"), ("Period 4", "10:30", "11:10", "Lesson"), ("Period 5", "11:10", "11:50", "Lesson"),
                ("Period 6", "11:50", "12:30", "Lesson"), ("Lunch", "12:30", "13:00", "Break"), ("Period 7", "13:00", "13:40", "Lesson"),
                ("Period 8", "13:40", "14:20", "Lesson")], 1):
            d.execute("INSERT INTO periods(number, label, start_time, end_time, kind) VALUES(?,?,?,?,?)", (n, label, a, b, kind))
    d.commit()
    d.close()
    _ready.add(path)


def use_school(row):
    """Point this request at one school's database."""
    path = school_path(row)
    init_db(path)
    g.school = dict(row)
    g.db_path = path
    g.pop("db", None)
    g.pop("settings", None)


def get_db():
    if "db" not in g:
        if not g.get("db_path"):
            raise RuntimeError("No school selected for this request")
        g.db = connect(g.db_path)
    return g.db


def close_db(_exc=None):
    d = g.pop("db", None)
    if d is not None:
        d.close()


def q(sql, args=()):
    return get_db().execute(sql, args).fetchall()


def one(sql, args=()):
    return get_db().execute(sql, args).fetchone()


def val(sql, args=(), default=0):
    r = get_db().execute(sql, args).fetchone()
    return r[0] if r and r[0] is not None else default


def run(sql, args=()):
    d = get_db()
    cur = d.execute(sql, args)
    d.commit()
    return cur.lastrowid


def settings():
    if not g.get("db_path"):
        return dict(DEFAULT_SETTINGS, school_name="School Management")
    if "settings" not in g:
        g.settings = get_settings_from(get_db())
    return g.settings


def set_setting(key, value):
    run("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
    g.pop("settings", None)


init_registry()
