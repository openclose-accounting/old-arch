"""recon_adapter.py — OBSERVE, the task tools, the agent-recon-gate, and
SUBMIT for agent-recon's task loop (`reAct.md` § 9.1–§ 9.7). Paired with
`agent_recon.py`, which owns the THINK/ACT loop itself.

This module is the current and only recon adapter — an earlier generation
(same name, measures/roles based) is archived in full at
`archive/backend/agents-legacy-v2/recon_adapter.py`; nothing live imports it.
Most of the actual work — proposing, running the code phases, running a
batch — is the pure functions T5/T6/T9 built (`phase0.py`, `rules.py`,
`batches.py`); this module is the OBSERVE assembly, the thin task-tool
wrappers around them, the gate, and the submission, not a second copy of
that logic.

**"Promote notes" (T11's own wording, carried over from the archived
generation's SUBMIT step) does not apply here as a separate step.** That
design collected `recon_working_notes` in memory across a task and filtered
case-knowledge from run-narrative only at submit time, because nothing was
durable until then. Here `append-note` (the task tool below) writes straight
to `append_note_accrued` the moment it is called — there is nothing left
in memory to filter. Promotion already happened at write time.
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field

from store.port import NotFound
from value_recon import batch_tools as batch_tools_mod
from value_recon import params as params_mod
from value_recon import phase0
from value_recon import rules as rules_mod
from value_recon import verdict as verdict_mod
from value_recon.batches import start_batches as _start_batches


# ============================================================== OBSERVE =====

def _plan_entry_for(store, case_id: str, rel_id: str) -> dict | None:
    for pid in store.list_ids("recon_plan", case_id=case_id):
        entry = store.read("recon_plan", case_id=case_id, id=pid)
        if entry.get("file_relationship_id") == rel_id:
            return entry
    return None


def _case_period(store, case_id: str) -> dict:
    try:
        meta = store.read("case_metadata", case_id=case_id)
    except NotFound:
        return {"start": None, "end": None}
    return {"start": meta.get("period_start"), "end": meta.get("period_end")}


def _file_names(store, case_id: str) -> dict:
    out = {}
    for fid in store.list_ids("file_profiles", case_id=case_id):
        profile = store.read("file_profiles", case_id=case_id, id=fid)
        out[fid] = profile.get("filename")
    return out


def _files_view(store, case_id: str) -> list[dict]:
    """Every file on the case: its sheets, row counts and header-row keys —
    from `case_all_transactions`, not the workbook (`reAct.md` § 9.2).

    `profiled` costs no extra read: `file_profiles` already carries
    `p1_1_fidelity_id`/`p1_2_schema_id` as the FK pointers to its own p1
    output (`001_init.sql`, B7), and this function reads that row for every
    file already. Reporting the two as one bool here is the same fact
    `_has_p1_output` re-derives with two more store reads later — surfacing
    it up front is what lets the model call `ensure-file-profiled` BEFORE
    it tries `get-fidelity-snapshot`, instead of discovering the gap only
    as a refusal."""
    try:
        txns = store.read("case_all_transactions", case_id=case_id).get("records") or []
    except NotFound:
        txns = []
    by_file_sheet: dict[tuple, list] = {}
    for t in txns:
        by_file_sheet.setdefault((t["file_id"], t["sheet"]), []).append(t)

    out = []
    for fid in store.list_ids("file_profiles", case_id=case_id):
        profile = store.read("file_profiles", case_id=case_id, id=fid)
        sheets = []
        for sheet in profile.get("sheets") or []:
            rows = by_file_sheet.get((fid, sheet), [])
            headers: set = set()
            for r in rows:
                headers.update((r.get("columns") or {}).keys())
            sheets.append({"sheet": sheet, "rows": len(rows), "headers": sorted(headers)})
        profiled = bool(
            (profile.get("p1_1_fidelity_id") and profile.get("p1_2_schema_id"))
            or (
                profile.get("source_type") == "pdf"
                and profile.get("processing_status") == "imported"
                and profile.get("canonical_document_id")
            )
        )
        out.append({"file_id": fid, "name": profile.get("filename"), "profiled": profiled,
                   "sheets": sheets})
    return out


def _file_profile_detail(store, case_id: str, file_id: str) -> dict:
    """`get-file-profile`'s tool result: the `file_profiles` row, plus WHEN it
    was actually last profiled. `file_profiles.uploaded_at` is upload time,
    not profiling time, and nothing else on that row says when p1 last ran —
    `p1_1_fidelity.created_at` is the real one. One extra read, only on
    explicit request (this tool is read-budgeted already), rather than
    folded into `_files_view`'s per-turn OBSERVE payload."""
    profile = store.read("file_profiles", case_id=case_id, id=file_id)
    fid_id, _ = _p1_ids(store, case_id, file_id)
    profiled_at = None
    if fid_id:
        try:
            profiled_at = store.read("p1_1_fidelity", case_id=case_id, id=fid_id).get("created_at")
        except NotFound:
            pass
    return {**profile, "profiled_at": profiled_at}


def _rejected_since_latest_run(repo, case_id: str, rel_id: str, latest: dict | None) -> int:
    """`rejected_pairs` carries no run number of its own — the best signal
    available is its `created_at` against the latest run's, so this is a
    timestamp comparison, not an exact run linkage."""
    pairs = repo.rejected_pairs(case_id, rel_id)
    if latest is None:
        return len(pairs)
    return sum(1 for p in pairs if p.get("created_at", "") >= latest.get("created_at", ""))


def _relationship_view(store, repo, case_id: str, rel_id: str) -> dict:
    rel = repo.get_relationship(case_id, rel_id)
    plan_entry = _plan_entry_for(store, case_id, rel_id)
    runs = rel.get("runs") or []
    latest = max(runs, key=lambda r: r["run"]) if runs else None
    live = repo.live_matches(case_id, rel_id)
    unmatched = repo.unmatched(case_id, rel_id)
    unmatched_counts = {"lhs": 0, "rhs": 0}
    for u in unmatched:
        unmatched_counts[u["side"]] += 1

    names = _file_names(store, case_id)

    def _side(side_files):
        return [{"file_id": f["file_id"], "name": names.get(f["file_id"]),
                 "sheets": f["sheets"]} for f in side_files]

    return {
        "relationship_id": rel_id,
        "about": (plan_entry or {}).get("about"),
        "lhs": _side(rel["lhs"]), "rhs": _side(rel["rhs"]),
        "params": rel["params"],
        "phase": (plan_entry or {}).get("phase"),
        "latest_run": ({"run": latest["run"], "exit": (latest.get("gate") or {}).get("exit"),
                        "batches": latest["batches"]} if latest else None),
        "verdict": verdict_mod.verdict(repo, case_id, rel_id),
        "matched": len(live),
        "unmatched": unmatched_counts,
        "pending_review": sum(1 for m in live if m.get("review") == "pending"),
        "rejected_since_latest_run": _rejected_since_latest_run(repo, case_id, rel_id, latest),
        "ambiguous": len(repo.ambiguous_flags(case_id, rel_id)),
    }


def _latest_approval(store, case_id: str) -> dict:
    """The latest `plan_approval` or `match_review` question on the case —
    there is no `task_id` column on `questions` to scope this more tightly
    than `phase0.propose_plan`'s own R-99 dedup check already does."""
    rows = [store.read("questions", case_id=case_id, id=qid)
           for qid in store.list_ids("questions", case_id=case_id)]
    relevant = sorted((r for r in rows if r.get("kind") in ("plan_approval", "match_review")),
                     key=lambda r: phase0._q_ordinal(r["id"]))
    if not relevant:
        return {"state": "none", "question_id": None, "their_answer": None}
    latest = relevant[-1]
    answer = latest.get("answer")
    if answer is None:
        return {"state": "awaiting", "question_id": latest["id"], "their_answer": None}
    verdict_word = answer.get("verdict")
    state = "approved" if verdict_word == "approved" else "amended" if verdict_word else "answered"
    return {"state": state, "question_id": latest["id"], "their_answer": answer.get("text")}


def _questions_answered(store, repo, case_id: str, task_id: str) -> list[dict]:
    """The answered question set(s) this task raised, handed back RAW (`R-130`).

    Two rules in one function, and the second is the load-bearing one.

    **Raw** — `answer` is the human's text exactly as it arrived, and `question`
    is the orch's wording exactly as it was asked. Nothing is summarised, which
    is structural rather than instructed: this is code, and code cannot
    paraphrase.

    **Unmapped** — there is deliberately no field saying which answer settles
    which problem. `raised_by` names the raise, not the problem inside it.
    Working that out is agent-recon's own job (`R-133`), and an orch that
    pre-mapped would be deciding what an answer resolves, which is a judgement
    about the case and not this layer's to make (§ 14).
    """
    mine = {n["id"] for n in repo.get_case_state_working_notes(case_id, task_id=task_id)
            if n.get("note_type") == "question_request"}
    if not mine:
        return []
    out = []
    for qid in store.list_ids("questions", case_id=case_id):
        q = store.read("questions", case_id=case_id, id=qid)
        raised = {r.get("ref_id") for r in (q.get("raised_by") or [])
                  if r.get("ref_type") == "working-note"}
        if not (raised & mine):
            continue
        answer = q.get("answer") or {}
        if q.get("status") != "answered":
            continue
        out.append({
            "question_id": qid,
            "kind": q.get("kind"),
            "question": q.get("question"),
            "answer": answer.get("text"),
            "verdict": answer.get("verdict"),
            "answered_at": answer.get("answered_at"),
            "raised_by": q.get("raised_by") or [],
            "blocks": q.get("blocks") or [],
        })
    # The orch's assembly order, which `questions` ids already carry: one
    # `ask_user` call mints them in sequence (`R-128`), so q-04 before q-05 is
    # "a then b" as the orch chose it, not an accident of when rows landed.
    return sorted(out, key=lambda r: phase0._q_ordinal(r["question_id"]))


def observe(store, repo, case_id: str, *, task_id: str, gap_id: str, dispatch: str,
           requested: list[str]) -> dict:
    """`reAct.md` § 9.2. Assembled by code, every pass — no LLM call, no
    read budget spent."""
    try:
        notes = store.read("append_note_accrued", case_id=case_id) or []
    except NotFound:
        notes = []
    plan = [store.read("recon_plan", case_id=case_id, id=pid)
           for pid in store.list_ids("recon_plan", case_id=case_id)]
    return {
        "task_id": task_id,
        "gap_id": gap_id,
        "orch_guidance": dispatch,
        "case_period": _case_period(store, case_id),
        "requested": list(requested),
        "relationships": [_relationship_view(store, repo, case_id, rid) for rid in requested],
        "plan": plan,
        "files": _files_view(store, case_id),
        "approval": _latest_approval(store, case_id),
        # MANDATORY, [] when empty — the same rule as `append_notes` (R-106): an
        # absent block and an empty block must never be confusable.
        #
        # NOT the same block as `approval`, and they must not be merged.
        # `approval` is where THIS TASK'S OWN plan proposal stands — a workflow
        # position. This is what the human said, verbatim, about the questions
        # this task raised (R-130).
        "questions_answered": _questions_answered(store, repo, case_id, task_id),
        "append_notes": notes,
    }


# ============================================================ task tools =====

def _query_relationships(store, repo, case_id: str) -> list[dict]:
    report = repo.report(case_id)
    rels = report.get("relationships") or []
    out = []
    for r in rels:
        out.append({**r, "verdict": verdict_mod.verdict(repo, case_id, r["id"])})
    return out


def _query_matches(repo, case_id: str, rel_id: str, *, status=None, review=None,
                   reason=None, by_entity=None) -> list[dict]:
    live = repo.live_matches(case_id, rel_id)
    if status is not None and status != "live":
        return []  # `live_matches` is the only listing this repo exposes
    out = live
    if review is not None:
        out = [m for m in out if m.get("review") == review]
    if reason is not None:
        out = [m for m in out if m.get("reason") == reason]
    if by_entity is not None:
        out = [m for m in out if m.get("by_entity") == by_entity]
    return out


def _p1_ids(store, case_id: str, file_id: str) -> tuple[str | None, str | None]:
    """`(p1_1_fidelity_id, p1_2_schema_id)` for this file, or `(None, None)`.

    `p1_1_fidelity`/`p1_2_schema` are keyed by their OWN generated id
    (`fid-NNN`/`sch-NNN` — `db_runner._store_p1`'s `rid = f"{prefix}-{seq}"`),
    never by `file_id`. `file_profiles.p1_1_fidelity_id`/`p1_2_schema_id` are
    the only pointers to them; reading either table with `id=file_id`
    directly (what both callers below did before this) matches nothing on
    either store backend, ever — a perfectly profiled file would still
    report "no p1 output" forever."""
    try:
        profile = store.read("file_profiles", case_id=case_id, id=file_id)
    except NotFound:
        return None, None
    return profile.get("p1_1_fidelity_id"), profile.get("p1_2_schema_id")


def _get_fidelity_snapshot(store, case_id: str, file_id: str, sheet: str, *,
                          from_row: int = 0) -> dict:
    """~20 sample rows of one sheet, bounded on both axes (`R-96`): 20 rows
    from `from_row`, columns capped at 30.

    Reads `case_all_transactions`, NOT the raw `p1_1_fidelity`/`p1_2_schema`
    payload. This used to re-derive rows independently from those two
    tables' cell/table structure — but that structure is genuinely
    complicated (a table's `data_rows` is only the FIRST and LAST cell of
    its range, not a literal row list; hidden rows, blank-row gaps and
    truncation cutoffs all need resolving on top of that — see
    `p1-sheet-extractor/docs.md`, several rounds of real fixes), and
    `pipeline/rows.py::build_rows` already resolves all of it correctly,
    once, into `case_all_transactions` — one row per resolved transaction,
    with a `columns` dict of header-name -> value. Reading THAT here, the
    same table `_relationship_view`/`_check_scope` already read elsewhere in
    this module, means there is one place that understands p1's raw shape,
    not two independent readers that can silently drift apart (`params.py`'s
    own docstring makes the identical argument about a schema kept in two
    copies).

    Refuses on `no p1 output` only when the file has never been profiled at
    all (`_has_p1_output`) — a specific, actionable signal telling the model
    to call `ensure-file-profiled` first. A profiled file whose sheet simply
    resolved no rows (a header-only sheet, or one p1 could not map any table
    on) is a different, honest state: `rows: []`, not a refusal.
    """
    if not _has_p1_output(store, case_id, file_id):
        return {"refused": f"no p1 output for {file_id!r}"}
    try:
        txns = store.read("case_all_transactions", case_id=case_id).get("records") or []
    except NotFound:
        txns = []
    sheet_rows = sorted(
        (t for t in txns if t.get("file_id") == file_id and t.get("sheet") == sheet
         and (t.get("source_row") or 0) >= from_row),
        key=lambda t: t.get("source_row") or 0)
    page = sheet_rows[:20]
    columns = sorted({c for t in page for c in (t.get("columns") or {}).keys()})[:30]
    out_rows = [{"source_row": t.get("source_row"),
                **{c: (t.get("columns") or {}).get(c) for c in columns}} for t in page]
    return {"file_id": file_id, "sheet": sheet, "rows": out_rows,
           "columns_shown": len(columns)}


class ProfileBudget:
    """`ensure_file_profiled`'s own pool — separate from the task's read/tool-
    call budgets (`agent_recon._MAX_READS`/`_MAX_TOOL_CALLS`), for the same
    reason `recon_adapter.ProfileBudget` gives: p1 is one LLM call per sheet,
    so how many of this task's files happen to need it is not the task's
    fault and not its business."""

    def __init__(self, limit: int = 2):
        self.limit = limit
        self.used = 0

    def spend(self) -> bool:
        if self.used >= self.limit:
            return False
        self.used += 1
        return True


def _has_p1_output(store, case_id: str, file_id: str) -> bool:
    """Same lookup `_get_fidelity_snapshot` makes before it refuses — reused
    here so "is this file profiled" and "why did that refusal happen" can
    never disagree."""
    profile = store.read("file_profiles", case_id=case_id, id=file_id)
    if (
        profile.get("source_type") == "pdf"
        and profile.get("processing_status") == "imported"
        and profile.get("canonical_document_id")
    ):
        return True
    fid_id, sch_id = profile.get("p1_1_fidelity_id"), profile.get("p1_2_schema_id")
    if not fid_id or not sch_id:
        return False
    try:
        store.read("p1_1_fidelity", case_id=case_id, id=fid_id)
        store.read("p1_2_schema", case_id=case_id, id=sch_id)
    except NotFound:
        return False
    return True


def ensure_file_profiled(store, case_id: str, file_id: str, *, budget: ProfileBudget,
                         failed_profiles: set, by_entity: str, session: str) -> dict:
    """A real freshness check, and — when a file has never been profiled or
    its bytes have changed since — actually running Phase 1, instead of only
    reporting that it should be run.

    This used to be a hardcoded stub (`{"status": "not_stale", ...}`) that
    could not tell an unprofiled file from a fresh one, so a relationship
    proposal over an unprofiled file could only fail opaquely at
    `get-fidelity-snapshot`, deep into the task's read budget, with nothing
    able to fix it. This is the one place in the loop that can.

    `failed_profiles` is per-task, per-file memory `ProfileBudget` does not
    have: the budget is a blind counter, so nothing stopped a model from
    spending its whole pool retrying the one file that will never profile
    successfully. A file already in this set refuses immediately, without
    touching the budget again — and the failure that put it there is also
    written as a durable `append-note` (below), so a LATER task — with no
    conversation history of this one — still sees "this file already failed
    profiling" instead of re-discovering it from a blank slate.
    """
    import hashlib

    from pipeline.db_runner import fetch_workbook, run_p1_for_file  # noqa: PLC0415

    try:
        profile = store.read("file_profiles", case_id=case_id, id=file_id)
    except NotFound:
        return {"file_id": file_id, "status": "no_such_file", "fresh": False}

    if profile.get("source_type") == "pdf":
        fresh = profile.get("processing_status") == "imported" and bool(
            profile.get("canonical_document_id")
        )
        return {
            "file_id": file_id,
            "status": "already_fresh" if fresh else "document_not_ready",
            "fresh": fresh,
        }

    if file_id in failed_profiles:
        return {"file_id": file_id, "status": "already_failed_this_task", "fresh": False,
               "note": "extraction already failed once for this file, this task — "
                       "retrying will not fix a code or data problem by itself. See "
                       "the append-note that failure wrote (get-working-notes / "
                       "get-append-note-accrued) and escalate — amend-plan "
                       "missing_document, or report it — rather than spending more "
                       "budget on the same file."}

    try:
        _, blob = fetch_workbook(store, case_id=case_id, file_id=file_id)
    except Exception:
        # A profile with no workbook behind it. Reported, not raised — an
        # unuploaded file is a state the task should hear about and route
        # around, not a crash mid-task.
        return {"file_id": file_id, "status": "source_missing", "fresh": False}

    current_hash = hashlib.sha256(blob).hexdigest()
    stale = current_hash != profile.get("content_hash")
    if not stale and _has_p1_output(store, case_id, file_id):
        return {"file_id": file_id, "status": "already_fresh", "fresh": True}

    if not budget.spend():
        # Exhaustion reports upward; it does not abort.
        return {"file_id": file_id, "status": "profiling_budget_spent", "fresh": False}

    try:
        run_p1_for_file(store, case_id=case_id, file_id=file_id)
    except Exception as e:
        failed_profiles.add(file_id)
        _append_note(
            store, case_id, appended_to=[{"ref_type": "file", "ref_id": file_id}],
            type="correction",
            message=f"file-profiling (p1) failed for {file_id}: {type(e).__name__}: {e}",
            by_entity=by_entity, session=session)
        return {"file_id": file_id, "status": "extraction_failed", "fresh": False,
               "error": f"{type(e).__name__}: {e}"}

    if stale:
        store.write("file_profiles", {**profile, "content_hash": current_hash},
                    case_id=case_id, by_entity="system", id=file_id)

    return {"file_id": file_id, "status": "reprofiled",
           "fresh": _has_p1_output(store, case_id, file_id)}


def _amend_plan(store, case_id: str, entries: list[dict], *, by_entity: str) -> dict:
    """Attach agent rationale without allowing an agent decision.

    Plan approval, waiver, and missing-document states are human decisions.
    The old adapter accepted all four phases and therefore let a model mutate
    coverage policy directly.  Keep the tool for backward-compatible prompts,
    but make state transitions an explicit refusal; a caller can still attach
    rationale without changing the phase.
    """
    applied, refused = [], []
    for e in entries or []:
        pid = e.get("plan_id") or e.get("recon_id")
        phase = e.get("phase")
        try:
            entry = store.read("recon_plan", case_id=case_id, id=pid)
        except NotFound:
            refused.append({"plan_id": pid, "reason": "no such plan entry"})
            continue
        if phase is not None and phase != entry.get("phase"):
            refused.append({
                "plan_id": pid,
                "reason": "human_review_required: agent cannot change plan phase",
                "requested_phase": phase,
            })
            continue
        if e.get("rationale") is not None:
            entry["rationale"] = e["rationale"]
            store.write("recon_plan", entry, case_id=case_id, id=pid,
                        by_entity=batch_tools_mod._bare_entity(by_entity))
            applied.append(pid)
        elif phase is not None:
            refused.append({"plan_id": pid, "reason": "no rationale supplied"})
    return {"applied": applied, "refused": refused}


def _add_case_state_working_note(repo, case_id: str, task_id: str, *, note_type: str,
                                 pointed_id: list[dict] | None = None,
                                 hypothesis: str | None = None,
                                 findings: list[str] | None = None,
                                 question_id: str | None = None,
                                 interpretation: str | None = None,
                                 question: str | None = None,
                                 why_blocking: str | None = None,
                                 residual_gap: str | None = None,
                                 by_entity: str, session: str) -> dict:
    """The task tool behind `add-case-state-working-note` (`reAct.md` § 9.5).
    Tags every note with `{ref_type:"task", ref_id:task_id}` so `checkout`
    (below) can find "this task's own notes" without scanning the whole
    case — and, for a `question_request`, so the hand-back knows which task
    to redispatch when the answers land (`R-135`).
    """
    pointed = list(pointed_id or [])
    pointed.append({"ref_type": "task", "ref_id": task_id})
    if note_type == "hypothesis":
        content = {"hypothesis": hypothesis, "findings": findings or [],
                  "residual_gap": residual_gap}
    elif note_type == "question_request":
        # The raise (R-126). It carries no `question_id`, and cannot: it PRECEDES
        # any question, so there is nothing to point at yet. That is the whole
        # difference from `user_question`, which is the opposite direction.
        if not (question or "").strip():
            raise ValueError("a question_request note needs a `question`")
        content = {"question": question.strip(),
                  "why_blocking": (why_blocking or "").strip()
                                   or "not stated by the agent",
                  "residual_gap": residual_gap}
    else:
        content = {"question_id": question_id, "interpretation": interpretation,
                  "residual_gap": residual_gap}
    wid = repo.add_case_state_working_note(case_id, note_type=note_type, pointed_id=pointed,
                                           content=content, by_entity=by_entity,
                                           session=session)
    return {"id": wid}


def _append_note(store, case_id: str, *, appended_to, type, message,
                 empirical_evidence=None, by_entity: str, session: str) -> dict:
    existing = store.read("append_note_accrued", case_id=case_id)
    nums = [int(n["append_note_id"].split("-", 1)[1]) for n in existing
           if str(n.get("append_note_id", "")).startswith("note-")]
    note_id = f"note-{(max(nums) + 1) if nums else 1:03d}"
    store.append("append_note_accrued", {
        "append_note_id": note_id, "session_id": session, "appended_to": appended_to,
        "type": type, "message": message, "empirical_evidence": empirical_evidence or [],
        "status": "current",
    }, case_id=case_id, by_entity=batch_tools_mod._bare_entity(by_entity), id=note_id,
       session=session)
    return {"id": note_id}


def task_tools(store, repo, case_id: str, *, task_id: str, session: str, by_entity: str,
              failed_this_task: set, batch_complete_fn=None,
              profile_budget: ProfileBudget | None = None,
              failed_profiles: set | None = None) -> dict:
    """`{name: callable(**args)}`, snake_case keys — `agent_recon.py` converts
    the model's hyphenated tool names before dispatch, same as `batches.py`
    does for the batch tools.

    `profile_budget` is one pool for the whole task — every file this task
    touches shares it, so a task with several unprofiled files cannot spend
    the p1 budget of a task that has none. Sized here, when the caller does
    not pass one, from what this case actually needs rather than a guessed
    constant: `ensure_file_profiled` only spends the budget on a file that
    is not `already_fresh` (`_has_p1_output` is checked BEFORE `budget.spend()`,
    `recon_adapter.py`'s own `ensure_file_profiled`), so counting today's
    `profiled: false` files is the exact number of files this task can
    legitimately need to spend on — not a ceiling that happens to be smaller
    than an ordinary case's file count. `+ 1` covers the one case that count
    misses: a file OBSERVE reported `profiled: true` for, that changed since
    (stale by content hash) and needs a re-profile the flag can't see coming.
    A genuinely large case is still bounded — every call here also counts
    against `_MAX_TOOL_CALLS`, same as any other tool call.

    `failed_profiles` is `profile_budget`'s companion, not a duplicate of it:
    the budget bounds HOW MANY spends a task gets; this bounds WHICH files it
    is allowed to keep re-spending on. A blind counter cannot tell "four
    different files, each tried once" from "one broken file, retried four
    times" — this can, per file, within this task."""
    if profile_budget is None:
        needs_profiling = sum(1 for f in _files_view(store, case_id) if not f["profiled"])
        profile_budget = ProfileBudget(limit=needs_profiling + 1)
    if failed_profiles is None:
        failed_profiles = set()
    return {
        # reads
        "get_relationship": lambda relationship_id: repo.get_relationship(case_id, relationship_id),
        "query_relationships": lambda: _query_relationships(store, repo, case_id),
        "get_recon_plan": lambda: [store.read("recon_plan", case_id=case_id, id=pid)
                                   for pid in store.list_ids("recon_plan", case_id=case_id)],
        "query_matches": lambda relationship_id, status=None, review=None, reason=None,
                                by_entity=None: _query_matches(
            repo, case_id, relationship_id, status=status, review=review, reason=reason,
            by_entity=by_entity),
        "query_unmatched": lambda relationship_id: repo.unmatched(case_id, relationship_id),
        "get_file_profile": lambda file_id: _file_profile_detail(store, case_id, file_id),
        "get_fidelity_snapshot": lambda file_id, sheet, from_row=0: _get_fidelity_snapshot(
            store, case_id, file_id, sheet, from_row=from_row),
        "get_working_notes": lambda: repo.get_case_state_working_notes(case_id),
        "get_append_note_accrued": lambda: store.read("append_note_accrued", case_id=case_id),

        # writes. `recon_plan`/`questions` are writable by the bare entity kind
        # only (`layout.py`) — the instance suffix (`agent-recon-001`) is what
        # `recon_repo` records on a match, not what the bucket guard checks.
        "propose_relationship": lambda **kw: phase0.propose_relationship(
            store, case_id, by_entity=batch_tools_mod._bare_entity(by_entity), **kw),
        "propose_plan": lambda **kw: phase0.propose_plan(
            store, case_id, session=session,
            by_entity=batch_tools_mod._bare_entity(by_entity), **kw),
        "amend_plan": lambda entries: _amend_plan(store, case_id, entries, by_entity=by_entity),
        "run_rules": lambda relationship_id: rules_mod.run_rules(
            store, repo, case_id, relationship_id, session=session,
            failed_this_task=failed_this_task),
        "start_batches": lambda relationship_id: _start_batches(
            store, repo, case_id, relationship_id, by_entity=by_entity,
            complete_fn=batch_complete_fn, session=session),
        "ensure_file_profiled": lambda file_id: ensure_file_profiled(
            store, case_id, file_id, budget=profile_budget, failed_profiles=failed_profiles,
            by_entity=by_entity, session=session),
        "append_note": lambda **kw: _append_note(
            store, case_id, by_entity=by_entity, session=session, **kw),
        "add_case_state_working_note": lambda **kw: _add_case_state_working_note(
            repo, case_id, task_id, by_entity=by_entity, session=session, **kw),
    }


# =================================================================== gate =====

def _run_rows_retired(repo, case_id: str, rel_id: str, run: int) -> set:
    return {r["transaction_id"] for r in repo.get_run_rows(case_id, rel_id, run)
           if r.get("retired")}


def _check_completeness(store, repo, case_id: str, rel_id: str) -> list[str]:
    rel = repo.get_relationship(case_id, rel_id)
    runs = rel.get("runs") or []
    latest = max(runs, key=lambda r: r["run"]) if runs else None
    if latest is None or latest.get("gate") is None:
        return [f"{rel_id}: no finished run"]
    retired = _run_rows_retired(repo, case_id, rel_id, latest["run"])
    unresolved = [u for u in repo.unmatched(case_id, rel_id)
                 if u["transaction_id"] not in retired]
    if unresolved:
        return [f"{rel_id}: {len(unresolved)} unmatched, non-retired row(s)"]
    return []


def _check_run_gate(repo, case_id: str, rel_id: str) -> list[str]:
    rel = repo.get_relationship(case_id, rel_id)
    runs = rel.get("runs") or []
    latest = max(runs, key=lambda r: r["run"]) if runs else None
    if latest is None:
        return []
    gate = latest.get("gate")
    if gate is not None and gate.get("exit") == "forced_invalid_outcome":
        return [f"{rel_id}: run {latest['run']}'s gate is forced_invalid_outcome"]
    return []


def _check_scope(store, repo, case_id: str, rel_id: str, case_period: dict) -> list[str]:
    if not case_period.get("start") or not case_period.get("end"):
        return []
    rel = repo.get_relationship(case_id, rel_id)
    params = rel["params"]
    date_field = params_mod._date_field(params)
    if date_field is None:
        return []
    try:
        txns = store.read("case_all_transactions", case_id=case_id).get("records") or []
    except NotFound:
        txns = []
    by_id = {t["transaction_id"]: t for t in txns}
    start = _dt.date.fromisoformat(case_period["start"])
    end = _dt.date.fromisoformat(case_period["end"])
    errors = []
    for m in repo.live_matches(case_id, rel_id):
        for mem in m.get("members") or []:
            txn = by_id.get(mem["transaction_id"])
            if txn is None:
                continue
            d = params_mod.date(txn, params)
            if d is not None and not (start <= d <= end):
                errors.append(f"{m['id']}: {mem['transaction_id']}'s date {d} is outside "
                              f"the case period {case_period['start']}..{case_period['end']}")
    return errors


def _open_plan_approval(store, case_id: str) -> dict | None:
    """An unanswered `plan_approval` question — checked directly against
    `answer`, not `_latest_approval`'s display state: a `match_review`
    question that is still technically open but whose matches have all
    since been resolved must not block a later task (that resolution is
    T14's job, on its own schedule, and the gate's block on REVIEW is
    decided from `live_matches` directly, in `agent_recon_gate` below)."""
    rows = [store.read("questions", case_id=case_id, id=qid)
           for qid in store.list_ids("questions", case_id=case_id)]
    open_ones = sorted((r for r in rows if r.get("kind") == "plan_approval"
                       and r.get("answer") is None),
                      key=lambda r: phase0._q_ordinal(r["id"]))
    return open_ones[-1] if open_ones else None


def _unasked_question_request(store, repo, case_id: str, task_id: str) -> dict | None:
    """This task's most recent `question_request` note that the orch has not yet
    turned into a question (`R-127`).

    "Not yet asked" is decided from the `questions` side: a question carrying this
    note in `raised_by` means the orch has assembled it. Checked against
    `raised_by` rather than against anything on the note because the note is
    append-only and nobody may edit it to mark it consumed — which is also why
    this is safe to run on every gate pass.
    """
    notes = [n for n in repo.get_case_state_working_notes(case_id, task_id=task_id)
             if n.get("note_type") == "question_request"]
    if not notes:
        return None
    asked: set[str] = set()
    for qid in store.list_ids("questions", case_id=case_id):
        q = store.read("questions", case_id=case_id, id=qid)
        for r in q.get("raised_by") or []:
            if r.get("ref_type") == "working-note":
                asked.add(r.get("ref_id"))
    pending = [n for n in notes if n["id"] not in asked]
    return pending[-1] if pending else None


def _open_match_review_for(store, case_id: str, rel_id: str) -> dict | None:
    for qid in store.list_ids("questions", case_id=case_id):
        q = store.read("questions", case_id=case_id, id=qid)
        if q.get("kind") != "match_review" or q.get("answer") is not None:
            continue
        if any(b.get("ref_type") == "file-relationship" and b.get("ref_id") == rel_id
              for b in q.get("blocks") or []):
            return q
    return None


def _next_question_id(store, case_id: str) -> str:
    existing = store.list_ids("questions", case_id=case_id)
    nums = [int(i.split("-", 1)[1]) for i in existing if i.startswith("q-")]
    return f"q-{(max(nums) + 1) if nums else 1:02d}"


def _write_match_review(store, repo, case_id: str, rel_id: str, *, session: str,
                        by_entity: str) -> str:
    """T14's shape, written here because the gate is what discovers the need
    for one (`notes/todo.md` T12 § 4): `question` names the count and the
    relationship, `proposal: null`, `blocks` names the relationship."""
    plan_entry = _plan_entry_for(store, case_id, rel_id)
    pending = sum(1 for m in repo.live_matches(case_id, rel_id) if m.get("review") == "pending")
    about = (plan_entry or {}).get("about") or rel_id
    qid = _next_question_id(store, case_id)
    store.write("questions", {
        "id": qid, "kind": "match_review", "status": "open",
        "question": f"{pending} match(es) on {about} need your review",
        "proposal": None, "session_id": session, "asked_at": None, "answer": None,
        "blocks": [{"ref_type": "file-relationship", "ref_id": rel_id}],
    }, case_id=case_id, by_entity=batch_tools_mod._bare_entity(by_entity), id=qid)
    return qid


def agent_recon_gate(store, repo, case_id: str, requested: list[str], *,
                     session: str, by_entity: str, task_id: str | None = None) -> dict:
    """`reAct.md` § 9.7 — code only, run after the task loop stops calling
    tools. Two named checks (completeness, scope), then the three exits.

    `task_id` is what lets the gate see this task's own `question_request` notes
    (`R-127`). Optional so existing callers and tests keep working; without it
    the raise check is simply skipped, which is the pre-relay behaviour.
    """
    completeness_errors: list[str] = []
    scope_errors: list[str] = []
    run_gate_errors: list[str] = []
    case_period = _case_period(store, case_id)

    for rel_id in requested:
        completeness_errors += _check_completeness(store, repo, case_id, rel_id)
        scope_errors += _check_scope(store, repo, case_id, rel_id, case_period)
        run_gate_errors += _check_run_gate(repo, case_id, rel_id)

    checks = [
        {"check": "completeness", "result": "pass" if not completeness_errors else "fail",
        "errors": completeness_errors},
        {"check": "scope", "result": "pass" if not scope_errors else "fail",
        "errors": scope_errors},
    ]

    if run_gate_errors:
        checks.append({"check": "run-gate", "result": "fail", "errors": run_gate_errors})
        return {"passed": False, "checks": checks}

    open_plan_approval = _open_plan_approval(store, case_id)
    if open_plan_approval is not None:
        return {"passed": True, "checks": checks,
               "blocked_on": {"ref_type": "question", "ref_id": open_plan_approval["id"]}}

    # A raise the orch has not asked yet (R-127). `blocked_on` names the NOTE, not a
    # question, because at this point no question exists — the orch authors it. This
    # is `blocked`, i.e. PASS with a reference (R-98): agent-recon did the only thing
    # it was permitted to do, and calling that a failure would send the orch off to
    # re-plan work that is merely waiting on a human.
    if task_id is not None:
        raise_note = _unasked_question_request(store, repo, case_id, task_id)
        if raise_note is not None:
            content = (raise_note.get("note_content") or [{}])[-1]
            checks.append({
                "check": "question raised for the user",
                "result": "blocked",
                "note": f"{raise_note['id']}: {content.get('question', '')}",
                "errors": [],
            })
            return {"passed": True, "checks": checks,
                   "blocked_on": {"ref_type": "working-note", "ref_id": raise_note["id"]}}

    for rel_id in requested:
        pending = any(m.get("review") == "pending" for m in repo.live_matches(case_id, rel_id))
        if not pending:
            continue
        existing = _open_match_review_for(store, case_id, rel_id)
        qid = existing["id"] if existing is not None else _write_match_review(
            store, repo, case_id, rel_id, session=session, by_entity=by_entity)
        return {"passed": True, "checks": checks,
               "blocked_on": {"ref_type": "question", "ref_id": qid}}

    if completeness_errors or scope_errors:
        return {"passed": False, "checks": checks}

    return {"passed": True, "checks": checks}


def advance_plan_phases(store, repo, case_id: str, requested: list[str]) -> None:
    """"Write the plan phase only when nothing is pending" (T11) —
    `verdict.phase_for` already returns `None` for `PARKED`/`INVALID_OUTCOME`,
    so skipping a `None` is exactly that rule."""
    for rel_id in requested:
        plan_entry = _plan_entry_for(store, case_id, rel_id)
        if plan_entry is None:
            continue
        phase = verdict_mod.phase_for(verdict_mod.verdict(repo, case_id, rel_id))
        if phase is None or plan_entry.get("phase") == phase:
            continue
        plan_entry["phase"] = phase
        store.write("recon_plan", plan_entry, case_id=case_id, id=plan_entry["id"],
                   by_entity="agent-recon")


def checkout(store, repo, case_id: str, *, task_id: str, session: str,
            by_entity: str) -> list[str]:
    """`reAct.md` § 9.3 phase 5 — SUBMIT, promote notes (`R-120`). A
    `hypothesis` working note this task itself wrote (tagged via
    `pointed_id: {ref_type:"task", ref_id:task_id}`) graduates into
    `append_note_accrued` once its latest entry has `residual_gap: null` —
    the agent's own signal that nothing about it is still open. Anything
    still open stays a working note; nothing is discarded. Code only, no
    second model call (`R-95` stays the only one in the task loop)."""
    promoted = []
    for note in repo.get_case_state_working_notes(case_id, task_id=task_id):
        if note.get("note_type") != "hypothesis":
            continue
        content = note.get("note_content") or []
        if not content or content[-1].get("residual_gap") is not None:
            continue
        latest = content[-1]
        appended_to = [p for p in (note.get("pointed_id") or []) if p.get("ref_type") != "task"]
        appended_to.append({"ref_type": "working-note", "ref_id": note["id"]})
        result = _append_note(
            store, case_id, appended_to=appended_to, type="general_note",
            message=latest.get("hypothesis") or "",
            empirical_evidence=latest.get("findings") or [],
            by_entity=by_entity, session=session)
        promoted.append(result["id"])
    return promoted


# ================================================================= submit =====

@dataclass
class Submission:
    task_id: str
    produced: list[dict] = field(default_factory=list)
    gate: dict | None = None

    def as_row(self) -> dict:
        return {"task_id": self.task_id, "produced": self.produced,
               "gate": self.gate or {"passed": False, "checks": []}}
