# School Management System

One website for the whole school, modelled on the video: dark sidebar, KPI dashboard with quick actions, pop-up forms,
status tabs, and a module for each part of school life. Built with Flask + SQLite (no other services needed).

## Run it
    pip install -r requirements.txt
    python app.py       # open http://127.0.0.1:5000 ; the first screen creates your admin account
    python app.py seed  # optional demo data. Logins: admin/admin123, teacher1/teacher123, clerk/clerk123,
                        # supervisor/super123, parent1/parent123, student1/student123

## Who can do what
- admin: everything, settings, users, activity log
- clerk (office): admissions, students, parents, fees, accounts, assets, stock, documents, notices, reports
- supervisor (head): read most things; manage timetable, substitutes, exams, notices, lesson-plan approval, discipline
- teacher: own classes: attendance, marks for own subjects, lesson plans, logbook, discipline, activities, PTM
- parent / student: own portal: results, attendance, fees, notices (create logins with the key icon)

## Modules
Dashboard, Reports | Admissions (enrol in one click), Students (full profile), Classes & Sections, Parents (auto-created from the
student form), Assets (+ maintenance), Stock/Inventory (+ movements, low-stock alerts), Subjects, Teachers | Timetable (clash
checking), Attendance (mark all, copy previous day, report), Substitutes, School Notices, PTM, Calendar, Lesson Planning
(approval), Teaching Logbook | Exams, Exam timetable, Marks entry, Results with positions, Report cards (PDF, Academic Report
layout), Hall tickets (PDF), Discipline, Activities | Fee Structure, Fee Collection (receipts), Daily Accounts | Helpdesk,
Complaints, Documents (verify/reject) | Users & Staff, Settings, Activity log, My Account.

## Fees
Balance = arrears + fee items due so far this academic year (an "Every term" item counts once per term reached) minus payments
made this academic year. Change the current term in Settings and every balance updates.

## Files
    app.py         routes, access rules, pages      modules.py    every list-and-form module as data (one entry = new module)
    db.py          tables built from modules.py     grading.py    totals, positions, remarks
    report_pdf.py  report cards                     hall_tickets.py  hall tickets
    seed.py        demo data                        templates/, static/  pages and styling
    uploads/       photos and documents (served only to signed-in users)


## What is new in this version

- **Teachers** can add and edit pupils and subjects, but only in classes they teach (class teacher, assistant, or a subject/timetable slot). They cannot delete pupils.
- **Empty class lists** now explain themselves ("There are no classes yet. Add a class first") with a link.
- **PDF and Excel**: every list and report has a **PDF** button. The other button is **Excel (CSV)**, a plain spreadsheet file for Excel or Google Sheets.
- **Periods and times**: edit under *Periods & times* (add, rename, change times, add breaks). School days are ticked in Settings.
- **Messages (SMS)**: to a class, all parents, parents who owe fees, parents of absent pupils, staff, or one number. Runs in *test mode* until you add a provider key in Settings (Arkesel is supported). The Arkesel call has not been tested against the live service, so send one message to yourself first.
- **Insights**: a rule-based analysis of marks and attendance (weakest subjects, falling averages, low attendance, pupils needing support). It is not an AI service.
- **BECE / WASSCE aggregates**: best 4 core + best 2 others (BECE), best 3 core + best 3 electives (WASSCE). Core subjects are matched by the words in Settings. Check the rules and grade bands against current exam body guidance.
- **Payroll**: staff salaries, monthly payslips with SSNIT and PAYE (bands editable in Settings), printable payslips, mark as paid (adds an expense in Daily Accounts). Verify rates with GRA/SSNIT.
- **Online admissions**: public form at `/apply/<school-code>` (switch on in Settings), status check with reference and phone number.
- **Digital library**: past questions and textbooks for staff, parents and pupils; staff upload under *Manage*.
- **Many schools**: each school has its own database and its own admin. The person running the install uses `/platform` (the first admin made at setup can sign in there) to add, suspend or reset schools. Sign-in asks for the school when there is more than one.
- **Backup**: Settings > Download backup.

## Putting it online

1. Use a server with Python 3.11+ and `pip install -r requirements.txt gunicorn`.
2. Set `SECRET_KEY` to a long random value, `PRODUCTION=1`, and `DATA_DIR` to a folder that is kept safe.
3. Run `gunicorn -w 2 -b 0.0.0.0:8000 app:app` behind HTTPS (Caddy or nginx).
4. Download backups regularly; all data is in `DATA_DIR` (registry.db, schools/, uploads/).

## Parent and student portal (version 3)

- **Publishing results:** results show to parents and students only when an exam's status is *Published*. Setting it to Published also texts the class's parents (if switched on in Settings).
- **Report cards:** parents download the PDF from their child's Results tab. Students can view but not download. Settings control whether parents may download, and whether students see results, remarks and fees.
- **Alerts:** a parent is texted when their child is marked absent today (unless approved leave covers the day). The portal home also shows absences, new results, fee balance, homework due, unread messages and conduct notes waiting for acknowledgement.
- **Fees:** parents see statements, receipts and balances; payment is recorded by the office.
- **Homework** (teachers post, scoped to their classes), **timetable and exam timetable**, **messages and meeting requests** to class and subject teachers, **leave requests** (shown on the attendance page), **contact detail changes** (office approves), **document requests** (office uploads the finished file), **conduct acknowledgement**, **progress chart**, **past questions grouped by exam body and subject**, **transport routes and boarding**.
- **Forgotten password:** "Forgot your password?" on the sign-in page. The office sees the request under *Password requests* and makes a new password (shown once, texted if SMS is live).
- **Installable web page:** on a phone, use the browser's "Add to home screen".
- Not done: Twi/Ewe labels (needs a native speaker to check the wording).

## Changes in version 4

- **Parents** no longer see Homework or Library (students do). Parents can send **complaints** to the head teacher and read the answer.
- **Messages:** a parent can write to the class or subject teachers (only that teacher reads it; the admin sees only that a message was sent) or to the **Head teacher / Proprietor** (the admin reads and replies). Note that the database file itself still contains every message, so protect backups.
- **Complaints:** only the admin changes the status (Pending, Under review, Resolved, Rejected) and writes feedback. The supervisor can read. The parent sees status and feedback.
- **Publish results:** admin page *Exams > Publish results*. Parents see an exam only after it is published. Hide it to take it back.
- **Vacation and resumption dates:** set in *Settings > Academic calendar*, or for one exam in the exam form (overrides Settings). They print on the report card.
- **Report card letters:** *Settings > Report card letters* sets capitals, lowercase or Title Case for everything or for one part, with a sample card to check.

## Version 4 notes

- **Parents** no longer see Homework or the Library (students do). Parents keep Timetable, Messages, Leave, Requests, Complaints and My details.
- **Messages:** a parent can write to the class or a subject teacher (private between them) or to the *Head teacher / Proprietor* (the admin). The admin only opens messages sent to the head teacher and sets their status (Open, Pending, Resolved, Rejected). For parent-teacher messages the admin sees only who wrote to whom and when, under Messages.
- **Complaints:** parents send them from the portal. Only the admin can change the status (Pending, Under review, Resolved, Rejected) and write feedback, which the parent sees.
- **Publish results:** Exams > *Publish results* (admin). Hide them again at any time.
- **Report card setup:** Exams > *Report card setup* (admin): vacation and resumption dates (printed on the card and shown to parents) and letter case (everything, or one part at a time).
- **Phone and tablet:** tables become cards on small screens, tabs scroll sideways, and every page was checked at 375 and 768 pixels wide for sideways scrolling.
- **Look:** banner headers, a background on the sign-in pages and dashboards, and soft page backgrounds.

## Version 5 notes (navigation and layout)

- **Sidebar:** groups fold and unfold (your choice is remembered), the star beside any item pins it to a *Pinned* list at the top, and the panel button at the top collapses the menu to icons only. On tablet-width screens it starts collapsed.
- **Search:** the top bar searches pupils, staff, parents, receipts, fee items and admissions. Press `/` to jump to it. Teachers only find pupils in their own classes.
- **Breadcrumbs** now show the group, for example Records / Students.
- **Pop-up forms** are taller, full-screen on phones, and have an "open as full page" arrow. A short confirmation appears after saving.
- **Dashboard banner** is shorter and has a button to shrink it further.
- **Empty lists** say what is missing and offer the main action, such as *Add the first student*.
- **Phones:** status tabs wrap into pills, KPI cards adjust to the width, and row icons are larger on touch screens.

## v6 notes
- **Remarks auto-fill** (Exams > Remarks): optional panel to fill class teacher's remark, headmaster's remark, conduct or interest for all pupils or only ticked ones, either matched to each pupil's average (varied) or one chosen remark. Optionally only empty boxes. Nothing is saved until you press Save, and every box stays typeable. Edit the wording in the **Remark bank** (`/m/remark_bank`).
- Softer dashboard styling (rounder cards, tinted KPI tiles). The Dribbble page could not be read by the tool, so this is a general modern-dashboard refresh.

## v7 notes
- New bright royal-blue design with tinted stat tiles, coloured status tabs and icon chips.
- **Light / Dark / Auto** button in the top bar (and on the sign-in page). The choice is remembered per browser; Auto follows the device. Logic is in `static/theme.js`; colours are tokens at the top of `static/style.css`.
