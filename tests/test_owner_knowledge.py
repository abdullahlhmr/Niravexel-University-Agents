import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import knowledge, rag
from agents.orchestrator import _messages_for


class OwnerKnowledgeTest(unittest.TestCase):
    def test_retired_sources_are_filtered_and_user_vectors_stay_aligned(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            docs = [
                {"source": "المعرفة-الأساسية", "title": "Old", "text": "old university"},
                {"source": "الروابط", "title": "Old links", "text": "old portal"},
                {"source": "my-guide.txt", "title": "User guide", "text": "User supplied content"},
            ]
            (path / "chunks.json").write_text(json.dumps({"docs": docs, "vectors": [[1], [2], [3]]}), encoding="utf-8")
            with patch.object(rag, "INDEX_DIR", path), patch.object(rag, "_state", dict(rag._state)):
                rag._load_index(force=True)
                self.assertEqual(rag._state["docs"], [docs[2]])
                self.assertEqual(rag._state["vectors"], [[3]])
        self.assertEqual(knowledge.ALL_LINKS, [])
        self.assertEqual(knowledge.build_knowledge_chunks(), [])

    def test_old_university_reply_is_excluded_from_model_context(self):
        tail = [{"role": "user", "content": "مصاريفي"},
                {"role": "assistant", "content": "Visit sls.sphinx.edu.eg"},
                {"role": "user", "content": "من أين أحصل على البيانات؟"}]
        messages = _messages_for("affairs", {}, "current request", tail)
        self.assertFalse(any("sls.sphinx.edu.eg" in m["content"] for m in messages))
        self.assertTrue(any(m["content"] == "مصاريفي" for m in messages))
