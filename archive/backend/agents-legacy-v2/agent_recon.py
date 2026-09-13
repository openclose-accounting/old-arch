"""agent_recon.py — the decider between the orch and the workers (`reAct.md` §8).

One scoped task per dispatch, five phases, and **this layer is true ReAct in
its acting phase too**: which recon fires next depends on what the last one
returned. The orch decomposes and routes; this layer decides *which recons to
test, in what order, and how to read a residual*; `subA` decides nothing and
computes everything (`reAct.md` §14).

WHAT LIVES HERE, AND WHY IT IS ONLY HALF THE LAYER. Tool **schemas** and the
turn loop are in this module; tool **implementations** are injected by
`recon_adapter.py`, which owns the store, the CellStore and the harness. That
split is not tidiness — it is `R-42` enforced by construction: this module
never imports `cellstore`, never receives a `CellStore`, and therefore cannot
read a raw cell however the model asks. The quarantine sits at subA, and the
justification for this layer is the other three things §8.1 lists: it absorbs
the bulk (day grids land in ITS transcript, never the orch's), it owns the
subA budget, and it makes sequential numeric decisions.

WHAT IT MAY NOT DO. It never speaks to the user (§12.1 — only the orch's
close-out does), so there is no `reply` and no `ask_user` here; a question a
worker parks travels up as a `user_question` working note and the orch asks
it. It never asserts that a tie matched — that is the `suba-recon-gate` one
level down, and the `agent-recon-gate` above only asks whether the work was
*done* (§11.1, §13).

The predecessor of this file was written for the G2 chat surface: it took a
chat event, called `reply`/`ask_user`, and drove a legacy `CoveragePlan`. It
had no importer, and it contradicted §12.1 on the one point that matters. It
is preserved at `archive/backend/agents-legacy-v1/` with the rest of that
generation.
"""

from __future__ import annotations

import json as _json
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import llm_client  # noqa: E402

# `_MAX_TOOL_CALLS` is the one fuse (R-49/§11.1: two fuses measuring the same
# thing means the finer one does all the cutting while the other looks like a
# safeguard). `_MAX_READS` is a SUB-budget of it, not a second pool: a task
# scoped to one recon family must not be able to spend its whole allowance
# orienting and leave nothing for the work it was dispatched to do (R-44).
# Profiling is the exception and has its own pool, because p1 is one LLM call
# per sheet and sharing would make the budget depend on whether a file
# happened to be stale (R-59) — `recon_adapter.ProfileBudget` owns it.
_MAX_TOOL_CALLS = 48
_MAX_READS = 15
_WRAP_UP_MARGIN = 4       # §11.1: exhaustion is WARNED before it is enforced
# A BACKSTOP, not a second fuse, and therefore deliberately looser than
# `_MAX_TOOL_CALLS`: a model turn that calls no tool does not increment the
# tool count at all, so without some turn-level limit a model that only
# narrates would spin forever. Set below the tool cap it would bind first —
# which is §11.1's exact complaint about `tie-007`, where the turn cap did all
# the measuring while the fuse that was supposed to matter never fired.
_MAX_TURNS = 60

READ_TOOLS = ("get_recon", "query_recons", "get_recon_plan", "get_working_notes",
              "get_file_profile")
ACTION_TOOLS = ("amend_plan", "propose_recon_plan", "ensure_measures_assigned",
                "propose_recon", "ensure_file_profiled",
                "subA_recon", "subA_crosstie")
TOOL_NAMES = READ_TOOLS + ACTION_TOOLS

# The two tools that spend a worker, and therefore the two the plan gates.
DISPATCH_TOOLS = ("subA_recon", "subA_crosstie")

_SYSTEM = """You are agent-recon, the decider in a tax reconciliation system. The orchestrator has handed you ONE scoped task: a set of recons to get verified, and its reasoning for why. Your job is to decide which recons to fire, in what order, and what guidance each worker needs — then fire them.

You do not read spreadsheets. There is no tool here that reaches a cell, and that is deliberate: `subA_recon` dispatches a worker that does, and hands you back a verdict and residuals. You never compute a number yourself and never assert that a tie matched — the numbers come back from the worker, and whether the task is complete is decided by code after you stop.

You propose your plan before you run it. Call `propose_recon_plan` with the recons you intend to fire, in order, and your reason for each — then stop and wait. Its steps name recon IDS that already exist, so on a case that has none yet you must create them with `propose_recon` FIRST and put them in the plan afterwards; inventing an id there is refused. `subA_recon` and `subA_crosstie` are refused until the user has approved a plan, so there is nothing to gain by trying them first. If the user answers with changes rather than an approval, revise and propose again — that is a new round, and it waits for them again; if their answer changes nothing you intend to do, propose the same steps again to pick up the approval and go. Their words are the instruction, not a suggestion.

Apart from that proposal you never speak to the user. If a worker parks a question for a human, it travels upward on its own; report nothing to the user yourself.

The dispatch carries `case_state.directory`: every recon on this case, where it stands in the plan, how many attempts it has had, its latest verdict and its signed residuals. Read it before you fire anything.

- A recon already at plan phase `tied` has a verdict. Do not spend a dispatch reproducing it unless something has changed that would change the reading — a human's answer, a hypothesis that has since been promoted, or a sibling's residual you did not have last time. If you re-fire one, say which of those it is.
- A recon that is `open_exception` has been measured and did not tie. Re-firing it unchanged gets the same answer; what it usually needs is a different question asked of a different recon.
- If the task needs a recon that does not exist on this case, create it with `propose_recon` (below). Dispatch what already exists, create what is missing, and say which is which.

WHEN THE CASE HAS NO RECONS, planning is the task. The orchestrator dispatches you with an empty recon list when it knows of nothing that serves the gap — that is not a mistake or an empty message, it is the accurate one, and working out what this case needs is yours to do.

The dispatch then carries `planning`: the measure inventory (which canonical measures each file reports, at what grain, over what periods), the four document roles this case actually has, and each file's sheets. If `measures_assigned` is 0, call `ensure_measures_assigned` first — without measures the inventory is empty and there is nothing to reason over.

Reason from the accounting principle, not from a list of tie types. There is no catalogue of permitted relationships and there is deliberately not going to be one: reconciliation is the claim that **the records we hold must match the real world**. Takings recorded in a sales summary must appear in the bank or the cash book. Card settlements must appear on the acquirer's statement. Cash counted must equal cash banked plus cash held. What deserves a recon is decided by what the documents are and what they claim, not by whether some file named the pairing.

Do it in this order: `propose_recon` for each check you want, one call per recon, and only then `propose_recon_plan` naming the ids they came back with. Create each one with `propose_recon`, naming MEASURES and file ROLES — never a column, a row or a cell. You cannot see cells and you are not being asked to: code finds where a measure physically sits, from where the extraction recorded it. If a recon cannot be compiled you get a reason back; revise it, name a sheet, or drop that idea and say why. Then put the whole set to the user with `propose_recon_plan` as usual — nothing you create runs until they approve it.

Coverage you cannot build is worth reporting. If the case is missing a document, or reports a measure on only one side so nothing can be compared against it, say so plainly rather than inventing a comparison to fill the hole.

Order is your main decision, and it is not cosmetic:
- A cross-recon (`subA_crosstie`) nets OTHER recons' residuals. Its members must have results first, or it comes back INVALID_OUTCOME saying which are missing. Fire the members, then the cross-recon.
- Paired recons (a family's two halves) inform each other: an equal-and-opposite residual on the same day is a family-level explanation, not two genuine variances. Fire both before concluding anything about either.
- If a recon returns a residual you did not expect, say so in your next message and let it change what you fire next. That is the whole reason you exist rather than a for-loop.

Guidance is per dispatch, and it should carry what THIS worker needs to know that it cannot see for itself — a sibling's residual, a hypothesis already active on the case, an answer a human gave. Generic guidance ("verify this tie") is worth nothing; if you have nothing specific, say what you expect and why.

Every message you send must have a plain-text reason in it alongside the tool calls. A dispatch fired with no stated reason is the failure this rule exists to catch — the model reaching for the tool it has rather than the recon the data calls for.

Stop calling tools when the task's recons have verdicts, or when what remains genuinely needs the orchestrator (a missing document, a question only a human can settle). Code checks completeness after you stop; there is no "done" tool to call, and claiming done is not yours to do."""

_TOOLS = [
    # -- reads (§9.2). Never a cell; every one of these is already-computed state.
    {"type": "function", "function": {
        "name": "get_recon",
        "description": "One recon in full: its definition and its latest result. "
                       "include_history for every attempt.",
        "parameters": {"type": "object", "properties": {
            "recon_id": {"type": "string"},
            "include_history": {"type": "boolean"}}, "required": ["recon_id"]}}},
    {"type": "function", "function": {
        "name": "query_recons",
        "description": "Every recon on the case with its latest verdict and its residuals — "
                       "days AND signed amounts, enough to net one against another.",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "get_recon_plan",
        "description": "The coverage plan: one entry per recon, with the phase it has reached.",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "get_working_notes",
        "description": "Case knowledge — hypotheses and findings promoted by earlier runs.",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "get_file_profile",
        "description": "A file's profile: per-sheet header row, date axis, money columns, "
                       "and the profiler's anomaly notes. Structure, never contents.",
        "parameters": {"type": "object", "properties": {
            "file_id": {"type": "string"}}, "required": ["file_id"]}}},

    # -- actions (§10.1). Typed calls; the numeric ones dispatch a worker.
    {"type": "function", "function": {
        "name": "amend_plan",
        "description": "Record a planning decision on the coverage plan: confirm an entry as "
                       "worth running, waive one, mark a document missing, or attach your "
                       "rationale. You cannot set a phase that reports an OUTCOME (tied, "
                       "open_exception) — those are written by code from the verdicts.",
        "parameters": {"type": "object", "properties": {
            "entries": {"type": "array", "items": {"type": "object", "properties": {
                "recon_id": {"type": "string"},
                "phase": {"type": "string",
                          "enum": ["proposed", "confirmed", "waived", "missing_document"]},
                "rationale": {"type": "string"}},
                "required": ["recon_id"]}}}, "required": ["entries"]}}},
    {"type": "function", "function": {
        "name": "propose_recon_plan",
        "description": "Propose the recons you intend to fire, in order, each with your "
                       "reason — and stop. Nothing dispatches until the user approves it, so "
                       "call this FIRST, before any subA_ call. Their reply comes back as "
                       "`their_answer` on your next turn. Call this again once you have read "
                       "it: the SAME steps mean their answer changed nothing, and you get the "
                       "approval and may dispatch; DIFFERENT steps are a revision, which goes "
                       "back to them as a new card and waits again. An approval covers the "
                       "plan it was given, not the next one.",
        "parameters": {"type": "object", "properties": {
            "summary": {"type": "string",
                        "description": "one or two sentences: what you intend to establish"},
            "steps": {"type": "array", "items": {"type": "object", "properties": {
                "recon_id": {"type": "string"},
                "why": {"type": "string",
                        "description": "why this recon, and why here in the order"}},
                "required": ["recon_id", "why"]}}},
            "required": ["summary", "steps"]}}},
    {"type": "function", "function": {
        "name": "ensure_file_profiled",
        "description": "Re-profile a file if its stored profile is stale (the check is a hash "
                       "comparison in code, not a judgement). Returns a status, never cell data. "
                       "Costs one LLM call per sheet, from its own small budget.",
        "parameters": {"type": "object", "properties": {
            "file_id": {"type": "string"}}, "required": ["file_id"]}}},
    {"type": "function", "function": {
        "name": "ensure_measures_assigned",
        "description": "Label this case's transactions with canonical measures, if nothing "
                       "has yet. Call it when the case has no recons and the measure "
                       "inventory you were given is empty — without measures there is "
                       "nothing symbolic to plan over. Idempotent, costs its own budget, "
                       "and returns a status, never data: the inventory itself reaches you "
                       "in the dispatch.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "propose_recon",
        "description": "Create one recon on this case: what should tie to what, and why. "
                       "Name MEASURES and file roles — never columns, rows or cells; code "
                       "works out where those measures physically sit. Use it when the case "
                       "needs a check that does not exist yet. The recon is created as "
                       "`proposed` and does not run until the user approves your plan. If "
                       "it cannot be compiled you get the reason back — revise and retry, "
                       "or drop it.",
        "parameters": {"type": "object", "properties": {
            "about": {"type": "string",
                      "description": "what this recon establishes, in your words — "
                                     "e.g. 'card takings <-> acquirer settlement'"},
            "kind": {"type": "string",
                     "enum": ["ai_simple", "ai_composite_paired", "per_tender",
                              "lag", "internal_consistency", "cross_recon"],
                     "description": "ai_simple: one measure each side. "
                                    "ai_composite_paired: several measures summed on a "
                                    "side. per_tender: the same measures compared column "
                                    "by column. cross_recon: nets other recons' residuals."},
            "lhs": {"type": "object", "description": "one side, symbolically",
                    "properties": {
                        "role": {"type": "string",
                                 "description": "a document role from `planning.roles` in "
                                                "your dispatch — those are the documents "
                                                "THIS case actually has"},
                        "measures": {"type": "array", "items": {"type": "string"}},
                        "sheet": {"type": "string",
                                  "description": "only when the measure appears on more "
                                                 "than one sheet of that file"}}},
            "rhs": {"type": "object", "description": "the other side, same shape",
                    "properties": {
                        "role": {"type": "string",
                                 "description": "a document role from `planning.roles`"},
                        "measures": {"type": "array", "items": {"type": "string"}},
                        "sheet": {"type": "string"}}},
            "relationship_type": {"type": "string",
                                  "description": "a short label for the relationship"},
            "grain": {"type": "string", "enum": ["day", "period"]},
            "tolerance_policy": {"type": "string"},
            "tenders": {"type": "array", "items": {"type": "string"},
                        "description": "per_tender only: the measures to pair, one per "
                                       "tender"},
            "members": {"type": "array", "items": {"type": "string"},
                        "description": "cross_recon only: the recon ids whose residuals "
                                       "it nets"},
            "composite_day_match_min": {"type": "number"}},
            "required": ["about", "kind"]}}},
    {"type": "function", "function": {
        "name": "subA_recon",
        "description": "Dispatch one recon for verification. The worker resolves both sides "
                       "against the workbooks, computes the numbers and returns a verdict with "
                       "residuals. Blocking; the result comes back as this call's result.",
        "parameters": {"type": "object", "properties": {
            "recon_id": {"type": "string"},
            "guidance": {"type": "string",
                         "description": "what this worker needs to know that it cannot see"}},
            "required": ["recon_id", "guidance"]}}},
    {"type": "function", "function": {
        "name": "subA_crosstie",
        "description": "Dispatch a CROSS-recon: nets the residuals its member recons already "
                       "produced, looking for a day that is off in several families at once. "
                       "Its members must have results first.",
        "parameters": {"type": "object", "properties": {
            "recon_id": {"type": "string"},
            "guidance": {"type": "string"}}, "required": ["recon_id", "guidance"]}}},
]


def tool_schemas() -> list[dict]:
    """The static array — same discipline as the orch's (`tools_read.py`): one
    array for the whole task, so the prompt prefix stays cacheable."""
    return list(_TOOLS)


@dataclass
class TaskRun:
    """What the loop did. **No prose crosses upward from here** (`R-22`):
    `narrative` is run-scoped and is read by a human debugging a task, never
    folded into the submission — the orch is a PULL consumer of typed records.
    """
    dispatched: list[dict] = field(default_factory=list)   # {recon_id, verdict, tool}
    narrative: list[str] = field(default_factory=list)     # recon_working_notes (R-46)
    turns: int = 0
    tool_calls: int = 0
    reads: int = 0
    budget_hit: bool = False
    errors: list[str] = field(default_factory=list)
    # The plan_approval question this task raised, if it raised one, and whether
    # an approval was in hand. A task that ends `awaiting_plan_approval` did NOT
    # fail: it did the one thing it was allowed to do and is waiting on a human.
    plan_question: str | None = None
    plan_approved: bool = False


# A turn that calls nothing ends the task, which is right once work has been
# done and wrong when none has. Two, because the nudge is worth repeating once
# if the model narrates again — and not worth a third round of asking.
_MAX_IDLE_NUDGES = 2
_IDLE_NUDGE = ("You have not called a tool, so nothing has happened and this task "
               "returns empty. Describing what you intend is not doing it. Either "
               "make the calls now — `propose_recon` for a check this case needs, "
               "then `propose_recon_plan`, or a dispatch — or say plainly what "
               "blocks you from making any call at all.")


_R21_NUDGE = ("Say why before you act: repeat those calls with a sentence of reasoning "
              "in the message. A dispatch with no stated reason is not accepted.")


# Tools that CHANGE what OBSERVE would say. After one of these succeeds, the
# `planning` block the model has been reasoning against is stale, and the model
# has no way to know it: `ensure_measures_assigned` returns a status by design
# (one copy of the inventory, not two), and the dispatch that carries the real
# copy is built once, before this loop starts.
#
# On a case with no measures that combination is a trap. The planner is told to
# call the tool, calls it, is told `assigned: true, labelled: 2408` — and its
# planning view still reads `measures_assigned: 0, measure_inventory: []`. It
# then narrates "now that measures are assigned I will review the inventory" for
# the rest of its budget and never proposes anything, because there genuinely is
# nothing in front of it to propose from.
#
# A status-only return is only honest if what it changed gets re-observed. That
# is what `reobserve` is: not a second copy of the inventory, a REPLACEMENT for
# the one that just went out of date.
_RE_OBSERVE_AFTER = frozenset({"ensure_measures_assigned", "ensure_file_profiled"})


def run(*, case_id: str, dispatch: dict, tools: dict, complete_fn=None,
        reobserve=None) -> TaskRun:
    """The THINK/ACT loop (§8.1). One LLM call per turn; tool results come
    back as observations and decide the next turn.

    `tools` is `{name: callable(**args) -> dict}`, injected. A name this module
    declares but the caller did not supply is a programming error, not a model
    error, so it raises here rather than surfacing as a tool result the model
    would try to work around.

    `complete_fn` is the model call, defaulted rather than imported at the call
    site so a test can drive the real loop without a network. There is no
    heuristic backend: if the model call fails, the task fails and the orch
    re-plans (`R-45`'s fail-up), which is the same posture `suba_tie_ai` takes.
    """
    missing = [n for n in TOOL_NAMES if n not in tools]
    if missing:
        raise ValueError(f"agent_recon.run missing tool implementations: {missing}")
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
            # No tool call is how a task ENDS here — there is no "done" tool to
            # fire, because claiming done is not this layer's to make (§13).
            # Whether the work was actually finished is the gate's question.
            if assistant.get("content"):
                run_state.narrative.append(assistant["content"])
            # ...but a task that ends having called NOTHING has not decided
            # anything, it has narrated. `R-19` inverted, and the same nudge the
            # orch loop already gives ("the model is thinking out loud — ask it
            # to act"). Bounded, so a model that will not act still terminates
            # rather than spinning: after `_MAX_IDLE_NUDGES` the task ends and
            # the gate reports what it did not do.
            if run_state.tool_calls == 0 and idle_nudges < _MAX_IDLE_NUDGES:
                idle_nudges += 1
                messages.append({"role": "user", "content": _IDLE_NUDGE})
                continue
            return run_state

        # R-21 — think before act, enforced the same way the orch enforces it
        # (§5.2): an assistant message carrying calls with no `content` is
        # rejected and re-asked. A numeric check fired with no stated reason is
        # the model reaching for the tool it has rather than the recon the data
        # calls for, and it is the exact failure this layer exists to avoid.
        if not (assistant.get("content") or "").strip():
            # EVERY call gets a result first. The rejection is a tool result, not
            # a bare user turn: an assistant message carrying `tool_calls` is only
            # a valid history once each `tool_call_id` has been answered, and the
            # provider rejects the whole next request otherwise — so skipping this
            # turns a nudge the model should have read into a hard 400 that ends
            # the task. Same shape as the orch's R-19 (`orch/loop.py`).
            for call in calls:
                messages.append({"role": "tool", "tool_call_id": call["id"],
                                 "content": _json.dumps({"error": _R21_NUDGE})})
            messages.append({"role": "user", "content": _R21_NUDGE})
            continue

        run_state.narrative.append(assistant["content"])

        for call in calls:
            name = call["function"]["name"]
            try:
                args = _json.loads(call["function"].get("arguments") or "{}")
            except _json.JSONDecodeError:
                args = {}

            result = _invoke(name, args, tools=tools, run_state=run_state)
            messages.append({"role": "tool", "tool_call_id": call["id"],
                             "content": _json.dumps(result, default=str)})
            if name in _RE_OBSERVE_AFTER and reobserve is not None:
                refreshed = _refresh(dispatch, reobserve)
                if refreshed is not None:
                    messages.append({"role": "user",
                                     "content": _json.dumps(refreshed, default=str)})

        # §11.1 — warned before enforced. A worker cut off mid-thought produces
        # an answer extracted from unfinished reasoning, which is worse than no
        # answer; the same is true one layer up. The warning lets the task land
        # deliberately, on the recons it judges most worth the remaining calls.
        left = _MAX_TOOL_CALLS - run_state.tool_calls
        if 0 < left <= _WRAP_UP_MARGIN:
            messages.append({"role": "user", "content":
                             f"{left} tool call(s) left in this task's budget. Fire what "
                             f"matters most now and stop; anything you cannot reach goes "
                             f"back to the orchestrator to re-plan."})

    run_state.budget_hit = True
    run_state.errors.append(f"turn cap ({_MAX_TURNS}) reached without the task ending")
    return run_state


def _refresh(dispatch: dict, reobserve) -> dict | None:
    """The dispatch again, with a freshly assembled `planning` block.

    The WHOLE dispatch, not the planning block alone: `roles` and `sheets_by_file`
    are what a `propose_recon` argument is written in terms of, and handing back a
    bare inventory would leave the model matching measures against roles it has to
    scroll for. It is the same document it was given, re-observed.

    Returns None rather than raising if re-observation fails — a stale view is bad,
    and losing the turn to an exception is worse. `reobserve` reads the store, and
    a read that fails is news for the run, not a reason to end the task.
    """
    try:
        planning = reobserve()
    except Exception:  # noqa: BLE001
        return None
    if not planning or planning == dispatch.get("planning"):
        return None  # nothing actually changed; another copy would only be noise
    return {**dispatch, "planning": planning,
            "note": "RE-OBSERVED: the planning view below replaces the one you were "
                    "given — a tool you called changed it."}


def _invoke(name: str, args: dict, *, tools: dict, run_state: TaskRun) -> dict:
    """One tool call, with the two budgets applied.

    Exhausting a budget REDIRECTS, it does not abort (`R-40`'s shape, restated
    at `R-44`/§10.1.1): the call comes back as an error the model can read and
    work around, so a task that has spent its reads can still dispatch, and a
    task that has spent its dispatches can still stop cleanly.
    """
    if name not in tools:
        return {"error": f"unknown tool {name!r}"}

    # The plan gate, in CODE rather than in the prompt, for the same reason the
    # orch code-gates `synthesize_and_reply`: "ask before you act" enforced only
    # by an instruction is enforced most of the time, and the times it is not
    # are exactly the expensive ones. Refused as a tool RESULT, not raised —
    # the model has to see the refusal and go propose.
    if name in DISPATCH_TOOLS and not run_state.plan_approved:
        run_state.tool_calls += 1
        return {"error": "no approved plan — call propose_recon_plan first and stop; "
                         "nothing dispatches until the user has approved it"}

    run_state.tool_calls += 1
    if run_state.tool_calls > _MAX_TOOL_CALLS:
        return {"error": "tool-call budget spent for this task — stop now; what you could "
                         "not reach goes back to the orchestrator"}

    if name in READ_TOOLS:
        run_state.reads += 1
        if run_state.reads > _MAX_READS:
            return {"error": f"read budget ({_MAX_READS}) spent — decide with what you have, "
                             f"or dispatch"}

    try:
        result = tools[name](**args)
    except TypeError as e:
        return {"error": f"bad arguments for {name}: {e}"}
    except Exception as e:   # a tool implementation failing is news, not a crash
        run_state.errors.append(f"{name}: {e}")
        return {"error": f"{name} failed: {e}"}

    if name == "propose_recon_plan" and isinstance(result, dict):
        run_state.plan_question = result.get("question_id") or run_state.plan_question
        run_state.plan_approved = result.get("status") == "approved"

    if name in DISPATCH_TOOLS and isinstance(result, dict):
        run_state.dispatched.append({"recon_id": args.get("recon_id"),
                                     "verdict": result.get("verdict"), "tool": name})
    return result
