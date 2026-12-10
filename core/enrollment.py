"""Four-year registrar for the students of a fictional local university."""
from __future__ import annotations

import json
import re
import sqlite3
import time
import uuid

from .history import _db, _lock, _ensure_column
from . import curriculum
from .tuition import require_paid

UNIVERSITY = "جامعة نيرافكسل"
UNIVERSITY_EN = "Niravexel University"
LEGACY_SAMPLES = {"MAS101", "MAS102", "MAS103", "MAS201"}
MIN_TERM_CREDITS = 9
_ready: sqlite3.Connection | None = None


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False)


def _load(value: str | None, fallback: object) -> object:
    try:
        return json.loads(value or "")
    except (TypeError, json.JSONDecodeError):
        return fallback


def _init() -> sqlite3.Connection:
    global _ready
    with _lock:
        conn = _db()
        if _ready is conn:
            return conn
        conn.execute("""CREATE TABLE IF NOT EXISTS student_profile(
            id INTEGER PRIMARY KEY CHECK(id=1), name TEXT, student_number TEXT,
            level TEXT, department TEXT, passed_courses TEXT NOT NULL DEFAULT '[]',
            updated REAL NOT NULL)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS course_catalog(
            code TEXT PRIMARY KEY, name TEXT NOT NULL, credits REAL NOT NULL,
            prerequisites TEXT NOT NULL DEFAULT '[]', schedule TEXT NOT NULL DEFAULT '[]',
            active INTEGER NOT NULL DEFAULT 1, updated REAL NOT NULL)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS enrollment_plans(
            id TEXT PRIMARY KEY, course_codes TEXT NOT NULL, credits REAL NOT NULL,
            status TEXT NOT NULL, created REAL NOT NULL, confirmed REAL,
            note TEXT)""")
        _ensure_column(conn, "enrollment_plans", "preview", "TEXT")
        _ensure_column(conn, "enrollment_plans", "schedule_preferences", "TEXT NOT NULL DEFAULT '{}'")
        _ensure_column(conn, "enrollment_plans", "period", "TEXT NOT NULL DEFAULT '1:1:COMMON'")
        _ensure_column(conn, "enrollment_plans", "student_id", "INTEGER NOT NULL DEFAULT 1")
        _ensure_column(conn, "student_profile", "study_year", "INTEGER NOT NULL DEFAULT 1")
        _ensure_column(conn, "student_profile", "term", "INTEGER NOT NULL DEFAULT 1")
        _ensure_column(conn, "student_profile", "track", "TEXT NOT NULL DEFAULT 'COMMON'")
        _ensure_column(conn, "student_profile", "cgpa", "REAL")
        conn.execute("""CREATE TABLE IF NOT EXISTS demo_registrations(
            code TEXT PRIMARY KEY, plan_id TEXT NOT NULL REFERENCES enrollment_plans(id),
            course_snapshot TEXT NOT NULL)""")
        now = time.time()
        with conn:
            from . import sections
            sections.init(conn)
            conn.execute("""CREATE TABLE IF NOT EXISTS term_registrations(
                period TEXT NOT NULL, code TEXT NOT NULL, plan_id TEXT NOT NULL REFERENCES enrollment_plans(id),
                course_snapshot TEXT NOT NULL, PRIMARY KEY(period,code))""")
            conn.execute("""INSERT OR IGNORE INTO term_registrations
                SELECT '1:1:COMMON',code,plan_id,course_snapshot FROM demo_registrations""")
            conn.execute("""INSERT OR IGNORE INTO student_profile
                (id,name,student_number,level,department,passed_courses,updated)
                VALUES(1,'طالب تجريبي','1000','الأول','مشترك','[]',?)""", (now,))
            conn.execute("""CREATE TABLE IF NOT EXISTS students(
                id INTEGER PRIMARY KEY, student_number TEXT NOT NULL UNIQUE COLLATE NOCASE,
                name TEXT NOT NULL, level TEXT, department TEXT, passed_courses TEXT NOT NULL DEFAULT '[]',
                updated REAL NOT NULL, study_year INTEGER NOT NULL DEFAULT 1, term INTEGER NOT NULL DEFAULT 1,
                track TEXT NOT NULL DEFAULT 'COMMON', cgpa REAL)""")
            if not conn.execute("SELECT 1 FROM students LIMIT 1").fetchone():
                conn.execute("""INSERT INTO students
                    SELECT id,'1000',COALESCE(NULLIF(name,''),'طالب تجريبي'),level,department,passed_courses,
                           updated,study_year,term,track,cgpa FROM student_profile""")
                conn.executemany("""INSERT INTO students(student_number,name,level,department,updated)
                    VALUES(?,?,'1','مشترك',?)""",
                    [("1001", "سلمى عادل", now), ("1002", "عمر نادر", now), ("1003", "ليلى سامح", now)])
            # Public numbers change; internal student keys on payments, plans and chats stay intact.
            mismatch = "student_number <> CAST(id + 999 AS TEXT)"
            if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='imported_students'").fetchone():
                mismatch += " AND id NOT IN (SELECT student_id FROM imported_students)"
            if conn.execute(f"SELECT 1 FROM students WHERE {mismatch} LIMIT 1").fetchone():
                conn.execute(f"UPDATE students SET student_number=? || id WHERE {mismatch}", (uuid.uuid4().hex + "-",))
                conn.execute(f"UPDATE students SET student_number=CAST(id + 999 AS TEXT) WHERE {mismatch}")
            conn.execute("""CREATE TABLE IF NOT EXISTS student_registrations(
                student_id INTEGER NOT NULL REFERENCES students(id), period TEXT NOT NULL, code TEXT NOT NULL,
                plan_id TEXT NOT NULL REFERENCES enrollment_plans(id), course_snapshot TEXT NOT NULL,
                PRIMARY KEY(student_id,period,code))""")
            _ensure_column(conn, "student_registrations", "withdrawn", "INTEGER NOT NULL DEFAULT 0")
            conn.execute("""INSERT OR IGNORE INTO student_registrations(student_id,period,code,plan_id,course_snapshot)
                SELECT 1,period,code,plan_id,course_snapshot FROM term_registrations""")
            conn.execute("""CREATE TABLE IF NOT EXISTS schedule_edits(
                chat_id TEXT PRIMARY KEY REFERENCES chats(id) ON DELETE CASCADE,
                student_id INTEGER NOT NULL REFERENCES students(id), period TEXT NOT NULL, ref TEXT NOT NULL,
                request TEXT NOT NULL, preview TEXT, done INTEGER NOT NULL DEFAULT 0)""")
            conn.execute("""CREATE TABLE IF NOT EXISTS chat_students(
                chat_id TEXT PRIMARY KEY REFERENCES chats(id) ON DELETE CASCADE,
                student_id INTEGER NOT NULL REFERENCES students(id))""")
            conn.execute("""CREATE TABLE IF NOT EXISTS office_replies(
                message_id INTEGER PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
                chat_id TEXT NOT NULL, command TEXT NOT NULL, agent TEXT NOT NULL, reply TEXT NOT NULL)""")
            _ensure_column(conn, "office_replies", "student_id", "INTEGER NOT NULL DEFAULT 1")
            _ensure_column(conn, "schedule_edits", "cancelled", "INTEGER NOT NULL DEFAULT 0")
            conn.execute('''CREATE TABLE IF NOT EXISTS schedule_edit_history(
                ref TEXT PRIMARY KEY, student_id INTEGER, chat_id TEXT, period TEXT,
                request TEXT, preview TEXT, done INTEGER, cancelled INTEGER)''')
            conn.execute("""CREATE TABLE IF NOT EXISTS tuition_payments(
                ref TEXT PRIMARY KEY, student_id INTEGER NOT NULL REFERENCES students(id),
                year INTEGER NOT NULL, term INTEGER NOT NULL, cents INTEGER NOT NULL CHECK(cents>0),
                created REAL NOT NULL, paid REAL)""")
            conn.execute("""CREATE TABLE IF NOT EXISTS student_statements(
                ref TEXT PRIMARY KEY, student_id INTEGER NOT NULL REFERENCES students(id), year INTEGER NOT NULL,
                term INTEGER NOT NULL, track TEXT NOT NULL, created REAL NOT NULL,
                UNIQUE(student_id,year,term,track))""")
            _ensure_column(conn, "tuition_payments", "cancelled", "INTEGER NOT NULL DEFAULT 0")
            conn.executemany("""INSERT OR IGNORE INTO course_catalog
                (code,name,credits,prerequisites,schedule,active,updated) VALUES(?,?,?,?,?,1,?)""",
                [(code, name, hours, _json(prereqs.split()), "[]", now)
                 for code, (name, hours, prereqs) in curriculum.COURSES.items()])
        _ready = conn
        return conn


def get_profile(student_id: int = 1) -> dict:
    conn = _init()
    row = conn.execute("SELECT name,student_number,level,department,passed_courses,updated,study_year,term,track,cgpa FROM students WHERE id=?", (student_id,)).fetchone()
    if not row:
        raise ValueError("الرقم الجامعي غير موجود.")
    return {"name": row[0] or "", "student_number": row[1] or "", "level": row[2] or "", "department": row[3] or "",
            "passed_courses": _load(row[4], []), "updated": row[5], "study_year": row[6], "term": row[7],
            "track": row[8], "cgpa": row[9]}


def save_profile(data: dict, student_id: int = 1) -> dict:
    from .student_auth import current_student
    if current_student.get() is not None:
        raise ValueError("السنة والقسم والمعدل والمواد المجتازة محددة من كشوف الإدارة ولا تتغير من حساب الطالب.")
    # Preserve the legacy level/department fields as inputs to the profile API.
    data = dict(data)
    if "level" in data and "study_year" not in data:
        value = str(data["level"]).strip()
        labels = {"الأول": 1, "الثاني": 2, "الثالث": 3, "الرابع": 4}
        data["study_year"] = int(value) if value.isdecimal() else labels.get(value)
    if "department" in data and "track" not in data:
        value = str(data["department"]).strip()
        data["track"] = next((k for k, name in curriculum.MAJORS.items() if name == value), value.upper())
    if "passed_courses" in data and not (isinstance(data["passed_courses"], list)
            and all(isinstance(c, str) for c in data["passed_courses"])):
        raise ValueError("أدخل قائمة أكواد المواد المجتازة.")
    old = get_profile(student_id)
    if "student_number" in data and data["student_number"] != old["student_number"]:
        raise ValueError("الرقم الجامعي ثابت. لإضافة طالب استخدم شؤون الطلاب.")
    data = {**old, **data}
    plan = curriculum.semester(data["study_year"], data["term"], data["track"])
    cgpa = data.get("cgpa")
    if cgpa is not None and (not isinstance(cgpa, (int, float)) or not 0 <= cgpa <= 4):
        raise ValueError("المعدل التراكمي بين 0 و4.")
    passed = sorted({str(x).strip().upper() for x in data.get("passed_courses", []) if str(x).strip()})
    now = time.time()
    with _lock:
        conn = _init()
        name = str(data.get("name") or "").strip()
        if not name or len(name) > 120:
            raise ValueError("اسم الطالب مطلوب، بحد أقصى 120 حرفًا.")
        conn.execute("""UPDATE students SET name=?,passed_courses=?,updated=?,study_year=?,term=?,
                     track=?,cgpa=?,level=?,department=? WHERE id=?""",
                     (name, _json(passed), now, plan["year"], plan["term"], plan["track"], cgpa, str(plan["year"]),
                      curriculum.MAJORS.get(plan["track"], "مشترك"), student_id))
        new_period = f"{plan['year']}:{plan['term']}:{plan['track']}"
        conn.execute("DELETE FROM schedule_edits WHERE student_id=? AND period<>?", (student_id, new_period))
        conn.commit()
    return get_profile(student_id)


def upsert_course(data: dict) -> dict:
    from .student_auth import current_student
    if current_student.get() is not None:
        raise ValueError("إضافة مقررات للكتالوج متاحة للإدارة فقط.")
    code = str(data.get("code") or "").strip().upper()
    name = str(data.get("name") or "").strip()
    if not re.fullmatch(r"[A-Z0-9_-]{2,30}", code) or not name:
        raise ValueError("Course code and name are required")
    try:
        credits = float(data.get("credits"))
    except (TypeError, ValueError):
        raise ValueError("Credits must be a number")
    if not 0 < credits <= 12:
        raise ValueError("Credits must be between 0 and 12")
    prereq = sorted({str(x).strip().upper() for x in data.get("prerequisites", []) if str(x).strip()})
    schedule = [str(x).strip() for x in data.get("schedule", []) if str(x).strip()]
    now = time.time()
    with _lock:
        conn = _init()
        conn.execute("""INSERT INTO course_catalog(code,name,credits,prerequisites,schedule,active,updated)
            VALUES(?,?,?,?,?,?,?) ON CONFLICT(code) DO UPDATE SET name=excluded.name,credits=excluded.credits,
            prerequisites=excluded.prerequisites,schedule=excluded.schedule,active=excluded.active,updated=excluded.updated""",
            (code, name[:200], credits, _json(prereq), _json(schedule), 1 if data.get("active", True) else 0, now))
        conn.commit()
    return get_course(code)


def get_course(code: str) -> dict | None:
    conn = _init()
    row = conn.execute("SELECT code,name,credits,prerequisites,schedule,active FROM course_catalog WHERE code=?", (code.upper(),)).fetchone()
    if not row:
        return None
    return {"code": row[0], "name": row[1], "credits": row[2], "prerequisites": _load(row[3], []), "schedule": _load(row[4], []), "active": bool(row[5])}


def active_semester(student_id: int = 1) -> dict:
    profile = get_profile(student_id)
    return curriculum.semester(profile["study_year"], profile["term"], profile["track"])


def _period(student_id: int) -> str:
    plan = active_semester(student_id)
    return f"{plan['year']}:{plan['term']}:{plan['track']}"


def list_courses(plan: dict | None = None, student_id: int = 1) -> list[dict]:
    conn = _init()
    plan = plan or active_semester(student_id)
    extra = [row[0] for row in conn.execute("SELECT code FROM course_catalog ORDER BY code")
             if row[0] not in curriculum.COURSES and row[0] not in LEGACY_SAMPLES]
    return [course for code in plan["required"] + plan["options"] + extra
            if (course := get_course(code)) and course["active"]]


def timetable(student_id: int = 1) -> dict:
    with _lock:
        rows = _init().execute("""SELECT course_snapshot FROM student_registrations
                               WHERE student_id=? AND period=? AND withdrawn=0 ORDER BY code""",
                               (student_id, _period(student_id))).fetchall()
        courses = [json.loads(row[0]) for row in rows]
    return {"university": UNIVERSITY, "courses": courses, "credits": sum(c["credits"] for c in courses)}


def credit_limit(cgpa):
    return 18 if cgpa is None or 2 <= cgpa < 3 else (21 if cgpa >= 3 else 15 if cgpa > 1 else 12)


def course_limit(profile):
    return 5 if profile['study_year'] == 3 and profile['cgpa'] is not None and profile['cgpa'] < 2 else 7


def simulated_prior_success(profile):
    """Local university policy: senior students with GPA >= 2 passed prior requirements.

    This is an eligibility assumption, not an edit to their academic transcript.
    """
    return profile['study_year'] in (3, 4) and profile['cgpa'] is not None and profile['cgpa'] >= 2


def _validate(codes: list[str], student_id: int, replacing: str | None = None, section_choices=None) -> list[dict]:
    profile = get_profile(student_id)
    passed = set(profile["passed_courses"])
    remaining = [c for c in timetable(student_id)["courses"] if c["code"] != replacing]
    registered = {c["code"] for c in remaining}
    plan = active_semester(student_id)
    allowed = set(plan["required"] + plan["options"])
    senior_success = simulated_prior_success(profile)
    if len(set(plan["options"]) & (registered | set(codes))) > 1:
        raise ValueError("خانة الاختياري في الترم تتسع لمقرر تخصص واحد.")
    slots = {s for c in remaining for s in c.get("schedule", [])}
    courses = []
    for code in codes:
        course = get_course(code)
        if code in LEGACY_SAMPLES or (code in curriculum.COURSES and code not in allowed):
            raise ValueError(f"{code} خارج خطة السنة والترم والقسم المحددين.")
        if not course or not course["active"]:
            raise ValueError(f"المادة غير مطروحة / Unavailable: {code}")
        if code in registered or code in passed:
            raise ValueError(f"المادة مسجلة أو مجتازة بالفعل / Already registered or completed: {code}")
        courses.append(course)
        # A prerequisite must already be completed.  Co-requisites need a
        # separate explicit field instead of silently treating them as one.
        # The three project-I tables spell the common project CS227 rather than
        # CSC227 (p. 50). Preserve the printed code and accept either spelling here.
        required = [p for p in course["prerequisites"] if p not in passed
                    and not (code in {"AI415", "BIO415", "SEC415"} and p == "CS227" and "CSC227" in passed)]
        assumed_passed = senior_success and code in allowed
        if required and not assumed_passed:
            raise ValueError(f"{code} — اجتز المتطلب أولًا / Complete first: {', '.join(required)}")
        if not assumed_passed and code in {"AI415", "SEC415", "BIO415", "AI425", "SEC425", "BIO425"}:
            earned = sum(curriculum.COURSES[p][1] for p in passed if p in curriculum.COURSES)
            if earned < 0.70 * curriculum.DEGREE_CREDITS:
                raise ValueError("تسجيل مشروع التخرج يتطلب اجتياز 70% من ساعات الدرجة.")
        for slot in course["schedule"]:
            if slot in slots:
                raise ValueError(f"تعارض مواعيد / Schedule conflict: {slot}")
            slots.add(slot)
    total = sum(c["credits"] for c in remaining + courses)
    cgpa = profile["cgpa"]
    if cgpa == 1 and total > 12:
        # Page 40 specifies <1 and >1, leaving the exact boundary unspecified.
        raise ValueError("الدليل لا يحدد حد الساعات عند معدل 1.00 بالضبط. يلزم حسم القاعدة.")
    limit = credit_limit(cgpa)
    max_courses = course_limit(profile)
    if total > limit or len(registered) + len(codes) > max_courses:
        raise ValueError(f"حد الترم {limit} ساعة و{max_courses} مواد / Term limit exceeded")
    from . import sections
    return sections.assign(student_id, courses, remaining, fixed=section_choices)


def create_plan(course_codes: list[str], note: str = "", student_id: int = 1, preferences=None) -> dict:
    if not isinstance(course_codes, list) or not all(isinstance(c, str) for c in course_codes):
        raise ValueError("Expected a list of course codes")
    codes = list(dict.fromkeys(c.strip().upper() for c in course_codes if c.strip()))
    if not codes:
        raise ValueError("اختر مادة واحدة على الأقل / Choose at least one course")
    with _lock, _init() as conn:
        conn.execute("BEGIN IMMEDIATE")
        require_paid(conn, student_id)
        courses = _validate(codes, student_id)
        if preferences:
            from . import sections
            courses = sections.assign(student_id, courses, timetable(student_id)['courses'], **preferences)
        plan_id = _store_plan(conn, courses, student_id, note)
        conn.execute('UPDATE enrollment_plans SET schedule_preferences=? WHERE id=?', (_json(preferences or {}), plan_id))
        return get_plan(plan_id, student_id)


def _store_plan(conn, courses, student_id, note=""):
    plan_id = uuid.uuid4().hex[:10]
    conn.execute("UPDATE enrollment_plans SET status='superseded' WHERE student_id=? AND period=? AND status='draft'",
                 (student_id, _period(student_id)))
    conn.execute("""INSERT INTO enrollment_plans(id,course_codes,credits,status,created,note,preview,period,student_id)
                 VALUES(?,?,?,?,?,?,?,?,?)""", (plan_id, _json([c["code"] for c in courses]),
                 sum(c["credits"] for c in courses), "draft", time.time(), str(note or "").strip()[:500],
                 _json(courses), _period(student_id), student_id))
    return plan_id


def _commit_courses(conn, plan_id, courses, student_id):
    period = _period(student_id)
    conn.executemany("""INSERT INTO student_registrations(student_id,period,code,plan_id,course_snapshot)
                     VALUES(?,?,?,?,?) ON CONFLICT(student_id,period,code) DO UPDATE SET
                     plan_id=excluded.plan_id,course_snapshot=excluded.course_snapshot,withdrawn=0
                     WHERE student_registrations.withdrawn=1""",
                     [(student_id, period, c["code"], plan_id, _json(c)) for c in courses])
    conn.execute("UPDATE enrollment_plans SET status='confirmed',confirmed=? WHERE id=?", (time.time(), plan_id))
    actual = {c['code']: c for c in timetable(student_id)['courses']}
    if any(actual.get(c['code']) != c for c in courses):
        raise ValueError('تعذر التحقق من حفظ المواد. لم يكتمل التسجيل؛ أعد المحاولة.')


def register_required(conn, student_id):
    """Apply the active curriculum in the caller's write transaction, including payment confirmation."""
    require_paid(conn, student_id)
    semester = active_semester(student_id)
    table = timetable(student_id)
    taken = {c["code"] for c in table["courses"]} | set(get_profile(student_id)["passed_courses"])
    taken.update(row[0] for row in conn.execute("""SELECT code FROM student_registrations
                 WHERE student_id=? AND period=? AND withdrawn=1""", (student_id, _period(student_id))))
    selected, courses, skipped = [], [], []
    for code in semester["required"]:
        if code in taken:
            continue
        try:
            courses = _validate([*selected, code], student_id)
        except ValueError as exc:
            skipped.append(f"{code} — {exc}")
        else:
            selected.append(code)
    below_minimum = bool(courses) and table["credits"] + sum(c["credits"] for c in courses) < MIN_TERM_CREDITS
    if courses and not below_minimum:
        plan_id = _store_plan(conn, courses, student_id)
        _commit_courses(conn, plan_id, courses, student_id)
        table = timetable(student_id)
    options = semester["options"]
    return {"table": table, "skipped": skipped, "below_minimum": below_minimum,
            "options": [] if any(c["code"] in options for c in table["courses"]) else options,
            "university_elective": semester["university_elective"]}


def auto_register(student_id):
    with _lock, _init() as conn:
        conn.execute("BEGIN IMMEDIATE")
        return register_required(conn, student_id)


def prepare_required(student_id, note='مراجعة المواد الإجبارية المناسبة', preferences=None, elective=None):
    """Review-only default registration; no registration row is written here."""
    with _lock:
        require_paid(_init(), student_id)
        excluded = {r[0] for r in _init().execute('SELECT code FROM student_registrations WHERE student_id=? AND period=? AND withdrawn=1',
                                                 (student_id, _period(student_id)))}
        semester = active_semester(student_id)
        if elective is not None and elective not in semester['options']:
            raise ValueError('المادة ليست ضمن اختيارات تخصصك في هذا الترم.')
        existing = {c['code'] for c in timetable(student_id)['courses']}
        passed = set(get_profile(student_id)['passed_courses'])
        codes, skipped = [], []
        for code in semester['required'] + ([elective] if elective else []):
            if code in existing or code in passed:
                continue
            if code in excluded:
                continue
            try:
                _validate(codes + [code], student_id)
            except ValueError as exc:
                skipped.append(str(exc))
            else:
                codes.append(code)
        if not codes:
            raise ValueError('لا توجد مواد إجبارية إضافية مؤهلة للتسجيل. راجع جدولك أو المواد المتاحة. / No eligible additional required courses.')
        if elective and elective not in codes and elective not in existing:
            raise ValueError('تعذر إضافة الاختياري للخطة: ' + '؛ '.join(skipped))
        courses = _validate(codes, student_id)
        if timetable(student_id)['credits'] + sum(c['credits'] for c in courses) < MIN_TERM_CREDITS:
            raise ValueError('المواد المؤهلة أقل من الحد الأدنى 9 ساعات. راجع المتطلبات والاختيارات المتاحة. / Below the 9-credit minimum.')
        plan = create_plan(codes, note, student_id, preferences=preferences)
        plan['skipped'] = skipped
        return plan


def get_plan(plan_id: str, student_id: int = 1) -> dict | None:
    conn = _init()
    row = conn.execute("SELECT id,course_codes,credits,status,created,confirmed,note,preview FROM enrollment_plans WHERE id=? AND student_id=?", (plan_id, student_id)).fetchone()
    if not row:
        return None
    codes = _load(row[1], [])
    return {"id": row[0], "course_codes": codes, "courses": json.loads(row[7]) if row[7] else [get_course(c) for c in codes], "credits": row[2],
            "status": row[3], "created": row[4], "confirmed": row[5], "note": row[6] or "", "student_id": student_id}


def confirm_plan(plan_id: str, student_id: int = 1) -> dict:
    with _lock, _init() as conn:
        conn.execute("BEGIN IMMEDIATE")
        plan = get_plan(plan_id, student_id)
        if not plan:
            raise KeyError("Plan not found")
        if conn.execute("SELECT period FROM enrollment_plans WHERE id=?", (plan_id,)).fetchone()[0] != _period(student_id):
            raise ValueError("هذه الخطة لفصل أو قسم مختلف.")
        if not conn.execute("SELECT preview FROM enrollment_plans WHERE id=?", (plan_id,)).fetchone()[0]:
            raise ValueError("هذه خطة من النسخة السابقة. أنشئ خطة جديدة / Create a new demo plan.")
        if plan["status"] == "confirmed":
            return plan
        if plan['status'] != 'draft':
            raise ValueError('طلب التسجيل ملغي أو استُبدل بخطة أحدث. اكتب «طلباتي». / Canceled or superseded plan.')
        require_paid(conn, student_id)
        courses = _validate(plan["course_codes"], student_id,
                            section_choices={c['code']: c['section']['id'] for c in plan['courses'] if c.get('section')})
        preferences = json.loads(conn.execute('SELECT schedule_preferences FROM enrollment_plans WHERE id=?', (plan_id,)).fetchone()[0])
        if preferences:
            from . import sections
            courses = sections.assign(student_id, courses, timetable(student_id)['courses'],
                fixed={c['code']: c['section']['id'] for c in courses if c.get('section')}, **preferences)
        if courses != plan["courses"]:
            raise ValueError("تغيرت بيانات المواد. راجع خطة جديدة / Course details changed. Create a new plan.")
        if timetable(student_id)["credits"] + sum(c["credits"] for c in courses) < MIN_TERM_CREDITS:
            raise ValueError("يتطلب تأكيد التسجيل في الفصل الرئيسي 9 ساعات على الأقل. أعد تجهيز الخطة.")
        _commit_courses(conn, plan_id, courses, student_id)
        return get_plan(plan_id, student_id)


def _edit_preview(conn, sid, remove, add):
    table = timetable(sid)
    old = next((c for c in table["courses"] if c["code"] == remove), None)
    if remove and not old:
        raise ValueError("المادة المطلوب سحبها غير مسجلة في جدولك الحالي. / Course not registered.")
    if remove == add:
        raise ValueError("اختار مادتين مختلفتين للتبديل. / Choose two different courses.")
    new = None
    if add:
        require_paid(conn, sid)
        new, = _validate([add], sid, replacing=remove)
    after = table["credits"] - (old["credits"] if old else 0) + (new["credits"] if new else 0)
    if after < MIN_TERM_CREDITS:
        raise ValueError(f"التعديل هيوصّل جدولك إلى {after:g} ساعة. الحد الأدنى للترم 9 ساعات. / Minimum: 9 credits.")
    versions = conn.execute("""SELECT code,plan_id FROM student_registrations
                            WHERE student_id=? AND period=? AND withdrawn=0 ORDER BY code""", (sid, _period(sid)))
    return {"old": old, "new": new, "before": table["credits"], "after": after,
            "versions": [list(row) for row in versions]}


def save_edit(chat_id, sid, request, *, review=False):
    with _lock, _init() as conn:
        conn.execute("BEGIN IMMEDIATE")
        preview = _edit_preview(conn, sid, request.get("remove"), request.get("add")) if review else None
        ref = uuid.uuid4().hex[:10]
        conn.execute('''INSERT OR IGNORE INTO schedule_edit_history
            SELECT ref,student_id,chat_id,period,request,preview,done,cancelled FROM schedule_edits WHERE chat_id=?''', (chat_id,))
        conn.execute("""INSERT OR REPLACE INTO schedule_edits(chat_id,student_id,period,ref,request,preview)
                     VALUES(?,?,?,?,?,?)""", (chat_id, sid, _period(sid), ref, _json(request),
                                               _json(preview) if review else None))
        return ref, preview


def current_edit(chat_id, sid):
    with _lock:
        row = _init().execute("""SELECT request,preview,ref,done FROM schedule_edits
                              WHERE chat_id=? AND student_id=? AND period=? AND cancelled=0""", (chat_id, sid, _period(sid))).fetchone()
        if row:
            return {"request": json.loads(row[0]), "review": bool(row[1]), "ref": row[2], "done": bool(row[3])}


def cancel_edit(chat_id, sid):
    with _lock, _init() as conn:
        return conn.execute("""UPDATE schedule_edits SET cancelled=1 WHERE chat_id=? AND student_id=? AND period=? AND done=0 AND cancelled=0""",
                            (chat_id, sid, _period(sid))).rowcount


def confirm_edit(chat_id, sid, ref):
    with _lock, _init() as conn:
        conn.execute("BEGIN IMMEDIATE")
        period = _period(sid)
        row = conn.execute("""SELECT preview,done FROM schedule_edits
                           WHERE chat_id=? AND student_id=? AND period=? AND ref=? AND cancelled=0""", (chat_id, sid, period, ref)).fetchone()
        if not row or not row[0]:
            raise ValueError("طلب التعديل غير موجود لهذا الطالب والترم والمحادثة. / No matching edit.")
        if row[1]:
            return False
        prior = json.loads(row[0])
        remove = prior["old"]["code"] if prior["old"] else None
        add = prior["new"]["code"] if prior["new"] else None
        current = _edit_preview(conn, sid, remove, add)
        if current != prior:
            raise ValueError("الجدول أو بيانات المادة اتغيّرت. اطلب التعديل تاني لمراجعة النتيجة الجديدة. / Preview the change again.")
        if remove:
            conn.execute("UPDATE student_registrations SET withdrawn=1 WHERE student_id=? AND period=? AND code=?",
                         (sid, period, remove))
        if add:
            courses = [current["new"]]
            plan_id = _store_plan(conn, courses, sid)
            _commit_courses(conn, plan_id, courses, sid)
        conn.execute("UPDATE schedule_edits SET done=1 WHERE chat_id=?", (chat_id,))
        saved = timetable(sid)
        saved_codes = {c['code'] for c in saved['courses']}
        if (remove and remove in saved_codes) or (add and add not in saved_codes) or saved['credits'] != prior['after']:
            raise ValueError('تعذر التحقق من تعديل الجدول. لم يكتمل التعديل؛ أعد المحاولة.')
        return True
