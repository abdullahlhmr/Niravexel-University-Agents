"""Full HTTP journeys for every year/track and three credit-limit bands."""
import json
import re
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from app import app
from core import student_auth, enrollment, history, student_services
from core.roster_import import import_records


class AllCohortsJourneyTest(unittest.TestCase):
    def test_all_cohorts_payment_registration_edit_restart_and_isolation(self):
        with ExitStack() as stack:
            folder = stack.enter_context(tempfile.TemporaryDirectory())
            stack.enter_context(patch.object(history, 'DB_PATH', Path(folder) / 'journeys.db'))
            stack.enter_context(patch.object(history, '_conn', None))
            stack.callback(lambda: history._conn.close() if history._conn else None)
            cohorts = [(1, 'COMMON'), (2, 'COMMON'), (3, 'AI'), (3, 'SEC'), (4, 'AI'), (4, 'SEC')]
            records = [dict(student_number=str(910000 + i*10+j), name=f'Test year {year} {track} {gpa}',
                            study_year=year, track=track, cgpa=gpa, source='journey fixture', source_row=i*3+j)
                       for i, (year, track) in enumerate(cohorts) for j, gpa in enumerate((1.8, 2.5, 3.5))]
            import_records(records)
            for record in records:
                student_auth.set_password(student_services.find_student(record['student_number']),'test-student-password',temporary=False)
            client = stack.enter_context(TestClient(app))
            stack.enter_context(patch('agents.orchestrator.resolve_provider', side_effect=AssertionError('Deterministic workflow must not need a model')))
            def chat(cid, text):
                response = client.post('/api/chat/stream', json={'chat_id': cid, 'message': text})
                self.assertEqual(response.status_code, 200)
                events = [json.loads(s[6:]) for s in response.text.splitlines() if s.startswith('data: ')]
                self.assertFalse([e for e in events if e['type'] == 'error'], events)
                return next(e['content'] for e in events if e['type'] == 'done')
            previous_chat = None
            for record in records:
                with self.subTest(year=record['study_year'], track=record['track'], gpa=record['cgpa']):
                    profile = client.post('/api/auth/login', json={'student_number': record['student_number'],'password':'test-student-password'}).json()['student']
                    self.assertEqual((profile['study_year'], profile['track'], profile['cgpa']),
                                     (record['study_year'], record['track'], record['cgpa']))
                    self.assertEqual(client.get('/api/chats').json()['chats'], [])
                    if previous_chat:
                        self.assertEqual(client.get('/api/chats/' + previous_chat + '/messages').status_code, 404)
                    cid = client.post('/api/chats', json={}).json()['id']
                    previous_chat = cid
                    sid = student_services.find_student(record['student_number'])
                    payment = re.search(r'أكد الدفع [A-F0-9]{10}', chat(cid, 'عايز أدفع مصاريفي وأسجل المواد المناسبة ليا'))[0]
                    self.assertEqual(enrollment.timetable(sid)['credits'], 0)
                    review = chat(cid, payment)
                    self.assertEqual(student_services.balance(sid)['due'], 0)
                    self.assertEqual(enrollment.timetable(sid)['credits'], 0)
                    confirm = re.search(r'أكد التسجيل [a-f0-9]{10}', review)[0]
                    self.assertIn(confirm, chat(cid, 'كمل'))
                    history._conn.close()
                    history._conn = None
                    enrollment._ready = None
                    self.assertIn(confirm, chat(cid, 'كمل'))
                    chat(cid, confirm)
                    original = enrollment.timetable(sid)
                    self.assertGreaterEqual(original['credits'], 9)
                    self.assertLessEqual(original['credits'], profile['max_credits'])
                    self.assertLessEqual(len(original['courses']), 7)
                    allowed = enrollment.active_semester(sid)
                    self.assertTrue({c['code'] for c in original['courses']} <= set(allowed['required']))
                    chat(cid, payment)
                    chat(cid, confirm)
                    self.assertEqual(enrollment.timetable(sid), original)
                    self.assertEqual(len(student_services.balance(sid)['receipts']), 1)
                    removable = next((c for c in original['courses'] if original['credits'] - c['credits'] >= 9), None)
                    if removable is None:
                        refusal = chat(cid, 'شيل ' + original['courses'][0]['code'])
                        self.assertNotRegex(refusal, r'أكد التعديل [a-f0-9]{10}')
                        self.assertEqual(enrollment.timetable(sid), original)
                        client.post('/api/auth/logout')
                        self.assertEqual(client.get('/api/enrollment/profile').status_code, 401)
                        continue
                    preview = chat(cid, 'شيل ' + removable['code'])
                    edit = re.search(r'أكد التعديل [a-f0-9]{10}', preview)[0]
                    self.assertEqual(enrollment.timetable(sid), original)
                    chat(cid, 'إلغاء الطلب ' + edit.split()[-1])
                    chat(cid, edit)
                    self.assertEqual(enrollment.timetable(sid), original)
                    edit = re.search(r'أكد التعديل [a-f0-9]{10}', chat(cid, 'شيل ' + removable['code']))[0]
                    chat(cid, edit)
                    self.assertNotIn(removable['code'], [c['code'] for c in enrollment.timetable(sid)['courses']])
                    restore = re.search(r'أكد التعديل [a-f0-9]{10}', chat(cid, 'رجع ' + removable['code']))[0]
                    chat(cid, restore)
                    self.assertEqual({c['code'] for c in enrollment.timetable(sid)['courses']}, {c['code'] for c in original['courses']})
                    client.post('/api/auth/logout')
                    self.assertEqual(client.get('/api/enrollment/profile').status_code, 401)
