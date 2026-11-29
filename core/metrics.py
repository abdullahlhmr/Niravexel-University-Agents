"""خفيف لتتبع أداء المراحل والأخطاء (Observability) دون أي تبعيات خارجية."""
from __future__ import annotations

import threading

_lock = threading.Lock()
_counters: dict[str, int] = {
    "requests_total": 0,
    "llm_errors": 0,
    "react_tool_calls": 0,
    "web_searches": 0,
}
_timings: dict[str, dict[str, float]] = {}


def inc(name: str, delta: int = 1) -> None:
    with _lock:
        _counters[name] = _counters.get(name, 0) + delta


def record_ms(stage: str, elapsed_ms: float) -> None:
    with _lock:
        entry = _timings.setdefault(stage, {"count": 0, "total_ms": 0.0, "last_ms": 0.0, "max_ms": 0.0})
        entry["count"] += 1
        entry["total_ms"] += elapsed_ms
        entry["last_ms"] = round(elapsed_ms, 1)
        if elapsed_ms > entry["max_ms"]:
            entry["max_ms"] = round(elapsed_ms, 1)


def snapshot() -> dict:
    with _lock:
        stages = {}
        for k, v in _timings.items():
            cnt = v["count"] or 1
            stages[k] = {
                "count": int(v["count"]),
                "avg_ms": round(v["total_ms"] / cnt, 1),
                "last_ms": v["last_ms"],
                "max_ms": v["max_ms"],
            }
        return {"counters": dict(_counters), "stages": stages}
