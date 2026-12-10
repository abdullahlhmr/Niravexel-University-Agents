"""Tests for ReAct agent tools, long-term memory, metrics, and Egyptian colloquial Arabic support."""
import json
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from agents import agent_tools, orchestrator, tool_runner
from core import enrollment, history, metrics


class AgentToolsAndMemoryTest(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        folder = stack.enter_context(tempfile.TemporaryDirectory())
        stack.enter_context(patch.object(history, "DB_PATH", Path(folder) / "agent_test.db"))
        stack.enter_context(patch.object(history, "_conn", None))
        stack.callback(lambda: history._conn.close() if history._conn else None)
        self.cid = history.create_chat("ReAct Test")
        enrollment._init()
        self.cfg = {"ollama_url": "http://localhost:11434", "web_search": True, "rag_k": 4}
        self.prov = {"provider": "ollama", "model": "test"}

    def test_long_term_memory_crud(self):
        history.save_memory("student:1", "target_track", "AI")
        history.save_memory("student:1", "preferred_day_off", "Thursday")
        items = history.get_memory("student:1")
        self.assertEqual({m["key"]: m["value"] for m in items}, {"target_track": "AI", "preferred_day_off": "Thursday"})
        self.assertTrue(history.delete_memory("student:1", "preferred_day_off"))
        self.assertEqual([m["key"] for m in history.get_memory("student:1")], ["target_track"])

    def test_react_loop_emits_notices_calculates_gpa_and_saves_memory(self):
        actions = [
            ("", json.dumps({"action": "tool", "tool": "calc_gpa", "args": {
                "rows": [{"course": "AI", "hours": 3, "grade": "A"}, {"course": "Math", "hours": 3, "grade": "B"}],
                "scale": "standard4",
            }})),
            ("", json.dumps({"action": "tool", "tool": "save_memory", "args": {"key": "goal", "value": "AI track"}})),
            ("", json.dumps({"action": "answer"})),
        ]
        with patch("agents.agent_tools.complete", side_effect=actions):
            events = list(agent_tools.run_react(
                message="احسبلي معدلي واحفظ اني عايز اتخصص AI",
                cfg=self.cfg, prov=self.prov, chat_id=self.cid, initial_rag="", lang="ar",
            ))
        notices = [e["text"] for e in events if e["type"] == "notice"]
        result = next(e for e in events if e["type"] == "result")
        self.assertEqual(len(notices), 2)
        self.assertIn("3.5", result["block"])
        self.assertEqual(history.get_memory(f"chat:{self.cid}")[0]["value"], "AI track")

    def test_react_offline_returns_empty_without_llm_call(self):
        block, sources = agent_tools.gather_observations(
            message="اي حاجة", cfg=self.cfg, prov={"provider": "offline"}, chat_id=self.cid, initial_rag=""
        )
        self.assertEqual(block, "")
        self.assertEqual(sources, [])

    def test_colloquial_egyptian_patterns(self):
        self.assertTrue(orchestrator.GREETING_RE.match("ازيك عامل ايه"))
        self.assertTrue(orchestrator.SHORT_SMALLTALK_RE.match("تسلم يا باشا") is None)
        self.assertTrue(orchestrator.SHORT_SMALLTALK_RE.match("تسلم"))
        self.assertTrue(orchestrator.GPA_RE.search("احسبلي التراكمي جبت كام"))
        self.assertTrue(tool_runner.prefers_tools("عايز هسجل المواد اللي تنفع ليا"))

    def test_metrics_records_counters_and_stages(self):
        before = metrics.snapshot()["counters"].get("requests_total", 0)
        metrics.inc("requests_total")
        metrics.record_ms("routing_ms", 12.5)
        snap = metrics.snapshot()
        self.assertEqual(snap["counters"]["requests_total"], before + 1)
        self.assertGreaterEqual(snap["stages"]["routing_ms"]["count"], 1)
