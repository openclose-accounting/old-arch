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

import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

from pipeline.db_runner import fetch_workbook  # noqa: E402

_MAX_PROFILE_RUNS = 2   # its own pool — NOT drawn from _MAX_TOOL_CALLS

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

    import suba_tie
    import suba_tie_ai
    from assembler import assemble_tie_packet
    from harness import NOT_APPLICABLE, run_subA
    from recon_runtime import FILE_NAMES, TIE_CATALOG, _cellstore, _gate_detail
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

    def worker(recon_id: str, definition: dict, guidance: str, budgets: dict) -> dict:
        legacy = definition.get("_legacy_id") or _legacy_of(recon_id)
        catalog = TIE_CATALOG.get(legacy)
        if catalog is None or catalog.get("tie") is None:
            # Kinds with no Tie (per-tender, lag, cross-recon) have no LLM
            # dispatch path in this build. Report it rather than substituting a
            # deterministic result that would look like a measurement.
            # OPEN: this is a real narrowing of "full harness, not a slice"
            # (agent-task.md hard constraint #3) that isn't named anywhere in
            # agent-task.md itself — cross_tie_resolve/lag/per-tender kinds
            # were already deterministic-only upstream (suba_tie_ai.py's own
            # module docstring scopes it the same way), but forcing
            # INVALID_OUTCOME for them here means assign_task on one of these
            # recon_ids always fails up rather than dispatching. Doesn't block
            # ⑩'s acceptance target (only tie-001..007 need a verdict), but a
            # future objective that assigns xtie-* work will hit this.
            return {"verdict": "INVALID_OUTCOME", "produced_by": "recon_adapter",
                    "gate_errors": [f"{recon_id}: kind {catalog.get('kind') if catalog else '?'} "
                                    f"has no LLM dispatch path in v1"]}

        hypotheses = _prework_hypotheses(legacy, catalog)

        packet = assemble_tie_packet(
            tie_id=legacy, attempt=1, tie=catalog["tie"], sheets=catalog["sheets"],
            guidance=" ".join(s for s in [guidance, catalog.get("guidance_hint", "")] if s),
            case_map={"files": list(FILE_NAMES.values())},
            active_hypotheses=hypotheses, hints_in_scope=[], answers=[])
        result = run_subA(
            packet,
            worker_fn=lambda p, c, h: suba_tie_ai.diagnose_tie_llm(p, c, h, case_id=case_id),
            cellstore=cs, active_hypotheses=hypotheses,
            reexecute_fn=_reexecute_for(catalog.get("tie")))
        out = result.outcome.as_dict()
        out["gate"] = _gate_detail(result)

        # A hypothesis is a claim about the BOOKS, not about this run, so it
        # promotes to case knowledge (R-46) rather than dying with the
        # dispatch that formed it. Routed through `recon_working_notes` so
        # `promote_notes` remains the one writer of `case_state_working_notes`.
        for h in hypotheses:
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
