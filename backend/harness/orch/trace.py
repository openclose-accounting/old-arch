"""Persist typed orchestration summaries without raw source payloads."""

from __future__ import annotations

import datetime as _dt
import logging
import re
from typing import Any

from store.port import Store

logger = logging.getLogger(__name__)
_ID_PREFIXES = {"turn_id": "turn", "thread": "turn", "job_id": "job", "task_id": "task",
                "relationship_id": "relationship", "gap_id": "gap", "question_id": "q",
                "reply_id": "reply"}
_JOB_STATUSES = {"queued", "claimed", "running", "waiting_for_user", "retryable_failure",
                 "terminal_failure", "succeeded", "canceled"}
_CODES = {
    "intent": {"answer", "new_query", "status", "ambiguous", "pleasantry"},
    "verdict": {"goal_met", "goal_met_with_exceptions", "converged", "budget_hit"},
    "outcome": {"replied", "failed", "asked", "awaiting", "event", "stopped"},
    "status": _JOB_STATUSES | {"emitted", "rejected"},
    "task_status": {"queued", "dispatched", "returned", "failed"},
    "job_status": _JOB_STATUSES,
    "reason": {"worker_unavailable"},
}

def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="milliseconds")


def _summary(value: Any) -> dict:
    if not isinstance(value, dict):
        return {}
    summary = {}
    for key, item in value.items():
        if key in _ID_PREFIXES and isinstance(item, str):
            suffix = r"[0-9a-f]{24}" if key == "job_id" else r"[0-9]{1,20}"
            if re.fullmatch(_ID_PREFIXES[key] + "-" + suffix, item):
                summary[key] = item
        if key in _CODES and isinstance(item, str) and item in _CODES[key]:
            summary[key] = item
        if key in {"count", "round"} and type(item) is int and 0 <= item <= 2**31 - 1:
            summary[key] = item
        if key == "should_close" and type(item) is bool:
            summary[key] = item
    return summary


def log_event(store: Store, *, case_id: str, session: str, thread: str,
              phase: str, entity: str, event: str, round: int | None = None,
              input: Any = None, output: Any = None, meta: Any = None) -> None:
    """Append one best-effort trace record without affecting business work."""
    try:
        store.append(
            "orch_trace",
            {"created_at": _now(), "thread": thread, "round": round,
              "phase": phase, "by_entity": entity, "event": event,
              "input": _summary(input), "output": _summary(output), "meta": _summary(meta)},
            case_id=case_id, by_entity=entity, session=session,
        )
    except Exception as exc:  # noqa: BLE001 - observability must not break a run
        logger.warning("orchestration trace write failed (%s)", type(exc).__name__,
                       extra={"case_id": case_id, "session_id": session,
                              "thread_id": thread, "event": event})
