"""Every list-and-form module of the school system, described as data.

Adding a module = adding one entry to MODULES. The generic screens in app.py then give it a list with search,
filters, status tabs, pagination, CSV export, an add/edit form (in a pop-up) and delete, and the database
table is created (and upgraded) automatically from the fields.
"""

TERMS = ["Term 1", "Term 2", "Term 3"]
GENDERS = ["Male", "Female"]
STAGES = ["Nursery", "KG", "Primary", "JHS", "SHS"]
STREAMS = ["General", "Science", "General Arts", "Business", "Visual Arts", "Home Economics", "Agriculture"]
ALL_ROLES = ["admin", "clerk", "teacher", "supervisor"]


def F(name, label, kind="text", req=False, list=False, search=False, filter=False, opts=None, ref=None,
      default=None, sec=None, badge=False, help="", wide=False):
    return dict(name=name, label=label, kind=kind, req=req, list=list, search=search, filter=filter,
                opts=opts, ref=ref, default=default, sec=sec, badge=badge, help=help, wide=wide)


# ref name -> (table, label SQL, option filter SQL, order SQL)
REFS = {
    "classes": ("classes", "name || CASE WHEN section!='' THEN ' ' || section ELSE '' END", "active=1", "name, section"),
    "transport": ("transport_routes", "name", "1=1", "name"),
    "all_classes": ("classes", "name || CASE WHEN section!='' THEN ' ' || section ELSE '' END", "1=1", "name, section"),
    "students": ("students", "full_name || ' (' || admission_no || ')'", "status='Active'", "full_name"),
    "teachers": ("users", "full_name", "role IN ('teacher','supervisor') AND status='Active'", "full_name"),
    "users": ("users", "full_name", "status='Active'", "full_name"),
    "subjects": ("subjects", "name || ' - ' || COALESCE((SELECT name FROM classes c WHERE c.id=subjects.class_id),'')", "1=1", "name"),
    "parents": ("parents", "name", "1=1", "name"),
    "assets": ("assets", "name || ' (' || asset_tag || ')'", "1=1", "name"),
    "stock_items": ("stock_items", "name", "1=1", "name"),
    "exams": ("exams", "name", "1=1", "id DESC"),
    "fee_structure": ("fee_structure", "name", "1=1", "name"),
    "staff": ("users", "full_name || ' (' || role || ')'", "role IN ('admin','clerk','teacher','supervisor') AND status!='Inactive'", "full_name"),
}

R = {"admin": "rw"}  # helper base


def roles(**kw):
    return dict(admin="rw", **kw)


MODULES = {
    # ------------------------------------------------------------------ people and places
    "admissions": dict(
        title="Admissions", singular="application", table="admissions", icon="clipboard", group="records",
        roles=roles(clerk="rw", supervisor="r"), order="id DESC", tabs="status",
        actions=[("Enrol as student", "enrol", "user-plus")],
        fields=[
            F("applicant_name", "Applicant name", req=True, list=True, search=True, sec="Applicant"),
            F("gender", "Gender", "select", opts=GENDERS, list=True, filter=True),
            F("dob", "Date of birth", "date"),
            F("class_id", "Applying for class", "ref", ref="classes", req=True, list=True, filter=True),
            F("previous_school", "Previous school"),
            F("guardian_name", "Parent / guardian", req=True, list=True, search=True, sec="Parent or guardian"),
            F("guardian_phone", "Phone", "tel", req=True, list=True, search=True),
            F("email", "Email", "email"),
            F("address", "Address", wide=True),
            F("applied_on", "Date applied", "date", default="today", list=True, sec="Decision"),
            F("status", "Status", "select", opts=["Pending", "Approved", "Rejected", "Enrolled"], default="Pending",
              list=True, badge=True),
            F("source", "Source", "select", opts=["Office", "Online"], default="Office", list=True),
            F("notes", "Notes", "textarea", wide=True),
            F("student_id", "Student record", "int", sec="hidden"),
            F("ref_code", "Reference", sec="hidden", list=True),
        ]),

    "students": dict(
        title="Students", singular="student", table="students", icon="users", group="records",
        roles=roles(clerk="rw", teacher="rw", supervisor="r"), order="full_name", tabs="status", scope="class_id", no_delete=("teacher",),
        profile=True, actions=[("Create login", "make_login", "key")],
        deps=[("payments", "student_id", "payments"), ("marks", "student_id", "exam marks")],
        extra_cols={"fee_balance": "student_balance(t.id)"},
        fields=[
            F("admission_no", "Admission no.", help="Leave blank to generate one", list=True, search=True, sec="Identity"),
            F("full_name", "Full name", req=True, list=True, search=True),
            F("gender", "Gender", "select", opts=GENDERS, req=True, list=True, filter=True),
            F("dob", "Date of birth", "date"),
            F("class_id", "Class", "ref", ref="classes", req=True, list=True, filter=True),
            F("roll_no", "Roll no.", "int"),
            F("status", "Status", "select", opts=["Active", "Inactive", "Transferred", "Passed out", "Suspended"],
              default="Active", list=True, badge=True),
            F("admission_date", "Admission date", "date", default="today"),
            F("phone", "Phone", "tel", sec="Contact and personal"),
            F("nationality", "Nationality", default="Ghanaian"),
            F("religion", "Religion", "select", opts=["Christian", "Muslim", "Traditional", "Other"]),
            F("blood_group", "Blood group", "select", opts=["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"]),
            F("house", "House"),
            F("boarding", "Day or boarding", "select", opts=["Day", "Boarding"], default="Day"),
            F("transport_id", "School transport route", "ref", ref="transport"),
            F("address", "Home address", wide=True),
            F("parent_name", "Parent / guardian name", req=True, list=True, search=True, sec="Parent or guardian",
              help="Saved to Parents automatically"),
            F("parent_relationship", "Relationship", "select",
              opts=["Father", "Mother", "Guardian", "Grandparent", "Uncle", "Aunt", "Other"]),
            F("parent_phone", "Parent phone", "tel", req=True, list=True, search=True),
            F("parent_email", "Parent email", "email"),
            F("parent_occupation", "Parent occupation"),
            F("previous_school", "Previous school", sec="Other"),
            F("nhis_no", "NHIS number"),
            F("arrears", "Fee arrears brought forward", "money", default=0),
            F("health_notes", "Allergies / medical notes", "textarea", wide=True),
            F("photo", "Photo", "file", wide=True),
            F("parent_id", "Parent record", "int", sec="hidden"),
        ]),

    "classes": dict(
        title="Classes & Sections", singular="class", table="classes", icon="school", group="records",
        roles=roles(supervisor="r", teacher="r", clerk="r"), order="name, section",
        extra_cols={"strength": "(SELECT COUNT(*) FROM students s WHERE s.class_id=t.id AND s.status='Active')"},
        deps=[("students", "class_id", "students")],
        fields=[
            F("name", "Class name", req=True, list=True, search=True, sec="Basics", help="e.g. Class 5, JHS 2"),
            F("section", "Section", default="A", list=True),
            F("academic_year", "Academic year", req=True, default="year", list=True, filter=True),
            F("grade_level", "Grade level", "int"),
            F("code", "Class code", list=True, help="Leave blank to generate"),
            F("stage", "Curriculum stage", "select", opts=STAGES, req=True, default="Primary", list=True, filter=True,
              sec="Curriculum and capacity"),
            F("medium", "Medium of instruction", "select", opts=["English", "Twi", "Ga", "Ewe", "French"],
              default="English"),
            F("stream", "Subject stream", "select", opts=STREAMS, default="General"),
            F("capacity", "Max capacity", "int", default=40, req=True),
            F("building", "Building", sec="Location and staff"),
            F("room", "Room number", list=True),
            F("class_teacher_id", "Class teacher", "ref", ref="teachers", list=True),
            F("assistant_teacher_id", "Assistant teacher", "ref", ref="teachers"),
            F("active", "Active", "bool", default=1, list=True, help="Untick to hide from new admissions; history is kept"),
        ]),

    "parents": dict(
        title="Parents", singular="parent", table="parents", icon="heart", group="records",
        roles=roles(clerk="rw", supervisor="r", teacher="r"), order="name",
        actions=[("Create login", "make_login", "key")],
        extra_cols={"children": "(SELECT COUNT(*) FROM students s WHERE s.parent_id=t.id)"},
        fields=[
            F("name", "Full name", req=True, list=True, search=True),
            F("relationship", "Relationship", "select", opts=["Father", "Mother", "Guardian", "Other"]),
            F("phone", "Phone", "tel", req=True, list=True, search=True),
            F("email", "Email", "email", list=True),
            F("occupation", "Occupation", list=True),
            F("address", "Address", wide=True),
        ]),

    "subjects": dict(
        title="Subjects", singular="subject", table="subjects", icon="book", group="records",
        roles=roles(supervisor="rw", teacher="rw", clerk="r"), order="name", scope="class_id", no_delete=("teacher",),
        deps=[("marks", "subject_id", "marks")],
        fields=[
            F("name", "Subject name", req=True, list=True, search=True),
            F("code", "Subject code", req=True, list=True, search=True, help="Unique within a class"),
            F("class_id", "Class", "ref", ref="classes", req=True, list=True, filter=True),
            F("teacher_id", "Subject teacher", "ref", ref="teachers", list=True, filter=True),
            F("kind", "Type", "select", opts=["Theory", "Practical", "Theory and practical"], default="Theory", list=True),
            F("max_marks", "Maximum marks", "int", default=100, list=True),
            F("pass_marks", "Pass marks", "int", default=40, list=True),
        ]),

    "teachers": dict(
        title="Teachers", singular="teacher", table="users", icon="user-check", group="records",
        roles=roles(supervisor="r", clerk="r"), order="full_name", tabs="status",
        base_where="role='teacher'", base_defaults={"role": "teacher"}, nolog=False,
        extra_cols={"classes": "(SELECT COUNT(*) FROM classes c WHERE c.class_teacher_id=t.id)",
                    "subjects": "(SELECT COUNT(*) FROM subjects s WHERE s.teacher_id=t.id)"},
        actions=[("Today's schedule", "schedule", "clock")],
        fields=[
            F("full_name", "Full name", req=True, list=True, search=True, sec="Account"),
            F("username", "Username", req=True, list=True, search=True),
            F("password", "Password", "password", help="Leave blank to keep the current one"),
            F("email", "Email", "email", list=True),
            F("mobile", "Mobile", "tel", list=True),
            F("gender", "Gender", "select", opts=GENDERS),
            F("dob", "Date of birth", "date", sec="Professional"),
            F("qualification", "Qualification"),
            F("specialization", "Specialisation", list=True),
            F("joined_on", "Date joined", "date"),
            F("status", "Status", "select", opts=["Active", "Inactive", "On leave"], default="Active", list=True,
              badge=True),
            F("address", "Address", wide=True),
        ]),

    "users": dict(
        title="Users & Staff", singular="user", table="users", icon="shield", group="admin",
        roles=dict(admin="rw"), order="role, full_name", tabs="role", base_where="role IN ('admin','clerk','teacher','supervisor')",
        fields=[
            F("full_name", "Full name", req=True, list=True, search=True, sec="Account"),
            F("username", "Username", req=True, list=True, search=True),
            F("password", "Password", "password", help="Leave blank to keep the current one"),
            F("role", "Role", "select", opts=["admin", "clerk", "teacher", "supervisor"], req=True, list=True,
              filter=True, badge=True, help="Clerk = office staff. Supervisor = head / read-only oversight"),
            F("email", "Email", "email", list=True),
            F("mobile", "Mobile", "tel", list=True),
            F("status", "Status", "select", opts=["Active", "Inactive", "On leave"], default="Active", list=True,
              badge=True),
        ]),

    # ------------------------------------------------------------------ assets and stock
    "assets": dict(
        title="Assets", singular="asset", table="assets", icon="box", group="records",
        roles=roles(clerk="rw", supervisor="r"), order="name", tabs="status",
        actions=[("Maintenance history", "maint", "tool")], deps=[("asset_maintenance", "asset_id", "maintenance records")],
        fields=[
            F("asset_tag", "Asset tag", list=True, search=True, help="Leave blank to generate (AST-0001)"),
            F("name", "Asset name", req=True, list=True, search=True),
            F("category", "Category", "select", opts=["Furniture", "Electronics", "Sports", "Lab equipment", "Books",
                                                     "Vehicle", "Building", "Other"], list=True, filter=True),
            F("location", "Location", list=True),
            F("purchase_date", "Purchase date", "date"),
            F("cost", "Purchase cost", "money", default=0, list=True),
            F("condition", "Condition", "select", opts=["New", "Good", "Fair", "Poor"], default="Good", list=True,
              badge=True),
            F("status", "Status", "select", opts=["In use", "In store", "Under repair", "Disposed"], default="In use",
              list=True, badge=True),
            F("notes", "Notes", "textarea", wide=True),
        ]),

    "asset_maintenance": dict(
        title="Asset maintenance", singular="maintenance record", table="asset_maintenance", icon="tool", group="records",
        roles=roles(clerk="rw", supervisor="r"), order="date DESC", hidden=True,
        fields=[
            F("asset_id", "Asset", "ref", ref="assets", req=True, list=True, filter=True),
            F("date", "Date", "date", req=True, default="today", list=True),
            F("description", "What was done", req=True, list=True, wide=True),
            F("cost", "Cost", "money", default=0, list=True),
            F("performed_by", "Done by", list=True),
        ]),

    "stock_items": dict(
        title="Stock / Inventory", singular="stock item", table="stock_items", icon="package", group="records",
        roles=roles(clerk="rw", supervisor="r"), order="name", tabs="stock_state",
        actions=[("Stock movements", "moves", "repeat")], deps=[("stock_txn", "item_id", "stock movements")],
        fields=[
            F("name", "Item", req=True, list=True, search=True),
            F("category", "Category", "select", opts=["Stationery", "Cleaning", "Teaching aids", "Food", "Sports",
                                                     "Lab supplies", "Other"], list=True, filter=True),
            F("unit", "Unit", default="pcs", list=True),
            F("quantity", "Opening quantity", "int", default=0, list=True, help="After this, use Stock movements"),
            F("min_level", "Re-order level", "int", default=5, list=True),
            F("location", "Store location"),
        ]),

    "stock_txn": dict(
        title="Stock movements", singular="stock movement", table="stock_txn", icon="repeat", group="records",
        roles=roles(clerk="rw", supervisor="r"), order="date DESC, id DESC", hidden=True, no_edit=True,
        fields=[
            F("item_id", "Item", "ref", ref="stock_items", req=True, list=True, filter=True),
            F("kind", "Movement", "select", opts=["IN", "OUT"], req=True, list=True, badge=True, filter=True),
            F("quantity", "Quantity", "int", req=True, list=True),
            F("date", "Date", "date", req=True, default="today", list=True),
            F("party", "Supplier / issued to", list=True),
            F("note", "Note", wide=True),
        ]),

    # ------------------------------------------------------------------ academics
    "substitutes": dict(
        title="Substitutes", singular="substitution", table="substitutes", icon="repeat", group="academic",
        roles=roles(supervisor="rw", teacher="r", clerk="r"), order="date DESC",
        fields=[
            F("date", "Date", "date", req=True, default="today", list=True, filter=False),
            F("class_id", "Class", "ref", ref="classes", req=True, list=True, filter=True),
            F("period", "Period", "int", list=True),
            F("absent_teacher_id", "Absent teacher", "ref", ref="teachers", req=True, list=True),
            F("sub_teacher_id", "Substitute teacher", "ref", ref="teachers", req=True, list=True),
            F("reason", "Reason", list=True, wide=True),
            F("status", "Status", "select", opts=["Assigned", "Completed", "Cancelled"], default="Assigned", list=True,
              badge=True),
        ]),

    "notices": dict(
        title="School Notices", singular="notice", table="notices", icon="megaphone", group="academic",
        roles=roles(clerk="rw", supervisor="rw", teacher="r"), order="pinned DESC, date DESC, id DESC",
        fields=[
            F("title", "Title", req=True, list=True, search=True, wide=True),
            F("body", "Message", "textarea", req=True, wide=True),
            F("audience", "For", "select", opts=["Everyone", "Teachers", "Parents", "Students", "Staff"],
              default="Everyone", list=True, filter=True),
            F("date", "Date", "date", default="today", list=True),
            F("expires", "Hide after", "date"),
            F("pinned", "Pin to top", "bool", default=0, list=True),
        ]),

    "ptm": dict(
        title="Parent-Teacher Meetings", singular="meeting", table="ptm", icon="message", group="academic",
        roles=roles(supervisor="rw", teacher="rw", clerk="r"), order="date DESC", tabs="status",
        fields=[
            F("title", "Title", req=True, list=True, search=True, wide=True),
            F("date", "Date", "date", req=True, default="today", list=True),
            F("time", "Time", "time", list=True),
            F("class_id", "Class", "ref", ref="classes", list=True, filter=True),
            F("student_id", "Student (if one-to-one)", "ref", ref="students", list=True),
            F("teacher_id", "Teacher", "ref", ref="teachers", list=True),
            F("venue", "Venue"),
            F("agenda", "Agenda", "textarea", wide=True),
            F("status", "Status", "select", opts=["Scheduled", "Completed", "Cancelled"], default="Scheduled",
              list=True, badge=True),
            F("outcome", "Outcome / minutes", "textarea", wide=True),
        ]),

    "events": dict(
        title="Calendar events", singular="event", table="events", icon="calendar", group="academic",
        roles=roles(clerk="rw", supervisor="rw", teacher="r"), order="start_date DESC", hidden=True,
        fields=[
            F("title", "Event", req=True, list=True, search=True, wide=True),
            F("kind", "Type", "select", opts=["Holiday", "Exam", "Meeting", "Sports", "Event", "Vacation", "Deadline"],
              default="Event", list=True, filter=True, badge=True),
            F("start_date", "Starts", "date", req=True, default="today", list=True),
            F("end_date", "Ends", "date", list=True),
            F("description", "Details", "textarea", wide=True),
        ]),

    "lesson_plans": dict(
        title="Lesson Planning", singular="lesson plan", table="lesson_plans", icon="file-text", group="academic",
        roles=roles(teacher="rw", supervisor="rw", clerk="r"), order="date DESC", tabs="status", own="teacher_id",
        actions=[("Approve", "approve", "check")],
        fields=[
            F("date", "Date", "date", req=True, default="today", list=True),
            F("class_id", "Class", "ref", ref="classes", req=True, list=True, filter=True),
            F("subject_id", "Subject", "ref", ref="subjects", req=True, list=True, filter=True),
            F("teacher_id", "Teacher", "ref", ref="teachers", default="me", list=True),
            F("topic", "Topic", req=True, list=True, search=True, wide=True),
            F("objectives", "Objectives", "textarea", wide=True),
            F("activities", "Teaching and learning activities", "textarea", wide=True),
            F("resources", "Resources", "textarea"),
            F("homework", "Homework / assessment", "textarea"),
            F("status", "Status", "select", opts=["Draft", "Submitted", "Approved", "Taught"], default="Draft",
              list=True, badge=True),
        ]),

    "logbook": dict(
        title="Teaching Logbook", singular="log entry", table="logbook", icon="notebook", group="academic",
        roles=roles(teacher="rw", supervisor="rw", clerk="r"), order="date DESC, period", own="teacher_id",
        fields=[
            F("date", "Date", "date", req=True, default="today", list=True),
            F("class_id", "Class", "ref", ref="classes", req=True, list=True, filter=True),
            F("subject_id", "Subject", "ref", ref="subjects", req=True, list=True, filter=True),
            F("teacher_id", "Teacher", "ref", ref="teachers", default="me", list=True),
            F("period", "Period", "int", list=True),
            F("topic", "Topic taught", req=True, list=True, search=True, wide=True),
            F("homework", "Homework given", list=True),
            F("status", "Status", "select", opts=["Taught", "Partly taught", "Not taught"], default="Taught",
              list=True, badge=True),
            F("remarks", "Remarks", "textarea", wide=True),
        ]),

    "timetable": dict(
        title="Timetable", singular="period", table="timetable", icon="clock", group="academic",
        roles=roles(supervisor="rw", teacher="r", clerk="r"), order="day, period", hidden=True,
        fields=[
            F("class_id", "Class", "ref", ref="classes", req=True, list=True, filter=True),
            F("day", "Day", "select", opts=["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"], req=True, list=True),
            F("period", "Period", "int", req=True, list=True),
            F("subject_id", "Subject", "ref", ref="subjects", req=True, list=True),
            F("teacher_id", "Teacher", "ref", ref="teachers", list=True),
            F("room", "Room", list=True),
        ]),

    "periods": dict(
        title="School periods", singular="period", table="periods", icon="clock", group="academic",
        roles=roles(supervisor="rw", teacher="r", clerk="r"), order="number", hidden=True,
        fields=[
            F("number", "Order", "int", req=True, list=True, help="1, 2, 3 ... top to bottom on the timetable"),
            F("label", "Name", req=True, list=True, help="e.g. Period 1, Break, Lunch, Assembly"),
            F("start_time", "Starts", "time", req=True, list=True),
            F("end_time", "Ends", "time", req=True, list=True),
            F("kind", "Type", "select", opts=["Lesson", "Break"], default="Lesson", req=True, list=True, badge=True),
        ]),

    # ------------------------------------------------------------------ exams and conduct
    "exams": dict(
        title="Exams", singular="exam", table="exams", icon="award", group="exams",
        roles=roles(supervisor="rw", teacher="r", clerk="r"), order="id DESC", tabs="status",
        actions=[("Schedule", "schedule", "calendar"), ("Marks", "marks", "edit"), ("Results", "results", "list")],
        deps=[("marks", "exam_id", "marks"), ("exam_schedule", "exam_id", "timetable entries")],
        fields=[
            F("name", "Exam name", req=True, list=True, search=True, sec="Basics"),
            F("code", "Exam code", list=True),
            F("kind", "Type", "select", opts=["Class test", "Mid-term", "End of term", "Mock", "BECE mock", "WASSCE mock"],
              default="End of term", list=True, filter=True),
            F("class_id", "Class", "ref", ref="classes", req=True, list=True, filter=True),
            F("academic_year", "Academic year", default="year", list=True),
            F("term", "Term", "select", opts=TERMS, default="term", list=True, filter=True),
            F("start_date", "Start date", "date", list=True, sec="Dates and marks"),
            F("end_date", "End date", "date", list=True),
            F("term_end", "Vacation date (term ends)", "date", help="Printed on the report card. Leave empty to use the date in Settings."),
            F("next_term", "Resumption date (next term begins)", "date", help="Printed on the report card. Leave empty to use the date in Settings."),
            F("class_max", "Class score out of", "int", default="class_max", req=True),
            F("exam_max", "Exam score out of", "int", default="exam_max", req=True),
            F("status", "Status", "select", opts=["Scheduled", "Ongoing", "Completed", "Published"],
              default="Scheduled", list=True, badge=True,
              help="Set to Published when marks are final. Parents (and students, if allowed in Settings) can then see the results."),
        ]),

    "exam_schedule": dict(
        title="Exam timetable", singular="paper", table="exam_schedule", icon="calendar", group="exams",
        roles=roles(supervisor="rw", teacher="r", clerk="r"), order="date, start_time", hidden=True,
        fields=[
            F("exam_id", "Exam", "ref", ref="exams", req=True, list=True, filter=True),
            F("subject_id", "Subject", "ref", ref="subjects", req=True, list=True),
            F("date", "Date", "date", req=True, list=True),
            F("start_time", "Starts", "time", list=True),
            F("end_time", "Ends", "time", list=True),
            F("room", "Room / hall", list=True),
        ]),

    "discipline": dict(
        title="Discipline", singular="incident", table="discipline", icon="alert", group="exams",
        roles=roles(teacher="rw", supervisor="rw", clerk="r"), order="date DESC", tabs="status",
        fields=[
            F("student_id", "Student", "ref", ref="students", req=True, list=True, filter=True),
            F("date", "Date", "date", req=True, default="today", list=True),
            F("kind", "Type", "select", opts=["Lateness", "Truancy", "Fighting", "Disrespect", "Uniform", "Bullying",
                                              "Cheating", "Other"], list=True, filter=True),
            F("severity", "Severity", "select", opts=["Minor", "Moderate", "Serious"], default="Minor", list=True,
              badge=True),
            F("description", "What happened", "textarea", req=True, wide=True),
            F("action_taken", "Action taken", "textarea", wide=True),
            F("status", "Status", "select", opts=["Open", "Resolved"], default="Open", list=True, badge=True),
            F("ack_on", "Acknowledged by parent on", "date", sec="hidden"),
        ]),

    "activities": dict(
        title="Activities", singular="activity", table="activities", icon="trophy", group="exams",
        roles=roles(teacher="rw", supervisor="rw", clerk="r"), order="date DESC",
        fields=[
            F("student_id", "Student", "ref", ref="students", req=True, list=True, filter=True),
            F("name", "Activity", req=True, list=True, search=True),
            F("category", "Category", "select", opts=["Sports", "Club", "Cultural", "Academic", "Community"], list=True,
              filter=True),
            F("date", "Date", "date", default="today", list=True),
            F("role", "Role / position", list=True),
            F("achievement", "Achievement", list=True, wide=True),
        ]),

    # ------------------------------------------------------------------ finance
    "fee_structure": dict(
        title="Fee Structure", singular="fee item", table="fee_structure", icon="tag", group="finance",
        roles=roles(clerk="rw", supervisor="r"), order="name", deps=[("payments", "fee_id", "payments")],
        fields=[
            F("name", "Fee item", req=True, list=True, search=True, help="e.g. Tuition, PTA, Feeding, Books"),
            F("class_id", "Class (blank = every class)", "ref", ref="classes", list=True, filter=True),
            F("term", "Charged", "select", opts=["Every term", "Term 1", "Term 2", "Term 3"], default="Every term",
              list=True, req=True),
            F("amount", "Amount", "money", req=True, list=True),
        ]),

    "payments": dict(
        title="Fee Collection", singular="payment", table="payments", icon="wallet", group="finance",
        roles=roles(clerk="rw", supervisor="r"), order="date DESC, id DESC", no_edit=False,
        actions=[("Receipt", "receipt", "printer")],
        fields=[
            F("student_id", "Student", "ref", ref="students", req=True, list=True, filter=True),
            F("fee_id", "Fee item (optional)", "ref", ref="fee_structure", list=True),
            F("amount", "Amount paid", "money", req=True, list=True),
            F("method", "Method", "select", opts=["Cash", "Mobile Money", "Bank deposit", "Cheque"], default="Cash",
              list=True, filter=True),
            F("date", "Date", "date", req=True, default="today", list=True),
            F("receipt_no", "Receipt no.", list=True, search=True, help="Leave blank to generate"),
            F("academic_year", "Year", default="year"),
            F("term", "Term", "select", opts=TERMS, default="term", list=True),
            F("note", "Note", wide=True),
        ]),

    "transactions": dict(
        title="Daily accounts entries", singular="entry", table="transactions", icon="book-open", group="finance",
        roles=roles(clerk="rw", supervisor="r"), order="date DESC, id DESC", hidden=True,
        fields=[
            F("date", "Date", "date", req=True, default="today", list=True),
            F("kind", "Type", "select", opts=["Income", "Expense"], req=True, list=True, badge=True, filter=True),
            F("category", "Category", "select", opts=["Donation", "Grant", "Canteen", "Salaries", "Utilities", "Repairs",
                                                      "Supplies", "Transport", "Events", "Other"], list=True, filter=True),
            F("description", "Description", req=True, list=True, search=True, wide=True),
            F("amount", "Amount", "money", req=True, list=True),
            F("reference", "Reference / voucher", list=True),
        ]),

    # ------------------------------------------------------------------ support
    "helpdesk": dict(
        title="Helpdesk", singular="ticket", table="helpdesk", icon="life-buoy", group="support",
        roles=roles(clerk="rw", teacher="rw", supervisor="rw"), order="id DESC", tabs="status",
        fields=[
            F("subject", "Subject", req=True, list=True, search=True, wide=True),
            F("category", "Category", "select", opts=["IT / computers", "Facilities", "Academic", "Finance", "Other"],
              list=True, filter=True),
            F("priority", "Priority", "select", opts=["Low", "Medium", "High", "Urgent"], default="Medium", list=True,
              badge=True, filter=True),
            F("description", "Describe the problem", "textarea", req=True, wide=True),
            F("status", "Status", "select", opts=["Open", "In progress", "Resolved", "Closed"], default="Open",
              list=True, badge=True),
            F("assigned_to", "Assigned to", "ref", ref="users", list=True),
            F("response", "Response", "textarea", wide=True),
        ]),

    "complaints": dict(
        title="Complaints", singular="complaint", table="complaints", icon="flag", group="support",
        roles=roles(supervisor="r"), order="id DESC", tabs="status",
        fields=[
            F("title", "Title", req=True, list=True, search=True, wide=True),
            F("kind", "About", "select", opts=["Student", "Teacher", "Parent", "Facilities", "Fees", "Other"],
              list=True, filter=True),
            F("complainant", "Complainant", list=True),
            F("student_id", "Student concerned", "ref", ref="students"),
            F("date", "Date", "date", default="today", list=True),
            F("description", "Details", "textarea", req=True, wide=True),
            F("status", "Status", "select", opts=["Pending", "Under review", "Resolved", "Rejected"], default="Pending",
              list=True, badge=True, help="Only the admin can change this. The parent sees the status and your feedback."),
            F("resolution", "Feedback to the complainant", "textarea", wide=True,
              help="Explain what was done, or why it was rejected. A parent who sent this complaint sees it."),
        ]),

    "documents": dict(
        title="Documents", singular="document", table="documents", icon="folder", group="support",
        roles=roles(clerk="rw", supervisor="r", teacher="r"), order="id DESC", tabs="status",
        actions=[("Verify", "verify", "check"), ("Reject", "reject", "x")],
        fields=[
            F("title", "Document", req=True, list=True, search=True),
            F("doc_type", "Type", "select", opts=["Birth certificate", "Passport photo", "Previous report", "ID proof",
                                                  "NHIS card", "Transfer letter", "Teaching certificate", "Other"],
              list=True, filter=True),
            F("student_id", "Student", "ref", ref="all_students", list=True),
            F("teacher_id", "Teacher", "ref", ref="teachers", list=True),
            F("file", "File", "file", wide=True, list=True),
            F("status", "Status", "select", opts=["Pending", "Verified", "Rejected"], default="Pending", list=True,
              badge=True),
            F("remarks", "Remarks", wide=True),
        ]),
}

REFS["all_students"] = ("students", "full_name || ' (' || admission_no || ')'", "1=1", "full_name")

MODULES["sms_log"] = dict(
    title="Message history", singular="message", table="sms_log", icon="message", group="support",
    roles=roles(clerk="r", supervisor="r"), order="id DESC", hidden=True, no_add=True, no_edit=True, tabs="status",
    fields=[
        F("created", "Sent", list=True),
        F("to_name", "To", list=True, search=True),
        F("phone", "Phone", "tel", list=True, search=True),
        F("message", "Message", "textarea", list=True),
        F("status", "Status", "select", opts=["Sent", "Failed", "Test"], list=True, badge=True),
        F("detail", "Provider reply"),
    ])

MODULES["library"] = dict(
    title="Digital Library", singular="resource", table="library", icon="book-open", group="academic",
    roles=roles(teacher="rw", supervisor="rw", clerk="rw"), order="id DESC",
    fields=[
        F("title", "Title", req=True, list=True, search=True, wide=True),
        F("kind", "Kind", "select", opts=["Textbook", "Past question", "Notes", "Revision guide", "Other"], req=True,
          list=True, filter=True, badge=True),
        F("exam_body", "Exam", "select", opts=["BECE", "WASSCE", "Mock", "Class exam"], list=True, filter=True),
        F("subject", "Subject", list=True, search=True),
        F("class_id", "Class (blank = everyone)", "ref", ref="all_classes", list=True, filter=True),
        F("year", "Year", "int", list=True),
        F("file", "File (PDF, Word, PowerPoint, image)", "file", req=True, wide=True),
        F("description", "Description", "textarea", wide=True),
    ])

MODULES["salaries"] = dict(
    title="Salaries", singular="salary", table="salaries", icon="dollar", group="finance",
    roles=dict(admin="rw"), order="id", hidden=True,
    fields=[
        F("user_id", "Staff member", "ref", ref="staff", req=True, list=True),
        F("basic", "Basic salary (monthly)", "money", req=True, list=True),
        F("allowances", "Allowances (monthly)", "money", default=0, list=True),
        F("other_deductions", "Other deductions (monthly)", "money", default=0, list=True, help="Loans, welfare dues, etc."),
        F("bank", "Bank / mobile money"),
        F("account_no", "Account number", list=True),
        F("ssnit_no", "SSNIT number"),
        F("tin", "TIN"),
        F("status", "Status", "select", opts=["Active", "Inactive"], default="Active", list=True, badge=True),
    ])

MODULES["payslips"] = dict(
    title="Payslips", singular="payslip", table="payslips", icon="file-text", group="finance",
    roles=dict(admin="r"), order="month DESC, id", hidden=True, no_add=True, no_edit=True,
    fields=[
        F("month", "Month", list=True), F("user_id", "Staff member", "ref", ref="staff", list=True),
        F("basic", "Basic", "money", list=True), F("allowances", "Allowances", "money"), F("gross", "Gross", "money", list=True),
        F("ssnit_employee", "SSNIT (employee)", "money"), F("taxable", "Taxable", "money"), F("paye", "PAYE tax", "money", list=True),
        F("other_deductions", "Other deductions", "money"), F("net", "Net pay", "money", list=True),
        F("ssnit_employer", "SSNIT (employer)", "money"), F("status", "Status", "select", opts=["Draft", "Paid"], list=True, badge=True),
        F("paid_on", "Paid on", "date"),
    ])

MODULES["homework"] = dict(
    title="Homework", singular="assignment", table="homework", icon="notebook", group="academic",
    roles=roles(supervisor="rw", teacher="rw", clerk="r"), order="due_date DESC", own="created_by", scope="class_id",
    fields=[
        F("class_id", "Class", "ref", ref="classes", req=True, list=True, filter=True),
        F("subject_id", "Subject", "ref", ref="subjects", list=True),
        F("title", "Title", req=True, list=True, search=True, wide=True),
        F("description", "Instructions", "textarea", wide=True),
        F("due_date", "Due date", "date", req=True, list=True, default="today"),
        F("file", "Attach a file (optional)", "file"),
    ])

MODULES["leave_requests"] = dict(
    title="Leave requests", singular="leave request", table="leave_requests", icon="calendar", group="academic",
    roles=roles(clerk="rw", supervisor="rw", teacher="r"), order="id DESC", tabs="status",
    fields=[
        F("student_id", "Pupil", "ref", ref="students", req=True, list=True, filter=True),
        F("from_date", "From", "date", req=True, list=True),
        F("to_date", "To", "date", req=True, list=True),
        F("reason", "Reason", "textarea", req=True, wide=True),
        F("status", "Status", "select", opts=["Pending", "Approved", "Declined"], default="Pending", list=True, badge=True),
        F("reply", "Note to parent", wide=True),
    ])

MODULES["doc_requests"] = dict(
    title="Document requests", singular="request", table="doc_requests", icon="folder", group="support",
    roles=roles(clerk="rw", supervisor="r"), order="id DESC", tabs="status",
    fields=[
        F("student_id", "Pupil", "ref", ref="students", req=True, list=True, filter=True),
        F("doc_type", "Document", "select", opts=["Admission letter", "Transfer letter", "Testimonial", "Fee clearance", "Other"], req=True, list=True, filter=True),
        F("note", "Parent's note", "textarea", wide=True),
        F("status", "Status", "select", opts=["Pending", "Ready", "Declined"], default="Pending", list=True, badge=True),
        F("file", "Upload the finished document", "file"),
        F("reply", "Note to parent", wide=True),
    ])

MODULES["transport_routes"] = dict(
    title="Transport routes", singular="route", table="transport_routes", icon="bus", group="support",
    roles=roles(clerk="rw", supervisor="r", teacher="r"), order="name",
    extra_cols={"riders": "(SELECT COUNT(*) FROM students s WHERE s.transport_id=t.id AND s.status='Active')"},
    fields=[
        F("name", "Route name", req=True, list=True, search=True),
        F("pickup_points", "Pickup points", "textarea", wide=True),
        F("morning_time", "Morning pickup", "time", list=True),
        F("afternoon_time", "Afternoon drop-off", "time", list=True),
        F("driver", "Driver", list=True),
        F("driver_phone", "Driver phone", "tel", list=True),
        F("vehicle_no", "Vehicle number", list=True),
    ])

# these four are used through their own pages; the module entries create the tables
MODULES["contact_changes"] = dict(
    title="Contact changes", singular="change", table="contact_changes", icon="user", group="support",
    roles=dict(admin="r", clerk="r"), order="id DESC", hidden=True, no_add=True, no_edit=True,
    fields=[F("student_id", "Pupil", "ref", ref="students", list=True), F("new_parent_phone", "Parent phone", "tel", list=True),
            F("new_parent_email", "Parent email", "email", list=True), F("new_address", "Address", list=True),
            F("new_phone", "Pupil phone", "tel"), F("status", "Status", "select", opts=["Pending", "Approved", "Declined"], list=True, badge=True)])

MODULES["pmessages"] = dict(
    title="Messages", singular="message", table="pmessages", icon="message", group="academic",
    roles={}, order="id DESC", hidden=True, no_add=True, no_edit=True,
    fields=[F("student_id", "Pupil", "ref", ref="students", list=True), F("teacher_id", "Teacher (0 = head teacher)", "int", list=True),
            F("sender", "From", list=True), F("kind", "Type", list=True), F("body", "Message", "textarea", list=True),
            F("preferred_date", "Preferred date", "date"), F("created", "Sent"), F("seen", "Seen", "int"),
            F("status", "Status", "select", opts=["Open", "Pending", "Resolved", "Rejected"], default="Open")])

MODULES["reset_requests"] = dict(
    title="Password requests", singular="request", table="reset_requests", icon="key", group="admin",
    roles=dict(admin="r", clerk="r"), order="id DESC", hidden=True, no_add=True, no_edit=True,
    fields=[F("username", "Username", list=True), F("phone", "Phone", list=True), F("user_id", "User", "ref", ref="users"),
            F("created", "Asked on", list=True), F("status", "Status", "select", opts=["Pending", "Done"], list=True, badge=True)])

MODULES["remark_bank"] = dict(
    title="Remark bank", singular="remark", table="remark_bank", icon="message", group="exams", hidden=True,
    roles=roles(supervisor="rw", teacher="rw"), order="kind, band, id",
    fields=[
        F("kind", "Used for", "select", opts=["Class teacher's remark", "Headmaster's remark", "Conduct", "Interest"], req=True, list=True, filter=True),
        F("band", "Pupil's level", "select", opts=["Any", "Excellent (80% and above)", "Good (60 to 79%)", "Average (45 to 59%)", "Needs help (below 45%)"], default="Any", req=True, list=True, filter=True,
          help="Auto-fill picks remarks that match each pupil's average. 'Any' is used for everyone."),
        F("text", "Remark", req=True, list=True, search=True, wide=True),
    ])


# Sidebar, in the order shown in the video. (label, url endpoint or module key, icon, who, badge)
GROUPS = [
    ("overview", "Overview"), ("records", "Records"), ("academic", "Academic"), ("exams", "Exams & conduct"),
    ("finance", "Finance"), ("support", "Support"), ("admin", "Administration")]
