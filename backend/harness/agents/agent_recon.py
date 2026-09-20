"""agent_recon.py — the decider: agent-recon's task loop (`reAct.md` § 9.1–§ 9.7).

This is the only agent-recon in the tree. An earlier generation (measures/roles
based — `propose_recon`, `ensure_measures_assigned`) was superseded by this
module during the value-recon rewrite (T2-T17) and lived alongside it for a
while under the name `value_agent.py`; it is now archived in full at
`archive/backend/agents-legacy-v2/` (`agent_recon.py`, `recon_adapter.py`,
`suba_tie.py`, `suba_tie_ai.py`, `suba_crosstie.py`, `assembler.py`,
`harness.py`) and nothing live imports it. `measure` and `role` are not a
concept anywhere in this file or in `recon_adapter.py` — a relationship names
files and columns directly (`recon_adapter.observe`'s `files` block reports
each file's own header row), not a symbolic measure inventory.

THINK is the only model call in this loop (`R-95`) — the five branches of
§ 9.3, in order, decide whether to propose, ask, run the code phases, start
a batch run, or stop. `start-batches` itself opens its own fresh model
contexts per batch (§ 9.4); those are not turns of THIS loop.

The bare sys.path + bare-import convention below matches its sibling
`recon_adapter.py` and `run.py` itself, which is what actually reaches this
module in the live orch process — never `from harness.agents import ...`.
"""

from __future__ import annotations

import json as _json
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import llm_client  # noqa: E402
import recon_adapter  # noqa: E402
import agent_views  # noqa: E402

_MAX_TOOL_CALLS = 48
_WRAP_UP_MARGIN = 4
_MAX_TURNS = 60

# Two pools instead of one shared `_MAX_READS`. `get-file-profile` and
# `get-fidelity-snapshot` are the actual data-sampling calls a proposal needs
# — several sheets across several files, 20 rows a call — and used to share
# one pool with cheap, code-side orientation reads (`get-relationship`,
# `query-relationships`, ...). A task probing several unprofiled files could
# exhaust the whole pool on orientation before it ever got to sample a row.
# Split so legitimate multi-file, multi-sheet sampling has its own room.
_MAX_ORIENT_READS = 15
_MAX_SAMPLE_READS = 24

_SAMPLE_READ_TOOLS = ("get-file-profile", "get-fidelity-snapshot")
READ_TOOLS = ("get-relationship", "query-relationships", "get-recon-plan", "query-matches",
             "query-unmatched", "get-working-notes", "get-append-note-accrued",
             *_SAMPLE_READ_TOOLS)
WRITE_TOOLS = ("propose-relationship", "propose-plan", "amend-plan", "run-rules",
              "start-batches", "ensure-file-profiled", "append-note",
              "add-case-state-working-note")
TOOL_NAMES = READ_TOOLS + WRITE_TOOLS

_SYSTEM = """You are agent-recon, working the value-reconciliation task loop. The orchestrator handed you ONE gap and a set of relationship ids that may be empty. Every pass you are shown OBSERVE: the requested relationships in full (files, params, phase, latest run, computed verdict, matched/unmatched counts), every plan entry on the case, every file's sheets and header row, the latest plan_approval/match_review question and its answer if any, every question the orchestrator asked on your behalf together with the human's answer verbatim (`questions_answered`), and every case note. You never see a cell — a relationship names files and columns, never rows.

Decide which of these six applies, in this order, and act on the first that does:

1. Nothing proposed yet serves this gap. Check `profiled` on each file in OBSERVE first — `false` means call `ensure-file-profiled` for it before anything else; sampling an unprofiled file only wastes the call. Once profiled, read the file headers (already in OBSERVE) and about 20 sample rows from each side with `get-fidelity-snapshot`, then call `propose-relationship` with `relationship-type: "value"`, side entries shaped as `{"file_id":"file-001","sheets":["Sheet1"]}`, and the params (which column is which, the deltas, the space bounds). You may propose more than one. If `get-fidelity-snapshot` ever refuses with "no p1 output" anyway — the file changed since OBSERVE was built, or `profiled` was stale — call `ensure-file-profiled` for that file and retry the same sheet; do not stop or report the gap as unreconcilable on the strength of one refusal.
2. One or more proposals are waiting to be put to the user. Call `propose-plan` with a summary and the steps, and then stop calling tools — the task ends here. The orchestrator mints the card; the answer reaches you next time in OBSERVE's `approval` block. If you already proposed the same set and it is still open or was just answered, call `propose-plan` again with the identical steps to pick up the outcome.
3. An approved relationship (it has a phase in OBSERVE, not just a proposal) needs a run — it has none yet, a human rejected matches since the latest one, or the latest run failed its gate earlier in this task. Call `run-rules`. It refuses by itself when nothing is actually approved; read the refusal rather than retrying blindly.
4. The latest run has not started Phase 3 (`batches: 0`) and rows are still unmatched. Call `start-batches`. This runs a whole batch loop in a fresh context per batch and returns only when the run ends.
5. Something here can only be settled by the human and you cannot ask them yourself. Call `add-case-state-working-note` with `note-type: question_request`, the `question` and `why-blocking`, then stop calling tools — the task ends here. The orchestrator authors the wording, splits it if it is really several questions, asks them one at a time, and hands you back every question with its answer in OBSERVE's `questions_answered`. This also covers the case where an answer you were already given did NOT resolve the gap: work out for yourself which answer settles which problem, proceed on whatever it did settle, and raise again NARROWER for what it did not — saying what the answer did settle and what is still open. Nothing maps answers to your problems for you; that judgment is yours.
6. Nothing above applies. Stop calling tools. Code runs the gate and decides whether the stop was earned — you do not declare completion yourself, and you never write a verdict.

Coverage you cannot build is worth reporting. A file with nothing on the other side to compare against, or one you had to leave unprofiled this task, is not the same as "nothing to do here" — record the rationale with `amend-plan` or `append-note` and request human review rather than silently changing coverage. The agent may never confirm, waive, or mark a document missing by itself. Nothing checks that every file got a proposal; that is your judgment call to make and to account for, not code's to catch.

When proposing a value relationship, the only accepted `relationship-type` is exactly `"value"` (not `value-reconciliation` or `value_reconciliation`). Side entries must include `file_id` and `sheets`, not a singular `sheet`. Use this canonical parameter shape. It is a schema example, not source data: `columns` maps logical fields to headers per file; `sum-and-compare` names the amount field; `match-within-delta.date` names the date field; `match-exactly` and `show-only` may be empty; and the three space arrays always contain three entries. For an exact date-and-amount comparison use: {"columns":{"amount":{"file-001":"Gross","file-002":"Amount"},"date":{"file-001":"Date","file-002":"Date"}},"sum-and-compare":{"field":"amount","delta-type":"absolute","delta-range":0},"match-exactly":[],"match-within-delta":{"date":{"delta-type":"days","delta-range":0}},"match-by-name":null,"show-only":[],"space-nearest":[1,1,1],"max-days-before":[0,0,0],"max-days-after":[0,0,0],"batch-size":20}. Replace file ids and headers with OBSERVE values. Do not copy source amounts or totals into params; tolerances are policy and code owns arithmetic.

Every message with tool calls needs a plain-text reason alongside them — why this branch, on which relationship. `amend-plan`, `append-note` and `add-case-state-working-note` are available throughout: use `amend-plan` only to attach rationale or request a human decision; it cannot change a plan's approval, waiver, or missing-document state. Use `append-note` to record something worth every later run knowing (a settlement lag, a confirmed alias), and `add-case-state-working-note` for a hypothesis that is still being tested, your interpretation of a queued question, or a `question_request` for the human — set `residual-gap` to `null` only once nothing about it is still open; a fully-resolved hypothesis is promoted to a case note automatically when the task ends."""

_TOOLS = [
    {"type": "function", "function": {
        "name": "get-relationship",
        "description": "One relationship in full: files, params, every run with its gate.",
        "parameters": {"type": "object", "properties": {
            "relationship-id": {"type": "string"}}, "required": ["relationship-id"]}}},
    {"type": "function", "function": {
        "name": "query-relationships",
        "description": "Every relationship on the case with its phase, computed verdict, "
                       "and matched/unmatched/pending-review counts.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "get-recon-plan",
        "description": "Every plan entry, with its proposal while proposed.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "query-matches",
        "description": "recon_data entries for one relationship, filtered by status, "
                       "review, reason or by-entity.",
        "parameters": {"type": "object", "properties": {
            "relationship-id": {"type": "string"},
            "status": {"type": "string"}, "review": {"type": "string"},
            "reason": {"type": "string"}, "by-entity": {"type": "string"}},
            "required": ["relationship-id"]}}},
    {"type": "function", "function": {
        "name": "query-unmatched",
        "description": "The unmatched rows of one relationship, per side.",
        "parameters": {"type": "object", "properties": {
            "relationship-id": {"type": "string"}}, "required": ["relationship-id"]}}},
    {"type": "function", "function": {
        "name": "get-file-profile",
        "description": "A file's per-sheet header row, date axis, money columns, anomaly "
                       "notes, and `profiled_at` — when p1 last actually ran for it, or "
                       "null if it never has.",
        "parameters": {"type": "object", "properties": {
            "file-id": {"type": "string"}}, "required": ["file-id"]}}},
    {"type": "function", "function": {
        "name": "get-fidelity-snapshot",
        "description": "~20 resolved data rows of a sheet, from-row to page, each as "
                       "{source_row, <column name>: value, ...} — column names ARE the "
                       "sheet's headers, already resolved, columns capped at 30. Refuses "
                       "with 'no p1 output' only if the file was never profiled; a "
                       "profiled sheet with nothing on it comes back as rows: [].",
        "parameters": {"type": "object", "properties": {
            "file-id": {"type": "string"}, "sheet": {"type": "string"},
            "from-row": {"type": "integer"}}, "required": ["file-id", "sheet"]}}},
    {"type": "function", "function": {
        "name": "get-working-notes",
        "description": "Case knowledge — hypotheses and findings promoted by earlier runs.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "get-append-note-accrued",
        "description": "Every note appended to anything on this case.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "propose-relationship",
        "description": "Create a recon_plan entry proposing a relationship. Params must use "
                       "the canonical shape in the system instructions: columns, "
                       "sum-and-compare, match-exactly, optional match-within-delta and "
                       "match-by-name, show-only, three space arrays, and batch-size. "
                       "Refused when a file id does not exist, a side is empty, or params "
                       "do not check out.",
        "parameters": {"type": "object", "properties": {
            "about": {"type": "string"},
            "relationship-type": {"type": "string", "enum": ["value"]},
            "lhs": {"type": "array", "items": {"type": "object",
                    "additionalProperties": False,
                    "properties": {"file_id": {"type": "string"},
                                   "sheets": {"type": "array", "items": {"type": "string"}}},
                    "required": ["file_id", "sheets"]}},
            "rhs": {"type": "array", "items": {"type": "object",
                    "additionalProperties": False,
                    "properties": {"file_id": {"type": "string"},
                                   "sheets": {"type": "array", "items": {"type": "string"}}},
                    "required": ["file_id", "sheets"]}},
            "params": {"type": "object"}},
            "required": ["about", "relationship-type", "lhs", "rhs", "params"]}}},
    {"type": "function", "function": {
        "name": "propose-plan",
        "description": "Put one or more proposed relationships to the user and stop. "
                       "Nothing runs until they answer; the answer reaches you next time "
                       "in OBSERVE's approval block.",
        "parameters": {"type": "object", "properties": {
            "summary": {"type": "string"},
            "steps": {"type": "array", "items": {"type": "object", "properties": {
                "plan_id": {"type": "string"}, "why": {"type": "string"}},
                "required": ["plan_id", "why"]}}},
            "required": ["summary", "steps"]}}},
    {"type": "function", "function": {
        "name": "amend-plan",
        "description": "Attach rationale to a coverage-plan entry or report that a "
                       "human decision is required. This tool cannot confirm, waive, "
                       "or mark a document missing.",
        "parameters": {"type": "object", "properties": {
            "entries": {"type": "array", "items": {"type": "object", "properties": {
                "plan_id": {"type": "string"},
                "phase": {"type": "string",
                         "enum": ["proposed", "confirmed", "waived", "missing_document"]},
                "rationale": {"type": "string"}},
                "required": ["plan_id"]}}}, "required": ["entries"]}}},
    {"type": "function", "function": {
        "name": "run-rules",
        "description": "Grouping, Phase 1 and Phase 2 over an approved relationship's "
                       "unmatched rows. Refused unless the relationship is approved.",
        "parameters": {"type": "object", "properties": {
            "relationship-id": {"type": "string"}}, "required": ["relationship-id"]}}},
    {"type": "function", "function": {
        "name": "start-batches",
        "description": "Phase 3: the batch loop, one fresh context per batch. Refused "
                       "unless the latest run has not started Phase 3 yet. Returns when "
                       "the run ends.",
        "parameters": {"type": "object", "properties": {
            "relationship-id": {"type": "string"}}, "required": ["relationship-id"]}}},
    {"type": "function", "function": {
        "name": "ensure-file-profiled",
        "description": "Re-profile a file if its stored profile is stale. Idempotent, "
                       "returns a status. Refuses outright, without spending budget "
                       "again, if this exact file already failed once this task — that "
                       "failure was also recorded as a note for later tasks to see; do "
                       "not just retry the same file expecting a different result.",
        "parameters": {"type": "object", "properties": {
            "file-id": {"type": "string"}}, "required": ["file-id"]}}},
    {"type": "function", "function": {
        "name": "append-note",
        "description": "Record a finding against a file, column, relationship or "
                       "transaction so it survives the run.",
        "parameters": {"type": "object", "properties": {
            "appended-to": {"type": "array", "items": {"type": "object", "properties": {
                "ref_type": {"type": "string"}, "ref_id": {"type": "string"}},
                "required": ["ref_type", "ref_id"]}},
            "type": {"type": "string", "enum": ["general_note", "correction"]},
            "message": {"type": "string"},
            "empirical-evidence": {"type": "array", "items": {"type": "string"}}},
            "required": ["appended-to", "type", "message"]}}},
    {"type": "function", "function": {
        "name": "add-case-state-working-note",
        "description": "Record case knowledge that may still be open. Three kinds. "
                       "`hypothesis` — a hypothesis with its findings and residual gap. "
                       "`user_question` — your investigative interpretation of a question "
                       "already queued. `question_request` — something only the human can "
                       "settle, which you cannot ask yourself: write the question and why "
                       "it blocks you, and the ORCH will author the wording and ask it. "
                       "Use question_request when you are genuinely stuck on a fact or a "
                       "decision, including when an answer you were given did not resolve "
                       "the gap — in that case ask again, NARROWER, saying what the answer "
                       "did settle and what it did not. Distinct from append-note: this is "
                       "reasoning, not yet a confirmed fact. Set residual-gap to null only "
                       "once nothing about it is still open — that is what lets it graduate "
                       "into a case note when the task ends.",
        "parameters": {"type": "object", "properties": {
            "note-type": {"type": "string",
                          "enum": ["hypothesis", "user_question", "question_request"]},
            "pointed-id": {"type": "array", "items": {"type": "object", "properties": {
                "ref_type": {"type": "string"}, "ref_id": {"type": "string"}},
                "required": ["ref_type", "ref_id"]}},
            "hypothesis": {"type": "string"},
            "findings": {"type": "array", "items": {"type": "string"}},
            "question-id": {"type": "string"},
            "interpretation": {"type": "string"},
            "question": {"type": "string",
                         "description": "question_request only — what the human must "
                                        "settle. The orch may reword or split it"},
            "why-blocking": {"type": "string",
                             "description": "question_request only — what cannot proceed "
                                            "until this is answered"},
            "residual-gap": {"type": ["string", "null"]}},
            "required": ["note-type", "residual-gap"]}}},
]


def tool_schemas() -> list[dict]:
    return list(_TOOLS)


@dataclass
class TaskRun:
    turns: int = 0
    tool_calls: int = 0
    orient_reads: int = 0
    sample_reads: int = 0
    budget_hit: bool = False
    errors: list[str] = field(default_factory=list)
    narrative: list[str] = field(default_factory=list)
    # Set from `propose-plan`'s own result, exactly like `agent_recon.TaskRun` —
    # the loop ends here either way (§ 9.3 branch 2), but the gate wants to know
    # which question, if any, is still open.
    plan_question: str | None = None
    # Read-tool results this task has already seen, keyed by (tool, sorted
    # args) — cleared on every write, since a write is the only thing that can
    # make one of these stale (`R-94`'s own reobserve-after-every-write rule
    # already assumes reads are otherwise stable between writes). Without
    # this, re-asking about the same relationship or file across THINK
    # iterations spent a real read each time, which is what let a task burn
    # its whole budget confirming a gap that one query already showed.
    cache: dict = field(default_factory=dict)

    @property
    def reads(self) -> int:
        return self.orient_reads + self.sample_reads


_MAX_IDLE_NUDGES = 2
_IDLE_NUDGE = ("You have not called a tool, so nothing has happened. Either act now — "
              "propose-relationship, propose-plan, run-rules or start-batches — or say "
              "plainly why nothing here applies (branch 5) and stop.")

_R21_NUDGE = ("Say why before you act: repeat those calls with a sentence of reasoning "
             "in the message. A tool call with no stated reason is not accepted.")


def _to_snake(args: dict) -> dict:
    return {k.replace("-", "_"): v for k, v in (args or {}).items()}


def run(*, case_id: str, dispatch: dict, tools: dict, reobserve, complete_fn=None,
       store=None, session: str | None = None) -> TaskRun:
    """The THINK loop. `tools` is `{name: callable(**kwargs)}` with snake_case
    keys (`recon_adapter.task_tools`); `reobserve()` rebuilds OBSERVE from the
    database — called after every write tool (`R-94`), not just some of them,
    since nothing here is exempt the way `ensure_measures_assigned` was in
    `agent_recon.py`.

    `store`/`session` are optional — direct callers (this module's own tests)
    that never wire a Stop button through have nothing to check against, and
    `llm_client.check_stop` already treats `session=None` as "nothing to look
    up" rather than an error."""
    missing = [n.replace("-", "_") for n in TOOL_NAMES if n.replace("-", "_") not in tools]
    if missing:
        raise ValueError(f"agent_recon.run missing tool implementations: {missing}")
    complete_fn = complete_fn or llm_client.complete_with_tools

    run_state = TaskRun()
    idle_nudges = 0
    # The model-facing context is a distinct view.  `observe()` is assembled
    # from authoritative store state, so never serialize it directly: doing
    # so would bypass the same numeric/source-value redaction used for tool
    # results.
    messages = [{"role": "system", "content": _SYSTEM},
               {"role": "user", "content": _json.dumps(
                   agent_views.payload_for_agent(dispatch), default=str)}]

    for turn in range(_MAX_TURNS):
        run_state.turns = turn + 1
        # Between turns, not just between orch rounds one level up — a single
        # dispatched task can run up to `_MAX_TURNS` of these before the orch
        # round loop ever gets control back (`run.py`'s `_run_dispatched_tasks`
        # calls this synchronously), so a stop that only checked there could
        # wait through the task's ENTIRE remaining budget first.
        llm_client.check_stop()
        assistant = complete_fn(messages, _TOOLS, case_id=case_id, actor="agent_recon",
                                max_tokens=1500)
        messages.append(assistant)
        calls = assistant.get("tool_calls") or []

        if not calls:
            if assistant.get("content"):
                run_state.narrative.append(assistant["content"])
            if run_state.tool_calls == 0 and idle_nudges < _MAX_IDLE_NUDGES:
                idle_nudges += 1
                messages.append({"role": "user", "content": _IDLE_NUDGE})
                continue
            return run_state

        if not (assistant.get("content") or "").strip():
            for call in calls:
                messages.append({"role": "tool", "tool_call_id": call["id"],
                                 "content": _json.dumps({"error": _R21_NUDGE})})
            messages.append({"role": "user", "content": _R21_NUDGE})
            continue

        run_state.narrative.append(assistant["content"])
        wrote = False

        for call in calls:
            name = call["function"]["name"]
            try:
                args = _json.loads(call["function"].get("arguments") or "{}")
            except _json.JSONDecodeError:
                args = {}

            result = _invoke(name, args, tools=tools, run_state=run_state)
            messages.append({"role": "tool", "tool_call_id": call["id"],
                             "content": _json.dumps(result, default=str)})
            if name in WRITE_TOOLS:
                wrote = True
                run_state.cache.clear()
            if name == "propose-plan" and isinstance(result, dict):
                run_state.plan_question = result.get("question_id") or run_state.plan_question

        if wrote:
            messages.append({"role": "user", "content": _json.dumps(
                agent_views.payload_for_agent(reobserve()), default=str)})

        left = _MAX_TOOL_CALLS - run_state.tool_calls
        if 0 < left <= _WRAP_UP_MARGIN:
            messages.append({"role": "user", "content":
                             f"{left} tool call(s) left in this task's budget. Fire what "
                             f"matters most now and stop."})

    run_state.budget_hit = True
    run_state.errors.append(f"turn cap ({_MAX_TURNS}) reached without the task ending")
    return run_state


def _invoke(name: str, args: dict, *, tools: dict, run_state: TaskRun) -> dict:
    key = name.replace("-", "_")
    if key not in tools:
        return {"error": f"unknown tool {name!r}"}

    is_read = name in READ_TOOLS
    cache_key = (name, tuple(sorted(_to_snake(args).items()))) if is_read else None
    if cache_key is not None and cache_key in run_state.cache:
        # A repeat of a read this task already made since its last write —
        # free, exactly like `case_overview` is free: nothing changed, so
        # nothing was actually re-fetched.
        return run_state.cache[cache_key]

    run_state.tool_calls += 1
    if run_state.tool_calls > _MAX_TOOL_CALLS:
        return {"error": "tool-call budget spent for this task — stop now; what you could "
                         "not reach goes back to the orchestrator"}

    if is_read:
        sampling = name in _SAMPLE_READ_TOOLS
        if sampling:
            run_state.sample_reads += 1
            if run_state.sample_reads > _MAX_SAMPLE_READS:
                return {"error": f"sampling-read budget ({_MAX_SAMPLE_READS}) spent — decide "
                                 f"with what you have, or write"}
        else:
            run_state.orient_reads += 1
            if run_state.orient_reads > _MAX_ORIENT_READS:
                return {"error": f"orientation-read budget ({_MAX_ORIENT_READS}) spent — "
                                 f"decide with what you have, or write"}

    try:
        result = tools[key](**_to_snake(args))
    except TypeError as e:
        return {"error": f"bad arguments for {name}: {e}"}
    except llm_client.StopRequested:
        # NOT a tool failure — `start-batches` (the one tool whose call graph
        # reaches `llm_client.check_stop` itself, via `value_recon.batches`'
        # two loops) is asking to unwind all the way to `orch.run.drive`'s
        # `except`, not to report an error back to THIS turn's model context.
        # Falling through to the generic handler below would turn a stop
        # request into `{"error": "start-batches failed: ..."}` and the task
        # loop would just carry on.
        raise
    except Exception as e:  # a tool implementation failing is news, not a crash
        run_state.errors.append(f"{name}: {e}")
        return {"error": f"{name} failed: {e}"}

    visible = agent_views.tool_result_for_agent(name, result) if isinstance(result, dict) else result
    if cache_key is not None:
        run_state.cache[cache_key] = visible
    return visible


def run_task(store, repo, case_id: str, *, task_id: str, gap_id: str, dispatch: str,
            relationship_ids: list[str], entity: str, session: str,
            complete_fn=None, batch_complete_fn=None) -> recon_adapter.Submission:
    """One orch task, through agent-recon's five phases (`reAct.md` § 9),
    tying `recon_adapter`'s pieces to this module's loop — the entry point
    `run.py`'s orch wiring calls (T13; before the rename this replaced the
    archived generation's `recon_adapter.run_task`, same name, old module).

    `relationship_ids` are already-resolved ids (`R-43` — the caller resolves
    `task.relationship_ids` References before calling this, the same way the
    archived generation's `recon_adapter.run_task` resolved `task.recon_ids`).
    """
    requested = list(relationship_ids)
    failed_this_task: set = set()

    def _reobserve() -> dict:
        return recon_adapter.observe(store, repo, case_id, task_id=task_id, gap_id=gap_id,
                                     dispatch=dispatch, requested=requested)

    tools = recon_adapter.task_tools(store, repo, case_id, task_id=task_id, session=session,
                                     by_entity=entity, failed_this_task=failed_this_task,
                                     batch_complete_fn=batch_complete_fn)

    run_state = run(case_id=case_id, dispatch=_reobserve(), tools=tools,
                    reobserve=_reobserve, complete_fn=complete_fn,
                    store=store, session=session)

    gate_result = recon_adapter.agent_recon_gate(store, repo, case_id, requested,
                                                session=session, by_entity=entity,
                                                task_id=task_id)
    recon_adapter.advance_plan_phases(store, repo, case_id, requested)
    promoted_note_ids = recon_adapter.checkout(store, repo, case_id, task_id=task_id,
                                               session=session, by_entity=entity)

    sub = recon_adapter.Submission(
        task_id=task_id,
        produced=[{"ref_type": "file-relationship", "ref_id": rid} for rid in requested]
                + [{"ref_type": "append-note", "ref_id": nid} for nid in promoted_note_ids],
        gate=gate_result,
    )
    # THE WRITE IS THE UPWARD TRIGGER. No separate signal (`reAct.md` § 9.7).
    store.write("recon_agent_submitTo_orch", sub.as_row(), case_id=case_id,
               by_entity="agent-recon", id=sub.task_id, session=session)
    return sub
