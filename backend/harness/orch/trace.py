"""Small, durable orchestration trace writer.

Trace is operational audit data, not a second workflow state machine. Payloads
are deliberately summarized and bounded so prompts, source values, and secrets
do not become an accidental observability sink.
"""

from __future__ import annotations

import datetime as _dt
import logging
from typing import Any

from store.port import Store

logger = logging.getLogger(__name__)
_MAX_TEXT = 1200


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="milliseconds")


def _summary(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return value[:_MAX_TEXT]
    if isinstance(value, dict):
        # Keep identifiers and counts useful for debugging; do not persist raw
        # model prompts or full transaction payloads in the trace stream.
        safe_keys = {"name", "event", "phase", "count", "status", "turn_id",
                     "thread", "round", "job_id", "task_id", "relationship_id",
                     "gap_id", "question_id", "intent", "verdict", "reply_id",
                     "task_status", "job_status", "outcome", "should_close",
                     "result", "error", "reason"}
        return {str(k): _summary(v) for k, v in value.items() if str(k) in safe_keys}
    if isinstance(value, (list, tuple)):
        return [_summary(v) for v in value[:20]]
    return str(value)[:_MAX_TEXT]


def log_event(store: Store, *, case_id: str, session: str, thread: str,
              phase: str, entity: str, event: str, round: int | None = None,
              input: Any = None, output: Any = None, meta: Any = None) -> None:
    """Append one best-effort trace record without affecting business work."""
    try:
        trace_input = _summary(input)
        trace_output = _summary(output)
        trace_meta = _summary(meta)
        store.append(
            "orch_trace",
            {"created_at": _now(), "thread": thread, "round": round,
             "phase": phase, "by_entity": entity, "event": event,
             "input": {} if trace_input is None else trace_input,
             "output": {} if trace_output is None else trace_output,
             "meta": {} if trace_meta is None else trace_meta},
            case_id=case_id, by_entity=entity, session=session,
        )
    except Exception:  # noqa: BLE001 - observability must not break a run
        logger.warning("orchestration trace write failed", exc_info=True,
                       extra={"case_id": case_id, "session_id": session,
                              "thread_id": thread, "event": event})
