"""value_agent.py — the value-recon task loop (`reAct.md` § 9.1–§ 9.7),
adapted from `agent_recon.py`'s task loop onto the new tools.

THINK is the only model call in this loop (`R-95`) — the five branches of
§ 9.3, in order, decide whether to propose, ask, run the code phases, start
a batch run, or stop. `start-batches` itself opens its own fresh model
contexts per batch (§ 9.4); those are not turns of THIS loop.

The bare sys.path + bare-import convention below matches every other module
in this directory (`agent_recon.py`, `recon_adapter.py`) and `run.py` itself,
which is what actually reaches this module in the live orch process — never
`from harness.agents import ...`, since `harness/agents/harness.py` (the
unrelated legacy 6-exit loop) shadows the `harness` namespace package the
instant `harness/agents` is on `sys.path`, which `run.py` does unconditionally
at import time, before anything else gets a chance to cache it clean.
"""

from __future__ import annotations

import json as _json
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import llm_client  # noqa: E402
import value_adapter  # noqa: E402

_MAX_TOOL_CALLS = 48
_MAX_READS = 15
_WRAP_UP_MARGIN = 4
_MAX_TURNS = 60

READ_TOOLS = ("get-relationship", "query-relationships", "get-recon-plan", "query-matches",
             "query-unmatched", "get-file-profile", "get-fidelity-snapshot",
             "get-working-notes", "get-append-note-accrued")
WRITE_TOOLS = ("propose-relationship", "propose-plan", "amend-plan", "run-rules",
              "start-batches", "ensure-file-profiled", "append-note")
TOOL_NAMES = READ_TOOLS + WRITE_TOOLS

_SYSTEM = """You are agent-recon, working the value-reconciliation task loop. The orchestrator handed you ONE gap and a set of relationship ids that may be empty. Every pass you are shown OBSERVE: the requested relationships in full (files, params, phase, latest run, computed verdict, matched/unmatched counts), every plan entry on the case, every file's sheets and header row, the latest plan_approval/match_review question and its answer if any, and every case note. You never see a cell — a relationship names files and columns, never rows.

Decide which of these five applies, in this order, and act on the first that does:

1. Nothing proposed yet serves this gap. Read the file headers (already in OBSERVE) and about 20 sample rows from each side with `get-fidelity-snapshot`, then call `propose-relationship` with the files on each side and the params (which column is which, the deltas, the space bounds). You may propose more than one.
2. One or more proposals are waiting to be put to the user. Call `propose-plan` with a summary and the steps, and then stop calling tools — the task ends here. The orchestrator mints the card; the answer reaches you next time in OBSERVE's `approval` block. If you already proposed the same set and it is still open or was just answered, call `propose-plan` again with the identical steps to pick up the outcome.
3. An approved relationship (it has a phase in OBSERVE, not just a proposal) needs a run — it has none yet, a human rejected matches since the latest one, or the latest run failed its gate earlier in this task. Call `run-rules`. It refuses by itself when nothing is actually approved; read the refusal rather than retrying blindly.
4. The latest run has not started Phase 3 (`batches: 0`) and rows are still unmatched. Call `start-batches`. This runs a whole batch loop in a fresh context per batch and returns only when the run ends.
5. Nothing above applies. Stop calling tools. Code runs the gate and decides whether the stop was earned — you do not declare completion yourself, and you never write a verdict.

Every message with tool calls needs a plain-text reason alongside them — why this branch, on which relationship. `amend-plan` and `append-note` are available throughout: use `amend-plan` to waive an entry or mark a document missing, `append-note` to record something worth every later run knowing (a settlement lag, a confirmed alias)."""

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
                       "notes.",
        "parameters": {"type": "object", "properties": {
            "file-id": {"type": "string"}}, "required": ["file-id"]}}},
    {"type": "function", "function": {
        "name": "get-fidelity-snapshot",
        "description": "~20 rows of a sheet from the data region, header row always "
                       "included, from-row to page, columns capped at 30. A formula cell "
                       "reports that it carries a formula, never the formula text.",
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
        "description": "Create a recon_plan entry proposing a relationship: which files on "
                       "each side, and the params (columns, deltas, space bounds). Refused "
                       "when a file id does not exist, a side is empty, or params do not "
                       "check out.",
        "parameters": {"type": "object", "properties": {
            "about": {"type": "string"},
            "relationship-type": {"type": "string"},
            "lhs": {"type": "array", "items": {"type": "object"}},
            "rhs": {"type": "array", "items": {"type": "object"}},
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
        "description": "Record a planning decision on the coverage plan: waive an entry, "
                       "mark a document missing, or attach rationale.",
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
                       "returns a status.",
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
]


def tool_schemas() -> list[dict]:
    return list(_TOOLS)


@dataclass
class TaskRun:
    turns: int = 0
    tool_calls: int = 0
    reads: int = 0
    budget_hit: bool = False
    errors: list[str] = field(default_factory=list)
    narrative: list[str] = field(default_factory=list)
    # Set from `propose-plan`'s own result, exactly like `agent_recon.TaskRun` —
    # the loop ends here either way (§ 9.3 branch 2), but the gate wants to know
    # which question, if any, is still open.
    plan_question: str | None = None


_MAX_IDLE_NUDGES = 2
_IDLE_NUDGE = ("You have not called a tool, so nothing has happened. Either act now — "
              "propose-relationship, propose-plan, run-rules or start-batches — or say "
              "plainly why nothing here applies (branch 5) and stop.")

_R21_NUDGE = ("Say why before you act: repeat those calls with a sentence of reasoning "
             "in the message. A tool call with no stated reason is not accepted.")


def _to_snake(args: dict) -> dict:
    return {k.replace("-", "_"): v for k, v in (args or {}).items()}


def run(*, case_id: str, dispatch: dict, tools: dict, reobserve, complete_fn=None) -> TaskRun:
    """The THINK loop. `tools` is `{name: callable(**kwargs)}` with snake_case
    keys (`value_adapter.task_tools`); `reobserve()` rebuilds OBSERVE from the
    database — called after every write tool (`R-94`), not just some of them,
    since nothing here is exempt the way `ensure_measures_assigned` was in
    `agent_recon.py`."""
    missing = [n.replace("-", "_") for n in TOOL_NAMES if n.replace("-", "_") not in tools]
    if missing:
        raise ValueError(f"value_agent.run missing tool implementations: {missing}")
    complete_fn = complete_fn or llm_client.complete_with_tools

    run_state = TaskRun()
    idle_nudges = 0
    messages = [{"role": "system", "content": _SYSTEM},
               {"role": "user", "content": _json.dumps(dispatch, default=str)}]

    for turn in range(_MAX_TURNS):
        run_state.turns = turn + 1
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
            if name == "propose-plan" and isinstance(result, dict):
                run_state.plan_question = result.get("question_id") or run_state.plan_question

        if wrote:
            messages.append({"role": "user", "content": _json.dumps(reobserve(), default=str)})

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

    run_state.tool_calls += 1
    if run_state.tool_calls > _MAX_TOOL_CALLS:
        return {"error": "tool-call budget spent for this task — stop now; what you could "
                         "not reach goes back to the orchestrator"}

    if name in READ_TOOLS:
        run_state.reads += 1
        if run_state.reads > _MAX_READS:
            return {"error": f"read budget ({_MAX_READS}) spent — decide with what you have, "
                             f"or write"}

    try:
        return tools[key](**_to_snake(args))
    except TypeError as e:
        return {"error": f"bad arguments for {name}: {e}"}
    except Exception as e:  # a tool implementation failing is news, not a crash
        run_state.errors.append(f"{name}: {e}")
        return {"error": f"{name} failed: {e}"}


def run_task(store, repo, case_id: str, *, task_id: str, gap_id: str, dispatch: str,
            relationship_ids: list[str], entity: str, session: str,
            complete_fn=None, batch_complete_fn=None) -> value_adapter.Submission:
    """One orch task, through agent-recon's five phases (`reAct.md` § 9),
    tying `value_adapter`'s pieces to this module's loop — the entry point
    T13's orch wiring calls, in place of `recon_adapter.run_task`.

    `relationship_ids` are already-resolved ids (`R-43` — the caller resolves
    `task.relationship_ids` References before calling this, the same way
    `recon_adapter.run_task` resolves `task.recon_ids`).
    """
    requested = list(relationship_ids)
    failed_this_task: set = set()

    def _reobserve() -> dict:
        return value_adapter.observe(store, repo, case_id, task_id=task_id, gap_id=gap_id,
                                     dispatch=dispatch, requested=requested)

    tools = value_adapter.task_tools(store, repo, case_id, session=session, by_entity=entity,
                                     failed_this_task=failed_this_task,
                                     batch_complete_fn=batch_complete_fn)

    run_state = run(case_id=case_id, dispatch=_reobserve(), tools=tools,
                    reobserve=_reobserve, complete_fn=complete_fn)

    gate_result = value_adapter.agent_recon_gate(store, repo, case_id, requested,
                                                session=session, by_entity=entity)
    value_adapter.advance_plan_phases(store, repo, case_id, requested)

    sub = value_adapter.Submission(
        task_id=task_id,
        produced=[{"ref_type": "file-relationship", "ref_id": rid} for rid in requested],
        gate=gate_result,
    )
    # THE WRITE IS THE UPWARD TRIGGER. No separate signal (`reAct.md` § 9.7).
    store.write("recon_agent_submitTo_orch", sub.as_row(), case_id=case_id,
               by_entity="agent-recon", id=sub.task_id, session=session)
    return sub
