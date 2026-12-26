"""Demo data so you can look around. Run with `python app.py seed` or tick the box on the first-run page."""
import datetime
import random

from werkzeug.security import generate_password_hash

H = generate_password_hash


def load(con):
    random.seed(7)
    today = datetime.date.today()
    iso = lambda d: d.isoformat()

    def ins(table, **kw):
        cur = con.execute(f"INSERT INTO {table}({','.join(kw)}) VALUES({','.join('?' * len(kw))})", list(kw.values()))
        return cur.lastrowid

    def setting(k, v):
        con.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, v))

    year = f"{today.year}/{today.year + 1}" if today.month >= 8 else f"{today.year - 1}/{today.year}"
    for k, v in dict(school_name="Demo School", address="P.O. Box 12, Accra", phone="0302 000 000", email="info@demoschool.edu.gh",
                     academic_year=year, term="Term 1", term_start=iso(today - datetime.timedelta(days=60)),
                     term_end=iso(today + datetime.timedelta(days=40)), next_term=iso(today + datetime.timedelta(days=75))).items():
        if k != "school_name" or not con.execute("SELECT 1 FROM settings WHERE key='school_name' AND value!=''").fetchone():
            setting(k, v)
    if not con.execute("SELECT 1 FROM users WHERE role='admin'").fetchone():
        ins("users", full_name="Administrator", username="admin", password_hash=H("admin123"), role="admin", status="Active")
    ins("users", full_name="Ama Mensah", username="clerk", password_hash=H("clerk123"), role="clerk", status="Active", mobile="0244000001")
    ins("users", full_name="Kofi Boateng", username="supervisor", password_hash=H("super123"), role="supervisor", status="Active")
    tnames = [("Akosua Owusu", "Mathematics"), ("Kwame Asante", "English"), ("Efua Darko", "Science"), ("Yaw Adjei", "Computing")]
    teachers = []
    for i, (n, sp) in enumerate(tnames, 1):
        teachers.append(ins("users", full_name=n, username=f"teacher{i}", password_hash=H("teacher123"), role="teacher", status="Active",
                            specialization=sp, mobile=f"02400000{i}0", email=f"teacher{i}@demoschool.edu.gh", qualification="B.Ed", gender="Female" if i % 2 else "Male"))
    classes = []
    for i, (n, st) in enumerate([("Class 1", "Primary"), ("Class 2", "Primary"), ("Class 3", "Primary"), ("Class 4", "Primary"),
                                 ("Class 5", "Primary"), ("Class 6", "Primary"), ("JHS 1", "JHS"), ("JHS 2", "JHS")]):
        classes.append(ins("classes", name=n, section="A", academic_year=year, grade_level=i + 1, code=n.replace(" ", "").upper() + "A", stage=st,
                           medium="English", stream="General", capacity=40, room=f"A-{101 + i}", building="Main",
                           class_teacher_id=teachers[i % 4] if i < 4 else None, active=1))
    subs = {}
    for c in classes:
        subs[c] = []
        for j, (n, code) in enumerate([("English Language", "ENG"), ("Mathematics", "MTH"), ("Science", "SCI"), ("Religious & Moral Education", "RME"), ("Social Studies", "SOC")]):
            subs[c].append(ins("subjects", name=n, code=code, class_id=c, teacher_id=teachers[(j + classes.index(c)) % 4], kind="Theory", max_marks=100, pass_marks=40))
    first = ["Kojo", "Adwoa", "Yaa", "Kwesi", "Abena", "Nana", "Esi", "Kofi", "Ama", "Kweku", "Afia", "Yaw"]
    last = ["Mensah", "Owusu", "Boateng", "Asante", "Adjei", "Darko", "Quaye", "Tetteh", "Ofori", "Amoah"]
    sids, n = [], 0
    for c in classes:
        for k in range(4):
            n += 1
            fn, ln = random.choice(first), random.choice(last)
            ph = f"0{random.choice(['24', '54', '20', '55'])}{random.randint(1000000, 9999999)}"
            pid = ins("parents", name=f"{random.choice(first)} {ln}", relationship=random.choice(["Father", "Mother"]), phone=ph, occupation="Trader")
            sids.append(ins("students", admission_no=f"ADM{today.year}{n:04d}", full_name=f"{fn} {ln}", gender="Male" if fn in ("Kojo", "Kwesi", "Kofi", "Kweku", "Yaw", "Nana") else "Female",
                            dob=iso(datetime.date(today.year - 6 - classes.index(c), random.randint(1, 12), random.randint(1, 28))), class_id=c,
                            roll_no=k + 1, status="Active", admission_date=iso(today - datetime.timedelta(days=300)), nationality="Ghanaian",
                            parent_name=f"{random.choice(first)} {ln}", parent_relationship="Father", parent_phone=ph, parent_id=pid, arrears=0))
    # fees
    tu = ins("fee_structure", name="Tuition", class_id=None, term="Every term", amount=450)
    ins("fee_structure", name="PTA levy", class_id=None, term="Term 1", amount=50)
    ins("fee_structure", name="Feeding", class_id=None, term="Every term", amount=200)
    for i, s in enumerate(sids):
        paid = random.choice([0, 300, 700, 700, 700, 450])
        if paid:
            d = today - datetime.timedelta(days=random.randint(0, 25))
            pid = ins("payments", student_id=s, fee_id=tu, amount=paid, method=random.choice(["Cash", "Mobile Money", "Bank deposit"]), date=iso(d),
                      academic_year=year, term="Term 1", created_by=1)
            con.execute("UPDATE payments SET receipt_no=? WHERE id=?", (f"RCP-{pid:06d}", pid))
    # attendance: last 10 school days
    d, done = today, 0
    while done < 10:
        if d.weekday() < 5:
            for s in sids:
                c = con.execute("SELECT class_id FROM students WHERE id=?", (s,)).fetchone()[0]
                ins("attendance", student_id=s, class_id=c, date=iso(d), status=random.choices("PALH", [88, 5, 5, 2])[0], remark="", marked_by=1)
            done += 1
        d -= datetime.timedelta(days=1)
    # exam with marks for Class 1
    e = ins("exams", name="End of Term 1 Exam", code="EOT1", kind="End of term", class_id=classes[0], academic_year=year, term="Term 1",
            start_date=iso(today + datetime.timedelta(days=30)), end_date=iso(today + datetime.timedelta(days=36)), class_max=50, exam_max=50, status="Ongoing")
    for s in sids[:4]:
        for sub in subs[classes[0]]:
            ins("marks", exam_id=e, student_id=s, subject_id=sub, class_score=random.randint(25, 48), exam_score=random.randint(20, 48))
    for j, sub in enumerate(subs[classes[0]]):
        ins("exam_schedule", exam_id=e, subject_id=sub, date=iso(today + datetime.timedelta(days=30 + j)), start_time="09:00", end_time="10:30", room="Main hall")
    ins("exams", name="Mid-term Test", code="MT1", kind="Mid-term", class_id=classes[1], academic_year=year, term="Term 1",
        start_date=iso(today + datetime.timedelta(days=10)), end_date=iso(today + datetime.timedelta(days=12)), class_max=50, exam_max=50, status="Scheduled")
    # timetable for Class 1
    days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
    for di, dn in enumerate(days):
        for p in range(1, 6):
            sub = subs[classes[0]][(di + p) % 5]
            t = con.execute("SELECT teacher_id FROM subjects WHERE id=?", (sub,)).fetchone()[0]
            ins("timetable", class_id=classes[0], day=dn, period=p, subject_id=sub, teacher_id=t, room="A-101")
    # the rest
    ins("notices", title="Welcome back to a new term", body="Classes begin at 7:30am. Please ensure all pupils are in full uniform.", audience="Everyone", date=iso(today), pinned=1)
    ins("notices", title="PTA meeting this Friday", body="All parents are invited to the PTA meeting at 3pm in the school hall.", audience="Parents", date=iso(today))
    ins("events", title="Independence Day", kind="Holiday", start_date=iso(today + datetime.timedelta(days=14)), end_date="")
    ins("events", title="Inter-house sports", kind="Sports", start_date=iso(today + datetime.timedelta(days=21)), end_date=iso(today + datetime.timedelta(days=22)))
    ins("ptm", title="Term 1 parent-teacher meeting", date=iso(today + datetime.timedelta(days=9)), time="15:00", class_id=classes[0], teacher_id=teachers[0], venue="Class 1A", status="Scheduled", agenda="Progress and conduct")
    a = ins("assets", asset_tag="AST-0001", name="Leather football", category="Sports", location="Sports store", cost=120, condition="Good", status="In use", purchase_date=iso(today - datetime.timedelta(days=200)))
    ins("assets", asset_tag="AST-0002", name="Projector", category="Electronics", location="Staff room", cost=2800, condition="Good", status="In use")
    ins("asset_maintenance", asset_id=a, date=iso(today - datetime.timedelta(days=20)), description="Re-stitched and inflated", cost=15, performed_by="Mr. Adjei")
    s1 = ins("stock_items", name="Chalk (box)", category="Stationery", unit="box", quantity=3, min_level=5, location="Store")
    s2 = ins("stock_items", name="Exercise books", category="Stationery", unit="pcs", quantity=240, min_level=50, location="Store")
    ins("stock_txn", item_id=s2, kind="OUT", quantity=20, date=iso(today), party="Class 3")
    ins("lesson_plans", date=iso(today), class_id=classes[0], subject_id=subs[classes[0]][1], teacher_id=teachers[0], topic="Addition up to 100", objectives="Add two-digit numbers", status="Submitted")
    ins("logbook", date=iso(today), class_id=classes[0], subject_id=subs[classes[0]][1], teacher_id=teachers[0], period=2, topic="Counting in tens", status="Taught")
    ins("discipline", student_id=sids[1], date=iso(today), kind="Lateness", severity="Minor", description="Came late three days this week", status="Open")
    ins("activities", student_id=sids[0], name="School choir", category="Club", date=iso(today), role="Soloist", achievement="Regional festival finalist")
    ins("helpdesk", subject="Projector bulb not working", category="Facilities", priority="Medium", description="Staff room projector shows a dim image.", status="Open", assigned_to=1)
    ins("complaints", title="Fee receipt not received", kind="Fees", complainant="A parent", date=iso(today), description="Parent says no receipt was given on payment.", status="Pending")
    ins("documents", title="Birth certificate", doc_type="Birth certificate", student_id=sids[0], status="Pending")
    ins("transactions", date=iso(today), kind="Expense", category="Utilities", description="Electricity bill", amount=380, reference="V-001")
    ins("transactions", date=iso(today), kind="Income", category="Donation", description="PTA donation", amount=500, reference="D-014")
    ins("admissions", applicant_name="Selasi Agbeko", gender="Female", class_id=classes[2], guardian_name="Mr. Agbeko", guardian_phone="0244112233", status="Pending", applied_on=iso(today))
    ins("substitutes", date=iso(today), class_id=classes[0], period=3, absent_teacher_id=teachers[0], sub_teacher_id=teachers[1], reason="Sick leave", status="Assigned")
    # portal accounts
    p = con.execute("SELECT parent_id, id FROM students ORDER BY id LIMIT 1").fetchone()
    ins("users", full_name="Demo Parent", username="parent1", password_hash=H("parent123"), role="parent", status="Active", parent_id=p[0])
    ins("users", full_name="Demo Pupil", username="student1", password_hash=H("student123"), role="student", status="Active", student_id=p[1])
    con.execute("UPDATE classes SET class_teacher_id=? WHERE id=?", (teachers[0], classes[0]))
    con.execute("UPDATE exams SET status='Published' WHERE id IN (SELECT DISTINCT exam_id FROM marks)")
    con.commit()
