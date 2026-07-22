"""Session shape — `snapshot/session.json` (view) + `log/session_history.jsonl`
(accrual), p3-recon-spec.md §4.4. Field list is illustrative, not a closed
schema (sim finding 9) — `findings_summary`/`wake_count`/`dispatch_count` are
DERIVED, and per finding 11 the orchestrator must recompute-and-compare them
on every atomic write rather than trust a copy drifting out of `log/`+`work/`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class PendingQuestion:
    question_id: str
    text: str
    status: str = "open"  # "open" | "answered" | "answered_partial" | "stale"
    origin: Optional[str] = None
    answer_findings_seq: Optional[int] = None
    note: Optional[str] = None

    def as_dict(self) -> dict:
        d = {"question_id": self.question_id, "text": self.text, "status": self.status}
        for k in ("origin", "answer_findings_seq", "note"):
            v = getattr(self, k)
            if v is not None:
                d[k] = v
        return d


@dataclass
class PlanStatus:
    family: str
    status: str
    proposal: Optional[str] = None
    confirmed_at: Optional[str] = None
    exception: Optional[dict] = None
    note: Optional[str] = None
    hint_id: Optional[str] = None

    def as_dict(self) -> dict:
        d = {"family": self.family, "status": self.status}
        for k in ("proposal", "confirmed_at", "exception", "note", "hint_id"):
            v = getattr(self, k)
            if v is not None:
                d[k] = v
        return d


@dataclass
class SessionSnapshot:
    """`phase` is retired (planned redesign, 2026-07-22) — there is no
    remaining whole-session state to name once the plan is one persistent
    object whose entries move independently through `PLAN_STATUSES`. Use
    `aggregate_status()` below for the read-time open/caught-up badge;
    nothing routes on it."""
    case_id: str
    revision: int
    started_at: str
    closed_at: Optional[str] = None
    applied_event_ids: list[str] = field(default_factory=list)
    plan_status: dict[str, PlanStatus] = field(default_factory=dict)
    pool: list[str] = field(default_factory=list)
    confirmed: list[str] = field(default_factory=list)
    rejected: list[str] = field(default_factory=list)
    pending_questions: list[PendingQuestion] = field(default_factory=list)
    budgets: dict = field(default_factory=dict)

    def as_dict(self, *, derived: Optional[dict] = None) -> dict:
        """`derived` (findings_summary/wake_count/dispatch_count) is passed
        in by the caller (session_store), never stored as authoritative
        state on this object — it must be recomputed from log/+work/ every
        write, per finding 11."""
        d = {
            "case_id": self.case_id, "revision": self.revision,
            "started_at": self.started_at, "closed_at": self.closed_at,
            "applied_event_ids": self.applied_event_ids,
            "plan_status": {k: v.as_dict() for k, v in self.plan_status.items()},
            "pool": self.pool, "confirmed": self.confirmed, "rejected": self.rejected,
            "pending_questions": [q.as_dict() for q in self.pending_questions],
            "budgets": self.budgets,
        }
        if derived:
            d.update(derived)
        return d


_OPEN_PLAN_STATUSES = ("proposed", "confirmed", "tied_with_open_exception", "open_exception")


def aggregate_status(*, plan_status: dict, pending_questions: list[dict]) -> str:
    """Read-time aggregate (planned redesign, 2026-07-22) replacing `phase`.
    Never persisted, never routed on — UI badge / narration only. `open` if
    any plan entry is still in flight or any question is open; `caught_up`
    otherwise (this is a snapshot, always re-evaluated — not a session
    terminus a new ask can't get past)."""
    for entry in plan_status.values():
        status = entry.get("status") if isinstance(entry, dict) else getattr(entry, "status", None)
        if status in _OPEN_PLAN_STATUSES:
            return "open"
    for q in pending_questions:
        status = q.get("status") if isinstance(q, dict) else getattr(q, "status", None)
        if status == "open":
            return "open"
    return "caught_up"
