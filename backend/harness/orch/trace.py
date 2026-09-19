"""trace.py — the `orch_trace` write (B5): one row per harness event.

Every OBSERVE/READ/ACTION/GATE/CRITIC/DISPATCH/EMIT step already has its input
and output sitting in a local variable at the call site the moment it happens —
this module's only job is to shape that into one row and append it. No LLM
call, no judgement, nothing derived that was not already computed by the step
itself: a copier, the same role `activity.py::describe()` plays for the
human-readable feed.

`round` is nullable and OMITTED means "no round yet" — pass it explicitly as
`None` for phases that predate round 1 (there currently are none, but the
column stays nullable rather than defaulted to 0 so "no round" is never
confused with "round zero").
"""

from __future__ import annotations

import datetime as _dt
from typing import Any


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="milliseconds")


def log_event(store, *, case_id: str, session: str, thread: str,
              phase: str, entity: str, event: str, round: int | None = None,
              input: Any = None, output: Any = None, meta: dict | None = None) -> None:
    """Append one `orch_trace` row. Failures here must never break the harness
    step being traced — the same rule `llm_client.AUDIT_SINK` follows — so a
    broken store write is swallowed after one message, not raised.
    """
    row = {
        "thread": thread,
        "round": round,
        "phase": phase,
        "by_entity": entity,
        "event": event,
        "input": input,
        "output": output,
        "meta": meta or {},
        "created_at": _now(),
    }
    try:
        store.append("orch_trace", row, case_id=case_id, by_entity=entity, session=session)
    except Exception as e:  # noqa: BLE001
        print(f"[trace] orch_trace write failed for {phase}/{event}: "
              f"{type(e).__name__}: {e}", flush=True)
