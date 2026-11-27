import json
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from core import history, enrollment, student_services
from agents import tool_runner


class ToolRunnerTest(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        folder = stack.enter_context(tempfile.TemporaryDirectory())
        stack.enter_context(patch.object(history, 'DB_PATH', Path(folder) / 'tools.db'))
        stack.enter_context(patch.object(history, '_conn', None))
        stack.callback(lambda: history._conn.close() if history._conn else None)
        self.cid = history.create_chat('Test')
        enrollment._init()
        self.mid = history.add_message(self.cid, 'user', 'عايز أسجل المواد المناسبة ليا')
        self.cfg = {'ollama_url': 'http://localhost:11434'}
        self.prov = {'provider': 'ollama', 'model': 'test'}

    def paid(self):
        ref, _ = student_services.payment_preview(1, None)
        with enrollment._init() as db:
            db.execute('UPDATE tuition_payments SET paid=1 WHERE ref=?', (ref,))

    def run_actions(self, actions, message='عايز أسجل المواد المناسبة ليا', mid=None):
        outputs = [('', json.dumps(a)) for a in actions]
        with patch('agents.tool_runner.complete', side_effect=outputs) as model:
            answer = tool_runner.run(self.cid, message, [], self.cfg, self.prov, user_mid=mid)
        return answer, model

    def test_model_reads_state_and_creates_preview_then_user_confirms(self):
        self.paid()
        actions = [{'tool': n, 'arguments': {}} for n in ('profile', 'balance', 'courses', 'schedule', 'prepare_registration')]
        answer, model = self.run_actions(actions, mid=self.mid)
        self.assertIn('أكد التسجيل', answer[1])
        self.assertEqual(len(enrollment.timetable(1)['courses']), 0)
        plan_id, = enrollment._init().execute('SELECT id FROM enrollment_plans').fetchone()
        self.assertEqual(model.call_count, 5)
        with patch('agents.tool_runner.complete', side_effect=AssertionError('Cached retry must not call model')):
            self.assertEqual(tool_runner.run(self.cid, 'عايز أسجل المواد المناسبة ليا', [], self.cfg, self.prov, user_mid=self.mid), answer)
        enrollment.confirm_plan(plan_id, 1)
        self.assertGreater(len(enrollment.timetable(1)['courses']), 0)
        enrollment.confirm_plan(plan_id, 1)
        self.assertEqual(enrollment._init().execute('SELECT COUNT(*) FROM enrollment_plans').fetchone()[0], 1)

    def test_unpaid_registration_cannot_be_prepared_or_committed(self):
        actions = [{'tool': n} for n in ('profile', 'balance', 'courses', 'schedule', 'prepare_registration', 'finish')]
        answer, _ = self.run_actions(actions)
        self.assertIn('قبل التسجيل', answer[1])
        self.assertEqual(enrollment._init().execute('SELECT COUNT(*) FROM enrollment_plans').fetchone()[0], 0)
        self.assertEqual(enrollment.timetable(1)['courses'], [])

    def test_forged_student_and_confirmation_tools_are_rejected(self):
        answer, _ = self.run_actions([{'tool': 'profile', 'arguments': {'student_id': 2}},
                                     {'tool': 'confirm_payment', 'arguments': {'ref': '123'}}, {'tool': 'finish'}])
        self.assertNotIn('سلمى', answer[1])
        self.assertIn('غير مسموح', answer[1])
        self.assertEqual(student_services.balance(1)['due'], 600000)

    def test_payment_review_does_not_pay_and_requires_balance(self):
        answer, _ = self.run_actions([{'tool': 'balance'}, {'tool': 'prepare_payment'}])
        self.assertIn('أكد الدفع', answer[1])
        self.assertEqual(student_services.balance(1)['due'], 600000)
        self.assertEqual(enrollment.timetable(1)['courses'], [])

    def test_read_prerequisites_malformed_output_and_loop_limit(self):
        with self.assertRaisesRegex(ValueError, 'أولًا'):
            tool_runner.execute('prepare_registration', {}, 1, self.cid, set())
        with patch('agents.tool_runner.complete', return_value=('', 'not json')) as model:
            answer = tool_runner.run(self.cid, 'سجل المناسب', [], self.cfg, self.prov)
        self.assertEqual(model.call_count, tool_runner.MAX_STEPS)
        self.assertEqual(enrollment.timetable(1)['courses'], [])
        self.assertNotIn('تم التسجيل', answer[1])

    def test_knowledge_questions_fall_through(self):
        answer, _ = self.run_actions([{'tool': 'unhandled'}], message='اشرح اللائحة')
        self.assertIsNone(answer)

    def test_request_status_tool_reports_actual_pending_payment(self):
        ref, _ = student_services.payment_preview(1, None)
        answer, _ = self.run_actions([{'tool': 'requests'}, {'tool': 'finish'}], message='فين الطلب اللي كنت بعمله؟')
        self.assertIn(ref, answer[1])
        self.assertIn('مستني تأكيد', answer[1])
        self.assertEqual(student_services.balance(1)['due'], 600000)
