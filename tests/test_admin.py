import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from app import app
from core import admin_auth, enrollment, history, student_services
from core.roster_import import import_records


class AdminTest(unittest.TestCase):
    def setUp(self):
        self.stack=ExitStack()
        self.addCleanup(self.stack.close)
        folder=Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.stack.enter_context(patch.object(history,'DB_PATH',folder/'test.db'))
        self.stack.enter_context(patch.object(history,'_conn',None))
        self.stack.enter_context(patch.object(admin_auth,'CREDENTIAL_PATH',folder/'admin.json'))
        self.stack.callback(lambda: history._conn.close() if history._conn else None)
        import_records([dict(student_number='950001', name='طالب اختبار الإدارة',study_year=3,track='SEC',cgpa=2.5,source='test',source_row=1)])
        self.client=self.stack.enter_context(TestClient(app,client=('127.0.0.1',50001)))
        self.password='test-only-admin-password'

    def login(self):
        admin_auth.configure(self.password)
        response=self.client.post('/api/admin/login',json={'password':self.password})
        self.assertEqual(response.status_code,200)
        self.assertIn('HttpOnly',response.headers['set-cookie'])

    def test_unconfigured_student_cookie_and_cross_origin_are_not_authorized(self):
        self.assertFalse(self.client.get('/api/admin/me').json()['configured'])
        self.assertEqual(self.client.post('/api/admin/login',json={'password':'anything'}).status_code,400)
        self.client.post('/api/auth/login',json={'student_number':'950001'})
        for route in ('overview','students','courses','students/950001'):
            self.assertEqual(self.client.get('/api/admin/'+route).status_code,401)
        self.login()
        self.assertEqual(self.client.get('/api/admin/overview',headers={'Origin':'https://external.example'}).status_code,403)
        self.assertEqual(self.client.post('/api/admin/students/950001',json={'cgpa':4}).status_code,405)
        self.assertEqual(self.client.get('/api/admin/students/950001').json()['profile']['cgpa'],2.5)

    def test_readonly_dashboard_matches_payment_and_registration(self):
        self.login()
        sid=student_services.find_student('950001')
        before=self.client.get('/api/admin/overview').json()
        self.assertEqual((before['students'],before['paid'],before['registered']),(1,0,0))
        ref,_=student_services.payment_preview(sid,None)
        student_services.confirm_payment(sid,ref)
        plan=enrollment.prepare_required(sid)
        enrollment.confirm_plan(plan['id'],sid)
        after=self.client.get('/api/admin/overview').json()
        self.assertEqual((after['paid'],after['registered'],after['unpaid']),(1,1,0))
        filtered=self.client.get('/api/admin/students',params={'q':'950001','year':3,'track':'SEC'}).json()
        self.assertEqual(filtered['total'],1)
        self.assertEqual(filtered['items'][0]['due'],0)
        self.assertEqual(self.client.get('/api/admin/students?q=missing').json()['total'],0)
        self.assertEqual(self.client.get('/api/admin/students?page=0').status_code,422)
        self.assertEqual(self.client.get('/api/admin/students/99999').status_code,404)
        self.assertEqual(self.client.get('/api/admin/courses?q=NUNI301').json()['total'],1)
        self.assertEqual(self.client.get('/api/admin/courses?q=MAS101').json()['total'],0)
        detail=self.client.get('/api/admin/students/950001').json()
        self.assertEqual(len(detail['schedule']['courses']),7)
        self.assertEqual(len(detail['account']['receipts']),1)
        self.assertEqual(len(enrollment.timetable(sid)['courses']),7)

    def test_session_expiry_rotation_logout_and_password_hash(self):
        self.login()
        self.assertNotIn(self.password,admin_auth.CREDENTIAL_PATH.read_text())
        self.assertTrue(self.client.get('/api/admin/me').json()['authenticated'])
        with history._lock,admin_auth.db() as conn:
            conn.execute('UPDATE admin_sessions SET expires=0')
        self.assertEqual(self.client.get('/api/admin/overview').status_code,401)
        self.login()
        admin_auth.configure('changed-test-password')
        self.assertEqual(self.client.get('/api/admin/overview').status_code,401)
        self.login()
        self.client.post('/api/admin/logout')
        self.assertEqual(self.client.get('/api/admin/overview').status_code,401)

    def test_remote_clients_and_repeated_password_guesses(self):
        remote=self.stack.enter_context(TestClient(app,client=('192.0.2.1',50002)))
        self.assertEqual(remote.get('/api/admin/me').status_code,403)
        admin_auth.configure(self.password)
        for _ in range(5):
            self.assertEqual(self.client.post('/api/admin/login',json={'password':'wrong'}).status_code,400)
        reply=self.client.post('/api/admin/login',json={'password':self.password})
        self.assertEqual(reply.status_code,400)
        self.assertIn('خمس دقائق',reply.json()['detail'])
