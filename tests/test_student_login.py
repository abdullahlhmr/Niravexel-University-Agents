import json
import re
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from app import app
from core import history, enrollment, student_auth, student_services
from core.roster_import import import_records, previous_courses


class StudentLoginTest(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        folder = self.stack.enter_context(tempfile.TemporaryDirectory())
        self.stack.enter_context(patch.object(history, 'DB_PATH', Path(folder) / 'test.db'))
        self.stack.enter_context(patch.object(history, '_conn', None))
        self.stack.callback(lambda: history._conn.close() if history._conn else None)
        self.records = [dict(student_number='90001', name='طالب أول', study_year=1, track='COMMON', cgpa=3.35, source='test', source_row=1),
                        dict(student_number='90002', name='طالبة ثانية', study_year=3, track='SEC', cgpa=1.85, source='test', source_row=2)]
        import_records(self.records)
        for record in self.records:
            student_auth.set_password(student_services.find_student(record['student_number']),'test-student-password',temporary=False)
        self.client = self.stack.enter_context(TestClient(app))
        self.stack.enter_context(patch('agents.orchestrator.resolve_provider', side_effect=AssertionError('Unexpected LLM call')))

    def login(self, number='90001'):
        response = self.client.post('/api/auth/login', json={'student_number': number,'password':'test-student-password'})
        self.assertEqual(response.status_code, 200)
        return response.json()['student']

    def chat(self, cid, command):
        response = self.client.post('/api/chat/stream', json={'chat_id': cid, 'message': command})
        self.assertEqual(response.status_code, 200)
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
        self.assertFalse([ev for ev in events if ev['type'] == 'error'], events)
        return next(ev['content'] for ev in events if ev['type'] == 'done')

    def test_login_required_unknown_and_demo_ids_rejected_and_logout(self):
        self.assertEqual(self.client.get('/api/chats').status_code, 401)
        for number in ('1000', 'unknown', '999999999'):
            self.assertEqual(self.client.post('/api/auth/login', json={'student_number': number,'password':'test-student-password'}).status_code, 400)
        profile = self.login('٩٠٠٠١')
        self.assertEqual(profile['student_number'], '90001')
        self.assertEqual(profile['max_credits'], 21)
        self.client.post('/api/auth/logout')
        self.assertEqual(self.client.get('/api/enrollment/profile').status_code, 401)

    def test_pending_action_buttons_are_scoped_and_repeated_confirmation_is_safe(self):
        self.login()
        cid = self.client.post('/api/chats', json={}).json()['id']
        url = f'/api/chats/{cid}/pending-actions'
        self.assertEqual(self.client.get(url).json()['actions'], [])
        self.chat(cid, 'ادفع المصاريف')
        payment = self.client.get(url).json()['actions'][0]
        self.chat(cid, payment['confirm'])
        self.chat(cid, payment['confirm'])
        self.assertEqual(self.client.get(url).json()['actions'], [])
        self.chat(cid, 'سجل مواد')
        registration = self.client.get(url).json()['actions'][0]
        self.chat(cid, registration['cancel'])
        self.assertEqual(self.client.get(url).json()['actions'], [])
        self.chat(cid, registration['confirm'])
        sid = student_services.find_student('90001')
        self.assertFalse(enrollment.timetable(sid)['courses'])
        self.assertEqual(len(student_services.balance(sid)['receipts']), 1)
        self.login('90002')
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.post('/api/auth/logout')
        self.assertEqual(self.client.get(url).status_code, 401)

    def test_restart_preserves_imported_ids_and_gpa(self):
        history._conn.close()
        history._conn = None
        enrollment._ready = None
        profile = self.login('90002')
        self.assertEqual(profile['cgpa'], 1.85)
        self.assertEqual(profile['student_number'], '90002')

    def test_accounts_isolate_chats_profile_and_commands(self):
        self.login()
        first = self.client.post('/api/chats', json={}).json()['id']
        self.assertIn('90001', self.chat(first, 'بياناتي'))
        self.assertIn('تسجيل خروج', self.chat(first, 'اختار الطالب 90002').replace('سجّل خروج', 'تسجيل خروج'))
        self.assertIn('محددة من كشوف', self.chat(first, 'معدلي 4'))
        self.assertEqual(self.client.get('/api/enrollment/profile').json()['cgpa'], 3.35)
        self.assertEqual(self.client.get('/api/enrollment/profile?student_number=90002').status_code, 403)
        second_profile = self.login('90002')
        self.assertEqual((second_profile['study_year'], second_profile['track'], second_profile['max_credits']), (3, 'SEC', 15))
        self.assertTrue(second_profile['passed_courses'])
        self.assertEqual(self.client.get('/api/chats').json()['chats'], [])
        for suffix in ('', '/messages'):
            self.assertEqual(self.client.get('/api/chats/' + first + suffix).status_code, 404)
        self.assertEqual(self.client.post('/api/chat/stream', json={'chat_id': first, 'message': 'مصاريفي'}).status_code, 404)
        self.assertEqual(self.client.post('/api/chats/' + first + '/branch', json={}).status_code, 404)
        self.assertEqual(len(self.client.get('/api/students').json()['students']), 1)

    def test_payment_registers_only_logged_in_student_with_credit_limit(self):
        self.login('90002')
        cid = self.client.post('/api/chats', json={}).json()['id']
        self.assertIn('قبل التسجيل', self.chat(cid, 'سجل مواد'))
        self.chat(cid, 'ادفع المصاريف')
        sid = student_services.find_student('90002')
        ref = enrollment._init().execute('SELECT ref FROM tuition_payments WHERE student_id=?', (sid,)).fetchone()[0]
        self.chat(cid, 'أكد الدفع ' + ref)
        table = self.client.get('/api/enrollment/schedule').json()
        self.assertEqual(table['credits'], 0)
        review = self.chat(cid, 'سجل مواد')
        self.assertEqual(self.client.get('/api/enrollment/schedule').json()['credits'], 0)
        self.chat(cid, re.search(r'أكد التسجيل [a-f0-9]{10}', review)[0])
        table = self.client.get('/api/enrollment/schedule').json()
        self.assertGreater(len(table['courses']), 0)
        self.assertLessEqual(table['credits'], 15)
        self.assertEqual(student_services.balance(student_services.find_student('90001'))['due'], 600000)
        import_records(self.records)
        self.assertEqual(enrollment.timetable(sid), table)
        self.assertEqual(student_services.balance(sid)['due'], 0)

    def test_student_cannot_change_roster_and_branch_stays_owned(self):
        self.login()
        with patch('app.load_config', return_value={'api_keys': {'groq': 'secret'}, 'model_keys': {'test': 'secret'}, 'auto_translate': False}):
            settings = self.client.get('/api/settings').json()
            self.assertNotIn('api_keys', settings)
            self.assertNotIn('model_keys', settings)
        self.assertEqual(self.client.put('/api/enrollment/profile', json={'cgpa': 4}).status_code, 403)
        self.assertEqual(self.client.post('/api/enrollment/courses', json={}).status_code, 403)
        cid = self.client.post('/api/chats', json={}).json()['id']
        self.chat(cid, 'بياناتي')
        branch = self.client.post('/api/chats/' + cid + '/branch', json={}).json()['id']
        self.assertEqual(self.client.get('/api/chats/' + branch).status_code, 200)
        self.assertIn('90001', self.chat(branch, 'بياناتي'))
        self.assertEqual(previous_courses(1, 'COMMON'), [])
        self.assertIn('CSC227', previous_courses(4, 'AI'))

    def test_source_reader_uses_higher_year_and_skips_summary_rows(self):
        from types import SimpleNamespace
        from core.roster_import import read_records, SOURCES
        def workbook(path, **kwargs):
            index = next(i for i, s in enumerate(SOURCES) if s[0] == path.name)
            number = '80000' if index in (0, 5) else str(80000 + index)
            rows = [('الاسم', 'ID', 'GPA'), ('طالب', number, 2.0 + index / 10), ('الإجمالي', None, None)]
            return SimpleNamespace(worksheets=[SimpleNamespace(values=rows)], close=lambda: None)
        with patch('openpyxl.load_workbook', side_effect=workbook):
            with self.assertRaisesRegex(ValueError, 'Duplicate'):
                read_records(Path('.'))
            records, counts = read_records(Path('.'), prefer_higher_year=True)
            self.assertEqual(sum(counts.values()), 6)
            self.assertEqual(len(records), 5)
            selected = next(r for r in records if r['student_number'] == '80000')
            self.assertEqual((selected['study_year'], selected['track'], selected['cgpa']), (4, 'SEC', 2.5))

    def test_natural_language_request_uses_tools_and_only_previews(self):
        self.login('90002')
        sid = student_services.find_student('90002')
        ref, _ = student_services.payment_preview(sid, None)
        with enrollment._init() as db:
            db.execute('UPDATE tuition_payments SET paid=1 WHERE ref=?', (ref,))
        cid = self.client.post('/api/chats', json={}).json()['id']
        calls = [('', json.dumps({'tool': name})) for name in ('profile', 'balance', 'courses', 'schedule', 'prepare_registration')]
        with patch('agents.orchestrator.resolve_provider', return_value={'provider': 'ollama', 'model': 'test'}), patch('agents.tool_runner.complete', side_effect=calls):
            reply = self.chat(cid, 'عايز أسجل المواد المناسبة ليا حسب معدلي')
        self.assertIn('أكد التسجيل', reply)
        self.assertEqual(enrollment.timetable(sid)['courses'], [])
        plan = enrollment._init().execute('SELECT id,student_id,credits FROM enrollment_plans').fetchone()
        self.assertEqual(plan[1], sid)
        self.assertLessEqual(plan[2], 15)
        self.chat(cid, 'أكد التسجيل ' + plan[0])
        self.assertGreater(len(enrollment.timetable(sid)['courses']), 0)
        self.assertEqual(enrollment.timetable(student_services.find_student('90001'))['courses'], [])
