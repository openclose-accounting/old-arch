"""Typed orchestration state, persisted snapshots, and concise plan rendering.

Code applies model-proposed patches; the model receives a rendered plan, not
the persisted state object. The stored plan field is ``orch_plan``.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
from dataclasses import asdict, dataclass, field

GAP_STATUSES = ("queued", "assigned", "resolved", "blocked_on_user", "abandoned")
TASK_STATUSES = ("queued", "dispatched", "returned", "failed")
OBJECTIVE_STATUSES = ("open", "met", "blocked")

MAX_ROUNDS = 8


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="milliseconds")


@dataclass
class Objective:
    """User goal whose status is derived from its serving gaps."""

    id: str
    text: str
    # status is COMPUTED — see OrchState.objective_status. It is written into
    # the serialised form for readers, and ignored on load.
    status: str = "open"


@dataclass
class Gap:
    """Work item with dependencies, status, and resolution evidence."""

    id: str
    objective_id: str | None = None
    description: str = ""
    depends_on: list[str] = field(default_factory=list)
    resolution_plan: str = ""
    status: str = "queued"
    resolved_by: list[dict] = field(default_factory=list)   # References
    blocked_on: dict | None = None                           # {ref_type,ref_id}

    def __post_init__(self):
        if self.status not in GAP_STATUSES:
            raise ValueError(f"{self.id}: bad gap status {self.status!r}")


@dataclass
class Task:
    """Reconciliation dispatch assigned to one gap and tracked through its gate."""

    id: str
    gap_id: str
    round: int
    entity: str = "agent-recon-001"
    relationship_ids: list[dict] = field(default_factory=list)   # Reconciliation relationships assigned to this task.
    dispatch: str = ""
    status: str = "queued"
    gate_errors: list[str] = field(default_factory=list)
    # NO result_ref: recon_agent_submitTo_orch is keyed BY task_id, so the
    # result is found from the task's own id and `status` says whether it has
    # landed. The old field was also ambiguous.

    def __post_init__(self):
        if self.status not in TASK_STATUSES:
            raise ValueError(f"{self.id}: bad task status {self.status!r}")


@dataclass
class OrchState:
    """Mutable in-memory view of one persisted orchestration run."""

    case_id: str
    session: str
    answers_turn: str                 # Thread id used to resume a blocked run.
    user_intent: str = ""
    objectives: list[Objective] = field(default_factory=list)
    orch_plan: list[Gap] = field(default_factory=list)
    tasks: list[Task] = field(default_factory=list)
    orch_working_notes: list[dict] = field(default_factory=list)
    convergence: dict = field(default_factory=lambda: {
        "rounds_without_new_records": 0,
        # Track each source separately. findings_log is a
        # VIEW rebuilt each round, so a seq assigned at build time is not
        # durable across rebuilds.
        "last_seen": {},
    })
    budget: dict = field(default_factory=lambda: {
        "rounds_used": 0, "max_rounds": MAX_ROUNDS, "dispatches_used": 0,
    })
    fetched: list[dict] = field(default_factory=list)
    synthesis: dict = field(default_factory=dict)
    resumed_by: list[dict] = field(default_factory=list)
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)
    # Last verdict saved for this run.
    last_verdict: dict | None = None

    # ------------------------------------------------------------- lookups --

    def gap(self, gap_id: str) -> Gap:
        """Return a planned gap or raise KeyError when it is absent."""
        for g in self.orch_plan:
            if g.id == gap_id:
                return g
        raise KeyError(f"no gap {gap_id!r}")

    def task(self, task_id: str) -> Task:
        """Return a task or raise KeyError when it is absent."""
        for t in self.tasks:
            if t.id == task_id:
                return t
        raise KeyError(f"no task {task_id!r}")

    def next_gap_id(self) -> str:
        """Return the next sequential gap identifier for this state."""
        return f"gap-{len(self.orch_plan) + 1:02d}"

    def next_task_id(self) -> str:
        """Return the next sequential task identifier for this state."""
        return f"task-{len(self.tasks) + 1:03d}"

    # ---------------------------------------------------------- computation --

    def objective_status(self, objective_id: str) -> str:
        """COMPUTED, never model-set. An objective is `met` when every gap
        serving it is `resolved`. If a tool let the model write this, the gate
        would be grading its own exam.
        """
        gaps = [g for g in self.orch_plan
                if g.objective_id == objective_id and g.status != "abandoned"]
        if not gaps:
            return "open"
        if all(g.status == "resolved" for g in gaps):
            return "met"
        if any(g.status == "blocked_on_user" for g in gaps):
            return "blocked"
        return "open"

    def state_hash(self) -> str:
        """Gap ids + statuses + the set of dispatched task ids. NOTHING ELSE.

        Timestamps and counters change every round and would hide a stalled run.
        If two rounds have the same hash, the run made no progress.
        """
        payload = {
            "gaps": sorted((g.id, g.status) for g in self.orch_plan),
            "dispatched": sorted(t.id for t in self.tasks if t.status != "queued"),
        }
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()

    # ------------------------------------------------------------ rendering --

    def render_plan(self) -> str:
        """Return the short plan included in each round.

        Full resolution details and working-note text are fetched when needed.
        Keep this under about 40 lines for a 12-gap case; longer detail belongs
        in the read tools.
        """
        lines = [f"goal: {self.user_intent}"]
        for o in self.objectives:
            lines.append(f"  {o.id} · {self.objective_status(o.id)} · {o.text}")
        if self.orch_plan:
            lines.append("plan:")
        for g in self.orch_plan:
            bits = [f"  {g.id}", g.status]
            if g.description:
                bits.append(g.description)
            if g.status == "resolved" and g.resolved_by:
                bits.append(f"({len(g.resolved_by)} evidence)")
            if g.blocked_on:
                bits.append(f"-> {g.blocked_on['ref_id']}")
            lines.append(" · ".join(bits))
        open_tasks = [t for t in self.tasks if t.status in ("queued", "dispatched")]
        if open_tasks:
            lines.append("in flight:")
            for t in open_tasks:
                lines.append(f"  {t.id} · {t.status} · {t.gap_id}")
        lines.append(
            f"round {self.budget['rounds_used']}/{self.budget['max_rounds']}"
        )
        return "\n".join(lines)

    # ------------------------------------------------------- serialisation --

    def as_dict(self) -> dict:
        # `session_id` / `thread`, not `session` / `answers_turn`. Same two
        # values, but these are the SCOPING columns and the schema names them
        # so; under the old names the document was fine on disk and rejected
        # outright by Postgres. `from_dict` still reads the old names so state
        # already written to a sandbox keeps loading.
        d = {
            "case_id": self.case_id,
            "session_id": self.session,
            "thread": self.answers_turn,
            "resumed_by": self.resumed_by,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "goal": {
                "user_intent": self.user_intent,
                "objectives": [
                    {**asdict(o), "status": self.objective_status(o.id)}
                    for o in self.objectives
                ],
            },
            "orch_plan": [asdict(g) for g in self.orch_plan],
            "tasks": [asdict(t) for t in self.tasks],
            "orch_working_notes": self.orch_working_notes,
            "convergence": self.convergence,
            "budget": self.budget,
            "fetched": self.fetched,
            "synthesis": self.synthesis,
        }
        # `last_verdict` is deliberately NOT persisted. It is `{round, verdict}`
        # of the newest `orch_state_accrued` row — A2 already holds both, and
        # `orch_state` has no column for it because A1 is a fold of A2, not a
        # place to keep a second copy of its last entry. Nothing reads it back;
        # it stays an in-memory convenience for the driver.
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "OrchState":
        """Load a stored snapshot and recompute derived objective status later."""
        goal = d.get("goal", {})
        s = cls(
            case_id=d["case_id"],
            # The old names are still accepted so state written before the
            # rename keeps loading off disk. New writes only use the new ones.
            session=d.get("session_id") or d["session"],
            answers_turn=d.get("thread") or d["answers_turn"],
            user_intent=goal.get("user_intent", ""),
            # status is dropped on load and recomputed — it is not the model's
            # to persist, and a stale one must never be believed.
            objectives=[Objective(o["id"], o["text"]) for o in goal.get("objectives", [])],
            orch_plan=[Gap(**g) for g in d.get("orch_plan", [])],
            tasks=[Task(**t) for t in d.get("tasks", [])],
            orch_working_notes=d.get("orch_working_notes", []),
            convergence=d.get("convergence", {"rounds_without_new_records": 0, "last_seen": {}}),
            budget=d.get("budget", {"rounds_used": 0, "max_rounds": MAX_ROUNDS,
                                    "dispatches_used": 0}),
            fetched=d.get("fetched", []),
            synthesis=d.get("synthesis", {}),
            resumed_by=d.get("resumed_by", []),
            created_at=d.get("created_at", _now()),
            updated_at=d.get("updated_at", _now()),
        )
        s.last_verdict = d.get("last_verdict")
        return s


# ------------------------------------------------------------------- store --

def load(store, case_id: str, session: str, thread: str) -> OrchState:
    """Use the originating turn id to find and resume a blocked run."""
    d = store.read("orch_state", case_id=case_id, session=session, thread=thread)
    return OrchState.from_dict(d)


def exists(store, case_id: str, session: str, thread: str) -> bool:
    return store.exists("orch_state", case_id=case_id, session=session, thread=thread)


def save(store, state: OrchState) -> None:
    state.updated_at = _now()
    store.write("orch_state", state.as_dict(), case_id=state.case_id,
                by_entity="orchestrator", session=state.session, thread=state.answers_turn)


def append_round(store, state: OrchState, *, round_no: int, verdict: str,
                 manifest: dict, tasks_dispatched: list[str],
                 notes_added: int) -> None:
    """A2 — one entry per round, of every run. Written by code, never hand-edited."""
    store.append("orch_state_accrued", {
        "round": round_no,
        "session_id": state.session,
        # `thread`, not `answers_turn`: they are the same value, but this is a
        # scoping COLUMN and the schema names it `thread`. Under the old name
        # the row was fine on disk and rejected by Postgres — caught by
        # test_parity.py.
        "thread": state.answers_turn,
        "verdict": verdict,
        "manifest": manifest,
        # STATUS ONLY — the snapshot is for the stall detector, not a copy of
        # the plan.
        "gaps_snapshot": [{"id": g.id, "status": g.status} for g in state.orch_plan],
        "tasks_dispatched": tasks_dispatched,
        "notes_added": notes_added,
        "state_hash": state.state_hash(),
    }, case_id=state.case_id, by_entity="system",
        session=state.session, thread=state.answers_turn)


def is_stalled(store, state: OrchState) -> bool:
    """THIS round versus the last durably-logged round: an identical
    state_hash means the round that just ran did not move the plan.

    Compares the LIVE state (this round's own `amend_gaps`/`update_gap` calls
    already applied) against the most recently accrued row — not two past
    rows against each other. Comparing `rows[-1]` to `rows[-2]` compares two
    rounds that both predate the current one, so the verdict it produces is
    always one round stale: a run whose first two rounds set no gaps (hash
    identical on both, trivially — there is no plan yet) reads as "stalled"
    and that flag then gets applied to round 3, the round that actually
    plans the first gaps.

    `not state.orch_plan` is excluded outright for the same reason `gate()`
    refuses a verdict when `not state.objectives`: an empty plan compared
    against another empty plan is not evidence of stalling, it is evidence
    that planning has not started yet.
    """
    if not state.orch_plan:
        return False
    rows = store.read("orch_state_accrued", case_id=state.case_id,
                      session=state.session, thread=state.answers_turn)
    if not rows:
        return False
    return state.state_hash() == rows[-1]["state_hash"]


def rounds_completed(store, case_id: str, session: str, thread: str) -> int:
    """How many rounds are durably logged for this thread — the source of truth
    for resuming, `orch_state.budget['rounds_used']` is not.

    `append_round` (the log write) and `save` (the state snapshot, which is
    where `budget['rounds_used']` lives) are two separate writes, not one
    transaction. A crash between them leaves a round logged here with the
    snapshot still reporting the round before it; resuming from the snapshot
    then re-runs and re-appends a round number that already exists, which is a
    primary-key violation on `orch_state_accrued`, not a retry. This reads the
    log directly so resuming is correct regardless of where a prior attempt
    was interrupted.
    """
    rows = store.read("orch_state_accrued", case_id=case_id, session=session, thread=thread)
    return max((r["round"] for r in rows), default=0)
