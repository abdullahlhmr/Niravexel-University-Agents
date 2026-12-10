import json
import re
import sqlite3
import tempfile
import unittest
from contextlib import ExitStack, closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import app
from core import history
from core import curriculum, enrollment, student_services, tuition


class DemoRegistrationTest(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        folder = stack.enter_context(tempfile.TemporaryDirectory())
        stack.enter_context(patch.object(history, "DB_PATH", Path(folder) / "demo.db"))
        stack.enter_context(patch.object(history, "_conn", None))
        stack.callback(self.close_db)
        stack.enter_context(patch("agents.orchestrator.resolve_provider", side_effect=AssertionError("offline command")))
        self.client = stack.enter_context(TestClient(app))
        self.chat_id = self.client.post("/api/chats", json={}).json()["id"]

    @staticmethod
    def close_db():
        if history._conn is not None:
            history._conn.close()
            history._conn = None

    def chat(self, message):
        res = self.client.post("/api/chat/stream", json={"chat_id": self.chat_id, "message": message})
        res.raise_for_status()
        events = [json.loads(line[6:]) for line in res.text.splitlines() if line.startswith("data: ")]
        self.routed = next(event["agents"][0]["id"] for event in events if event["type"] == "route")
        return next(event["content"] for event in events if event["type"] == "done")

    def seed_paid_term(self, sid=1):
        # A previously settled term with no registrations, for manual-plan tests.
        ref, _ = student_services.payment_preview(sid, None)
        with enrollment._init() as db:
            db.execute("UPDATE tuition_payments SET paid=1 WHERE ref=?", (ref,))

    def test_student_number_alone_routes_to_affairs(self):
        for command in ("1001", "١٠٠١", "رقمي الجامعي 1001", "id: 1001"):
            self.assertIn("سلمى عادل", self.chat(command))
            self.assertEqual(self.routed, "affairs")
            selected = self.client.get("/api/students", params={"chat_id": self.chat_id}).json()
            self.assertEqual(selected["selected"], "1001")
        self.assertIn("غير موجود", self.chat("1005"))
        self.assertEqual(self.routed, "affairs")
        self.assertIn("1001", self.chat("بياناتي"))
        self.assertEqual(len(student_services.directory()), 4)

    def test_service_roster_exposes_only_three_agents(self):
        for lang in ("ar", "en"):
            roster = self.client.get("/api/agents", params={"lang": lang}).json()
            self.assertEqual({a["id"] for a in roster["agents"]}, {"affairs", "finance", "registrar"})
            self.assertEqual(roster["orchestrator"]["id"], "orchestrator")

    def test_routing_and_selected_registrar_allow_regulation_questions(self):
        from agents.orchestrator import _classify_keywords, _office_response
        for message, agent in (("أهلا", "affairs"), ("المصاريف والدفع", "finance"),
                               ("اشرح اللائحة والساعات والأقسام", "registrar")):
            self.assertEqual(_classify_keywords(message)["agents"][0], agent)
        self.assertIsNone(_office_response(self.chat_id, "اشرح شروط التخرج حسب اللائحة", "ar", "registrar", None))

    def test_student_directory_accepts_egyptian_spellings(self):
        for command in ("اعرض الطلبه", "اعرض الطلبة", "أعرض الطلاب", "وريني اسامي الطلبه",
                        "ممكن تعرض الطلبه", "عايز اشوف الطلبه"):
            self.assertIn("سلمى عادل", self.chat(command))
            self.assertIn("1001", self.chat(command))
            self.assertEqual(self.routed, "affairs")

    def test_student_offices_and_scoped_confirmations(self):
        self.assertIn("سلمى عادل", self.chat("اعرض الطلبة"))
        self.assertEqual(self.routed, "affairs")
        self.chat("اختار الطالب ١٠٠١")
        statement = self.chat("اطلب إفادة قيد")
        self.assertIn("1001", statement)
        self.assertEqual(statement, self.chat("اطلب إفادة قيد"))
        self.assertIn("مرة واحدة", self.chat("ادفع ٥٠٠٫٥٠ جنيه"))
        self.assertEqual(self.routed, "finance")
        self.assertIn("بالكامل مطلوب", self.chat("سجّل مواد"))
        self.assertIn("بالكامل مطلوب", self.chat("سجل مواد BAS112 و BAS113 و BAS114"))
        self.assertEqual(self.routed, "registrar")
        self.assertEqual(self.client.post("/api/enrollment/plans?student_number=1001",
                                         json={"course_codes": ["BAS112"]}).status_code, 400)
        payment = self.chat("ادفع المصاريف")
        confirm = re.search(r"أكد الدفع [0-9A-F]{10}", payment)[0]
        self.assertIn(confirm, self.chat("ادفع ٦٠٠٠ جنيه"))
        self.assertIn("6,000.00", self.chat("مصاريفي"))
        self.assertIn("بالكامل مطلوب", self.chat("سجل موادي"))
        self.chat("اختار سنة 1 ترم 2")
        self.assertIn("غير موجود", self.chat(confirm))
        self.chat("اختار سنة 1 ترم 1")
        self.chat("اختار الطالب 1002")
        self.assertIn("غير موجود", self.chat(confirm))
        self.assertIn("فاضي", self.chat("اعرض جدولي"))
        self.chat("اختار الطالب 1001")
        receipt = self.chat(confirm)
        self.assertIn("المتبقي 0.00", receipt)
        self.assertEqual(enrollment.timetable(student_services.find_student('1001'))['credits'], 0)
        self.assertIn("لم يتغير جدولك", self.chat(confirm))
        receipt = self.confirm_default_plan()
        self.assertIn("7 مواد · 18 ساعة", receipt)
        self.assertIn("Calculus", receipt)
        self.assertIn("لا توجد", self.chat("سجل لي المواد"))
        self.assertIn("مسددة بالكامل", self.chat("ادفع المصاريف"))
        self.close_db()
        self.assertIn("1001", self.chat("بياناتي"))
        self.assertEqual(self.chat("إيصالاتي").count("PAY-"), 1)
        self.assertIn("Calculus", self.chat("اعرض جدولي"))
        self.assertEqual(self.client.get("/api/enrollment/schedule?student_number=1002").json()["credits"], 0)
        saved = self.client.get("/api/enrollment/schedule?student_number=1001").json()
        self.assertEqual(saved["credits"], 18)
        self.assertEqual({c["code"] for c in saved["courses"]}, set(curriculum.semester(1, 1)["required"]))
        for course in saved["courses"]:
            self.assertIn(course["name"], receipt)
        self.assertEqual(self.client.get("/api/enrollment/profile?student_number=INVALID").status_code, 404)
        self.chat_id = self.client.post("/api/chats", json={}).json()["id"]
        self.assertIn("1000", self.chat("بياناتي"))
        self.chat("اختار الطالب 1002")
        self.assertIn("6,000.00", self.chat("مصاريفي"))

    def test_add_student_retry_and_full_payment(self):
        self.assertEqual([p["student_number"] for p in student_services.directory()], ["1000", "1001", "1002", "1003"])
        created = self.chat("أضف طالب مريم حسن")
        self.assertIn("مريم حسن · 1004", created)
        messages = self.client.get(f"/api/chats/{self.chat_id}/messages").json()["messages"]
        self.client.post(f"/api/chats/{self.chat_id}/messages/{messages[-1]['id']}/retry", json={}).raise_for_status()
        self.assertEqual(self.chat("اعرض الطلبة").count("مريم حسن"), 1)
        self.close_db()
        self.assertIn("1005", self.chat("أضف طالب آدم حسن"))
        self.chat("اختار الطالب 1004")
        self.assertIn("مريم حسن", self.chat("بياناتي"))
        self.assertIn("مرة واحدة", self.chat("ادفع 7000"))
        ref = re.search(r"أكد الدفع [A-F0-9]{10}", self.chat("ادفع المصاريف"))[0]
        self.chat(ref)
        self.assertIn("المتبقي 0.00", self.chat("مصاريفي"))
        self.chat("اختار سنة 1 ترم 2")
        self.assertIn("6,000.00", self.chat("مصاريفي"))
        self.assertIn("بالكامل مطلوب", self.chat("سجل مواد"))
        self.assertIn("فاضي", self.chat("اعرض جدولي"))

    def test_branch_keeps_student_at_the_fork_point(self):
        self.chat("اختار الطالب 1001")
        self.chat("اطلب إفادة قيد")
        msgs = self.client.get(f"/api/chats/{self.chat_id}/messages").json()["messages"]
        cutoff = msgs[-1]["id"]
        self.chat("اختار الطالب 1002")
        fork = self.client.post(f"/api/chats/{self.chat_id}/branch", json={"message_id": cutoff}).json()["id"]
        self.assertIn("1002", self.chat("بياناتي"))
        self.chat_id = fork
        self.assertIn("1001", self.chat("بياناتي"))

    def test_upgrade_preserves_single_student_record_and_schedule(self):
        self.close_db()
        with closing(sqlite3.connect(history.DB_PATH)) as conn:
            conn.executescript("""
                CREATE TABLE student_profile(id INTEGER PRIMARY KEY CHECK(id=1),name TEXT,student_number TEXT,
                    level TEXT,department TEXT,passed_courses TEXT,updated REAL,study_year INTEGER,term INTEGER,
                    track TEXT,cgpa REAL);
                INSERT INTO student_profile VALUES(1,'سارة','OLD-77','2','مشترك','["BAS112"]',1,2,1,'COMMON',3.2);
                CREATE TABLE enrollment_plans(id TEXT PRIMARY KEY,course_codes TEXT,credits REAL,status TEXT,
                    created REAL,confirmed REAL,note TEXT,preview TEXT,period TEXT);
                INSERT INTO enrollment_plans VALUES('old-plan','["CSC222"]',2,'confirmed',1,1,'','[]','2:1:COMMON');
                CREATE TABLE term_registrations(period TEXT,code TEXT,plan_id TEXT,course_snapshot TEXT,
                    PRIMARY KEY(period,code));
                INSERT INTO term_registrations VALUES('2:1:COMMON','CSC222','old-plan','{"code":"CSC222","credits":2}');
            """)
        self.assertEqual(enrollment.get_profile()["student_number"], "1000")
        self.assertEqual(enrollment.get_profile()["name"], "سارة")
        self.assertEqual(enrollment.get_profile()["passed_courses"], ["BAS112"])
        self.assertEqual(enrollment.timetable()["credits"], 2)
        self.assertEqual(self.client.get("/api/enrollment/schedule?student_number=1001").json()["credits"], 0)
        self.close_db()
        self.assertEqual(enrollment.timetable()["credits"], 2)

    def test_offline_chat_registration_survives_restart(self):
        self.assertIn("BAS112", self.chat("اعرض المواد المتاحة"))
        self.seed_paid_term()
        self.assertIn("خارج خطة", self.chat("سجل مواد BIO415"))
        draft = self.chat("سجل مواد BAS112 و BAS113 و BAS114")
        confirm = re.search(r"أكد التسجيل [a-f0-9]{10}", draft)[0]
        self.assertIn("فاضي", self.chat("اعرض جدولي"))
        self.assertIn("تم تسجيل", self.chat(confirm))
        self.assertIn("تم تسجيل", self.chat(confirm))
        self.close_db()
        self.assertIn("Calculus", self.chat("اعرض جدولي"))
        schedule = self.client.get("/api/enrollment/schedule").json()
        self.assertEqual((schedule["credits"], len(schedule["courses"])), (9, 3))
        self.assertIn("بالفعل", self.chat("سجل مواد BAS113"))
        self.assertIn("GEN101", self.chat("اختار سنة ١ ترم ٢"))
        self.assertIn("فاضي", self.chat("اعرض جدولي"))
        self.seed_paid_term()
        self.assertIn("المتطلب", self.chat("سجل مواد GEN101"))
        self.chat("اختار سنة 1 ترم 1")
        self.assertIn("Calculus", self.chat("اعرض جدولي"))

    def test_revalidate_at_confirmation_and_no_partial_registration(self):
        self.seed_paid_term()
        stale = self.client.post("/api/enrollment/plans", json={"course_codes": ["CSC115", "BAS113"]}).json()
        other = self.client.post("/api/enrollment/plans", json={"course_codes": ["BAS112", "BAS113", "BAS114"]}).json()
        self.client.post(f"/api/enrollment/plans/{other['id']}/confirm").raise_for_status()
        self.assertEqual(self.client.post(f"/api/enrollment/plans/{stale['id']}/confirm").status_code, 409)
        self.assertEqual(self.client.get("/api/enrollment/schedule").json()["credits"], 9)
        self.assertEqual(self.client.get(f"/api/enrollment/plans/{stale['id']}").json()["status"], "superseded")

    def test_an_old_partial_payment_and_draft_keep_their_owner(self):
        self.chat("اختار الطالب 1001")
        sid = student_services.chat_student(self.chat_id)
        self.seed_paid_term(sid)
        draft = enrollment.create_plan(["BAS112", "BAS113", "BAS114"], student_id=sid)
        with enrollment._init() as db:
            db.execute("UPDATE tuition_payments SET cents=50000 WHERE student_id=?", (sid,))
            db.execute("""INSERT INTO tuition_payments(ref, student_id, year, term, cents, created)
                       VALUES('DEADBEEF01',?,1,1,50000,1)""", (sid,))
            # A legacy ID may already be another student's future numeric ID.
            db.execute("UPDATE students SET student_number='NV-1002' WHERE id=3")
            db.execute("UPDATE students SET student_number='1002' WHERE id=?", (sid,))
        self.close_db()
        self.assertIn("سلمى عادل · 1001", self.chat("بياناتي"))
        self.assertIn("5,500.00", self.chat("مصاريفي"))
        self.assertIn("كامل المستحق", self.chat("أكد الدفع DEADBEEF01"))
        self.assertIn("بالكامل مطلوب", self.chat(f"أكد التسجيل {draft['id']}"))
        url = f"/api/enrollment/plans/{draft['id']}/confirm"
        self.assertEqual(self.client.post(url + "?student_number=1001").status_code, 409)
        self.assertEqual(self.client.post(url + "?student_number=1002").status_code, 404)
        self.assertIn("فاضي", self.chat("اعرض جدولي"))
        self.assertIn("مرة واحدة", self.chat("أقدر أقسط؟"))
        ref = re.search(r"أكد الدفع [A-F0-9]{10}", self.chat("ادفع المصاريف"))[0]
        self.chat(ref)
        self.assertIn("7 مواد · 18 ساعة", self.confirm_default_plan())
        self.assertEqual([amount for _, amount in student_services.balance(sid)["receipts"]], [50000, 550000])
        self.assertEqual(student_services.balance(student_services.find_student("1002"))["due"], tuition.TERM_FEE)

    def test_paid_term_remains_settled_when_registration_needs_prerequisites(self):
        self.chat("اختار سنة 1 ترم 2")
        ref = re.search(r"أكد الدفع [A-F0-9]{10}", self.chat("ادفع المصاريف"))[0]
        receipt = self.chat(ref)
        self.assertIn("المتبقي 0.00", receipt)
        self.assertIn("9 ساعات", self.chat('سجل مواد'))
        self.assertIn("فاضي", self.chat("اعرض جدولي"))
        self.chat("مادة مجتازة: CSC115")
        registered = self.confirm_default_plan()
        self.assertIn("3 مواد · 9 ساعة", registered)
        self.assertEqual({c["code"] for c in enrollment.timetable()["courses"]}, {"CSC124", "CSC125", "AI127"})
        self.assertEqual(self.chat("إيصالاتي").count("PAY-"), 1)

    def test_colloquial_registration_and_senior_full_semester(self):
        for track in ('AI', 'SEC'):
            self.chat(f'اختار سنة 3 ترم 1 {track}')
            from core.roster_import import previous_courses
            enrollment.save_profile({'passed_courses': previous_courses(3, track)})
            if student_services.balance(1)['due']:
                self.seed_paid_term()
            for gpa in (1.99, 2.0, 2.5, 3.5):
                self.chat(f'معدلي {gpa}')
                for phrase in ('عايز اسجل موادي', 'ممكن تسجيـل المواد كلها', 'سجللي كل المواد', 'جهزلي المواد المتاحة'):
                    review = self.chat(phrase)
                    self.assertRegex(review, r'أكد التسجيل [a-f0-9]{10}')
                    ref = re.search(r'أكد التسجيل ([a-f0-9]{10})', review)[1]
                    plan = enrollment.get_plan(ref)
                    if gpa < 2:
                        self.assertLessEqual(len(plan['courses']), 5)
                        self.assertLessEqual(plan['credits'], 15)
                    elif track == 'SEC':
                        self.assertEqual(len(plan['courses']), 7)
                        self.assertIn('NUNI301', plan['course_codes'])
                    else:
                        self.assertEqual(len(plan['courses']), 6)
                        self.assertIn('اختار الاختياري', review)
                        chosen = self.chat('اختار الاختياري AIE31')
                        chosen_ref = re.search(r'أكد التسجيل ([a-f0-9]{10})', chosen)[1]
                        self.assertEqual(len(enrollment.get_plan(chosen_ref)['courses']), 7)
                    self.assertFalse(enrollment.timetable()['courses'])
            final = self.chat('اختار الاختياري AIE31' if track == 'AI' else 'سجللي كل المواد')
            self.chat(re.search(r'أكد التسجيل [a-f0-9]{10}', final)[0])
            self.assertEqual(len(enrollment.timetable()['courses']), 7)
            self.assertIn('7 مواد', self.chat('ممكن اشوف جدولي'))

    def test_registration_shortcuts_do_not_execute_negated_or_conditional_requests(self):
        from agents.registration_intent import respond
        for phrase in ('مش عايز اسجل مواد', 'ازاي اسجل مواد', 'سجل مواد لو دفعت', 'سجل مواد واحذف الفيزياء', 'سجل مواد ماعدا الفيزياء'):
            self.assertIsNone(respond(phrase, 1))

    def test_correction_invalidates_old_review_and_ordinal_swap_context(self):
        self.seed_paid_term()
        self.confirm_default_plan()
        first = self.chat('شيل الفيزياء')
        old_ref = re.search(r'أكد التعديل ([a-f0-9]{10})', first)[1]
        corrected = self.chat('لا قصدي الجبر')
        self.assertIn('BAS113', corrected)
        self.assertIn('أكد التعديل', corrected)
        self.assertIn('غير موجود', self.chat('أكد التعديل ' + old_ref))
        self.assertEqual(len(enrollment.timetable()['courses']), 7)
        self.chat('إلغاء التعديل')
        from agents import schedule_edits
        enrollment.save_edit(self.chat_id, 1, {'kind':'swap', 'remove':'BAS114', 'waiting':'new_text', 'choices':['BAS114','BAS113']})
        with patch.object(schedule_edits, 'advance', return_value='resolved') as advance:
            self.assertEqual(schedule_edits.clarify('بدلها بالتانية', self.chat_id, 1, True), 'resolved')
            self.assertEqual(advance.call_args.args[2]['remove'], 'BAS114')
            self.assertEqual(advance.call_args.args[2]['new_text'], 'BAS113')

    def test_registration_verification_rolls_back_missing_write(self):
        self.seed_paid_term()
        plan = enrollment.prepare_required(1)
        with enrollment._init() as db:
            db.execute('CREATE TRIGGER block_registration BEFORE INSERT ON student_registrations BEGIN SELECT RAISE(IGNORE); END')
        with self.assertRaisesRegex(ValueError, 'التحقق'):
            enrollment.confirm_plan(plan['id'])
        self.assertEqual(enrollment.get_plan(plan['id'])['status'], 'draft')
        self.assertFalse(enrollment.timetable()['courses'])

    def test_edit_verification_rolls_back_missing_write(self):
        self.seed_paid_term()
        self.confirm_default_plan()
        before = enrollment.timetable()
        ref, _ = enrollment.save_edit(self.chat_id, 1, {'remove':'BAS114'}, review=True)
        action = self.client.get(f'/api/chats/{self.chat_id}/pending-actions').json()['actions'][0]
        self.assertIn('الساعات قبل التعديل', action['summary'])
        with enrollment._init() as db:
            db.execute('CREATE TRIGGER block_edit BEFORE UPDATE OF withdrawn ON student_registrations BEGIN SELECT RAISE(IGNORE); END')
        with self.assertRaisesRegex(ValueError, 'التحقق'):
            enrollment.confirm_edit(self.chat_id, 1, ref)
        self.assertEqual(enrollment.timetable(), before)
        self.assertFalse(enrollment.current_edit(self.chat_id, 1)['done'])

    def test_payment_verification_rolls_back_missing_write(self):
        ref, _ = student_services.payment_preview(1, None)
        with enrollment._init() as db:
            db.execute('CREATE TRIGGER block_payment BEFORE UPDATE OF paid ON tuition_payments BEGIN SELECT RAISE(IGNORE); END')
        with self.assertRaisesRegex(ValueError, 'التحقق'):
            student_services.confirm_payment(1, ref)
        self.assertEqual(student_services.balance(1)['due'], tuition.TERM_FEE)

    def test_automatic_registration_obeys_credit_limit(self):
        self.chat("معدلي 0.8")
        ref = re.search(r"أكد الدفع [A-F0-9]{10}", self.chat("ادفع المصاريف"))[0]
        receipt = self.chat(ref)
        self.assertEqual(enrollment.timetable()['credits'], 0)
        self.confirm_default_plan()
        self.assertEqual(enrollment.timetable()["credits"], 11)
        self.assertEqual(self.chat("إيصالاتي").count("PAY-"), 1)

    def test_senior_gpa_policy_all_tracks_terms_and_boundary(self):
        from core.roster_import import previous_courses
        for year in (3, 4):
            for track in ('AI', 'BIO', 'SEC'):
                for term in (1, 2):
                    plan = curriculum.semester(year, term, track)
                    for gpa in (2.0, 2.5, 3.5):
                        with self.subTest(year=year, track=track, term=term, gpa=gpa):
                            profile = dict(enrollment.get_profile(), study_year=year, term=term,
                                           track=track, cgpa=gpa, passed_courses=[])
                            with patch.object(enrollment, 'get_profile', return_value=profile), \
                                 patch.object(enrollment, 'timetable', return_value={'courses': [], 'credits': 0}):
                                courses = enrollment._validate(plan['required'], 1)
                                self.assertEqual(len(courses), len(plan['required']))
                                if plan['options']:
                                    enrollment._validate(plan['required'] + [plan['options'][0]], 1)
                    profile['cgpa'] = 1.99
                    profile['passed_courses'] = previous_courses(year, track)
                    if term == 2:
                        profile['passed_courses'] += curriculum.semester(year, 1, track)['required']
                    with patch.object(enrollment, 'get_profile', return_value=profile), \
                         patch.object(enrollment, 'timetable', return_value={'courses': [], 'credits': 0}):
                        chosen = []
                        for code in plan['required']:
                            try:
                                enrollment._validate(chosen + [code], 1)
                            except ValueError:
                                continue
                            chosen.append(code)
                        self.assertLessEqual(sum(enrollment.get_course(c)['credits'] for c in chosen), 15)
        profile.update(study_year=4, term=1, track='AI', cgpa=1.99, passed_courses=[])
        with patch.object(enrollment, 'get_profile', return_value=profile):
            with self.assertRaisesRegex(ValueError, 'المتطلب'):
                enrollment._validate(['AI415'], 1)

    def test_curriculum_matches_all_guide_semesters(self):
        for track, upper in {"AI": [18, 16, 18, 17], "BIO": [17, 16, 18, 18], "SEC": [17, 17, 17, 18]}.items():
            terms = [curriculum.semester(year, term, track) for year in range(1, 5) for term in (1, 2)]
            self.assertEqual([t["credits"] for t in terms], [18, 17, 17, 17] + upper)
            self.assertEqual(sum(t["credits"] for t in terms), 138)
            self.assertEqual(sum(bool(t["options"]) for t in terms), 3)
            for term in terms:
                for code in term["required"] + term["options"]:
                    self.assertIn(code, curriculum.COURSES)
        self.assertIn("اختار قسم", self.chat("اختار سنة 3 ترم 1"))
        self.assertIn("BIO314", self.chat("مواد سنة 3 ترم 1 BIO"))
        self.assertIn("BAS112", self.chat("اعرض المواد المتاحة"))
        self.assertIn("BIO314", self.chat("اختار سنة 3 ترم 1 المعلوماتية الحيوية"))
        self.seed_paid_term()
        self.assertIn("خارج خطة", self.chat("سجل مواد AI314"))
        self.assertIn("BIOE44", self.chat("اختار سنة 3 ترم 2 BIO"))
        self.seed_paid_term()
        self.assertIn("خانة الاختياري", self.chat("سجل مواد BIOE42 و BIOE44"))
        self.assertIn("SEC411", self.chat("اختار سنة 4 ترم 1 SEC"))

    def test_confirmation_credit_minimum_and_project_alias(self):
        self.seed_paid_term()
        draft = self.chat("سجل مواد BAS112")
        confirm = re.search(r"أكد التسجيل [a-f0-9]{10}", draft)[0]
        self.assertIn("9 ساعات", self.chat(confirm))
        self.assertIn("فاضي", self.chat("اعرض جدولي"))
        self.chat("اختار سنة 4 ترم 1 BIO")
        self.seed_paid_term()
        self.assertIn("CS227", self.chat("سجل مواد BIO415"))
        self.chat("مادة مجتازة: CSC227")
        self.assertIn("70%", self.chat("سجل مواد BIO415"))

    def paid_schedule(self):
        self.seed_paid_term()
        self.confirm_default_plan()

    def confirm_default_plan(self):
        sid = student_services.chat_student(self.chat_id)
        before = enrollment.timetable(sid)
        review = self.chat('سجل مواد')
        self.assertEqual(enrollment.timetable(sid), before)
        command = re.search(r'أكد التسجيل [a-f0-9]{10}', review)[0]
        return self.chat(command)

    def test_failed_registration_explains_prerequisites_and_filters_alternatives(self):
        self.chat('اختار سنة 1 ترم 2')
        self.seed_paid_term()
        before = enrollment.timetable()
        reply = self.chat('سجل مواد GEN101')
        self.assertIn('GEN002', reply)
        self.assertIn('بدائل مؤهلة', reply)
        self.assertIn('سجل مواد CSC125', reply)
        self.assertNotIn('سجل مواد CSC124', reply)
        self.assertEqual(enrollment.timetable(), before)
        self.assertEqual(enrollment._init().execute('SELECT COUNT(*) FROM enrollment_plans').fetchone()[0], 0)

    def test_swap_alternatives_respect_times_and_wait_for_student_choice(self):
        enrollment.upsert_course({'code': 'BAS112', 'name': 'Calculus', 'credits': 3, 'schedule': ['SUN-09']})
        self.paid_schedule()
        enrollment.upsert_course({'code': 'BAD1', 'name': 'Needs prior course', 'credits': 3, 'prerequisites': ['MISSING']})
        enrollment.upsert_course({'code': 'GOOD1', 'name': 'Eligible replacement', 'credits': 3})
        enrollment.upsert_course({'code': 'CLASH1', 'name': 'Conflicting course', 'credits': 3, 'schedule': ['SUN-09']})
        before = enrollment.timetable()
        reply = self.chat('بدل الفيزياء بمادة BAD1')
        self.assertIn('MISSING', reply)
        self.assertIn('بدل BAS114 بمادة GOOD1', reply)
        self.assertNotIn('بدل BAS114 بمادة CLASH1', reply)
        self.assertEqual(enrollment.timetable(), before)
        review = self.chat('بدل BAS114 بمادة GOOD1')
        self.assertIn('أكد التعديل', review)
        self.assertEqual(enrollment.timetable(), before)

    def test_no_alternatives_when_credit_and_course_limits_are_full(self):
        self.paid_schedule()
        reply = self.chat('سجل مواد AI314')
        self.assertIn('خارج خطة', reply)
        self.assertIn('لا يوجد بديل إضافي', reply)
        self.assertEqual(enrollment.timetable()['credits'], 18)

    def test_combined_request_resumes_after_payment_and_restart(self):
        review = self.chat('عايز أدفع مصاريفي وأسجل المواد المناسبة ليا')
        payment = re.search(r'أكد الدفع [A-F0-9]{10}', review)[0]
        self.assertEqual(enrollment.timetable()['credits'], 0)
        self.close_db()
        self.assertIn(payment, self.chat('كمل'))
        plan_review = self.chat(payment)
        registration = re.search(r'أكد التسجيل [a-f0-9]{10}', plan_review)[0]
        self.assertEqual(student_services.balance(1)['due'], 0)
        self.assertEqual(enrollment.timetable()['credits'], 0)
        self.close_db()
        self.assertIn(registration, self.chat('كمل'))
        self.assertIn(registration, self.chat(payment))
        self.assertIn('7 مواد', self.chat(registration))
        self.assertIn('اكتمل', self.chat('طلباتي'))
        self.chat('كمل')
        self.chat(registration)
        self.assertEqual(len(student_services.balance(1)['receipts']), 1)
        self.assertEqual(enrollment._init().execute('SELECT COUNT(*) FROM enrollment_plans').fetchone()[0], 1)

    def test_combined_cancel_does_not_resume_or_undo_payment(self):
        review = self.chat('ادفع مصاريفي وسجل المواد المناسبة')
        payment = re.search(r'أكد الدفع [A-F0-9]{10}', review)[0]
        plan = self.chat(payment)
        registration = re.search(r'أكد التسجيل [a-f0-9]{10}', plan)[0]
        self.assertIn('تم إلغاء', self.chat('إلغاء الطلب ' + registration.split()[-1]))
        self.assertIn('توقف الطلب', self.chat('كمل'))
        self.assertIn('ملغي', self.chat(registration))
        self.assertEqual(student_services.balance(1)['due'], 0)
        self.assertEqual(enrollment.timetable()['credits'], 0)

    def test_combined_request_is_student_scoped_and_blocked_without_prerequisites(self):
        self.chat('اختار سنة 1 ترم 2')
        review = self.chat('ادفع مصاريفي وسجل المواد المناسبة')
        payment = re.search(r'أكد الدفع [A-F0-9]{10}', review)[0]
        self.chat('اختار الطالب 1001')
        self.assertIn('غير موجود', self.chat(payment))
        self.assertNotIn(payment, self.chat('كمل'))
        self.chat('اختار الطالب 1000')
        self.assertIn('9 ساعات', self.chat(payment))
        self.assertEqual(student_services.balance(1)['due'], 0)
        self.assertEqual(enrollment.timetable()['credits'], 0)
        self.chat('مادة مجتازة: CSC115')
        self.assertIn('أكد التسجيل', self.chat('كمل'))

    def test_combined_recovers_interrupted_state_update(self):
        from agents import workflows
        review = self.chat('ادفع مصاريفي وسجل المواد المناسبة')
        payment = re.search(r'أكد الدفع [A-F0-9]{10}', review)[0]
        student_services.confirm_payment(1, payment.split()[-1])
        flow = workflows.current(1)
        plan = enrollment.prepare_required(1, note='workflow:' + flow['ref'])
        self.close_db()
        self.assertIn(plan['id'], self.chat('كمل'))
        self.assertEqual(enrollment._init().execute('SELECT COUNT(*) FROM enrollment_plans').fetchone()[0], 1)

    def test_combined_conditional_payment_and_day_preference(self):
        reply = self.chat('شوف مصاريفي ولو مسدد سجل المناسب وخلي الخميس فاضي')
        self.assertIn('لم أبدأ دفع', reply)
        self.assertEqual(enrollment._init().execute('SELECT COUNT(*) FROM tuition_payments').fetchone()[0], 0)
        self.seed_paid_term()
        review = self.chat('كمل')
        cmd = re.search(r'أكد التسجيل [a-f0-9]{10}', review)[0]
        self.assertEqual(enrollment.timetable()['credits'], 0)
        self.close_db()
        self.assertIn(cmd, self.chat('كمل'))
        self.chat(cmd)
        self.assertTrue(all(m['day'] != 4 for c in enrollment.timetable()['courses'] for m in c['section']['meetings']))

    def test_combined_missing_day_and_changed_preference_invalidates_old_review(self):
        self.seed_paid_term()
        self.assertIn('أنهي يوم', self.chat('سجل المناسب وخلي يوم فاضي'))
        first = re.search(r'أكد التسجيل [a-f0-9]{10}', self.chat('الخميس'))[0]
        second = re.search(r'أكد التسجيل [a-f0-9]{10}', self.chat('سجل المناسب بمواعيد متأخرة'))[0]
        self.assertIn('ملغي', self.chat(first))
        self.chat(second)
        self.assertTrue(all(m['start'] >= 840 for c in enrollment.timetable()['courses'] for m in c['section']['meetings']))

    def test_independent_offices_do_not_execute_other_offices(self):
        from agents.orchestrator import _office_response
        for hint in ('affairs', 'finance'):
            agent, reply = _office_response(self.chat_id, 'سجل مواد', 'ar', hint, None)
            self.assertEqual(agent, hint)
            self.assertIn('المنسّق', reply)
        self.assertEqual(enrollment._init().execute('SELECT COUNT(*) FROM enrollment_plans').fetchone()[0], 0)
        reply = _office_response(self.chat_id, 'ادفع المصاريف', 'ar', 'registrar', None)[1]
        self.assertIn('المنسّق', reply)
        self.assertEqual(enrollment._init().execute('SELECT COUNT(*) FROM tuition_payments').fetchone()[0], 0)
        finance = _office_response(self.chat_id, 'ادفع المصاريف', 'ar', 'finance', None)[1]
        payment = re.search(r'أكد الدفع [A-F0-9]{10}', finance)[0]
        _office_response(self.chat_id, payment, 'ar', 'finance', None)
        self.assertEqual(student_services.balance(1)['due'], 0)
        self.assertEqual(enrollment.timetable()['credits'], 0)
        registrar = _office_response(self.chat_id, 'سجل مواد', 'ar', 'registrar', None)[1]
        cmd = re.search(r'أكد التسجيل [a-f0-9]{10}', registrar)[0]
        _office_response(self.chat_id, cmd, 'ar', 'registrar', None)
        self.assertEqual(enrollment.timetable()['credits'], 18)

    def test_combined_rejects_unspecified_course_subset_and_impossible_preference(self):
        self.seed_paid_term()
        self.assertIn('مواد محددة', self.chat('سجل الفيزياء وخلي الخميس فاضي'))
        self.assertEqual(enrollment._init().execute('SELECT COUNT(*) FROM enrollment_plans').fetchone()[0], 0)
        from core import sections
        for code in enrollment.active_semester(1)['required']:
            sections.offers(1, code)
        with enrollment._init() as db:
            db.execute("UPDATE course_sections SET capacity=0 WHERE id IN ('S5','S6','S7','S8')")
        self.assertIn('لم أسجّل', self.chat('سجل المناسب بمواعيد متأخرة'))
        self.assertEqual(enrollment._init().execute('SELECT COUNT(*) FROM enrollment_plans').fetchone()[0], 0)
        self.assertEqual(enrollment.timetable()['credits'], 0)

    def test_cancel_payment_and_restart_request_tracking(self):
        review = self.chat('ادفع المصاريف')
        command = re.search(r'أكد الدفع [A-F0-9]{10}', review)[0]
        ref = command.split()[-1]
        self.assertIn('مستني تأكيد', self.chat('طلباتي'))
        self.assertIn(ref, self.chat('كمل'))
        self.assertEqual(student_services.balance(1)['due'], tuition.TERM_FEE)
        self.assertIn('تم إلغاء', self.chat('إلغاء الطلب ' + ref))
        self.close_db()
        self.assertIn('ملغي', self.chat('طلباتي'))
        self.assertIn('غير موجود', self.chat(command))
        self.assertEqual(student_services.balance(1)['due'], tuition.TERM_FEE)
        replacement = self.chat('ادفع المصاريف')
        self.assertNotIn(ref, replacement)

    def test_superseded_and_cancelled_plans_never_execute(self):
        self.seed_paid_term()
        first = re.search(r'أكد التسجيل [a-f0-9]{10}', self.chat('سجل مواد'))[0]
        second = re.search(r'أكد التسجيل [a-f0-9]{10}', self.chat('سجل مواد BAS112 و BAS113 و BAS114'))[0]
        self.assertIn('استُبدل', self.chat(first))
        self.assertEqual(enrollment.timetable()['credits'], 0)
        self.assertIn('تم إلغاء', self.chat('إلغاء الطلب ' + second.split()[-1]))
        self.assertIn('ملغي', self.chat(second))
        self.assertEqual(enrollment.timetable()['credits'], 0)
        self.assertIn('استُبدل', self.chat('طلباتي'))

    def test_cancellation_is_student_scoped_and_executed_requests_stay_recorded(self):
        self.paid_schedule()
        first = self.edit_command('شيل الفيزياء من جدولي')
        ref = first.split()[-1]
        original_chat = self.chat_id
        self.chat_id = self.client.post('/api/chats', json={}).json()['id']
        self.chat('اختار الطالب 1001')
        self.assertIn('حدد رقم', self.chat('إلغاء الطلب ' + ref))
        self.chat_id = original_chat
        self.chat(first)
        self.assertIn('اتنفّذ', self.chat('طلباتي'))
        self.assertIn('اتنفّذ', self.chat('إلغاء الطلب ' + ref))
        self.chat('رجع الفيزياء')
        self.assertIn(ref, self.chat('طلباتي'))  # Previous edit survives a new preview.

    def test_compound_swap_and_pronoun_ask_for_missing_course(self):
        self.paid_schedule()
        before = enrollment.timetable()
        reply = self.chat('شيل الفيزياء وحط مكانها مادة مناسبة')
        self.assertIn('أنهي مادة عايز تضيفها', reply)
        self.assertEqual(enrollment.timetable(), before)
        reply = self.chat('شيلها')
        self.assertIn('BAS114', reply)
        self.assertIn('أكد التعديل', reply)
        self.assertEqual(enrollment.timetable(), before)
        self.chat('إلغاء الطلب')
        self.assertIn('أنهي مادة', self.chat('شيلها'))
        self.assertEqual(enrollment.timetable(), before)

    def test_ambiguous_cancel_does_not_cancel_multiple_requests(self):
        self.paid_schedule()
        self.chat(self.edit_command('شيل الجبر'))
        self.chat('معدلي 4')
        enrollment.upsert_course({'code': 'NEW1', 'name': 'New test', 'credits': 3})
        self.chat('سجل مواد NEW1')
        self.edit_command('شيل الفيزياء')
        self.assertIn('حدد رقم الطلب', self.chat('خلاص بلاش'))
        self.assertEqual(self.chat('طلباتي').count('مستني تأكيد'), 2)

    def edit_command(self, message):
        review = self.chat(message)
        self.assertEqual(self.routed, "registrar")
        self.assertIn("مراجعة تعديل جدولك", review)
        return re.search(r"أكد التعديل [a-f0-9]{10}", review)[0]

    def test_conversational_withdrawal_persists_until_explicit_add(self):
        self.paid_schedule()
        # Simulate a record also present in the old single-student registration table.
        with enrollment._init() as db:
            db.execute("""INSERT INTO term_registrations(period,code,plan_id,course_snapshot)
                       SELECT period,code,plan_id,course_snapshot FROM student_registrations WHERE code='BAS114'""")
        self.assertIn("BAS114", self.chat("عايز أعدل جدولي"))
        self.assertIn("أنهي مادة", self.chat("عايز أسحب مادة من التسجيل"))
        self.assertIn("تحدد المادة بالكود", self.chat("BAS119"))
        confirm = self.edit_command("قصدي الفيزياء")
        self.assertIn("رقم الطلب", self.chat("أكد التعديل 123"))
        self.assertIn("18 ساعة", self.chat("اعرض جدولي"))
        self.assertIn("6 مواد · 15 ساعة", self.chat(confirm))
        self.assertIn("اتنفّذ قبل كده", self.chat(confirm))
        self.close_db()
        self.assertNotIn("BAS114", self.chat("سجل مواد"))
        self.assertNotIn("Physics", self.chat("اعرض جدولي"))
        restore = self.edit_command("لو سمحت رجّع الفيزياء لجدولي")
        self.assertIn("7 مواد · 18 ساعة", self.chat(restore))
        self.assertIn("Physics", self.chat("اعرض جدولي"))
        self.assertEqual(len(student_services.balance(1)["receipts"]), 1)

    def test_ambiguity_negation_and_cancellation(self):
        self.paid_schedule()
        c = {"code": "EXT01", "name": "Applied Physics", "credits": 3}
        enrollment.upsert_course(c)
        c = {"code": "EXT02", "name": "Applied Mathematics", "credits": 3}
        enrollment.upsert_course(c)
        choices = self.chat("بدل الجبر بـ Applied")
        self.assertIn("EXT01", choices)
        self.assertIn("EXT02", choices)
        self.assertNotIn("أكد التعديل", choices)
        self.assertIn("BAS113", self.chat("اعرض جدولي"))
        confirm = self.edit_command("ext02")
        self.assertIn("اتلغى", self.chat("إلغاء التعديل"))
        self.assertIn("غير موجود", self.chat(confirm))
        self.assertNotIn("أكد التعديل", self.chat("مش عايز أحذف الفيزياء"))
        self.assertNotIn("أكد التعديل", self.chat("إزاي أشيل مادة الفيزياء؟"))
        self.assertEqual(enrollment.timetable()["credits"], 18)
        self.assertIn("شُعب", self.chat("غير ميعاد الفيزياء"))

    def test_swap_followup_preserves_the_outgoing_course(self):
        self.paid_schedule()
        enrollment.upsert_course({"code": "ALT17", "name": "Studio", "credits": 3})
        self.assertIn("أنهي مادة عايز تضيفها", self.chat("عايز أبدّل الفيزياء"))
        confirm = self.edit_command("حط مكانها ALT17")
        reply = self.chat(confirm)
        self.assertIn("Studio", reply)
        self.assertNotIn("BAS114", reply)
        self.assertIn("BAS113", reply)
        self.assertIn("جدولك", self.chat("عايز اعدل ف الجدول"))

    def test_numbered_clarification_survives_restart_and_side_question(self):
        self.paid_schedule()
        before = enrollment.timetable()
        for code, name in [('OPT1', 'Studio Arts'), ('OPT2', 'Studio Design')]:
            enrollment.upsert_course({'code': code, 'name': name, 'credits': 3})
        choices = self.chat('بدل الفيزياء بـ Studio')
        self.assertIn('1. OPT1', choices)
        self.assertIn('2. OPT2', choices)
        self.assertIn('محتاج تحدد', self.chat('تمام'))
        self.assertIn('مش ضمن', self.chat('اختار رقم 99'))
        self.chat('مصاريفي')
        self.close_db()
        confirm = self.edit_command('التانيه')
        self.assertEqual(enrollment.timetable(), before)
        reply = self.chat(confirm)
        self.assertIn('OPT2', reply)
        self.assertNotIn('BAS114', reply)

    def test_add_answer_keeps_swap_and_typo_needs_choice(self):
        self.paid_schedule()
        enrollment.upsert_course({'code': 'OPT1', 'name': 'Studio Arts', 'credits': 3})
        before = enrollment.timetable()
        self.assertIn('أنهي مادة', self.chat('بدل الفيزياا'))
        self.assertNotIn('أكد التعديل', self.chat('لا قصدي الفيزياء'))
        confirm = self.edit_command('ضيف OPT1')
        self.assertEqual(enrollment.timetable(), before)
        reply = self.chat(confirm)
        self.assertIn('OPT1', reply)
        self.assertNotIn('BAS114', reply)

    def test_cancelled_choice_cannot_resume_and_new_operation_replaces_wait(self):
        from agents import schedule_edits
        self.paid_schedule()
        self.chat('بدل الفيزياء')
        self.chat('إلغاء التعديل')
        self.assertIsNone(schedule_edits.clarify('التانيه', self.chat_id, 1, True))
        self.chat('بدل الفيزياء')
        confirm = self.edit_command('شيل الجبر')
        reply = self.chat(confirm)
        self.assertIn('BAS114', reply)
        self.assertNotIn('BAS113', reply)

    def test_swap_at_credit_minimum_and_revalidate_before_commit(self):
        self.seed_paid_term()
        plan = enrollment.create_plan(["BAS112", "BAS113", "BAS114"])
        enrollment.confirm_plan(plan["id"])
        self.assertIn("9 ساعات", self.chat("شيل الجبر من جدولي"))
        course = {"code": "LAB10", "name": "Local Lab", "credits": 3, "prerequisites": ["CSC115"]}
        enrollment.upsert_course(course)
        self.assertIn("CSC115", self.chat("بدّل BAS112 بـ LAB10"))
        course["prerequisites"] = []
        enrollment.upsert_course(course)
        confirm = self.edit_command("عايز أحط LAB10 بدل كالكولس")
        course["credits"] = 2
        enrollment.upsert_course(course)
        self.assertIn("9 ساعات", self.chat(confirm))
        self.assertIn("Calculus", self.chat("اعرض جدولي"))
        course["credits"] = 3
        enrollment.upsert_course(course)
        confirm = self.edit_command("اسحب مادة BAS112 وحط LAB10 مكانها")
        result = self.chat(confirm)
        self.assertIn("Local Lab", result)
        self.assertNotIn("Calculus", result)
        self.assertEqual(enrollment.timetable()["credits"], 9)

    def test_edit_scoping_and_concurrent_changes(self):
        self.paid_schedule()
        first_chat = self.chat_id
        first = self.edit_command("ممكن تشيل الفيزياء من جدولي؟")
        self.chat_id = self.client.post("/api/chats", json={}).json()["id"]
        self.assertIn("غير موجود", self.chat(first))
        other = self.edit_command("drop Linear Algebra")
        self.chat(other)
        self.chat_id = first_chat
        self.assertIn("اتغيّرت", self.chat(first))
        self.assertIn("Physics", self.chat("اعرض جدولي"))
        fresh = self.edit_command("احذف مادة bas ١١٤")
        self.chat("اختار الطالب 1001")
        self.assertIn("غير موجود", self.chat(fresh))
        self.chat("اختار الطالب 1000")
        self.assertIn("غير موجود", self.chat(fresh))
        self.assertIn("Physics", self.chat("اعرض جدولي"))
        fresh = self.edit_command("عايز اسحب الفيزياء")
        self.chat("اختار سنة 1 ترم 2")
        self.assertIn("غير موجود", self.chat(fresh))
        self.chat("اختار سنة 1 ترم 1")
        self.assertIn("غير موجود", self.chat(fresh))

    def test_swap_checks_payment_and_conflicting_times_without_dropping(self):
        self.paid_schedule()
        course = {"code": "LAB10", "name": "Practical Lab", "credits": 3, "schedule": ["MON-09"]}
        enrollment.upsert_course(course)
        # Replace using the last slot at the course/credit limit.
        confirm = self.edit_command("بدل الفيزياء بمادة LAB10")
        self.assertIn("Practical Lab", self.chat(confirm))
        course.update(code="LAB11", name="Second Lab")
        enrollment.upsert_course(course)
        self.assertIn("تعارض", self.chat("بدل الجبر بـ LAB11"))
        self.assertIn("Linear Algebra", self.chat("اعرض جدولي"))
        confirm = self.edit_command("swap LAB10 for LAB11")
        self.assertIn("Second Lab", self.chat(confirm))
        self.chat("اختار الطالب 1001")
        self.assertIn("قبل التسجيل", self.chat("ضيفلي مادة الفيزياء"))
