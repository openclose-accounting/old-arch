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
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

from pipeline.db_runner import fetch_workbook  # noqa: E402

_MAX_PROFILE_RUNS = 2   # its own pool — NOT drawn from _MAX_TOOL_CALLS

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
        passed = self.verdict == "returned"
        check = {"check": "subA gate", "result": "pass" if passed else "fail"}
        if self.gate_errors:
            check["errors"] = list(self.gate_errors)
        return {
            "task_id": self.task_id,
            "produced": self.produced,
            "gate": {"passed": passed, "checks": [check]},
        }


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


def run_task(store, case_id: str, task, *, session: str, worker,
             profiler=None, budget: ProfileBudget | None = None) -> Submission:
    """Execute one orch task and write the submission that wakes the orch.

    `task.recon_ids` are **References** — the adapter takes a recon_id and
    never a copy of the definition (R-43). agent-recon fetches the definition
    itself, so a re-dispatch reads whatever is current.

    `worker(recon_id, definition, guidance, budgets) -> outcome dict` is the
    seam onto the existing runtime. Injected so the boundary is real and
    testable rather than an import.
    """
    budget = budget or ProfileBudget()
    sub = Submission(task_id=task.id)
    notes: list[dict] = []

    for ref in task.recon_ids:
        recon_id = ref["ref_id"]
        definition = store.read("recon_data_definition", case_id=case_id, id=recon_id)

        for file_id in _files_in(definition):
            status = ensure_file_profiled(store, case_id, file_id,
                                          budget=budget, profiler=profiler)
            if status["status"] not in ("already_fresh",):
                sub.profiled.append(f"{file_id}:{status['status']}")

        outcome = _dispatch_once(worker, recon_id, definition, task.dispatch,
                                 budgets={"tool_calls": 30})

        # -- R-45 routing.
        if outcome.get("verdict") == "BUDGET_EXHAUSTED":
            # ONE re-dispatch with a larger budget, carrying partial_call_log
            # so the second attempt starts where the first stopped.
            outcome = _dispatch_once(
                worker, recon_id, definition, task.dispatch,
                budgets={"tool_calls": 60,
                         "partial_call_log": outcome.get("partial_call_log")})
            if outcome.get("verdict") == "BUDGET_EXHAUSTED":
                sub.verdict = "failed"
                sub.gate_errors.append(f"{recon_id}: budget exhausted twice")

        if outcome.get("verdict") == "INVALID_OUTCOME":
            # Fail up IMMEDIATELY, no local retry — the orch needs to know why
            # before it re-plans, so gate_errors travels with the task.
            sub.verdict = "failed"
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

        # The agent-recon-gate: did this recon return a VALID Outcome? Not "do
        # the numbers match" — that is one level down.
        if outcome.get("verdict") not in _VALID_VERDICTS:
            sub.verdict = "failed"
            if not any(recon_id in e for e in sub.gate_errors):
                sub.gate_errors.append(
                    f"{recon_id}: verdict {outcome.get('verdict')!r} is not a valid Outcome")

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
    Postgres never has one. `TIE_CATALOG` is keyed by the legacy id, so every live
    dispatch resolved to `catalog=None` and returned INVALID_OUTCOME without ever
    running a reconciliation. The mapping is total and deterministic, so deriving it
    beats storing a second copy of the id.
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
    from recon_runtime import CROSS_TIE_CATALOG, FILE_NAMES, TIE_CATALOG, _cellstore, _gate_detail
    from residuals import FamilyResidual
    from store.project import _recon_id
    from store.recon_report import build_recon_report
    from verifier import reexecute as verifier_reexecute
    from verifier import resolve_side, verify_tie

    cs = _cellstore(store, case_id)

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
        sibling = TIE_CATALOG.get(catalog.get("pair") or "")
        if sibling is None or sibling.get("tie") is None:
            return []
        try:
            own = _diffs_by_day(catalog["tie"])
            sib = _diffs_by_day(sibling["tie"])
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
            family = TIE_CATALOG.get(legacy_member, {}).get("family", legacy_member)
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
        never had an `id` in the tie catalogue to seed a `recon_data`
        row under, so nothing ever called them from the live path.

        Reads its members' LATEST results directly off `recon_data_results`
        rather than through `recon_data_report`. The view now carries signed
        amounts too, but it is keyed by recon and folds only the latest
        attempt — this needs each member's residuals mapped onto its FAMILY
        (`TIE_CATALOG[member]["family"]`), which is what `net_residuals`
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

        if legacy and legacy.startswith("xtie-"):
            cross_catalog = CROSS_TIE_CATALOG.get(legacy)
            if cross_catalog is None:
                return {"verdict": "INVALID_OUTCOME", "produced_by": "recon_adapter",
                        "gate_errors": [f"{recon_id}: no cross-tie-catalogue entry for {legacy!r}"]}
            return _dispatch_cross_tie(recon_id, legacy, cross_catalog, guidance)

        catalog = TIE_CATALOG.get(legacy)
        if catalog is None:
            return {"verdict": "INVALID_OUTCOME", "produced_by": "recon_adapter",
                    "gate_errors": [f"{recon_id}: no tie-catalogue entry for {legacy!r}"]}

        if catalog.get("kind") == "internal_consistency":
            return _dispatch_internal_consistency(recon_id, legacy, catalog, guidance)

        if catalog.get("kind") == "lag":
            return _dispatch_lag(recon_id, legacy, catalog, guidance)

        if catalog.get("kind") == "per_tender":
            return _dispatch_per_tender(recon_id, legacy, catalog, guidance)

        if catalog.get("tie") is None:
            # Nothing left in TIE_CATALOG reaches this — every kind with a
            # `tie: None` now has its own branch above. Kept as a guard
            # rather than an assert: a future catalogue entry with a new kind
            # and no dispatch written for it yet should fail loudly here
            # rather than falling through to the `tie`-execution code below
            # with `catalog["tie"]` missing.
            return {"verdict": "INVALID_OUTCOME", "produced_by": "recon_adapter",
                    "gate_errors": [f"{recon_id}: kind {catalog.get('kind')} "
                                    f"has no dispatch path in v1"]}

        prework = _prework_hypotheses(legacy, catalog)
        hypotheses = _active_hypotheses(prework)

        packet = assemble_tie_packet(
            tie_id=legacy, attempt=1, tie=catalog["tie"], sheets=catalog["sheets"],
            guidance=" ".join(s for s in [guidance, catalog.get("guidance_hint", "")] if s),
            case_map={"files": list(FILE_NAMES.values())},
            active_hypotheses=hypotheses, hints_in_scope=[], answers=[],
            findings=_wake_context(recon_id, _related_recons(catalog)))
        result = run_subA(
            packet,
            worker_fn=lambda p, c, h: suba_tie_ai.diagnose_tie_llm(p, c, h, case_id=case_id),
            cellstore=cs, active_hypotheses=hypotheses,
            reexecute_fn=_reexecute_for(catalog.get("tie")))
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
