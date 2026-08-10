"""agent_recon.py — the event-driven decider (design.md §7.1), heuristic
backend. Its two original jobs here: draft the coverage plan from profiles
(deterministic post-check: every profile money-column claimed by >=1 entry),
and evaluate the wake-trigger table. **Hard boundary preserved even in the
heuristic backend**: this module never touches CellStore directly — it only
sees what `get_prepared_data`-equivalent structures (profiles, plan, findings
digests) hand it, exactly as design.md's raw-file ban requires.

Design addendum (2026-07-22, "agent_recon becomes a full tool-calling loop"):
`run_loop()` below is the real behavior change. Its tool calls ARE the
output — same shape as `suba_tie_ai.diagnose_tie_llm`. Tool *schemas* + the
turn loop live here; tool *implementations* are injected by the caller
(`recon_runtime.py`, which owns CellStore/harness/findings/plan I/O) as a
plain `dict[str, Callable[..., dict]]` — this module still never imports
cellstore/harness/DispatchPacket and never receives a CellStore instance,
preserving the ban by construction, exactly like the heuristic
`draft_coverage_plan`/`wake` below always have.
"""

from __future__ import annotations

import json as _json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import llm_client  # noqa: E402
from contracts.plan import CoveragePlan, PlanEntry  # noqa: E402

WAKE_TRIGGERS_IMMEDIATE = (
    "question_for_recon", "hypothesis_proposed", "residual_correlation",
    "human_action", "budget_exhausted", "invalid_outcome", "forced_timeout",
)

_WAKE_SYSTEM = (
    "You are agent_recon, the decider in a tax reconciliation system. You "
    "are given a batch of coverage-plan entries that are ready to dispatch "
    "for verification, plus recent findings and any active hypotheses. "
    "For EACH entry, write one short guidance sentence for the worker that "
    "will actually verify it — point out anything from the findings/"
    "hypotheses that's relevant (e.g. \"check hyp-card-swap-netting before "
    "concluding a genuine variance\"), or just \"straightforward day-level "
    "match expected\" if there's nothing special.\n\n"
    "Reply with ONLY a JSON object mapping tie_id to guidance string, "
    "nothing else — no markdown fences, no commentary."
)


def draft_coverage_plan(*, tender_totals: dict[str, float], known_families: dict[str, dict],
                        case_period_total: dict[str, float] | None = None) -> CoveragePlan:
    """Deterministic plan draft (design.md §4 step 4): every tender column
    with real activity gets a plan entry from `known_families` (the tie
    catalogue's prior — which counterpart each tender family expects);
    zero-activity columns fold into one waived entry; the post-check is
    that every tender in `tender_totals` appears in exactly one entry."""
    entries: list[PlanEntry] = []
    claimed: set[str] = set()

    for i, (family_id, spec) in enumerate(known_families.items(), start=1):
        entries.append(PlanEntry(
            id=f"plan-{i:02d}", family=spec["family"], source=spec["source"],
            counterpart=spec.get("counterpart"),
            status="missing_document" if spec.get("counterpart") is None and spec.get("missing_document")
                  else ("waived" if spec.get("waived") else "proposed"),
            note=spec.get("note"), rationale=spec.get("rationale"),
            tie_id=spec.get("tie_id"),
        ))
        claimed.update(spec.get("claims_tenders", []))

    zero_activity = [t for t, total in tender_totals.items()
                     if abs(total) <= 0.01 and t not in claimed]
    claimed.update(zero_activity)
    if zero_activity:
        entries.append(PlanEntry(
            id=f"plan-{len(entries) + 1:02d}", family="zero-activity tender columns",
            source=f"{len(zero_activity)} SS columns ({', '.join(sorted(zero_activity))})",
            counterpart=None, status="waived",
            rationale="waived: zero activity this period",
        ))

    unclaimed = set(tender_totals) - claimed
    if unclaimed:
        # The post-check design.md §4 step 4 requires: a re-prompt in the
        # real (LLM) path; the heuristic backend's equivalent is a loud
        # auto-entry so the human sees it at approval, never a silent drop.
        entries.append(PlanEntry(
            id=f"plan-{len(entries) + 1:02d}", family="unclaimed tender columns",
            source=", ".join(sorted(unclaimed)), counterpart=None, status="waived",
            rationale="expected_counterpart: unknown — auto-entry, needs human review",
        ))

    return CoveragePlan(entries=entries)


def evaluate_wake_trigger(*, pending_findings: list[dict], pool_empty: bool,
                          batch_done: bool) -> str | None:
    """Wake policy table (design.md §7.1) — no debounced middle class.
    Returns the trigger name, or None if nothing warrants a wake."""
    for f in pending_findings:
        if f.get("type") in ("question_for_recon", "hypothesis_proposed", "residual_correlation",
                             "user_answer"):
            return f["type"] if f["type"] != "user_answer" else "human_action"
        if f.get("type") == "tie_outcome" and f.get("verdict") in (
                "BUDGET_EXHAUSTED", "INVALID_OUTCOME"):
            return "forced_non_success_exit"
    if batch_done:
        return "batch_done"
    if pool_empty:
        return "pool_empty"
    return None


def wake(*, batch: list[dict], findings_tail: list[dict], active_hypotheses: list[dict],
        case_id: str) -> dict[str, str]:
    """One real LLM decision (design.md's "agent_recon — the event-driven
    decider": input = findings-log tail + session digest; output = actions).
    Given a batch of ready-to-dispatch plan entries plus recent findings and
    committed hypotheses, authors per-tie guidance for the worker that will
    actually verify each one. Falls back to generic guidance on any
    call/parse failure — a wake that can't produce useful guidance should
    degrade, never block dispatch."""
    fallback = {b["tie_id"]: "Verify per plan entry; no special guidance available."
               for b in batch}
    user = _json.dumps({"batch": batch, "recent_findings": findings_tail[-20:],
                        "active_hypotheses": active_hypotheses}, default=str)
    try:
        text = llm_client.complete(_WAKE_SYSTEM, user, case_id=case_id, actor="agent_recon",
                                   max_tokens=600)
    except RuntimeError:
        return fallback
    try:
        parsed = _json.loads(text)
    except _json.JSONDecodeError:
        return fallback
    if not isinstance(parsed, dict):
        return fallback
    return {**fallback, **{k: v for k, v in parsed.items() if isinstance(v, str)}}


# ============================================================ tool-calling loop
# Design addendum (2026-07-22), "Revision" subsection — the eight tools, and
# the loop's exit condition (>=1 reply/ask_user call, subtext narrated
# throughout, amend_plan/subA_tie are mid-loop actions not terminal tools).

_MAX_TURNS = 14
_MAX_TOOL_CALLS = 48  # generous: a single "accept the plan" event can fan out
                      # into ~10 subA_tie dispatches plus read-tool calls

_LOOP_SYSTEM = """You are agent_recon, the decider in a live tax reconciliation session. You are handed ONE inbound chat/button event and must decide what to do about it, using tools — your tool calls (and any new plan entries/dispatches/questions they cause) ARE your output, not narration alone.

Read tools (never mutate anything, call freely to orient yourself):
- tie_data(tie_id?, family?, sheet?, status?, verdict?, query?, include_history?) — query already-computed tie state. Never touches raw files.
- get_plan_status(family?) — the live coverage plan, including entries with no dispatched tie yet.
- get_findings_digest(types?, since_seq?) — recent findings-log rows (tie_outcome / hypothesis_proposed / residual_correlation / finding / user_answer).
- get_open_questions() — currently open pending questions, so you don't open a duplicate.

Mid-loop actions (callable any number of times, in any order; narrate around them with plain text as you go — that plain text is always shown to the user, it is not hidden):
- amend_plan(entries) — add new plan entries (status "proposed") or edit/remove existing ones, but ONLY while they are still "proposed". Never touch an entry that has moved past "proposed" this way — a dispute on real work goes through subA_tie's reopen path instead. Exception: op "resolve_exception" closes a "tied_with_open_exception" entry once the human's answer has settled the cross-family question — that's applying an answer, not re-verifying, so it does not re-dispatch.
- subA_tie(tie_id, guidance, answers?) — dispatch a tie for verification (a brand-new tie, or re-verifying/continuing an existing one). A brand-new tie (no prior work/tie/<id>.json) is REFUSED unless its linked plan entry is "confirmed" — confirm it with amend_plan first. Re-dispatching an existing tie has no such precondition.

Terminal-for-the-turn actions (core text — the turn's official statement of record; you MUST call at least one of these before you stop, and it is legal to call more than one, e.g. two unrelated new questions):
- ask_user(text, options?) — open a question card for the human. `options`, if given, render as canned buttons, but a free-text box is always present regardless — there is no pure closed-choice question. Use this for anything needing human judgment/consent (a new plan entry you want to propose, a real client-facing question a worker parked, cross-family correlations needing an explanation) — an agent-initiated action (something YOU noticed, not something the user explicitly asked for) always goes through ask_user before it takes effect, never silently.
- reply(text) — answer a genuinely explanatory question straight from whatever the read tools turned up. Mutates nothing.

Consent rule: an explicit user instruction is its own consent (e.g. "recheck tie-004", "run the plan") — act immediately, no extra ask_user round-trip. Something YOU noticed that the user didn't ask about goes through ask_user first.

CRITICAL — "accept"/"confirm"/"run the plan" means finish the work, not just confirm it. If the user accepts the coverage plan, do NOT stop after amend_plan confirms the entries. In the SAME turn, go on to call subA_tie for every newly-confirmed entry that has a tie_id, one dispatch call after another, until each has either reached a terminal verdict or produced something that needs a human (a park, a scoped question, a cross-family alert) — only THEN call reply/ask_user to report what happened. "Proceeding to the next step" and then stopping without having taken that step is invalid — narrate progress with plain text between dispatches if you like, but keep calling tools until the confirmed work is actually done or genuinely blocked on a human.

Never end a turn having only called amend_plan/subA_tie with no reply/ask_user — that is invalid. Never fabricate a verdict or number yourself; only subA_tie's dispatched workers compute those."""

_TOOLS = [
    {"type": "function", "function": {
        "name": "tie_data",
        "description": "Read-only query over already-computed tie state (work/tie/*.json + findings + plan_status). Never touches raw files/CellStore.",
        "parameters": {"type": "object", "properties": {
            "tie_id": {"type": "string"}, "family": {"type": "string"}, "sheet": {"type": "string"},
            "status": {"type": "string"}, "verdict": {"type": "string"}, "query": {"type": "string"},
            "include_history": {"type": "boolean", "description": "true also returns each matched tie's full round-by-round record"},
        }, "required": []}}},
    {"type": "function", "function": {
        "name": "get_plan_status",
        "description": "The live coverage plan (all entries, including ones with no dispatched tie yet).",
        "parameters": {"type": "object", "properties": {
            "family": {"type": "string"}}, "required": []}}},
    {"type": "function", "function": {
        "name": "get_findings_digest",
        "description": "Recent findings-log rows — broader blackboard read than tie_data's per-tie summary.",
        "parameters": {"type": "object", "properties": {
            "types": {"type": "array", "items": {"type": "string"}},
            "since_seq": {"type": "integer"}}, "required": []}}},
    {"type": "function", "function": {
        "name": "get_open_questions",
        "description": "Currently open pending_questions, so you can check whether something is already covered before opening a duplicate.",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "amend_plan",
        "description": "Add new plan entries (status proposed) or edit/remove existing proposed entries. 'resolve_exception' closes a tied_with_open_exception entry once the human's answer has settled it (no re-dispatch). One CoveragePlan per case, mutated in place.",
        "parameters": {"type": "object", "properties": {
            "entries": {"type": "array", "items": {"type": "object", "properties": {
                "op": {"type": "string", "enum": ["add", "confirm", "edit", "remove", "resolve_exception"]},
                "id": {"type": "string", "description": "required for confirm/edit/remove/resolve_exception; omit for add"},
                "family": {"type": "string"}, "source": {"type": "string"},
                "counterpart": {"type": "string"}, "rationale": {"type": "string"},
                "tie_id": {"type": "string"},
                "note": {"type": "string", "description": "resolve_exception only: the human's resolution text"},
            }, "required": ["op"]}}}, "required": ["entries"]}}},
    {"type": "function", "function": {
        "name": "subA_tie",
        "description": "Dispatch a tie for verification — a brand-new tie, or re-verifying/continuing an existing one (attempt = last + 1). New ties require a confirmed plan entry first.",
        "parameters": {"type": "object", "properties": {
            "tie_id": {"type": "string"}, "guidance": {"type": "string"},
            "answers": {"type": "array", "items": {"type": "object", "properties": {
                "question_id": {"type": "string"}, "text": {"type": "string"}}}},
        }, "required": ["tie_id", "guidance"]}}},
    {"type": "function", "function": {
        "name": "ask_user",
        "description": "Open a question card for the human. Free-text box always present regardless of options.",
        "parameters": {"type": "object", "properties": {
            "text": {"type": "string"},
            "options": {"type": "array", "items": {"type": "string"}}},
            "required": ["text"]}}},
    {"type": "function", "function": {
        "name": "reply",
        "description": "Answer a genuinely explanatory question. Mutates nothing.",
        "parameters": {"type": "object", "properties": {
            "text": {"type": "string"}}, "required": ["text"]}}},
]

_CORE_TEXT_TOOLS = ("ask_user", "reply")


def run_loop(*, case_id: str, user_text: str, tools: dict) -> dict:
    """The real multi-turn loop (design addendum "Revision" subsection).
    `tools` is a dict[name -> Callable[..., dict]] of the eight tool
    *implementations*, injected by recon_runtime.py — this module never
    imports cellstore/harness/DispatchPacket and never receives a CellStore
    instance, so the raw-file ban holds even here.

    Returns {"text": str, "opened_question_ids": [...], "turns": int}. The
    returned `text` is every subtext/core-text segment produced this loop,
    joined in call order — subtext is always visible, core text (ask_user/
    reply) carries a `[question_id]` marker for ask_user so the existing
    frontend QuestionCard renders it with zero new UI."""
    missing = [name for name in ("tie_data", "get_plan_status", "get_findings_digest",
                                 "get_open_questions", "amend_plan", "subA_tie",
                                 "ask_user", "reply") if name not in tools]
    if missing:
        raise ValueError(f"run_loop missing tool implementations: {missing}")

    messages = [
        {"role": "system", "content": _LOOP_SYSTEM},
        {"role": "user", "content": user_text},
    ]
    segments: list[str] = []
    opened_question_ids: list[str] = []
    closed_with_core_text = False
    tool_call_count = 0

    for turn in range(_MAX_TURNS):
        assistant_msg = llm_client.complete_with_tools(
            messages, _TOOLS, case_id=case_id, actor="agent_recon", max_tokens=1200)
        messages.append(assistant_msg)
        if assistant_msg.get("content"):
            segments.append(assistant_msg["content"])  # subtext — always shown

        tool_calls = assistant_msg.get("tool_calls") or []
        if not tool_calls:
            if closed_with_core_text:
                break
            messages.append({"role": "user", "content":
                             "You must end with at least one reply/ask_user call — a turn that "
                             "only narrates or calls amend_plan/subA_tie and stops is invalid."})
            continue

        for tc in tool_calls:
            tool_call_count += 1
            name = tc["function"]["name"]
            try:
                args = _json.loads(tc["function"]["arguments"] or "{}")
            except _json.JSONDecodeError:
                args = {}

            if tool_call_count > _MAX_TOOL_CALLS:
                result = {"error": "tool-call budget exhausted for this event — wrap up with "
                                   "reply/ask_user using what you already have"}
            elif name not in tools:
                result = {"error": f"unknown tool {name!r}"}
            else:
                try:
                    result = tools[name](**args)
                except TypeError as e:
                    result = {"error": f"bad arguments for {name}: {e}"}

            if name in _CORE_TEXT_TOOLS and isinstance(result, dict) and not result.get("error"):
                closed_with_core_text = True
                if name == "ask_user":
                    qid = result.get("question_id", "?")
                    segments.append(f"[{qid}] {args.get('text', '')}")
                    opened_question_ids.append(qid)
                else:
                    segments.append(args.get("text", ""))

            messages.append({"role": "tool", "tool_call_id": tc["id"],
                             "content": _json.dumps(result, default=str)})

        if closed_with_core_text:
            # The loop's exit condition (design addendum): stop as soon as a
            # turn that included at least one reply/ask_user call finishes —
            # amend_plan/subA_tie are mid-loop actions, not terminal, but a
            # turn is done once it's said something official.
            break

    if not closed_with_core_text:
        segments.append("I wasn't able to reach a clear answer or question for this within the "
                        "turn budget — please try rephrasing, or ask for status.")

    return {"text": "\n\n".join(s for s in segments if s), "opened_question_ids": opened_question_ids,
           "turns": turn + 1}
