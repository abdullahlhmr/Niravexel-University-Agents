import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from app import app
from core import student_auth, admin_auth, enrollment, history, student_services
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
        student_auth.set_password(student_services.find_student('950001'),'test-student-password',temporary=False)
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
        self.client.post('/api/auth/login',json={'student_number':'950001','password':'test-student-password'})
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

    def edit_request(self, kind, key, changes, action='save', version=None):
        if version is None:
            version=self.client.get(f'/api/admin/edit/{kind}/{key}').json()['version']
        return self.client.post(f'/api/admin/edit/{kind}/{key}/{action}',json={'version':version,'changes':changes})

    def test_student_review_save_stale_version_and_limits(self):
        self.login()
        route='/api/admin/edit/students/950001'
        initial=self.client.get(route).json()
        preview=self.edit_request('students','950001',{'name':'اسم معدل','cgpa':1.8},'preview')
        self.assertEqual(preview.status_code,200,preview.text)
        self.assertEqual(self.client.get(route).json()['record']['cgpa'],2.5)
        saved=self.edit_request('students','950001',{'name':'اسم معدل','cgpa':1.8})
        self.assertEqual(saved.status_code,200,saved.text)
        profile=self.client.get('/api/admin/students/950001').json()['profile']
        self.assertEqual((profile['name'],profile['max_courses'],profile['max_credits']),('اسم معدل',5,15))
        stale=self.edit_request('students','950001',{'cgpa':3},version=initial['version'])
        self.assertEqual(stale.status_code,400)
        self.assertEqual(history._db().execute('SELECT COUNT(*) FROM admin_audit').fetchone()[0],1)
        for changes in ({'cgpa':5},{'cgpa':True},{'study_year':5},{'name':''},{'student_number':'other'},{'passed_courses':['NOTFOUND']}):
            self.assertEqual(self.edit_request('students','950001',changes).status_code,400)

    def test_academic_edit_cancels_previews_and_protects_active_registration(self):
        self.login()
        sid=student_services.find_student('950001')
        ref,_=student_services.payment_preview(sid,None)
        student_services.confirm_payment(sid,ref)
        draft=enrollment.prepare_required(sid)
        self.assertEqual(self.edit_request('students','950001',{'cgpa':3}).status_code,200)
        with self.assertRaises(ValueError):
            enrollment.confirm_plan(draft['id'],sid)
        plan=enrollment.prepare_required(sid)
        enrollment.confirm_plan(plan['id'],sid)
        for changes in ({'cgpa':1.8},{'study_year':4},{'track':'AI'},{'passed_courses':['GEN211']}):
            reply=self.edit_request('students','950001',changes)
            self.assertEqual(reply.status_code,400,reply.text)
        self.assertEqual(self.edit_request('students','950001',{'name':'اسم صحيح'}).status_code,200)
        self.assertEqual(len(enrollment.timetable(sid)['courses']),7)

    def test_course_validation_cycle_and_registration_snapshots(self):
        self.login()
        old=enrollment.get_course('NUNI301')
        preview=self.edit_request('courses','NUNI301',{'credits':3},'preview')
        self.assertEqual(preview.status_code,200,preview.text)
        self.assertEqual(enrollment.get_course('NUNI301')['credits'],old['credits'])
        for changes in ({'credits':0},{'active':'false'},{'prerequisites':['NUNI301']},{'prerequisites':['UNKNOWN']}):
            self.assertEqual(self.edit_request('courses','NUNI301',changes).status_code,400)
        self.assertEqual(self.edit_request('courses','GEN002',{'prerequisites':['NUNI301']}).status_code,200)
        self.assertEqual(self.edit_request('courses','NUNI301',{'prerequisites':['GEN002']}).status_code,400)
        self.assertEqual(self.edit_request('courses','NUNI301',{'credits':3}).status_code,200)
        sid=student_services.find_student('950001')
        ref,_=student_services.payment_preview(sid,None)
        student_services.confirm_payment(sid,ref)
        enrollment.confirm_plan(enrollment.prepare_required(sid)['id'],sid)
        for changes in ({'credits':4},{'active':False},{'prerequisites':['GEN002']}):
            self.assertEqual(self.edit_request('courses','NUNI301',changes).status_code,400)
        self.assertEqual(self.edit_request('courses','NUNI301',{'name':'مهارات جامعية معدلة'}).status_code,200)
        snapshot=next(c for c in enrollment.timetable(sid)['courses'] if c['code']=='NUNI301')
        self.assertEqual(snapshot['name'],old['name'])

    def test_edit_requires_admin_and_same_origin(self):
        self.client.post('/api/auth/login',json={'student_number':'950001','password':'test-student-password'})
        self.assertEqual(self.client.get('/api/admin/edit/students/950001').status_code,401)
        self.assertEqual(self.client.post('/api/admin/edit/students/950001/save',json={}).status_code,401)
        self.login()
        self.assertEqual(self.client.post('/api/admin/edit/students/950001/save',json={},headers={'Origin':'https://external.example'}).status_code,403)
        self.assertEqual(self.client.get('/api/admin/edit/courses/MAS101').status_code,404)
        self.assertEqual(self.client.get('/api/admin/edit/courses/nuni301').status_code,404)

    def test_new_cohort_and_inactive_course_apply_to_agent_reads(self):
        self.login()
        reply=self.edit_request('students','950001',{'study_year':4,'track':'AI','term':2,'passed_courses':['GEN211']})
        self.assertEqual(reply.status_code,200,reply.text)
        sid=student_services.find_student('950001')
        self.assertEqual(enrollment.active_semester(sid)['track'],'AI')
        self.assertEqual(enrollment.get_profile(sid)['passed_courses'],['GEN211'])
        self.assertEqual(self.edit_request('courses','AI421',{'active':False}).status_code,200)
        self.assertNotIn('AI421',[c['code'] for c in enrollment.list_courses(student_id=sid)])

    def test_password_lifecycle(self):
        reset='/api/admin/students/950001/password-reset'
        self.assertEqual(self.client.post(reset,json={}).status_code,401)
        self.login()
        first=self.client.post(reset,json={}).json()['temporary_password']
        def login(password):
            return self.client.post('/api/auth/login',json={'student_number':'950001','password':password})
        self.assertEqual(login('').status_code,400)
        self.assertEqual(login('test-student-password').status_code,400)
        self.assertTrue(login(first).json()['password_change_required'])
        self.assertIsNone(self.client.get('/api/auth/me').json()['student'])
        self.assertEqual(self.client.get('/api/chats').status_code,403)
        final='Student-private-passphrase'
        for old,new in [('incorrect',final),(first,'short'),(first,first)]:
            self.assertEqual(self.client.post('/api/auth/password',json={'current_password':old,'new_password':new}).status_code,400)
        self.assertEqual(self.client.post('/api/auth/password',json={'current_password':first,'new_password':final}).status_code,200)
        self.assertEqual(self.client.get('/api/chats').status_code,401)
        self.assertEqual(login(first).status_code,400)
        self.assertEqual(login(final).json()['student']['student_number'],'950001')
        self.assertEqual(self.client.post('/api/settings',json={}).status_code,403)
        second=self.client.post(reset,json={}).json()['temporary_password']
        self.assertNotEqual(first,second)
        self.assertEqual(self.client.get('/api/chats').status_code,401)
        self.assertEqual(login(final).status_code,400)
        self.assertNotIn(second,str(history._db().execute('SELECT * FROM student_credentials').fetchall()))

    def test_public_login_and_origin(self):
        with patch.dict('os.environ',{'NIRAVEXEL_PUBLIC_URL':'https://portal.example'}):
            with TestClient(app,base_url='https://portal.example',client=('192.0.2.1',50002)) as client:
                body={'student_number':'950001','password':'test-student-password'}
                self.assertEqual(client.post('/api/auth/login',json=body,headers={'origin':'https://other.example'}).status_code,403)
                response=client.post('/api/auth/login',json=body,headers={'origin':'https://portal.example'})
                self.assertIn('Secure',response.headers['set-cookie'])
                self.assertEqual(client.get('/api/chats').status_code,200)
                self.assertEqual(client.get('/api/admin/overview').status_code,401)
                self.assertEqual(client.get('/api/auth/me',headers={'host':'other.example'}).status_code,400)
