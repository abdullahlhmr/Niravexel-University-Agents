import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from contextlib import ExitStack
from fastapi.testclient import TestClient
from app import app
from core import student_auth, student_services, bootstrap, config, history, enrollment


class BundledStartupTest(unittest.TestCase):
    def test_fresh_install_login_and_repeat_preserves_data(self):
        with ExitStack() as stack:
            folder = Path(stack.enter_context(tempfile.TemporaryDirectory()))
            stack.enter_context(patch.object(history, 'DB_PATH', folder / 'test.db'))
            stack.enter_context(patch.object(history, '_conn', None))
            stack.enter_context(patch.object(config, 'CONFIG_PATH', folder / 'config.json'))
            stack.enter_context(patch.object(config, 'DATA_DIR', folder / 'data'))
            stack.callback(lambda: history._conn.close() if history._conn else None)
            self.assertEqual(bootstrap.initialize(), 1990)
            db = enrollment._init()
            self.assertEqual(db.execute('SELECT COUNT(*) FROM imported_students').fetchone()[0], 1990)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM student_sessions').fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM tuition_payments').fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM messages').fetchone()[0], 0)
            self.assertEqual(len(list(config.DATA_DIR.rglob('*.txt'))), 35)
            records = json.loads((config.ROOT / 'bundled/students.json').read_text(encoding='utf-8'))
            with TestClient(app) as client:
                for year in (1, 2, 3, 4):
                    record = next(p for p in records if p['study_year'] == year)
                    student_auth.set_password(student_services.find_student(record['student_number']),'test-student-password',temporary=False)
                    response = client.post('/api/auth/login', json={'student_number': record['student_number'],'password':'test-student-password'})
                    self.assertEqual(response.status_code, 200)
                    p = response.json()['student']
                    for key in ('name', 'student_number', 'cgpa', 'study_year', 'track', 'term'):
                        self.assertEqual(p[key], record[key])
                    client.post('/api/auth/logout')
            with db:
                db.execute('UPDATE students SET cgpa=1.23 WHERE student_number=?', (record['student_number'],))
            self.assertEqual(bootstrap.initialize(), 0)
            self.assertEqual(db.execute('SELECT cgpa FROM students WHERE student_number=?', (record['student_number'],)).fetchone()[0], 1.23)
