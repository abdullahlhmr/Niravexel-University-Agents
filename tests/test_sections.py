import json
import re
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from app import app
from core import enrollment as e, history, sections, student_services


class SectionTest(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        folder = self.stack.enter_context(tempfile.TemporaryDirectory())
        self.stack.enter_context(patch.object(history, 'DB_PATH', Path(folder) / 'sections.db'))
        self.stack.enter_context(patch.object(history, '_conn', None))
        self.stack.callback(lambda: history._conn.close() if history._conn else None)
        self.client = self.stack.enter_context(TestClient(app))
        self.stack.enter_context(patch('agents.orchestrator.resolve_provider', side_effect=AssertionError('No LLM required')))
        self.cid = self.client.post('/api/chats', json={}).json()['id']
        self.paid(1)

    def paid(self, sid):
        ref, _ = student_services.payment_preview(sid, None)
        with e._init() as db:
            db.execute('UPDATE tuition_payments SET paid=1 WHERE ref=?', (ref,))

    def chat(self, text):
        response = self.client.post('/api/chat/stream', json={'chat_id': self.cid, 'message': text})
        response.raise_for_status()
        events = [json.loads(s[6:]) for s in response.text.splitlines() if s.startswith('data: ')]
        self.assertFalse([v for v in events if v['type'] == 'error'])
        return next(v['content'] for v in events if v['type'] == 'done')

    def register(self):
        plan = e.prepare_required(1)
        self.assertFalse(e.timetable()['courses'])
        e.confirm_plan(plan['id'])
        return e.timetable()['courses']

    def test_section_verification_and_saved_preview_action(self):
        self.register()
        before = e.timetable()
        preview = self.chat('عايز الخميس فاضي')
        ref = re.search(r'أكد المواعيد ([a-f0-9]{10})', preview)[1]
        actions = self.client.get(f'/api/chats/{self.cid}/pending-actions').json()['actions']
        action = next(a for a in actions if a['ref'] == ref)
        self.assertIn('قاعة', action['summary'])
        with e._init() as db:
            db.execute('CREATE TRIGGER block_times BEFORE UPDATE OF course_snapshot ON student_registrations BEGIN SELECT RAISE(IGNORE); END')
        with self.assertRaisesRegex(ValueError, 'التحقق'):
            sections.confirm(self.cid, 1, ref)
        self.assertEqual(e.timetable(), before)
        self.assertEqual(e._init().execute('SELECT status FROM section_requests WHERE ref=?', (ref,)).fetchone()[0], 'pending')

    def test_registration_assigns_non_overlapping_rooms_and_sections(self):
        courses = self.register()
        meetings = []
        for c in courses:
            self.assertIn('section', c)
            self.assertEqual(len(c['section']['meetings']), 2)
            self.assertFalse(sections.clashes(meetings, c['section']['meetings']))
            meetings += c['section']['meetings']
        self.assertIn('قاعة', self.chat('اعرض جدولي'))

    def test_thursday_free_review_cancel_confirm_restart_and_scope(self):
        before = self.register()
        review = self.chat('عايز الخميس فاضي')
        cmd = re.search(r'أكد المواعيد [a-f0-9]{10}', review)[0]
        self.assertEqual(e.timetable()['courses'], before)
        self.assertIn(cmd, self.chat('طلباتي'))
        with self.assertRaises(ValueError):
            sections.confirm('another-chat', 1, cmd.split()[-1])
        with self.assertRaises(ValueError):
            sections.confirm(self.cid, 2, cmd.split()[-1])
        self.chat('إلغاء الطلب ' + cmd.split()[-1])
        self.assertIn('ملغي', self.chat(cmd))
        cmd = re.search(r'أكد المواعيد [a-f0-9]{10}', self.chat('عايز الخميس فاضي'))[0]
        history._conn.close()
        history._conn = None
        self.assertIn('تم تعديل المواعيد', self.chat(cmd))
        self.assertTrue(all(m['day'] != 4 for c in e.timetable()['courses'] for m in c['section']['meetings']))
        self.assertIn('اتنفّذ قبل', self.chat(cmd))
        self.assertEqual({c['code'] for c in before}, {c['code'] for c in e.timetable()['courses']})

    def test_later_and_explicit_section_commands(self):
        before = self.register()
        old = next(c for c in before if c['code'] == 'BAS114')
        self.assertIn('S5', self.chat('اعرض شعب الفيزياء'))
        cmd = re.search(r'أكد المواعيد [a-f0-9]{10}', self.chat('انقل الفيزياء لوقت متأخر'))[0]
        self.chat(cmd)
        new = next(c for c in e.timetable()['courses'] if c['code'] == 'BAS114')
        self.assertGreater(new['section']['meetings'][0]['start'], old['section']['meetings'][0]['start'])
        cmd = re.search(r'أكد المواعيد [a-f0-9]{10}', self.chat('انقل BAS114 لشعبة S1'))[0]
        self.chat(cmd)
        self.assertEqual(e.timetable()['courses'], before)

    def test_missing_course_followup_is_scoped_and_never_confirms(self):
        before = self.register()
        self.assertIn('أنهي مادة', self.chat('انقل المحاضرة لوقت متأخر'))
        self.assertIn('حدد المادة', self.chat('تمام'))
        self.chat('مصاريفي')
        history._conn.close()
        history._conn = None
        cmd = re.search(r'أكد المواعيد [a-f0-9]{10}', self.chat('الاول'))[0]
        self.assertEqual(e.timetable()['courses'], before)
        self.chat('إلغاء المواعيد')
        self.assertIn('ملغي', self.chat(cmd))
        self.assertEqual(e.timetable()['courses'], before)

    def test_last_seat_rechecked_at_registration_confirmation(self):
        self.paid(2)
        first = e.prepare_required(1)
        second = e.prepare_required(2)
        with e._init() as db:
            db.execute("UPDATE course_sections SET capacity=1 WHERE code='BAS114' AND id='S1'")
        # Refresh previews to contain the new capacity; both see the same last seat.
        first = e.prepare_required(1)
        second = e.prepare_required(2)
        e.confirm_plan(first['id'], 1)
        with self.assertRaisesRegex(ValueError, 'ممتلئة'):
            e.confirm_plan(second['id'], 2)
        self.assertFalse(e.timetable(2)['courses'])
        replacement = e.prepare_required(2)
        e.confirm_plan(replacement['id'], 2)
        self.assertNotEqual(next(c for c in e.timetable(2)['courses'] if c['code'] == 'BAS114')['section']['id'], 'S1')

    def test_full_section_and_partial_interval_conflict_do_not_mutate(self):
        before = self.register()
        with e._init() as db:
            db.execute("UPDATE course_sections SET capacity=0 WHERE code='BAS114' AND id='S5'")
        self.assertIn('ممتلئة', self.chat('انقل BAS114 لشعبة S5'))
        other = next(c for c in before if c['code'] == 'BAS112')['section']['meetings'][0]
        overlap = [dict(other, start=other['start'] + 30, end=other['end'] + 30)]
        with e._init() as db:
            db.execute("UPDATE course_sections SET meetings=? WHERE code='BAS114' AND id='S2'", (json.dumps(overlap),))
        self.assertIn('تعارض', self.chat('انقل BAS114 لشعبة S2'))
        self.assertEqual(e.timetable()['courses'], before)

    def test_stale_schedule_or_section_prevents_confirmation(self):
        before = self.register()
        ref, _, after = sections.preview(self.cid, 1, later_code='BAS114')
        selected = next(c for c in after if c['code'] == 'BAS114')['section']['id']
        with e._init() as db:
            db.execute('UPDATE course_sections SET capacity=0 WHERE code=? AND id=?', ('BAS114', selected))
        with self.assertRaises(ValueError):
            sections.confirm(self.cid, 1, ref)
        self.assertEqual(e.timetable()['courses'], before)
        ref, _, _ = sections.preview(self.cid, 1, avoid_day=4)
        with e._init() as db:
            db.execute("UPDATE student_registrations SET withdrawn=1 WHERE student_id=1 AND code='BAS114'")
        with self.assertRaisesRegex(ValueError, 'اتغير'):
            sections.confirm(self.cid, 1, ref)

    def test_legacy_registration_gets_times_only_after_confirmation(self):
        courses = self.register()
        with e._init() as db:
            for c in courses:
                c.pop('section')
                db.execute('UPDATE student_registrations SET course_snapshot=? WHERE student_id=1 AND code=?', (json.dumps(c), c['code']))
        cmd = re.search(r'أكد المواعيد [a-f0-9]{10}', self.chat('جهز مواعيد جدولي'))[0]
        self.assertTrue(all('section' not in c for c in e.timetable()['courses']))
        self.chat(cmd)
        self.assertTrue(all('section' in c for c in e.timetable()['courses']))
