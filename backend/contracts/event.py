"""Audit event records and the sequence/timestamp ordering invariant."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Event:
    """One user or button event with its optional case and proposal context."""

    event_id: str
    ts: str
    source: str  # "chat" | "button"
    focused_entity: Optional[str] = None
    raw_text: Optional[str] = None
    action: Optional[str] = None
    proposal: Optional[str] = None
    plan_revision: Optional[int] = None
    expected_revision: Optional[int] = None
    question_id: Optional[str] = None
    extra: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        d = {"event_id": self.event_id, "ts": self.ts, "source": self.source}
        for k in ("focused_entity", "raw_text", "action", "proposal", "plan_revision",
                  "expected_revision", "question_id"):
            v = getattr(self, k)
            if v is not None:
                d[k] = v
        d.update(self.extra)
        return d


class OrderingViolation(ValueError):
    """Raised when an audit-log append would break seq==append==wall-clock
    ==causal order (finding 10)."""


def check_ordering(prev_ts: Optional[str], prev_seq: Optional[int],
                    new_ts: str, new_seq: int) -> None:
    """Reject non-increasing sequence numbers or a timestamp regression."""
    if prev_seq is not None and new_seq <= prev_seq:
        raise OrderingViolation(f"seq must strictly increase: {new_seq} after {prev_seq}")
    if prev_ts is not None and new_ts < prev_ts:
        raise OrderingViolation(f"append-time ts regression: {new_ts!r} after {prev_ts!r}")
