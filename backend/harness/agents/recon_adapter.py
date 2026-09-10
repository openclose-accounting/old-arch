"""recon_adapter.py — boundary 2/2'.

An **adapter, not a rewrite**. The existing recon loop keeps working; what
changes is what crosses the boundary upward.

The raw-file ban is enforced *by construction* — `agent_recon.py` never
imports `cellstore` and never receives a `CellStore` instance. **This module
must not become the place where raw access leaks up**: it takes recon ids,
hands them to the runtime below, and returns References and a verdict. It
never returns cell data.
"""

from __future__ import annotations

import re
import sys
from inspect import signature as _signature
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))
# This module's own directory, so `agent_recon` imports by name whichever way
# the process reached us — `orch/run.py` adds it, a test adds it, and a plain
# `import recon_adapter` from `backend/` does not.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from pipeline.db_runner import fetch_workbook  # noqa: E402
from store.port import NotFound  # noqa: E402
from store.recon_report import build_recon_report  # noqa: E402

_MAX_PROFILE_RUNS = 2   # its own pool — NOT drawn from _MAX_TOOL_CALLS
_MAX_MEASURE_RUNS = 1   # likewise; assignment is case-wide and idempotent

# The `wake` step's two caps. G2 ran a dedicated LLM call
# (`agent_recon.wake(batch, findings_tail, active_hypotheses)`) immediately
# before each wave, which saw everything found so far and authored per-tie
# guidance from it. That call is gone, and nothing replaced it: guidance is
# whatever the orch model happened to type into `assign_task(dispatch=...)`,
# with nothing forcing it to have read the findings log first.
#
# `_wake_context` is the other half of the choice the notes leave open —
# assemble the same inputs MECHANICALLY at launch time instead of restoring a
# model call to author prose about them. Code cannot forget to read, and a
# packet is a record, so what the sub-agent saw stays auditable.
#
# Capped because a packet is a prompt: a case with fifty recons must not turn
# every dispatch into a directory listing. Sibling recons first, then whatever
# still carries a residual — the two things a diagnosis actually nets against.
_WAKE_RECONS = 12
_WAKE_NOTES = 12

# `"hyp-swap-001 (3/3): the two halves of the card family net to zero…"` — the
# line `_dispatch_lag` and the swap-netting promotion both write. Parsing it
# back is how a promoted hypothesis becomes an active one again; see
# `_promoted_hypotheses`.
_HYPOTHESIS_LINE = re.compile(
    r"^\s*(?P<id>[A-Za-z][\w.-]*)\s*\((?P<support>[^)]*)\)\s*:\s*(?P<statement>.*)$",
    re.DOTALL)

# Verdicts that mean the sub-agent produced a real measurement. The
# agent-recon-gate asks "did every requested recon return a valid Outcome?" —
# NOT "do the numbers match". GENUINE_VARIANCE is a perfectly good completion.
_VALID_VERDICTS = frozenset({
    "MATCHED", "MATCHED_WITH_EXPLANATIONS", "LABEL_MISMATCH_RESOLVED",
    "STRUCTURAL_MISPARSE_RESOLVED", "GENUINE_VARIANCE", "TAXONOMY_GAP", "PARKED",
})


@dataclass
class Submission:
    """`recon_agent_submitTo_orch` — References and a verdict. **No prose**
    (R-22), no expanded payloads: the orch is a PULL consumer and fetches what
    it wants through its own read tools."""
    task_id: str
    produced: list[dict] = field(default_factory=list)     # References
    verdict: str = "returned"                              # returned | failed
    gate_errors: list[str] = field(default_factory=list)
    profiled: list[str] = field(default_factory=list)
    # The agent-recon-gate's own record (`R-56`: a gate result lives on the
    # record of the thing it judged). Set by `run_task` from
    # `agent_recon_gate`; when it is None `as_row` falls back to summarising
    # `verdict` + `gate_errors`, which is what a Submission built by hand in a
    # test still carries.
    gate: dict | None = None

    def as_dict(self) -> dict:
        """The full submission, `profiled` included — for callers in this process."""
        return {**self.as_row(), "profiled": self.profiled}

    def as_row(self) -> dict:
        """Just the columns `recon_agent_submitto_orch` has.

        `profiled` is omitted, and not by oversight: the table is
        (task_id, gate, produced) and has no column for it, so including it made the
        submission write raise StoreError — which meant a recon could run, match, and
        store its RESULT, and still fail at the step that tells the orchestrator it
        finished. The list stays on the dataclass because `run_task` returns it to the
        caller in-process; it simply has nowhere to persist.
        """
        # `recon_agent_submitto_orch_j_gate` is `{passed: bool, checks: [...]}`, not the
        # `{verdict, errors}` this dataclass carries internally. Mapped rather than
        # widening the domain, because the mapping is lossless: `verdict` is only ever
        # "returned" or "failed", which is exactly what `passed` encodes, and the errors
        # become the failing check's `errors`. The in-process API keeps its own names —
        # `_run_dispatched_tasks` reads `sub.verdict` — so only the stored shape changes.
        if self.gate is not None:
            gate = _stored_gate(self.gate)
        else:
            passed = self.verdict == "returned"
            check = {"check": "subA gate", "result": "pass" if passed else "fail"}
            if self.gate_errors:
                check["errors"] = list(self.gate_errors)
            gate = {"passed": passed, "checks": [check]}
        return {
            "task_id": self.task_id,
            "produced": self.produced,
            "gate": gate,
        }


def _stored_gate(gate: dict) -> dict:
    """The in-process gate result -> the shape the column actually holds.

    `agent_recon_gate` returns `errors` beside `passed`/`checks`/`blocked_on`,
    because in-process callers read it — `run_task` copies it onto
    `sub.gate_errors` and the orch re-plans from it. The COLUMN is
    `{passed, checks, blocked_on?}` with `additionalProperties: false`, so
    passing the result through verbatim is a CheckViolation on every submission
    carrying a gate. It went unnoticed because no agent-recon task had ever
    reached a Postgres submission write: `recon_data` was empty on every
    Postgres case until the planner could create one.

    Errors are FOLDED rather than dropped. A top-level error that no check
    already carries becomes its own failing check, so the stored record still
    says what went wrong — the projection is lossless, which is the condition
    `as_row` already sets for mapping instead of widening the domain.
    """
    checks = [dict(c) for c in gate.get("checks") or []]
    accounted = {e for c in checks for e in (c.get("errors") or [])}
    unaccounted = [e for e in gate.get("errors") or [] if e not in accounted]
    if unaccounted:
        checks.append({"check": "the task returned what it was asked for",
                       "result": "fail", "errors": unaccounted})
    stored = {"passed": bool(gate.get("passed")), "checks": checks}
    if gate.get("blocked_on"):
        stored["blocked_on"] = gate["blocked_on"]
    return stored


class ProfileBudget:
    """`ensure_file_profiled`'s own pool. p1 is one LLM call per sheet, so
    sharing `_MAX_TOOL_CALLS` would make the recon budget depend on whether a
    file happened to be stale — which is not the recon's fault and not its
    business."""

    def __init__(self, limit: int = _MAX_PROFILE_RUNS):
        self.limit = limit
        self.used = 0

    def spend(self) -> bool:
        if self.used >= self.limit:
            return False
        self.used += 1
        return True


class MeasureBudget:
    """`ensure_measures_assigned`'s own pool, for `ProfileBudget`'s reason.

    One run per task. Assignment is idempotent and case-wide, so a second run
    in the same task cannot discover anything the first did not — a retry would
    only ever be the model reacting to a failure it cannot fix from here.
    """

    def __init__(self, limit: int = _MAX_MEASURE_RUNS):
        self.limit = limit
        self.used = 0

    def spend(self) -> bool:
        if self.used >= self.limit:
            return False
        self.used += 1
        return True


def ensure_file_profiled(store, case_id: str, file_id: str, *, budget: ProfileBudget,
                         profiler=None) -> dict:
    """One idempotent tool, not two (R-59).

    Freshness is a **deterministic hash comparison**, so code decides and the
    model only asks. Returns a **status, never cell data**, which is what keeps
    it inside the quarantine. Writes land under `by_entity: profiler`.

    The bytes come from `case_workbooks`, not from `tests/fixtures/input/`. The
    hash being compared is the hash of what the SYSTEM holds — comparing against
    a file in the checkout answered a different question, and answered it wrong
    the moment the two diverged.

    The profiler is handed those bytes rather than a path, for the same reason.
    """
    import hashlib

    profile = store.read("file_profiles", case_id=case_id, id=file_id)

    try:
        _, blob = fetch_workbook(store, case_id=case_id, file_id=file_id)
    except Exception:
        # A profile with no workbook behind it. Reported, not raised — an
        # unuploaded file is a state the orch should hear about and route
        # around, not a crash in the middle of a recon.
        return {"file_id": file_id, "status": "source_missing", "fresh": False}

    current = hashlib.sha256(blob).hexdigest()

    if current == profile.get("content_hash"):
        return {"file_id": file_id, "status": "already_fresh", "fresh": True}

    if not budget.spend():
        # Exhaustion reports upward; it does not abort.
        return {"file_id": file_id, "status": "profiling_budget_spent", "fresh": False}

    if profiler is None:
        return {"file_id": file_id, "status": "stale_no_profiler", "fresh": False}

    updated = profiler(file_id, blob)
    updated["content_hash"] = current
    store.write("file_profiles", {**profile, **updated},
                case_id=case_id, by_entity="profiler", id=file_id)
    return {"file_id": file_id, "status": "reprofiled", "fresh": True}


def measures_assigned(store, case_id: str) -> tuple[int, int]:
    """`(labelled, total)` transactions on this case."""
    try:
        records = store.read("case_all_transactions", case_id=case_id).get("records") or []
    except NotFound:
        return 0, 0
    return sum(1 for r in records if r.get("measure")), len(records)


def ensure_measures_assigned(store, case_id: str, *, budget: MeasureBudget,
                             assigner=None) -> dict:
    """Idempotent, like `ensure_file_profiled` (R-59) — and for the same reason.

    A planner has nothing to plan over until `measure` is populated:
    `build_measure_inventory` skips every record without one, so an unlabelled
    case yields an EMPTY inventory rather than an error, which is the worst of
    both worlds. This is the step that fills it.

    Returns a **status, never data**. The inventory itself reaches the model
    through OBSERVE, assembled by code — a tool that returned it here would put
    the same thing in front of the model twice and let the second copy go stale.

    Its own budget, not `_MAX_TOOL_CALLS`: assignment is one model call per
    batch of label patterns, so charging it to the recon budget would make the
    work a task can do depend on whether somebody had already labelled the
    case. Same argument as `ProfileBudget`, same shape.
    """
    labelled, total = measures_assigned(store, case_id)
    if total == 0:
        return {"status": "no_transactions", "assigned": False,
                "note": "p2a2 has not run on this case, so there are no transactions to "
                        "label and nothing to plan over"}
    if labelled:
        return {"status": "already_assigned", "assigned": True,
                "labelled": labelled, "transactions": total}
    if not budget.spend():
        return {"status": "measure_budget_spent", "assigned": False,
                "labelled": labelled, "transactions": total}

    if assigner is None:
        from pipeline.db_runner import run_measures_for_case  # noqa: PLC0415

        assigner = run_measures_for_case
    report = assigner(store, case_id=case_id)
    labelled, total = measures_assigned(store, case_id)
    return {"status": "assigned", "assigned": bool(labelled),
            "labelled": labelled, "transactions": total,
            "patterns": report.get("patterns"), "flagged": report.get("flagged")}


def _files_in(definition: dict) -> list[str]:
    out = []
    for side in ("side_a", "side_b"):
        s = definition.get(side) or {}
        if s.get("file"):
            out.append(s["file"])
    return sorted(set(out))



# --- shaping a model's note into the columns ---------------------------------------
#
# `suba_tie_ai`'s tool schema asks the model for a FLAT note: `content` and
# `pointed_id` as plain strings, `note_type` as hypothesis|general_note. The table
# wants none of those shapes — `note_content` is a structured array, `pointed_id` is a
# `j_reference_list`, and `working_note_type` is an enum that has no `general_note`.
# Every promoted note was therefore a domain violation, which took down the run that
# produced it. These three translate; they do not invent.

_REF_TYPES = frozenset({
    "recon", "recon-plan", "transaction", "transaction-group", "working-note",
    "append-note", "defect", "file", "column", "cell", "objective", "gap", "task",
    "question", "turn", "reply", "software-improvement", "case",
})

_REF_PREFIXES = {
    "recon": "recon", "txn": "transaction", "file": "file", "q": "question",
    "def": "defect", "wn": "working-note", "turn": "turn", "reply": "reply",
    "gap": "gap", "task": "task", "col": "column", "cell": "cell", "case": "case",
}


def _note_type(value):
    """`working_note_type` is ('hypothesis','user_question') — `general_note`, which the
    model's own schema offers, is not a member. Anything unrecognised becomes
    `hypothesis`: it is the neutral member, and the note's substance is in its content
    rather than in this label."""
    return value if value in ("hypothesis", "user_question") else "hypothesis"


def _pointed_id(value):
    """A bare ref_id string -> `j_reference_list`, with the type read off the prefix.

    `ref_type` is a closed enum, so a guess that misses is rejected outright. When the
    prefix is not one we know, the reference is DROPPED rather than forced into a
    plausible-looking type — a note that points nowhere is honest; one that points at
    the wrong kind of thing is a false citation. The column is nullable, which is what
    makes dropping available.
    """
    if not value:
        return None
    # A list is normalised ELEMENT-WISE, not passed through: the model returns a list of
    # plain id strings as readily as a single one, and handing those to
    # `j_reference_list` unchanged is a CheckViolation. Items that are already
    # well-formed references are kept as they are.
    items = value if isinstance(value, list) else [value]
    out = []
    for item in items:
        if isinstance(item, dict):
            if item.get("ref_type") in _REF_TYPES and item.get("ref_id"):
                out.append({"ref_type": item["ref_type"], "ref_id": str(item["ref_id"])})
            continue
        if not isinstance(item, str) or not item:
            continue
        # Split on the FIRST delimiter only — a cell reference like `recon-001!B12`
        # still names recon-001, and the prefix is what classifies it.
        ref_type = _REF_PREFIXES.get(item.split("-")[0].split("!")[0].lower())
        if ref_type:
            out.append({"ref_type": ref_type, "ref_id": item})
    return out or None


def _note_content(note):
    """The flat note -> `case_state_working_notes_j_content`.

    An array of at least one item, and every variant requires `residual_gap` — which
    the model returns as a SIBLING of content, not inside it. `findings` is empty
    because the model was not asked for any: an empty list says "none recorded", which
    is true, where inventing entries would not be.
    """
    content = note.get("content")
    residual = note.get("residual_gap")
    if isinstance(content, list):
        return [
            {**item, "residual_gap": item.get("residual_gap", residual)}
            if isinstance(item, dict) else
            {"hypothesis": str(item), "findings": [], "residual_gap": residual}
            for item in content
        ] or [{"hypothesis": "", "findings": [], "residual_gap": residual}]
    return [{"hypothesis": content if isinstance(content, str) else str(content),
             "findings": [], "residual_gap": residual}]


def promote_notes(store, case_id: str, recon_working_notes: list[dict], *,
                  session: str) -> list[str]:
    """Mandatory promotion at SUBMIT (R-46).

    Promotion is a **filter**, not a copy: case knowledge promotes to
    `case_state_working_notes`, run narrative is discarded. A note about *what
    is true of the books* promotes; a note about *what this run did* does not.
    """
    promoted = []
    existing = len(store.list_ids("case_state_working_notes", case_id=case_id))
    for note in recon_working_notes:
        if note.get("scope") != "case":
            continue  # run narrative — belongs to a run that is over
        existing += 1
        wid = f"wn-{existing:03d}"
        store.append("case_state_working_notes", {
            "id": wid,
            "note_type": _note_type(note.get("note_type")),
            "session_id": session,
            "pointed_id": _pointed_id(note.get("pointed_id")),
            "note_content": _note_content(note),
        }, case_id=case_id, by_entity="agent-recon", id=wid)
        promoted.append(wid)
    return promoted


# ============================================================ the coverage plan
#
# `recon_plan` is Bucket 3, writable by `orchestrator` and `agent-recon`
# (`layout.py:120`), read by the orch through `get_recon_plan` — and until now
# written by NOBODY, so that tool returned an empty table on every case. It is
# this layer's plan artifact: `reAct.md` §11.1 names `recon_plan.phase` as the
# agent-recon-gate's one write, and §8 makes "which recons to test, and in what
# order" this layer's decision. Drafting it is deterministic (one entry per
# recon that exists); deciding what to do with an entry is not.


def draft_plan_entries(store, case_id: str) -> list[str]:
    """One `proposed` plan entry per recon with none — code, no model.

    The G1 equivalent (`draft_coverage_plan`) had a post-check: every money
    column claimed by at least one entry. This has the same shape and a
    narrower claim, because `recon_data` is what exists to be planned over: no
    recon may be left out of the plan, so nothing can be worked on without
    being visible in the plan the orch reads.
    """
    planned = set()
    existing_ids = store.list_ids("recon_plan", case_id=case_id)
    for pid in existing_ids:
        entry = store.read("recon_plan", case_id=case_id, id=pid)
        if entry.get("recon_id"):
            planned.add(entry["recon_id"])

    written = []
    # The next id comes from the ids that EXIST, not from how many recons are
    # planned. A case projected from a legacy tree carries `plan-08` — a
    # planned line item with no recon behind it — so counting recon-bearing
    # entries lands the next write straight on top of an id already in use.
    seq = max((_plan_seq(pid) for pid in existing_ids), default=0)
    for recon_id in store.list_ids("recon_data_definition", case_id=case_id):
        if recon_id in planned:
            continue
        seq += 1
        defn = store.read("recon_data_definition", case_id=case_id, id=recon_id)
        pid = f"plan-{seq:02d}"
        store.write("recon_plan", {
            "id": pid,
            "recon_id": recon_id,
            # `about` is `not null` and a recon's own `about` may be null
            # (`recon-x01` on disk is exactly that) — the id is a true label
            # where a guess would not be.
            "about": defn.get("about") or recon_id,
            "phase": "proposed",
            "rationale": "seeded from the case's recon specs; not yet decided this session",
        }, case_id=case_id, by_entity="agent-recon", id=pid)
        written.append(pid)
    return written


def _plan_seq(plan_id: str) -> int:
    """`plan-07` -> 7. An id that is not in that shape contributes nothing to
    the high-water mark rather than raising: it cannot collide with one that
    is, and refusing to plan a case over an id we do not recognise would be
    the wrong trade."""
    try:
        return int(str(plan_id).split("-")[-1])
    except (ValueError, IndexError):
        return 0


def _plan_entry_for(store, case_id: str, recon_id: str) -> dict | None:
    for pid in store.list_ids("recon_plan", case_id=case_id):
        entry = store.read("recon_plan", case_id=case_id, id=pid)
        if entry.get("recon_id") == recon_id:
            return entry
    return None


# Phases that REPORT AN OUTCOME rather than a decision. The model may not set
# these — the same principle that keeps `declare_goal_achieved` out of the
# orch's catalogue: a layer does not get to grade its own work. Code derives
# them from the verdicts at the gate.
def _derive_sides(spec: dict, mnemonics: dict) -> tuple[dict | None, dict | None]:
    """`side_a`/`side_b` for a compiled spec, whatever kind it is.

    The same four helpers `run_p3_for_case` uses, tried in the same order, so a
    planner-authored row and a pack-seeded row are the same shape in the
    database. Nothing about a recon should record which of the two made it.
    """
    from store.project import (  # noqa: PLC0415
        _lag_sides, _per_tender_sides, _sides, _target_sides, _xtie_sides,
    )

    if spec.get("kind") == "cross_recon":
        return _xtie_sides(spec)
    for derive_fn in (_sides, _target_sides, _lag_sides, _per_tender_sides):
        side_a, side_b = derive_fn(spec, mnemonics)
        if side_a is not None:
            return side_a, side_b
    return None, None


def _next_recon_id(store, case_id: str, *, cross: bool = False) -> str:
    """The next free `recon-NNN` / `recon-xNN` on this case.

    Derived from the ids that EXIST rather than from a count, for the reason
    `draft_plan_entries` spells out: a case projected from a legacy tree can
    carry gaps, and counting rows lands the next write on top of a live id.
    """
    existing = set(store.list_ids("recon_data_definition", case_id=case_id))
    prefix, width = ("recon-x", 2) if cross else ("recon-", 3)
    seq = 0
    for rid in existing:
        tail = rid[len(prefix):] if rid.startswith(prefix) else ""
        if tail.isdigit() and (cross or not rid.startswith("recon-x")):
            seq = max(seq, int(tail))
    while True:
        seq += 1
        candidate = f"{prefix}{seq:0{width}d}"
        if candidate not in existing:
            return candidate


_VERDICT_PHASES = frozenset({"tied", "tied_with_open_exception", "open_exception"})
_DECIDABLE_PHASES = frozenset({"proposed", "confirmed", "waived", "missing_document"})

# verdict -> the phase it puts its plan entry in. `TAXONOMY_GAP` and `PARKED`
# both mean "measured, and the answer needs a person", which is an open
# exception rather than a tie; `tied_with_open_exception` is deliberately not
# used, because its `exception` payload wants a `question_id` that only the
# orch's `ask_user` can mint.
_PHASE_FOR_VERDICT = {
    "MATCHED": "tied",
    "MATCHED_WITH_EXPLANATIONS": "tied",
    "LABEL_MISMATCH_RESOLVED": "tied",
    "STRUCTURAL_MISPARSE_RESOLVED": "tied",
    "GENUINE_VARIANCE": "open_exception",
    "TAXONOMY_GAP": "open_exception",
    "PARKED": "open_exception",
}


def advance_plan_phases(store, case_id: str, outcomes: dict) -> dict:
    """The agent-recon-gate's write (`reAct.md` §11.1's Writes column).

    Only from a verdict, and only by code. A recon whose dispatch failed
    (`BUDGET_EXHAUSTED` twice, `INVALID_OUTCOME`) keeps whatever phase it had:
    nothing was measured, so nothing about the plan changed, and moving it
    would report progress that did not happen.
    """
    moved = {}
    for recon_id, outcome in outcomes.items():
        phase = _PHASE_FOR_VERDICT.get(outcome.get("verdict"))
        if phase is None:
            continue
        entry = _plan_entry_for(store, case_id, recon_id)
        if entry is None or entry.get("phase") == phase:
            continue
        store.write("recon_plan", {**entry, "phase": phase},
                    case_id=case_id, by_entity="agent-recon", id=entry["id"])
        moved[recon_id] = phase
    return moved


# ================================================================== the gate

def agent_recon_gate(requested: list[str], outcomes: dict, *, dispatch_errors=(),
                     run_errors=(), awaiting_plan: str | None = None,
                     produced: list[dict] | None = None) -> dict:
    """The **agent-recon-gate** (`reAct.md` §11.1, §13) — code, never a model.

    Mechanically: did every recon this task requested return a valid
    `Outcome`? NOT "do the numbers match" — that is the `suba-recon-gate` one
    level down, and a `GENUINE_VARIANCE` is a perfectly good task completion.
    This gate only asks whether the work was **done**.

    It COMPOSES the gate below it rather than repeating it: a recon whose
    numbers failed re-execution comes back as `INVALID_OUTCOME` from
    `run_subA`, and each check here records the subA gate's own exit beside
    the verdict, so one read of the submission says what happened and why
    (`R-56`: a gate result lives on the record of the thing it judged).

    `awaiting_plan` is the one state that is neither pass nor fail. agent-recon
    proposes its plan and stops; until the user answers, nothing was dispatched
    — and calling that a failure would send the orch off to re-plan work that is
    simply waiting on a human. The gate reports `blocked`, names the question,
    and passes: the task did the only thing it was permitted to do.

    The orch-gate is the next composition up — same programmatic chain, wider
    question (`gate.py`: every gap resolved-with-evidence or blocked, and no
    resolved gap standing on a task that failed here).
    """
    checks: list[dict] = []
    errors: list[str] = []
    dispatch_errors = list(dispatch_errors)

    if not requested:
        # A PLANNING task: the orch had no recon to point at, so "did every
        # requested recon return a verdict" is vacuously true and therefore
        # worthless. What it was actually for is deciding what this case needs,
        # so it is judged on what it produced — the same move the gate already
        # makes for `awaiting_plan`, which judges the state rather than the ask.
        created = [r for r in (produced or []) if r.get("ref_type") == "recon"]
        if not created:
            return {"passed": False,
                    "errors": ["this task was dispatched with no recons and created none, "
                               "so the gap it served is no closer to being answerable"],
                    "checks": [{"check": "the task decided what this case needs",
                                "result": "fail"}]}
        made = ", ".join(r["ref_id"] for r in created)
        if awaiting_plan:
            return {"passed": True,
                    "blocked_on": {"ref_type": "question", "ref_id": awaiting_plan},
                    "errors": [],
                    "checks": [{"check": "the task decided what this case needs",
                                "result": "pass", "note": f"created {made}"},
                               {"check": "the plan is with the user", "result": "blocked",
                                "note": f"proposed as {awaiting_plan}; nothing dispatches "
                                        f"until it is answered"}]}
        return {"passed": False,
                "errors": [f"created {made} but never put them to the user, so none of "
                           f"them can dispatch"],
                "checks": [{"check": "the task decided what this case needs",
                            "result": "pass", "note": f"created {made}"},
                           {"check": "the plan was put to the user", "result": "fail"}]}

    if awaiting_plan and not outcomes:
        return {"passed": True, "blocked_on": {"ref_type": "question", "ref_id": awaiting_plan},
                "errors": [],
                "checks": [{"check": "the plan is with the user", "result": "blocked",
                            "note": f"proposed as {awaiting_plan}; nothing dispatches "
                                    f"until it is answered"}]}

    for recon_id in requested:
        outcome = outcomes.get(recon_id)
        check = {"check": f"{recon_id} returned a valid Outcome"}
        # A reason recorded while dispatching — "budget exhausted twice", the
        # worker's own gate errors — is more specific than anything this gate
        # can say from the verdict alone, so it is reported instead of a
        # generic restatement and it leads the list the orch re-plans from.
        specific = [e for e in dispatch_errors if e.startswith(f"{recon_id}:")]
        if outcome is None:
            check["result"] = "fail"
            check["errors"] = specific or [
                f"{recon_id}: requested by this task and never dispatched"]
            errors.extend(check["errors"])
        elif outcome.get("verdict") not in _VALID_VERDICTS:
            check["result"] = "fail"
            check["errors"] = specific or [
                f"{recon_id}: {e}" for e in
                (outcome.get("gate_errors")
                 or [f"verdict {outcome.get('verdict')!r} is not a valid Outcome"])]
            errors.extend(check["errors"])
        else:
            check["result"] = "pass"
            check["note"] = (f"{outcome['verdict']} · subA gate: "
                             f"{(outcome.get('gate') or {}).get('exit', 'not_gated')}")
        checks.append(check)

    # A recon fired as a PREREQUISITE — a cross-recon's members, say — is not
    # in `requested` and so gets no check of its own, but a failure on it is
    # still why the task did not do what it was asked to. Reported rather than
    # dropped on the floor.
    unclaimed = [e for e in dispatch_errors if e not in errors]
    if unclaimed:
        checks.append({"check": "dispatches outside the requested set", "result": "fail",
                       "errors": unclaimed})
        errors.extend(unclaimed)

    for err in run_errors:
        checks.append({"check": "agent-recon reached a decision", "result": "fail",
                       "errors": [str(err)]})
        errors.append(str(err))

    return {"passed": not errors, "checks": checks, "errors": errors}


# ======================================================= OBSERVE + the tools

def _observe(store, case_id: str, task, requested: list[str]) -> dict:
    """Phase 1 — code assembles the dispatch (`reAct.md` §9.1). No LLM call.

    `R-43`: the task carries recon IDS, and this is where they are resolved —
    once, here, so a re-dispatched task reads whatever the row says now rather
    than a copy the orch made a round ago. What goes in is what §9.1 lists:
    the task, each recon's definition, its plan phase, and its progress so
    far. What does NOT go in is a cell, at this layer or any other above subA.
    """
    directory = _case_directory(store, case_id, requested)

    recons = []
    for recon_id in requested:
        try:
            defn = store.read("recon_data_definition", case_id=case_id, id=recon_id)
        except NotFound:
            recons.append({"recon_id": recon_id, "error": "no such recon on this case"})
            continue
        results = store.read("recon_data_results", case_id=case_id, id=recon_id)
        latest = results[-1] if results else None
        entry = _plan_entry_for(store, case_id, recon_id)
        recons.append({
            "recon_id": recon_id,
            "about": defn.get("about"),
            "recon_type": defn.get("recon_type"),
            "side_a": defn.get("side_a"),
            "side_b": defn.get("side_b"),
            "plan_phase": (entry or {}).get("phase"),
            "attempts": len(results),
            "latest_verdict": (latest or {}).get("verdict"),
            "residuals": (latest or {}).get("residuals") or [],
        })
    dispatch = {
        "task_id": task.id,
        "gap_id": task.gap_id,
        "orch_guidance": task.dispatch,
        "requested_recons": requested,
        "recons": recons,
        # What the whole case already knows, folded in rather than left to be
        # fetched: see `_case_directory`.
        "case_state": {"recons_on_case": len(directory), "directory": directory},
    }
    # The PLANNING view, and only when planning is actually on the table: a
    # task that named recons is here to run them, and an inventory it did not
    # ask for would be a second case description competing with the directory.
    if not requested or not directory:
        dispatch["planning"] = _planning_view(store, case_id)
    return dispatch


# The inventory is a SHAPE, not data, but a case with many measures across many
# files still has to fit in a prompt. Same reasoning as `_OBSERVE_DIRECTORY`:
# degrade into "there is more than this" rather than into an unreadable wall.
_OBSERVE_INVENTORY = 80


def _planning_view(store, case_id: str) -> dict:
    """What a planner needs to see, assembled by code (`R-44`: free, unmissable).

    The measure inventory is the whole symbolic view of the case — which
    canonical measures each file reports, at what grain, over what periods.
    No values, no cells: this is the layer at which recons are decidable, and
    it is the reason `measure` had to be assigned before a planner was
    possible at all (`notes/glue-recon/notes.md` §6).

    `roles` and `sheets` come with it because a recon names a role, and a
    measure that appears on several sheets of one file has to be disambiguated
    by name — the model cannot do either from measures alone.
    """
    from pipeline.measures import case_measure_inventory  # noqa: PLC0415

    labelled, total = measures_assigned(store, case_id)
    inventory = case_measure_inventory(store, case_id) if labelled else []

    sheets = {}
    for file_id in store.list_ids("file_profiles", case_id=case_id):
        profile = store.read("file_profiles", case_id=case_id, id=file_id)
        sheets[profile.get("filename") or file_id] = profile.get("sheets") or []

    view = {
        "measures_assigned": labelled,
        "transactions": total,
        "roles": _case_roles(store, case_id),
        "sheets_by_file": sheets,
        "measure_inventory": inventory[:_OBSERVE_INVENTORY],
    }
    if len(inventory) > _OBSERVE_INVENTORY:
        view["measure_inventory_truncated"] = len(inventory) - _OBSERVE_INVENTORY
    if not labelled and total:
        view["note"] = ("no transaction on this case carries a measure yet, so there is "
                        "nothing to plan over — call `ensure_measures_assigned` first")
    return view


def _case_roles(store, case_id: str) -> dict:
    """`{role: filename}` for the documents this case actually has."""
    from pipeline.db_runner import list_workbooks  # noqa: PLC0415
    from recon_runtime import match_file_roles  # noqa: PLC0415

    names = {fid: fetch_workbook(store, case_id=case_id, file_id=fid)[0]
             for fid in list_workbooks(store, case_id=case_id)}
    return {role: names[fid] for role, fid in match_file_roles(names).items()}


# How many directory rows OBSERVE carries. A case has a handful of recons; the
# cap exists so that a case which one day has hundreds degrades into "read the
# rest with query_recons" instead of into an unreadable prompt.
_OBSERVE_DIRECTORY = 40


def _case_directory(store, case_id: str, requested: list[str]) -> list[dict]:
    """Every recon on the case, with what has already been measured on it.

    Folded into OBSERVE rather than left to `query_recons` for two reasons.
    It is FREE — assembled by code, so it costs none of the 15 reads `R-44`
    allows, and a decider should not have to spend its orienting budget
    learning what the last session already did. And it is UNMISSABLE — the
    alternative is trusting the model to have called the read tool first,
    which is precisely the failure the wake step's absence caused one layer
    down (§7 item 8).

    It carries the SIGNED residuals, not just the days: whether a sibling's
    residual nets against this one's is the difference between a family-level
    explanation and two unexplained variances, and that is arithmetic on the
    amounts.

    `plan_phase` is what makes "already done" legible — a recon sitting at
    `tied` has a verdict this session should not spend a dispatch reproducing
    unless something has changed that would change the reading.
    """
    phases = {}
    for pid in store.list_ids("recon_plan", case_id=case_id):
        entry = store.read("recon_plan", case_id=case_id, id=pid)
        if entry.get("recon_id"):
            phases[entry["recon_id"]] = entry.get("phase")

    rows = []
    for row in build_recon_report(store, case_id)[:_OBSERVE_DIRECTORY]:
        rows.append({
            "recon_id": row["id"],
            "about": row.get("about"),
            "recon_type": row.get("recon_type"),
            "plan_phase": phases.get(row["id"]),
            "attempts": row.get("attempts", 0),
            "latest_verdict": row.get("latest_verdict"),
            "residuals": row.get("residuals") or [],
            "in_this_task": row["id"] in requested,
        })
    return rows


def _q_ordinal(qid: str) -> tuple[int, str]:
    """Sort key putting `q-09` before `q-10`.

    `propose_recon_plan` mints ids by count, so the LATEST plan_approval is the
    live round and the earlier ones are settled history. A lexical sort is
    right for the first ninety-nine and wrong after, which is not a
    distinction worth leaving to a listing order.
    """
    tail = qid.rsplit("-", 1)[-1]
    return (int(tail) if tail.isdigit() else 1 << 30, qid)


def _plan_steps(plan: dict | None) -> list:
    return [s.get("recon_id") for s in (plan or {}).get("steps") or []]


def _same_plan(approved: dict | None, proposed: dict) -> bool:
    """Do these two plans dispatch the same recons, in the same order?

    Identity is the ordered `recon_id` sequence and nothing else. That is the
    part the user was actually agreeing to, and it is what the
    `agent-recon-gate` later checks the dispatch against. `summary` and `why`
    are the model's words ABOUT the plan; sending a reworded rationale back for
    a second signature would teach it to say less rather than to plan better.
    """
    return _plan_steps(approved) == _plan_steps(proposed)


def _task_tools(store, case_id: str, task, *, session: str, worker, profiler,
                budget: ProfileBudget, sub: Submission, notes: list, outcomes: dict,
                measure_budget: "MeasureBudget | None" = None) -> dict:
    """The tool IMPLEMENTATIONS (`reAct.md` §8.1's split).

    `agent_recon.py` owns the schemas and the loop and never imports
    `cellstore`; this function owns the store, the worker and the harness. The
    raw-file ban therefore holds by construction rather than by instruction —
    there is no implementation here that returns a cell, so no prompt can ask
    for one.
    """
    measure_budget = measure_budget or MeasureBudget()

    def _defn(recon_id: str):
        return store.read("recon_data_definition", case_id=case_id, id=recon_id)

    # Compiling a recon reads every workbook on the case, so the transactions,
    # the role map and the CellStore are built ONCE per task and shared by
    # every `propose_recon` call in it. A planner proposing eight recons would
    # otherwise open the same four files eight times.
    _planning_cache: dict = {}

    def _planning_context() -> dict:
        if not _planning_cache:
            from pipeline import recon_compiler as RC  # noqa: PLC0415

            roles = RC.role_filenames(store, case_id)
            _planning_cache.update(
                transactions=RC.case_transactions(store, case_id),
                roles=roles,
                cellstore=RC.open_cellstore(store, case_id, roles))
        return dict(_planning_cache)

    def _role_file_ids() -> dict:
        """`{role: file_id}` — what `_derive_sides` needs, as against
        `role_filenames`'s `{role: filename}` which the compiler needs."""
        from pipeline.db_runner import list_workbooks  # noqa: PLC0415
        from recon_runtime import match_file_roles  # noqa: PLC0415

        names = {fid: fetch_workbook(store, case_id=case_id, file_id=fid)[0]
                 for fid in list_workbooks(store, case_id=case_id)}
        return match_file_roles(names)

    def ensure_measures_assigned_tool() -> dict:
        return ensure_measures_assigned(store, case_id, budget=measure_budget)

    def get_recon(recon_id: str, include_history: bool = False) -> dict:
        try:
            defn = dict(_defn(recon_id))
        except NotFound:
            return {"error": f"no recon {recon_id!r} on this case"}
        results = store.read("recon_data_results", case_id=case_id, id=recon_id)
        defn["results"] = results if include_history else results[-1:]
        defn["attempts"] = len(results)
        return defn

    def query_recons() -> list[dict]:
        return build_recon_report(store, case_id)

    def get_recon_plan() -> list[dict]:
        return [store.read("recon_plan", case_id=case_id, id=pid)
                for pid in store.list_ids("recon_plan", case_id=case_id)]

    def get_working_notes() -> list[dict]:
        out = []
        for wid in store.list_ids("case_state_working_notes", case_id=case_id):
            out.extend(store.read("case_state_working_notes", case_id=case_id, id=wid))
        return out

    def get_file_profile(file_id: str) -> dict:
        try:
            return store.read("file_profiles", case_id=case_id, id=file_id)
        except NotFound:
            return {"error": f"no profile for {file_id!r}"}

    def amend_plan(entries: list) -> dict:
        applied, refused = [], []
        for item in entries if isinstance(entries, list) else []:
            if not isinstance(item, dict):
                continue
            recon_id = item.get("recon_id")
            entry = _plan_entry_for(store, case_id, recon_id) if recon_id else None
            if entry is None:
                refused.append({"recon_id": recon_id, "why": "no plan entry for that recon"})
                continue
            phase = item.get("phase") or entry.get("phase")
            if phase in _VERDICT_PHASES:
                # The gate writes these, from verdicts. Refusing here is the
                # same rule as the orch having no `declare_goal_achieved`.
                refused.append({"recon_id": recon_id, "why":
                                f"{phase!r} reports an outcome — code sets it from the "
                                f"verdict, not you"})
                continue
            if phase not in _DECIDABLE_PHASES:
                refused.append({"recon_id": recon_id, "why": f"unknown phase {phase!r}"})
                continue
            store.write("recon_plan", {**entry, "phase": phase,
                                       "rationale": item.get("rationale") or entry.get("rationale")},
                        case_id=case_id, by_entity="agent-recon", id=entry["id"])
            applied.append({"recon_id": recon_id, "phase": phase})
        return {"applied": applied, "refused": refused}

    def propose_recon(about: str, kind: str, lhs: dict = None, rhs: dict = None,
                      relationship_type: str = "", grain: str = "day",
                      tolerance_policy: str = "exact", tenders: list = None,
                      members: list = None, composite_day_match_min=None) -> dict:
        """Author one recon on this case — the planner's one write.

        The arguments are SYMBOLIC and nothing here accepts a coordinate: a
        side is a role plus the measures it reports (`{"role": "SS",
        "measures": ["clearing.card.visa"]}`). `pipeline.recon_compiler` turns
        that into the columns, rows and date column the executor needs, from
        where p2a2 recorded those measures' cells. That split is `R-42` and
        `reAct.md` § 2.2 together: the model reasons about what should tie,
        code establishes where it lives, and neither does the other's job.

        A recon that cannot be compiled is NOT written. The compiler's reason
        comes back as the tool result so the model can pick different measures,
        name a sheet, or drop the idea — the redirect-don't-abort posture of
        `R-40`/`R-44`. Writing a spec-less row instead would leave a recon on
        the case that looks plannable and fails at dispatch.
        """
        from pipeline import recon_compiler as RC  # noqa: PLC0415 — opens workbooks

        ctx = _planning_context()
        try:
            spec = RC.compile_recon(
                store, case_id, kind=kind, about=about, lhs=lhs, rhs=rhs,
                relationship_type=relationship_type, grain=grain,
                tolerance_policy=tolerance_policy,
                composite_day_match_min=composite_day_match_min,
                tenders=tenders, members=members, **ctx)
        except RC.CompileError as e:
            return {"error": str(e), "written": False}
        except Exception as e:   # a malformed argument shape, not a crash
            return {"error": f"could not compile that recon: {e}", "written": False}

        cross = kind == "cross_recon"
        mnemonics = _role_file_ids()
        side_a, side_b = _derive_sides(spec, mnemonics)
        if side_a is None:
            return {"error": f"{kind!r} compiled but has no side shape this build can store",
                    "written": False}

        recon_id = _next_recon_id(store, case_id, cross=cross)
        # `by_entity: system`, and the bucket model is right to insist on it.
        # `recon_data` is Bucket 2 — what is TRUE about the case — and what is
        # true here is what the compiler established from the extraction: these
        # columns, these rows, this date column. The DECISION that the case
        # wants this check is agent-recon's, and it is recorded one bucket up,
        # on the `recon_plan` entry below (Bucket 3, agent-writable) and on the
        # `plan_approval` question the user answers. Same division as
        # `ensure_file_profiled` writing profiles as `profiler`: agent-recon
        # caused the row, something else produced its contents (`R-42`).
        store.write("recon_data_definition", {
            "id": recon_id,
            "recon_type": "cross-recon" if cross else "primary-recon",
            "about": about,
            "side_a": side_a,
            "side_b": side_b,
            "spec": spec,
        }, case_id=case_id, by_entity="system", id=recon_id)
        # So the recon is visible in the plan the moment it exists — the same
        # invariant `draft_plan_entries` keeps at task start (nothing worked on
        # without being in the plan), held for rows created mid-task.
        draft_plan_entries(store, case_id)
        entry = _plan_entry_for(store, case_id, recon_id)
        if entry is not None:
            # The plan entry is where authorship lives, so it says who and why
            # rather than carrying `draft_plan_entries`' "seeded from the pack"
            # default, which would be false for a recon nothing seeded.
            #
            # The FIELDS ARE NAMED, not spread from the row just read. `{**entry}`
            # round-trips every column the read returned, including `exception` —
            # whose domain requires `{days, question_id}` and rejects the empty
            # value a fresh entry carries. Naming them also keeps this off the
            # read-modify-write pattern `database.md` rules out for exactly this
            # class of bug: writing back fields nobody meant to touch.
            store.write("recon_plan", {
                "id": entry["id"],
                "recon_id": recon_id,
                "about": about or recon_id,
                "phase": entry.get("phase") or "proposed",
                "rationale": f"proposed by agent-recon this session: {about}",
            }, case_id=case_id, by_entity="agent-recon", id=entry["id"])
        sub.produced.append({"ref_type": "recon", "ref_id": recon_id})
        return {"written": True, "recon_id": recon_id, "kind": kind,
                "sheets": spec.get("sheets", []),
                "note": "created and added to the plan as `proposed`; it does not run "
                        "until the user approves the plan"}

    def propose_recon_plan(summary: str, steps: list) -> dict:
        """Put the intended plan in front of the user, and answer whether THIS
        plan has been approved.

        Approval is a `plan_approval` question that the user ANSWERS — the same
        write path every other question uses, so approving a plan is a chat
        turn and not a second, parallel notion of user input. `ask_user`'s R-17
        posture holds here too: this does not pause anything. It records the
        proposal, reports `awaiting_approval`, and the task ends without
        dispatching; the user's answer arrives on a later turn and the gate in
        `agent_recon._invoke` opens.

        A ROUND, not a one-shot. The user's answer goes back to the model as
        `their_answer`, the model decides whether that settled the question,
        and it either proposes again — which opens a new round — or proceeds.
        Parsing "yes" out of free text is not something to do with a regex, and
        it is not the code's judgement to make: the model reading its own
        approval is the whole point of handing the words back.

        So an answered card approves **the plan it carried**, not whatever is
        proposed next. Re-proposing the same plan reads that approval;
        proposing a revised one puts the revision to the user as a fresh card,
        because the plan the gate later checks the dispatch against has to be a
        record the user actually signed (`reAct.md` § 3, appended).
        """
        plan = {"summary": summary,
                "steps": [{"recon_id": s.get("recon_id"),
                           "about": (_plan_entry_for(store, case_id, s.get("recon_id")) or {}).get(
                               "about"),
                           "why": s.get("why", "")}
                          for s in (steps if isinstance(steps, list) else [])
                          if isinstance(s, dict)]}

        rows = [store.read("questions", case_id=case_id, id=qid)
                for qid in store.list_ids("questions", case_id=case_id)]
        existing_ids = [r["id"] for r in rows]
        approvals = sorted((r for r in rows if r.get("kind") == "plan_approval"),
                           key=lambda r: _q_ordinal(r["id"]))
        latest = approvals[-1] if approvals else None

        if latest is not None and not latest.get("answer"):
            # Still outstanding. Re-proposing would queue a second card asking
            # the same thing of the same person.
            return {"status": "awaiting_approval", "question_id": latest["id"],
                    "round": len(approvals),
                    "note": "a plan is already waiting on the user — stop and wait"}

        if latest is not None and _same_plan(latest.get("proposal"), plan):
            return {"status": "approved", "question_id": latest["id"],
                    "round": len(approvals),
                    "approved_plan": latest.get("proposal"),
                    "their_answer": (latest.get("answer") or {}).get("text", "")}

        # Nothing proposed yet, or the model read the answer and revised. Either
        # way this plan has not been put to the user, so it goes on a card.
        qid = f"q-{len(existing_ids) + 1:02d}"
        while qid in existing_ids:
            qid = f"q-{int(qid.split('-')[1]) + 1:02d}"
        store.write("questions", {
            "id": qid, "kind": "plan_approval", "status": "open",
            "question": summary,
            "proposal": plan,
            "session_id": session, "asked_at": None, "answer": None,
            "blocks": [{"ref_type": "recon", "ref_id": s["recon_id"]}
                       for s in plan["steps"] if s.get("recon_id")],
        }, case_id=case_id, by_entity="agent-recon", id=qid)
        return {"status": "awaiting_approval", "question_id": qid,
                "round": len(approvals) + 1,
                "note": ("your revised plan is with the user — stop now; the earlier "
                         "approval does not carry over to it"
                         if latest is not None else
                         "the plan is with the user — stop now; nothing dispatches "
                         "until they answer")}

    def ensure_file_profiled_tool(file_id: str) -> dict:
        status = ensure_file_profiled(store, case_id, file_id, budget=budget, profiler=profiler)
        if status["status"] not in ("already_fresh",):
            sub.profiled.append(f"{file_id}:{status['status']}")
        return status

    def _dispatch(recon_id: str, guidance: str, *, expect: str) -> dict:
        try:
            definition = _defn(recon_id)
        except NotFound:
            return {"error": f"no recon {recon_id!r} on this case"}
        recon_type = definition.get("recon_type")
        if recon_type != expect:
            other = "subA_crosstie" if recon_type == "cross-recon" else "subA_recon"
            return {"error": f"{recon_id} is a {recon_type}, not a {expect} — use {other}"}

        for file_id in _files_in(definition):
            ensure_file_profiled_tool(file_id)

        outcome = _run_one(store, case_id, recon_id, definition, guidance,
                           session=session, worker=worker, sub=sub, notes=notes)
        outcomes[recon_id] = outcome
        return _worker_result(recon_id, outcome)

    def subA_recon(recon_id: str, guidance: str) -> dict:
        return _dispatch(recon_id, guidance, expect="primary-recon")

    def subA_crosstie(recon_id: str, guidance: str) -> dict:
        return _dispatch(recon_id, guidance, expect="cross-recon")

    return {"get_recon": get_recon, "query_recons": query_recons,
            "get_recon_plan": get_recon_plan, "get_working_notes": get_working_notes,
            "get_file_profile": get_file_profile, "amend_plan": amend_plan,
            "ensure_measures_assigned": ensure_measures_assigned_tool,
            "propose_recon": propose_recon,
            "propose_recon_plan": propose_recon_plan,
            "ensure_file_profiled": ensure_file_profiled_tool,
            "subA_recon": subA_recon, "subA_crosstie": subA_crosstie}


def _worker_result(recon_id: str, outcome: dict) -> dict:
    """What a dispatch hands back UP to the decider.

    Typed fields only — `R-22`: thoughts do not cross a layer boundary, and
    the worker's `narrative` is its reasoning about its own run. The verdict,
    the sums, the residuals and a parked question are measurements and
    requests, which is what the next decision is made from.
    """
    return {
        "recon_id": recon_id,
        "verdict": outcome.get("verdict"),
        "matched": outcome.get("match"),
        "lhs_sum": outcome.get("lhs_sum"),
        "rhs_sum": outcome.get("rhs_sum"),
        "residuals": outcome.get("residuals", []),
        "explained": outcome.get("explained", []),
        "question": outcome.get("question") or outcome.get("scoped_question"),
        "gate": (outcome.get("gate") or {}).get("exit"),
        "gate_errors": outcome.get("gate_errors", []),
    }


def _run_one(store, case_id: str, recon_id: str, definition: dict, guidance: str, *,
             session: str, worker, sub: Submission, notes: list) -> dict:
    """One `subA_recon` / `subA_crosstie` call, end to end: dispatch, `R-45`
    routing, the result row, and whatever has to be promoted out of it."""
    outcome = _dispatch_once(worker, recon_id, definition, guidance,
                             budgets={"tool_calls": 30})

    # -- R-45 routing.
    if outcome.get("verdict") == "BUDGET_EXHAUSTED":
        # ONE re-dispatch with a larger budget, carrying partial_call_log
        # so the second attempt starts where the first stopped.
        outcome = _dispatch_once(
            worker, recon_id, definition, guidance,
            budgets={"tool_calls": 60,
                     "partial_call_log": outcome.get("partial_call_log")})
        if outcome.get("verdict") == "BUDGET_EXHAUSTED":
            sub.gate_errors.append(f"{recon_id}: budget exhausted twice")

    if outcome.get("verdict") == "INVALID_OUTCOME":
        # Fail up IMMEDIATELY, no local retry — the orch needs to know why
        # before it re-plans, so gate_errors travels with the task.
        sub.gate_errors.extend(
            f"{recon_id}: {e}" for e in outcome.get("gate_errors", ["invalid outcome"]))

    attempt = len(store.read("recon_data_results", case_id=case_id, id=recon_id)) + 1
    store.append("recon_data_results", {
        "attempt": attempt,
        "verdict": outcome.get("verdict"),
        "matched": outcome.get("match"),
        "lhs_sum": outcome.get("lhs_sum"),
        "rhs_sum": outcome.get("rhs_sum"),
        "residuals": outcome.get("residuals", []),
        # `explained` is DROPPED, and deliberately rather than by oversight:
        # `recon_data_results` has no such column and no domain describes it, so
        # including it made the whole append raise StoreError — which stored
        # nothing at all, explained residuals included. Losing one field beats
        # losing the result row. Giving it a real home is a schema change
        # (`recon_results_j_residuals` would need an `explained` sibling), not
        # something to invent here.
        "cell_refs": outcome.get("cell_refs", []),
        "day_grid": outcome.get("day_grid"),
        "session_id": session,
        # `not_gated`, not `accepted`. `recon_results_not_gated` reads
        # `(gate->>'exit' = 'not_gated') = (checks is empty)`, so the old default —
        # exit "accepted" with zero checks — violated it by construction. It is
        # reached exactly when the outcome carries no gate of its own, which is the
        # INVALID_OUTCOME path: nothing gated it, so saying "accepted" also claimed
        # a verification that never happened. The result row was rejected outright,
        # meaning a failed recon left no record at all.
        "gate": outcome.get("gate") or {"exit": "not_gated", "checks": []},
    }, case_id=case_id, by_entity=_entity_for(outcome), id=recon_id)

    if {"ref_type": "recon", "ref_id": recon_id} not in sub.produced:
        sub.produced.append({"ref_type": "recon", "ref_id": recon_id})

    # A PARKED outcome's `question` and `state_digest` have no column on
    # `recon_data_results` — the append above stores the verdict and drops
    # both. So the orch could see that a dispatch parked, but never what it
    # asked, which makes the whole ask-a-human path unreachable from above.
    # Promote it as a `user_question` working note instead: that IS the
    # existing route for "something the case needs a person to settle", and
    # `get_working_notes` is already in the orch's read catalogue.
    if outcome.get("verdict") == "PARKED" and outcome.get("question"):
        digest = outcome.get("state_digest")
        notes.append({
            "scope": "case",
            "note_type": "user_question",
            "pointed_id": [recon_id],
            "content": outcome["question"] + (f" (context: {digest})" if digest else ""),
            "residual_gap": 0.0,
        })

    notes.extend(outcome.get("recon_working_notes", []))
    return outcome


# ==================================================== the deterministic decider

def dispatch_as_listed(*, case_id: str, dispatch: dict, tools: dict, reobserve=None):
    """A decider with no model in it: fire every requested recon once, in the
    order the orch listed them, with the orch's own guidance.

    This is what the layer did before it had a decider, kept as an explicit,
    named choice rather than as the absence of one. It is what a test drives
    when the thing under test is the adapter and not the decision, and what
    `--no-llm` runs get. Cross-recons route to `subA_crosstie` — the tools
    refuse the wrong kind, so the routing has to be right even here.
    """
    from agent_recon import TaskRun  # noqa: PLC0415 — avoids a module-level cycle

    run_state = TaskRun()
    guidance = dispatch.get("orch_guidance", "")
    for entry in dispatch.get("recons", []):
        recon_id = entry.get("recon_id")
        tool = "subA_crosstie" if entry.get("recon_type") == "cross-recon" else "subA_recon"
        result = tools[tool](recon_id=recon_id, guidance=guidance)
        run_state.tool_calls += 1
        run_state.dispatched.append({"recon_id": recon_id,
                                     "verdict": (result or {}).get("verdict"), "tool": tool})
    return run_state


def agent_recon_decider(*, complete_fn=None):
    """The real decider: `agent_recon.run`, with the model call bound.

    A factory rather than the function itself so `orch/run.py` can hand it to
    `run_task` the same way it hands over `live_worker` — one seam, one place
    that decides what is real and what is stubbed.
    """
    import agent_recon  # noqa: PLC0415

    def _decide(*, case_id: str, dispatch: dict, tools: dict, reobserve=None):
        return agent_recon.run(case_id=case_id, dispatch=dispatch, tools=tools,
                               complete_fn=complete_fn, reobserve=reobserve)

    return _decide


# ======================================================== the task, five phases

def run_task(store, case_id: str, task, *, session: str, worker,
             profiler=None, budget: ProfileBudget | None = None,
             decider=None) -> Submission:
    """One orch task, through agent-recon's five phases (`reAct.md` §8).

        1. OBSERVE   code assembles the dispatch              no LLM call
        2. THINK  ┐  the decider: which recon next, and why   LLM (or `dispatch_as_listed`)
        3. ACT    ┘  subA_recon / subA_crosstie — typed calls
        4. GATE      agent-recon-gate: did the work get done  no LLM call
        5. SUBMIT    promote, then write the submission

    `worker(recon_id, definition, guidance, budgets) -> outcome dict` is the
    seam onto subA. `decider(case_id=, dispatch=, tools=) -> TaskRun` is the
    seam onto the decision — `dispatch_as_listed` when none is given, because
    a caller that has not chosen should get the behaviour it can predict, not
    a model call it did not ask for. `orch/run.py` passes the real one.

    `task.recon_ids` are **References** (R-43): this layer resolves them, so a
    re-dispatch reads whatever the row says now.
    """
    budget = budget or ProfileBudget()
    sub = Submission(task_id=task.id)
    notes: list[dict] = []
    outcomes: dict[str, dict] = {}
    requested = [ref["ref_id"] for ref in task.recon_ids]

    # 1 — OBSERVE. The plan is drafted first: a recon nothing has planned is
    # invisible to `get_recon_plan`, and the phase this task will move is the
    # gate's one write.
    draft_plan_entries(store, case_id)
    dispatch = _observe(store, case_id, task, requested)

    # 2/3 — THINK + ACT, interleaved. Each verdict is an observation that
    # decides the next call; that is what makes this layer ReAct and not a
    # loop (§8.1).
    tools = _task_tools(store, case_id, task, session=session, worker=worker,
                        profiler=profiler, budget=budget, sub=sub, notes=notes,
                        outcomes=outcomes)
    # `reobserve` re-assembles phase 1 on demand. A decider that calls a tool which
    # CHANGES the case — `ensure_measures_assigned` is the one that matters — has been
    # reasoning against a `planning` block built before that call, and its own tool
    # result cannot fix that: those tools return a status, never data, precisely so the
    # inventory is not in context twice. This is how the one copy gets replaced instead.
    #
    # Same function OBSERVE used, so the refreshed view cannot drift from the original.
    #
    # OPTIONAL, and checked rather than assumed. `decider` is a documented seam that
    # third parties and every test in this tree implement as
    # `(*, case_id, dispatch, tools)`; passing a fourth keyword unconditionally makes
    # each of those a `TypeError` at the call site — which is exactly the failure this
    # session traced through `assign_task`, where a required argument a caller could
    # not supply surfaced to the model as an unrelated error. A seam widens by
    # invitation, not by decree.
    _decide = decider or dispatch_as_listed
    extra = {}
    try:
        params = _signature(_decide).parameters
        if "reobserve" in params or any(p.kind is p.VAR_KEYWORD for p in params.values()):
            extra["reobserve"] = lambda: _planning_view(store, case_id)
    except (TypeError, ValueError):  # a callable with no introspectable signature
        pass
    run_state = _decide(case_id=case_id, dispatch=dispatch, tools=tools, **extra)

    # 4 — GATE. Code, never a model.
    gate_result = agent_recon_gate(
        requested, outcomes,
        dispatch_errors=sub.gate_errors,
        run_errors=getattr(run_state, "errors", []),
        awaiting_plan=(None if getattr(run_state, "plan_approved", False)
                       else getattr(run_state, "plan_question", None)),
        produced=sub.produced)
    sub.gate = gate_result
    sub.gate_errors = list(gate_result["errors"])
    sub.verdict = "returned" if gate_result["passed"] else "failed"
    advance_plan_phases(store, case_id, outcomes)

    # 5 — SUBMIT. Promotion is mandatory here (R-46): a task cannot return
    # without having decided what of its run was case knowledge.
    promote_notes(store, case_id, notes, session=session)

    # THE WRITE IS THE UPWARD TRIGGER. No separate signal.
    store.write("recon_agent_submitTo_orch", sub.as_row(), case_id=case_id,
                by_entity="agent-recon", id=sub.task_id, session=session)
    return sub


def _dispatch_once(worker, recon_id, definition, guidance, budgets) -> dict:
    """One dispatch, with the wrap-up warning injected before the cap bites.

    Warning first means BUDGET_EXHAUSTED reads as "I stopped on purpose, here
    is where I was" rather than "I was guillotined".
    """
    budgets = dict(budgets)
    budgets["warn_at"] = int(budgets.get("tool_calls", 30) * 0.8)
    return worker(recon_id, definition, guidance, budgets)


def _entity_for(outcome: dict) -> str:
    produced_by = outcome.get("produced_by", "")
    if "crosstie" in produced_by:
        return "subA-crosstie"
    return "subA-recon"


# ------------------------------------------------------------- live worker --


def _legacy_of(recon_id: str) -> str | None:
    """`recon-004` -> `tie-004`, `recon-x01` -> `xtie-001`. The inverse of
    `store.project._recon_id`.

    Needed because `_legacy_id` is NOT a column on `recon_data` — the projection puts
    it in the dict it writes, but nothing persists it, so a definition read back out of
    Postgres never has one. The spec pack and the legacy sessions are both keyed
    by the legacy id, so `_legacy_of` is what lets a `recon-NNN` row line up with
    them. The mapping is total and deterministic, so deriving it beats storing a
    second copy of the id.

    It no longer gates DISPATCH — the spec rides on the row, so a recon with no
    legacy id still executes. What it is still needed for is the `tie_id` a
    packet carries and the member lookups a cross-recon does.
    """
    if not recon_id or not recon_id.startswith("recon-"):
        return None
    tail = recon_id[len("recon-"):]
    if tail.startswith("x"):
        try:
            return f"xtie-{int(tail[1:]):03d}"
        except ValueError:
            return None
    try:
        return f"tie-{int(tail):03d}"
    except ValueError:
        return None


def live_worker(store, case_id: str):
    """The real dispatch path: `suba_tie_ai` through `harness.run_subA`, with
    the re-execution check wired (R-56).

    Takes the store because the CellStore is built from `case_workbooks` — the
    workbooks are case data and live where the rest of the case does, not in
    `tests/fixtures/input/`.

    It deliberately does NOT go through `recon_runtime._ToolContext`, which
    writes stage files into the legacy `cases/<id>/p3/session-N/` tree. The
    harness writes only under the sandbox root, so the canonical result is the
    one the adapter appends to `recon_data_results`; going through the legacy
    context would write a second, divergent copy into a tree this build treats
    as read-only input.

    No heuristic fallback. If the LLM path fails, it fails — a silent
    deterministic branch would mean the harness was never exercising what it
    claims to.
    """
    import sys as _sys
    _sys.path.insert(0, str(ROOT / "backend" / "services" / "p3-reconciliation"))
    _sys.path.insert(0, str(ROOT / "backend" / "harness" / "agents"))

    import suba_crosstie
    import suba_tie
    import suba_tie_ai
    from assembler import (
        assemble_cross_tie_packet, assemble_internal_consistency_packet, assemble_tie_packet,
    )
    from contracts.dispatch import Anchor, Selector, SideSpec, TargetSpec, Tie, Transform
    from contracts.outcome import Outcome
    from harness import NOT_APPLICABLE, run_subA
    from contracts.recon_spec import SpecError, executable_tie
    from recon_runtime import FILE_NAMES, _cellstore, _gate_detail
    from residuals import FamilyResidual
    from store.project import _recon_id
    from verifier import reexecute as verifier_reexecute
    from verifier import resolve_side, verify_tie

    cs = _cellstore(store, case_id)

    def _spec_of(recon_id: str) -> dict:
        """One recon's executable spec, off its own row.

        This used to be `TIE_CATALOG[legacy_id]` — a module constant of seven
        hand-mapped ties, which is why a recon the constant did not name could
        not run no matter what the row said. The row is the source now, so a
        sibling lookup is a read against the same case rather than against a
        table compiled into the application.

        Best-effort: a missing row or a spec-less one yields `{}`, and the
        callers distinguish "no sibling to compare against" (fine) from "this
        recon cannot be executed" (an INVALID_OUTCOME naming the row).
        """
        try:
            return store.read("recon_data_definition", case_id=case_id,
                              id=recon_id).get("spec") or {}
        except Exception:
            return {}

    def _sides_of(tie):
        lhs = resolve_side(cs, tie.lhs, tie.lhs.selector.row_start, tie.lhs.selector.row_end,
                           file_name=tie.lhs.anchor.file_name,
                           sheet_name=tie.lhs.anchor.sheet_name,
                           date_column=tie.lhs.selector.date_column)
        rhs = resolve_side(cs, tie.rhs, tie.rhs.selector.row_start, tie.rhs.selector.row_end,
                           file_name=tie.rhs.anchor.file_name,
                           sheet_name=tie.rhs.anchor.sheet_name,
                           date_column=tie.rhs.selector.date_column)
        return lhs, rhs

    def _diffs_by_day(tie) -> dict:
        """This tie's per-day diffs, computed deterministically. Mismatched
        days only — a day that already ties has no diff to net against, and
        including it would let two zeroes read as evidence of a swap."""
        lhs, rhs = _sides_of(tie)
        result = verify_tie(tie, lhs, rhs)
        return {i.day: i.diff for i in result.instances if i.status == "mismatch"}

    def _related_recons(catalog: dict) -> list[str]:
        """The recons whose findings bear DIRECTLY on this one: the other half
        of a pair, or a cross-tie's members. They sort to the front of the wake
        context because an equal-and-opposite residual is only meaningful
        against the sibling that carries it."""
        related = []
        pair = catalog.get("pair")
        if pair:
            related.append(_recon_id(pair))
        related.extend(_recon_id(m) for m in catalog.get("members", []) or [])
        return [r for r in related if r]

    def _promoted_hypotheses() -> list[dict]:
        """Hypotheses already promoted to case knowledge, read back OUT.

        `promote_notes` has always written them (R-46: a claim about the books
        outlives the dispatch that formed it) and nothing has ever read them
        back, so a hypothesis confirmed on tie-004 was invisible to tie-005 —
        the old `HypothesisStore` had an explicit `apply_to` step for exactly
        this, and it has no equivalent here.

        Parsed back out of the note text because that is the shape this module
        writes: `"{id} ({support}): {statement}"`. A note that does not parse
        is still handed over — as a statement with the working-note id standing
        in for a hypothesis id. Losing case knowledge because a string did not
        match a regex is the worse failure.
        """
        out: list[dict] = []
        for wid in store.list_ids("case_state_working_notes", case_id=case_id):
            for entry in store.read("case_state_working_notes", case_id=case_id, id=wid):
                if entry.get("note_type") != "hypothesis":
                    continue
                for item in entry.get("note_content") or []:
                    text = item.get("hypothesis") if isinstance(item, dict) else str(item)
                    if not text:
                        continue
                    m = _HYPOTHESIS_LINE.match(text)
                    out.append({
                        "id": m.group("id") if m else wid,
                        "status": "active",
                        "support": m.group("support") if m else "",
                        "statement": (m.group("statement") if m else text).strip(),
                        "promoted_from": {"ref_type": "working-note", "ref_id": wid},
                    })
        return out

    def _active_hypotheses(prework: list[dict]) -> list[dict]:
        """This run's prework plus everything already known, deduped by id.

        Prework wins a collision: it was computed against THIS dispatch's own
        cells minutes ago and carries the days, where the promoted copy is a
        sentence written by an earlier run.
        """
        seen = {h.get("id") for h in prework}
        out = list(prework)
        for h in _promoted_hypotheses():
            if h["id"] in seen:
                continue
            seen.add(h["id"])
            out.append(h)
        return out

    def _wake_context(recon_id: str, related: list[str]) -> dict:
        """What the wake step used to see: every result so far, and the case
        knowledge standing behind it.

        The sibling verdicts carry SIGNED residuals, not just days
        (`recon_data_report`'s own fix) — which is what makes "my sibling is
        off by the equal and opposite amount on the same day" a fact in the
        packet rather than something the sub-agent would have to go and derive.

        Best-effort: a dispatch must not fail because the context it would
        have been nice to have could not be read.
        """
        try:
            rows = [r for r in build_recon_report(store, case_id)
                    if r["id"] != recon_id and r["attempts"]]
        except Exception:
            rows = []
        rows.sort(key=lambda r: (0 if r["id"] in related else 1,
                                 0 if r["residuals"] else 1, r["id"]))

        notes: list[dict] = []
        try:
            for wid in store.list_ids("case_state_working_notes", case_id=case_id):
                for entry in store.read("case_state_working_notes", case_id=case_id, id=wid):
                    notes.append({
                        "id": wid,
                        "note_type": entry.get("note_type"),
                        "pointed_id": entry.get("pointed_id"),
                        "content": [i.get("hypothesis") if isinstance(i, dict) else str(i)
                                    for i in entry.get("note_content") or []],
                    })
        except Exception:
            notes = []

        return {"recons": rows[:_WAKE_RECONS], "working_notes": notes[-_WAKE_NOTES:],
                "related": related}

    def _prework_hypotheses(legacy: str, catalog: dict) -> list[dict]:
        """Turn 0 — the "deterministic hypothesis prework" `run_subA`'s own
        transcript has always named and no caller has ever supplied.

        A tie with a `pair` belongs to a family whose two halves can absorb
        each other's errors: a tender mis-keyed at the POS terminal leaves
        equal-and-opposite residuals in card-credit and card-debit on the
        same day. Neither half can see that alone, which is why both were
        reporting three such days as unexplained genuine variances.

        Pure code — resolving both sides and comparing is arithmetic, so
        this costs cell reads and no model call. Best-effort by design: a
        hypothesis is an aid to diagnosis, and failing to form one must
        never fail the dispatch it was meant to help.
        """
        pair = catalog.get("pair")
        if not pair:
            return []
        sibling = _spec_of(_recon_id(pair))
        try:
            own_tie, sib_tie = executable_tie(catalog), executable_tie(sibling)
            if own_tie is None or sib_tie is None:
                return []
            own = _diffs_by_day(own_tie)
            sib = _diffs_by_day(sib_tie)
        except Exception:
            return []
        hypothesis = suba_tie.discover_swap_netting_hypothesis(
            tie_id=legacy, own_diffs_by_day=own, sibling_diffs_by_day=sib)
        return [hypothesis] if hypothesis else []

    def _already_known(hypothesis_id: str) -> bool:
        """Both halves of a pair discover the same hypothesis, and it is one
        fact about the books either way — promoted once, by whichever half
        got there first."""
        for wid in store.list_ids("case_state_working_notes", case_id=case_id):
            for entry in store.read("case_state_working_notes", case_id=case_id, id=wid):
                if hypothesis_id in str(entry.get("note_content", "")):
                    return True
        return False

    def _reexecute_for(tie):
        if tie is None:
            return NOT_APPLICABLE

        def _run(outcome):
            class _Claimed:
                tie_id = outcome.proposal_id
                lhs_sum = outcome.lhs_sum or 0.0
                rhs_sum = outcome.rhs_sum or 0.0

                def match_str(self):
                    return outcome.match

            lhs = resolve_side(cs, tie.lhs, tie.lhs.selector.row_start,
                               tie.lhs.selector.row_end,
                               file_name=tie.lhs.anchor.file_name,
                               sheet_name=tie.lhs.anchor.sheet_name,
                               date_column=tie.lhs.selector.date_column)
            rhs = resolve_side(cs, tie.rhs, tie.rhs.selector.row_start,
                               tie.rhs.selector.row_end,
                               file_name=tie.rhs.anchor.file_name,
                               sheet_name=tie.rhs.anchor.sheet_name,
                               date_column=tie.rhs.selector.date_column)
            return verifier_reexecute(tie, lhs, rhs, _Claimed())

        return _run

    def _dispatch_internal_consistency(recon_id: str, legacy: str, catalog: dict,
                                       guidance: str) -> dict:
        """The `internal_consistency` objective — a single-file check with no
        counterpart side, e.g. "does SUMMARY!E22 (=D5-D21) agree with the range
        it claims to summarise?".

        Everything this needs was already built and merely unreachable:
        `assemble_internal_consistency_packet` makes the targets packet,
        `DispatchPacket.__post_init__` accepts `targets` in place of `tie` for
        exactly this objective, and `suba_tie_ai` carries `read_cell` /
        `resolve_formula` for it (its `resolve_side` handler even returns an
        error telling the model to use them instead). The only thing missing
        was a caller.

        `reexecute_fn=NOT_APPLICABLE` because `verifier.reexecute` re-derives a
        two-sided day grid, which a targets packet does not have. That is a
        real narrowing of the gate for this kind, so `_gate_detail` is told
        about it rather than reporting a check that never ran as "pass".

        This is the dispatch that can legitimately PARK: E22's answer is a
        question about the workbook author's intent, not something more cell
        reads can settle. `run_subA` turns `ParkRequested` into a PARKED
        outcome, and `run_task` routes it to the orch as a question.
        """
        targets = [TargetSpec(cell=cell, expected_source=expected_source,
                              sheet_name=sheet_name)
                   for cell, expected_source, sheet_name in catalog["targets"]]
        hypotheses = _active_hypotheses([])
        packet = assemble_internal_consistency_packet(
            tie_id=legacy, attempt=1, sheets=catalog["sheets"], targets=targets,
            guidance=" ".join(s for s in [guidance, catalog.get("guidance_hint", "")] if s),
            case_map={"files": list(FILE_NAMES.values())}, answers=[],
            active_hypotheses=hypotheses,
            findings=_wake_context(recon_id, []))
        result = run_subA(
            packet,
            worker_fn=lambda p, c, h: suba_tie_ai.diagnose_tie_llm(p, c, h, case_id=case_id),
            cellstore=cs, active_hypotheses=hypotheses, reexecute_fn=NOT_APPLICABLE)
        out = result.outcome.as_dict()
        out["gate"] = _gate_detail(result, reexecuted=False)
        return out

    def _lag_packet(recon_id: str, legacy: str, catalog: dict, guidance: str,
                    hypotheses: list[dict]):
        """A dispatch packet describing the lag check's EXTENT.

        `DispatchPacket` requires exactly one of `tie` / `targets`, and a lag
        rule is genuinely two-sided, so it takes the `tie` form. The `Tie`
        here is **descriptive, not executable**: `Transform(combine=[...])`
        says "these columns sum", which is true, but it has nowhere to record
        that they sum at DIFFERENT day offsets — and the offsets are the whole
        rule. Execution therefore never goes through this object; it goes
        through `suba_tie.diagnose_lag_tie` against `catalog["lag"]`, and the
        packet exists so the deterministic result is gated on the same path as
        every other kind.
        """
        spec = catalog["lag"]
        lhs, rhs = spec["lhs"], spec["rhs"]
        columns = sorted({c["column"] for c in spec["components"]})
        max_offset = max(c["offset_days"] for c in spec["components"])
        tie = Tie(
            relationship_type="tng<->wallet_lag",
            lhs=SideSpec(Anchor("h", lhs["sheet"], file_name=lhs["file"]),
                         Selector([lhs["column"]], row_start=lhs["row_start"],
                                  row_end=lhs["row_end"], date_column=lhs["date_column"])),
            rhs=SideSpec(Anchor("h", rhs["sheet"], file_name=rhs["file"]),
                         Selector(columns, row_start=rhs["row_start"],
                                  row_end=rhs["row_end"] + max_offset),
                         Transform(combine=columns)))
        return assemble_tie_packet(
            tie_id=legacy, attempt=1, tie=tie, sheets=catalog["sheets"],
            guidance=" ".join(s for s in [guidance, catalog.get("guidance_hint", "")] if s),
            case_map={"files": list(FILE_NAMES.values())},
            active_hypotheses=hypotheses, hints_in_scope=[], answers=[],
            findings=_wake_context(recon_id, _related_recons(catalog)))

    def _dispatch_lag(recon_id: str, legacy: str, catalog: dict, guidance: str) -> dict:
        """The `lag` kind — deterministic, no model call.

        `suba_tie.diagnose_lag_tie` was intact and unreferenced: the rule is
        `lhs(d) == sum(rhs[col](d + offset))`, and testing it is arithmetic,
        not judgment. What was missing was a caller and a real `Outcome` — the
        one historical caller hand-assembled a dict and wrote it straight to
        disk, so this kind had never once passed through the gate.

        It goes through `run_subA` anyway, with a deterministic `worker_fn`.
        That is the point: the schema gate then holds this kind to the same
        verdict-conditional contract as the LLM kinds, which is how the old
        hand-built `MATCHED_WITH_EXPLANATIONS` — carrying `match` and
        `residuals` but no `explained`, the field that verdict requires —
        would have been caught.

        `reexecute_fn=NOT_APPLICABLE` for the same reason as
        internal_consistency: `verifier.reexecute` re-derives a two-sided day
        grid from an executable `Tie`, and this kind has none.
        """
        spec = catalog["lag"]
        lhs, rhs = spec["lhs"], spec["rhs"]
        stats, hypothesis = suba_tie.diagnose_lag_tie(
            tie_id=legacy, cellstore=cs,
            lhs_file=lhs["file"], lhs_sheet=lhs["sheet"], lhs_col=lhs["column"],
            lhs_row_start=lhs["row_start"], lhs_row_end=lhs["row_end"],
            date_col=lhs["date_column"],
            rhs_file=rhs["file"], rhs_sheet=rhs["sheet"],
            rhs_row_start=rhs["row_start"], rhs_row_end=rhs["row_end"],
            lag_components=spec["components"])

        residuals, explained, n = stats["residuals"], stats["explained"], stats["n"]
        # The same three-way rule `diagnose_composite_tie` uses, so a reader
        # does not have to hold two different meanings of these verdicts.
        # Note the order: MATCHED_WITH_EXPLANATIONS wins over GENUINE_VARIANCE
        # even WITH residuals outstanding — it means "the hypothesis fired on
        # some days", not "every day is closed". Feb 5 and Feb 11 stay
        # residual on this tie precisely so the cross-family stage can pick
        # them up; calling the whole tie a genuine variance would bury that.
        if not residuals and not explained:
            verdict = "MATCHED"
        else:
            verdict = "MATCHED_WITH_EXPLANATIONS" if explained else "GENUINE_VARIANCE"

        outcome = Outcome(
            proposal_id=legacy, attempt=1, verdict=verdict, family=catalog.get("family", ""),
            match=f"{stats['lag_matched']}/{n}",
            lhs_sum=stats["lhs_sum"], rhs_sum=stats["rhs_sum"],
            residuals=residuals, explained=explained, produced_by="suba_tie",
            narrative=(f"lag rule {hypothesis['test_spec']}: {stats['lag_matched']}/{n} days agree "
                       f"({stats['naive_matched']}/{n} agree without the lag). "
                       f"{len(explained)} day(s) explained by {hypothesis['id']}, "
                       f"{len(residuals)} residual."))

        hypotheses = _active_hypotheses([hypothesis])
        result = run_subA(
            _lag_packet(recon_id, legacy, catalog, guidance, hypotheses),
            worker_fn=lambda p, c, h: outcome,
            cellstore=cs, active_hypotheses=hypotheses, reexecute_fn=NOT_APPLICABLE)
        out = result.outcome.as_dict()
        out["gate"] = _gate_detail(result, reexecuted=False)

        # The lag rule IS the hypothesis — promote it on the same terms as
        # swap-netting (R-46: a claim about the books outlives the dispatch),
        # but only when it actually fired. A hypothesis with nothing to explain
        # is not case knowledge.
        if explained and not _already_known(hypothesis["id"]):
            days = ", ".join(d for d in (e["day"] for e in explained) if d)
            out.setdefault("recon_working_notes", []).append({
                "scope": "case", "note_type": "hypothesis", "pointed_id": [recon_id],
                "content": f"{hypothesis['id']} ({hypothesis['support']}): "
                           f"{hypothesis['statement']}"
                           + (f" Lag days: {days}." if days else ""),
                "residual_gap": 0.0,
            })
        return out

    def _per_tender_packet(recon_id: str, legacy: str, catalog: dict, guidance: str,
                           hypotheses: list[dict]):
        """Descriptive only, same discipline as `_lag_packet`: `tie` here is
        NOT what gets executed — `_dispatch_per_tender` runs eight separate
        `verify_tie` calls against `catalog["per_tender"]["tenders"]` and
        this packet exists only so the result is gated on the same path as
        every other kind. `Selector` lists every tender column on each side
        with no `Transform.combine` — combining would be the exact bug this
        kind exists to avoid (an AMEX overstatement netting against a CASH
        understatement inside ONE summed column).
        """
        spec = catalog["per_tender"]
        lhs, rhs, tenders = spec["lhs"], spec["rhs"], spec["tenders"]
        lhs_cols = sorted({pair[0] for pair in tenders.values()})
        rhs_cols = sorted({pair[1] for pair in tenders.values()})
        tie = Tie(
            relationship_type="ss_spa_cross_check",
            lhs=SideSpec(Anchor("h", lhs["sheet"], file_name=lhs["file"]),
                         Selector(lhs_cols, row_start=lhs["row_start"], row_end=lhs["row_end"],
                                  date_column=lhs["date_column"])),
            rhs=SideSpec(Anchor("h", rhs["sheet"], file_name=rhs["file"]),
                         Selector(rhs_cols, row_start=rhs["row_start"], row_end=rhs["row_end"],
                                  date_column=rhs["date_column"])))
        return assemble_tie_packet(
            tie_id=legacy, attempt=1, tie=tie, sheets=catalog["sheets"],
            guidance=" ".join(s for s in [guidance, catalog.get("guidance_hint", "")] if s),
            case_map={"files": list(FILE_NAMES.values())},
            active_hypotheses=hypotheses, hints_in_scope=[], answers=[],
            findings=_wake_context(recon_id, _related_recons(catalog)))

    def _dispatch_per_tender(recon_id: str, legacy: str, catalog: dict, guidance: str) -> dict:
        """The `per_tender` kind — deterministic, no model call, one
        `verify_tie` per tender column, rolled up into a single Outcome.

        `verifier.verify_tie` was intact and already did exactly this work —
        the historical caller ran the same eight-way loop inline in the
        orchestrator script and always reported `verdict: "MATCHED"`
        regardless of what the loop actually found, because nothing there
        ever checked. This dispatch checks: MATCHED only when every tender
        agrees on every day, GENUINE_VARIANCE otherwise, with residuals from
        whichever tenders/days actually diverged.

        `recon_results_j_residuals` allows only `{day, diff}`
        (`additionalProperties: false`) — there is no field for WHICH tender
        a residual belongs to, so that breakdown goes in `narrative` instead
        of being silently dropped.

        `reexecute_fn=NOT_APPLICABLE` for the same reason as lag: there is no
        model claim here to re-verify — the numbers were computed once,
        directly, not asserted by an LLM.
        """
        spec = catalog["per_tender"]
        lhs_spec, rhs_spec, tenders = spec["lhs"], spec["rhs"], spec["tenders"]

        residuals: list[dict] = []
        mismatched_tenders: list[str] = []
        total_checked = total_matched = 0
        lhs_sum = rhs_sum = 0.0
        for tender, (lhs_col, rhs_col) in sorted(tenders.items()):
            tie = Tie(relationship_type="ss_spa_cross_check",
                     lhs=SideSpec(Anchor("h", lhs_spec["sheet"], file_name=lhs_spec["file"]),
                                  Selector([lhs_col])),
                     rhs=SideSpec(Anchor("h", rhs_spec["sheet"], file_name=rhs_spec["file"]),
                                  Selector([rhs_col])),
                     tolerance_policy="exact")
            lhs = resolve_side(cs, tie.lhs, lhs_spec["row_start"], lhs_spec["row_end"],
                               file_name=lhs_spec["file"], sheet_name=lhs_spec["sheet"],
                               date_column=lhs_spec["date_column"])
            rhs = resolve_side(cs, tie.rhs, rhs_spec["row_start"], rhs_spec["row_end"],
                               file_name=rhs_spec["file"], sheet_name=rhs_spec["sheet"],
                               date_column=rhs_spec["date_column"])
            r = verify_tie(tie, lhs, rhs, tie_id=f"{legacy}-{tender}")
            total_checked += r.checked
            total_matched += r.matched
            lhs_sum += r.lhs_sum
            rhs_sum += r.rhs_sum
            tender_residuals = [{"day": i.day, "diff": i.diff} for i in r.instances
                                if i.status not in ("match", "within_tolerance")]
            if tender_residuals:
                mismatched_tenders.append(tender)
                residuals.extend(tender_residuals)

        verdict = "GENUINE_VARIANCE" if residuals else "MATCHED"
        outcome = Outcome(
            proposal_id=legacy, attempt=1, verdict=verdict, family=catalog.get("family", ""),
            match=f"{total_matched}/{total_checked}", lhs_sum=round(lhs_sum, 2),
            rhs_sum=round(rhs_sum, 2), residuals=residuals, produced_by="suba_tie",
            narrative=(f"{total_matched}/{total_checked} tender-day pairs matched across "
                      f"{len(tenders)} tenders."
                      + (f" Diverged: {', '.join(mismatched_tenders)}." if mismatched_tenders else "")))

        hypotheses = _active_hypotheses([])
        result = run_subA(
            _per_tender_packet(recon_id, legacy, catalog, guidance, hypotheses),
            worker_fn=lambda p, c, h: outcome,
            cellstore=cs, active_hypotheses=hypotheses, reexecute_fn=NOT_APPLICABLE)
        out = result.outcome.as_dict()
        out["gate"] = _gate_detail(result, reexecuted=False)
        return out

    def _member_residuals(members: list[str]) -> list:
        """Each member tie's LATEST result, as `FamilyResidual`s. A member
        with no result yet contributes nothing — it has not run, not "it
        agrees" — so its absence is silent here and loud in the caller,
        which distinguishes "nothing to net" from "not ready to check".
        """
        out = []
        ready = True
        for legacy_member in members:
            member_id = _recon_id(legacy_member)
            results = store.read("recon_data_results", case_id=case_id, id=member_id)
            if not results:
                ready = False
                continue
            family = _spec_of(member_id).get("family", legacy_member)
            for r in results[-1].get("residuals") or []:
                if r.get("day") is None:
                    continue  # unparseable row — cannot net against a day it has none of
                out.append(FamilyResidual(family, r["day"], r["diff"]))
        return out, ready

    def _dispatch_cross_tie(recon_id: str, legacy: str, catalog: dict, guidance: str) -> dict:
        """The `cross-recon` kind — deterministic, no model call, and the
        mechanism that produced the demo's Feb 5/11 TAXONOMY_GAP escalation.

        `suba_crosstie.escalation_candidates` / `.run` and
        `residuals.net_residuals` were intact and unreferenced: `xtie-001`
        never had an `id` to seed a `recon_data` row under, so nothing ever
        called them from the live path.

        Reads its members' LATEST results directly off `recon_data_results`
        rather than through `recon_data_report`. The view now carries signed
        amounts too, but it is keyed by recon and folds only the latest
        attempt — this needs each member's residuals mapped onto its FAMILY
        (the member's own `spec.family`), which is what `net_residuals`
        correlates on and which no directory row carries.

        A member that has not run yet is not a failure of this dispatch, but
        it is also not silently "nothing to escalate" — the caller needs to
        know to come back after running tie-004/005/006, not conclude the
        books are clean. `INVALID_OUTCOME` says so explicitly rather than
        letting an early dispatch masquerade as a clean MATCHED.
        """
        members = catalog.get("members", [])
        residuals, ready = _member_residuals(members)
        if not ready:
            missing = [m for m in members if not store.read(
                "recon_data_results", case_id=case_id, id=_recon_id(m))]
            return {"verdict": "INVALID_OUTCOME", "produced_by": "recon_adapter",
                    "gate_errors": [f"{recon_id}: waiting on results from "
                                    f"{', '.join(_recon_id(m) for m in missing)}"]}

        candidates = suba_crosstie.escalation_candidates(
            residuals, min_families=catalog.get("min_families", 3))

        if not candidates:
            min_families = catalog.get("min_families", 3)
            outcome = Outcome(
                proposal_id=legacy, attempt=1, verdict="MATCHED", produced_by="suba_crosstie",
                # MATCHED requires match/lhs_sum/rhs_sum (VERDICT_REQUIRED_FIELDS) same as any
                # other clean tie — 0.0 is a real value here (no net residual to report), not a
                # placeholder standing in for a missing one.
                match=f"0 day(s) correlated across {len(members)} families (min {min_families})",
                lhs_sum=0.0, rhs_sum=0.0,
                narrative=f"no day carries unexplained residuals in {min_families}+ families "
                         f"across {', '.join(_recon_id(m) for m in members)} this run.")
        else:
            outcome = suba_crosstie.run(tie_id=legacy, candidates=candidates, cellstore=cs)

        hypotheses = _active_hypotheses([])
        member_ids = [_recon_id(m) for m in members]
        packet = assemble_cross_tie_packet(
            tie_id=legacy, attempt=1, sheets=[], guidance=guidance,
            case_map={"files": list(FILE_NAMES.values())},
            recon_ids=member_ids, active_hypotheses=hypotheses,
            findings=_wake_context(recon_id, member_ids))
        result = run_subA(
            packet, worker_fn=lambda p, c, h: outcome,
            cellstore=cs, active_hypotheses=hypotheses, reexecute_fn=NOT_APPLICABLE)
        out = result.outcome.as_dict()
        out["gate"] = _gate_detail(result, reexecuted=False)

        # TAXONOMY_GAP's `scoped_question` is the same kind of thing PARKED's
        # `question` is — something that needs to reach the accountant — but
        # unlike PARKED it is a valid, non-blocking Outcome verdict, so
        # `run_task`'s PARKED-only promotion does not see it. Promote it here,
        # at the source, rather than widening that check to a verdict it was
        # not written to know about.
        if out.get("verdict") == "TAXONOMY_GAP" and out.get("scoped_question"):
            out.setdefault("recon_working_notes", []).append({
                "scope": "case", "note_type": "user_question", "pointed_id": [recon_id],
                "content": out["scoped_question"], "residual_gap": 0.0,
            })
        return out

    def worker(recon_id: str, definition: dict, guidance: str, budgets: dict) -> dict:
        legacy = definition.get("_legacy_id") or _legacy_of(recon_id)

        # The row's own spec, with the passed-in definition preferred over a
        # re-read: `run_task` hands the definition it already loaded, and going
        # back to the store would let a row edited mid-task execute as
        # something other than what was dispatched.
        catalog = definition.get("spec") or _spec_of(recon_id)
        if not catalog:
            return {"verdict": "INVALID_OUTCOME", "produced_by": "recon_adapter",
                    "gate_errors": [f"{recon_id}: no executable spec on the recon — "
                                    "it has been proposed but nothing has said how to run it"]}

        if catalog.get("kind") == "cross_recon":
            return _dispatch_cross_tie(recon_id, legacy, catalog, guidance)

        if catalog.get("kind") == "internal_consistency":
            return _dispatch_internal_consistency(recon_id, legacy, catalog, guidance)

        if catalog.get("kind") == "lag":
            return _dispatch_lag(recon_id, legacy, catalog, guidance)

        if catalog.get("kind") == "per_tender":
            return _dispatch_per_tender(recon_id, legacy, catalog, guidance)

        # Every kind that carries no `tie` has its own branch above, so
        # reaching here with none is a spec the dispatcher cannot execute — a
        # kind nothing has written a path for, or a malformed `tie`. Both fail
        # loudly, naming the row, rather than falling through into the
        # tie-execution code below.
        try:
            tie = executable_tie(catalog)
        except SpecError as e:
            return {"verdict": "INVALID_OUTCOME", "produced_by": "recon_adapter",
                    "gate_errors": [f"{recon_id}: {e}"]}
        if tie is None:
            return {"verdict": "INVALID_OUTCOME", "produced_by": "recon_adapter",
                    "gate_errors": [f"{recon_id}: kind {catalog.get('kind')!r} "
                                    f"has no dispatch path"]}

        prework = _prework_hypotheses(legacy, catalog)
        hypotheses = _active_hypotheses(prework)

        packet = assemble_tie_packet(
            tie_id=legacy, attempt=1, tie=tie, sheets=catalog.get("sheets", []),
            guidance=" ".join(s for s in [guidance, catalog.get("guidance_hint", "")] if s),
            case_map={"files": list(FILE_NAMES.values())},
            active_hypotheses=hypotheses, hints_in_scope=[], answers=[],
            findings=_wake_context(recon_id, _related_recons(catalog)))
        result = run_subA(
            packet,
            worker_fn=lambda p, c, h: suba_tie_ai.diagnose_tie_llm(p, c, h, case_id=case_id),
            cellstore=cs, active_hypotheses=hypotheses,
            reexecute_fn=_reexecute_for(tie))
        out = result.outcome.as_dict()
        out["gate"] = _gate_detail(result, reexecuted=True)

        # A hypothesis is a claim about the BOOKS, not about this run, so it
        # promotes to case knowledge (R-46) rather than dying with the
        # dispatch that formed it. Routed through `recon_working_notes` so
        # `promote_notes` remains the one writer of `case_state_working_notes`.
        for h in prework:
            if _already_known(h["id"]):
                continue
            out.setdefault("recon_working_notes", []).append({
                "scope": "case",
                "note_type": "hypothesis",
                "pointed_id": [recon_id],
                "content": f"{h['id']} ({h['support']}): {h['statement']} "
                           f"Netting days: {', '.join(h['days'])}.",
                "residual_gap": 0.0,
            })
        return out

    return worker
