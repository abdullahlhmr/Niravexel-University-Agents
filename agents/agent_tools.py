"""ReAct Agent Loop — حلقة تفكير وأدوات موحدة (Think -> Act -> Observe) مع دعم العامية المصرية.

تُستخدم فقط في مسار الـ LLM عندما يحتاج الوكيل لاستدعاء أدوات مساعدة
(إعادة صياغة البحث، بحث ويب، حساب GPA، قراءة بيانات الطالب، حفظ تفضيلات)
قبل صياغة الإجابة النهائية، ولا تغيّر أي بيانات مالية أو تسجيلية.
"""
from __future__ import annotations

import json
import re

from core import enrollment, gpatool, history, knowledge, rag, student_auth, student_services, websearch
from core.config import get_model_key
from core.llm import LLMError, complete

MAX_REACT_STEPS = 3

REACT_SYSTEM = """You are an autonomous academic AI Agent planner. The user may write in Egyptian Colloquial Arabic (العامية المصرية), Standard Arabic, or English.
Understand colloquial intent accurately and decide if you need tools before answering.
Return ONLY ONE JSON object (no prose):
- {"action": "tool", "tool": "<name>", "args": {...}}
- {"action": "answer"}  (when you already have enough context to answer, or no tool is needed)

Available tools:
1. search_knowledge {"query": "..."}: Search university regulations, degree plans, and uploaded files. Tip: convert Egyptian colloquial to formal Arabic/English keywords for better retrieval!
2. search_web {"query": "..."}: Search the internet for fresh/external facts (only if needed and allowed).
3. calc_gpa {"rows": [{"course": "...", "hours": 3, "grade": "A"}], "scale": "egypt5"|"standard4", "previous_gpa": null, "previous_hours": null}: Deterministic GPA calculator.
4. get_student_info {"kind": "profile"|"balance"|"schedule"|"courses"}: Read-only info for the signed-in student.
5. get_links {"topic": "..."}: Find official university/platform/group links.
6. save_memory {"key": "...", "value": "..."}: Remember an important user preference or goal (e.g. target_track, preferred_language, study_goal).

Rules:
- Never repeat the exact same tool call.
- Never fabricate student data or university links; use tools when needed.
- If the initial RAG context already answers the question clearly, return {"action": "answer"} immediately.
- Stop after gathering enough facts (max 3 steps)."""


def _parse_json_obj(raw: str) -> dict | None:
    text = (raw or "").strip()
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text).strip()
    if not text.startswith("{"):
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            return None
        text = m.group(0)
    try:
        obj = json.loads(text)
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def _run_tool(name: str, args: dict, sid: int, mem_scope: str, cfg: dict, lang: str,
              extra_sources: list[dict]) -> str:
    if not isinstance(args, dict):
        return "Invalid tool arguments."

    if name == "search_knowledge":
        q = str(args.get("query") or "").strip()
        if not q:
            return "Empty query."
        ctx, srcs = rag.build_context(q, k=min(4, int(cfg.get("rag_k", 6))))
        for s in srcs:
            if s not in extra_sources:
                extra_sources.append(s)
        return ctx or "No matching chunks found in knowledge base."

    if name == "search_web":
        if not cfg.get("web_search", True):
            return "Web search is disabled in settings."
        q = str(args.get("query") or "").strip()
        if not q:
            return "Empty query."
        results = websearch.web_search_all(q, lang=lang, n=4)
        if not results:
            return "No web results found."
        lines = []
        for i, w in enumerate(results, 1):
            lines.append(f"[W{i}] {w['title']} — {w['url']}\n{w.get('snippet', '')[:250]}")
            extra_sources.append({"title": w["title"], "source": "ويب", "url": w["url"], "kind": "web"})
        return "\n".join(lines)

    if name == "calc_gpa":
        rows = args.get("rows")
        if not isinstance(rows, list) or not rows:
            return "Provide rows=[{course, hours, grade}]."
        scale = args.get("scale") if args.get("scale") in ("egypt5", "standard4") else "egypt5"
        try:
            res = gpatool.calc(
                rows,
                scale=scale,
                previous_gpa=args.get("previous_gpa"),
                previous_hours=args.get("previous_hours"),
                lang=lang,
            )
            return gpatool.to_markdown(res, lang=lang)
        except Exception as exc:
            return f"GPA calc error: {exc}"

    if name == "get_student_info":
        kind = str(args.get("kind") or "").strip()
        if kind == "profile":
            return json.dumps(student_auth.profile(sid), ensure_ascii=False)
        if kind == "balance":
            return json.dumps(student_services.balance(sid), ensure_ascii=False)
        if kind == "schedule":
            return json.dumps(enrollment.timetable(sid), ensure_ascii=False)
        if kind == "courses":
            from .tool_runner import catalog
            return json.dumps(catalog(sid), ensure_ascii=False)
        return "Unknown kind; use profile, balance, schedule, or courses."

    if name == "get_links":
        topic = str(args.get("topic") or "").lower().strip()
        hits = [
            l for l in knowledge.ALL_LINKS
            if not topic or topic in (l.get("name", "") + " " + l.get("name_en", "") + " " + l.get("category", "")).lower()
        ]
        return json.dumps(hits[:10], ensure_ascii=False) if hits else "No matching links."

    if name == "save_memory":
        k = str(args.get("key") or "").strip()
        v = str(args.get("value") or "").strip()
        if k and v:
            history.save_memory(mem_scope, k, v)
            return f"Saved memory: {k}={v}"
        return "Both key and value are required."

    return f"Unknown tool: {name}"


_TOOL_NOTICES = {
    "ar": {
        "search_knowledge": "🔍 ببحث في اللائحة والملفات المفهرسة…",
        "search_web": "🌐 ببحث في الإنترنت عن أحدث المعلومات…",
        "calc_gpa": "🧮 بحسب المعدل التراكمي بدقة…",
        "get_student_info": "🪪 براجع بيانات حسابك في النظام…",
        "get_links": "🔗 بجيب الروابط الجامعية الرسمية…",
        "save_memory": "🧠 بحفظ التفضيل في الذاكرة…",
    },
    "en": {
        "search_knowledge": "🔍 Searching regulations and indexed files…",
        "search_web": "🌐 Searching the web for recent info…",
        "calc_gpa": "🧮 Calculating GPA deterministically…",
        "get_student_info": "🪪 Checking your student record…",
        "get_links": "🔗 Fetching official university links…",
        "save_memory": "🧠 Saving preference to memory…",
    },
}


def run_react(
    *,
    message: str,
    cfg: dict,
    prov: dict,
    chat_id: str,
    initial_rag: str,
    lang: str = "ar",
):
    """مولّد يدير حلقة ReAct ويُخرج إشعارات حية ثم النتيجة النهائية."""
    if prov.get("provider") == "offline":
        yield {"type": "result", "block": "", "sources": []}
        return

    sid = student_services.chat_student(chat_id)
    mem_scope = f"student:{sid}" if student_auth.current_student.get() is not None else f"chat:{chat_id}"
    model = (cfg.get("router_models") or {}).get(prov["provider"]) or prov.get("model") or ""
    if not model:
        yield {"type": "result", "block": "", "sources": []}
        return

    observations: list[str] = []
    extra_sources: list[dict] = []
    seen_calls: set[str] = set()
    notices = _TOOL_NOTICES.get("en" if lang == "en" else "ar")

    for _ in range(MAX_REACT_STEPS):
        payload = {
            "user_message": message[:1500],
            "initial_rag_preview": (initial_rag or "")[:1200],
            "observations_so_far": observations[-3:],
        }
        messages = [
            {"role": "system", "content": REACT_SYSTEM},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ]
        try:
            _, raw = complete(
                prov["provider"],
                model,
                messages,
                api_key=get_model_key(prov["provider"], model, cfg),
                ollama_url=cfg.get("ollama_url", ""),
                temperature=0.0,
                json_mode=True,
            )
        except LLMError:
            break

        decision = _parse_json_obj(raw)
        if not decision or decision.get("action") != "tool":
            break

        tname = str(decision.get("tool") or "").strip()
        targs = decision.get("args") or {}
        sig = json.dumps({"t": tname, "a": targs}, sort_keys=True, ensure_ascii=False)
        if sig in seen_calls:
            break
        seen_calls.add(sig)

        if tname in notices:
            yield {"type": "notice", "text": notices[tname]}
        from core import metrics
        metrics.inc("react_tool_calls")
        obs = _run_tool(tname, targs, sid, mem_scope, cfg, lang, extra_sources)
        observations.append(f"[{tname}] {obs[:2500]}")

    block = ("=== نتائج أدوات الوكيل (ReAct Observations) ===\n" + "\n\n".join(observations)) if observations else ""
    yield {"type": "result", "block": block, "sources": extra_sources}


def gather_observations(
    *,
    message: str,
    cfg: dict,
    prov: dict,
    chat_id: str,
    initial_rag: str,
    lang: str = "ar",
) -> tuple[str, list[dict]]:
    """يدير حلقة ReAct قصيرة لجمع نتائج الأدوات قبل البث النهائي للوكيل."""
    block, sources = "", []
    for ev in run_react(message=message, cfg=cfg, prov=prov, chat_id=chat_id, initial_rag=initial_rag, lang=lang):
        if ev.get("type") == "result":
            block, sources = ev.get("block", ""), ev.get("sources", [])
    return block, sources
