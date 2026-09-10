"""suba_tie_ai.py — the real LLM-backed subA worker (design.md §7.4's `ai`
backend; harness.py's own docstring already frames this as
"`ai | openai | heuristic` backends" — this module is the `ai` one).

Where suba_tie.py (the heuristic backend) hardcodes the verification steps
a model would decide, this module lets the model actually decide: given a
DispatchPacket, it calls resolve_side / verify_tie / reverse_lookup /
ask_recon_agent as tools and must call submit_outcome to finish. Every
DECISION is real model output; every NUMBER is still computed by
verifier.py/cellstore, never by the model — it interprets evidence, it
does not do arithmetic.

harness.py needed no changes for this: `diagnose_tie_llm` is just another
`worker_fn(packet, cellstore, active_hypotheses) -> Outcome` that raises
ParkRequested/BudgetExhausted on the same two non-success paths, so
harness.run_subA's gate/exit-code logic applies unmodified.

Scope: covers `verify_and_diagnose` (simple + composite ties) and
`internal_consistency` (hardcoded-cell decoding, e.g. SUMMARY!E22) — the
two objectives that are genuinely "is this evidence consistent" judgment
calls. `cross_tie_resolve` (residual correlation across families) stays on
the deterministic path in suba_tie.py/suba_crosstie.py for now — that's
pattern-mining across the whole pool, not a single dispatch's verdict, and
extending the tool surface for it is real follow-up work, not silently
dropped.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "services" / "p3-reconciliation"))

import llm_client  # noqa: E402
from contracts.outcome import VERDICTS, DayGridRow, Outcome, gate_schema_check  # noqa: E402
from harness import BudgetExhausted, ParkRequested  # noqa: E402
from verifier import resolve_side, verify_tie  # noqa: E402

# R-49/⑧: one fuse, not two. tie-007 died at 19 tool calls on turn 6 of 14 —
# the turn cap never bound, so it was measuring nothing while looking like a
# safeguard. _MAX_TOOL_CALLS is the real fuse for normal operation.
#
# OPEN: agent-task.md ⑧ says "drop _MAX_TURNS" outright, but it is not
# literally redundant — a model turn with NO tool call doesn't increment
# tool_call_count at all (see the loop below), so a model that just talks
# without ever calling a tool would spin unbounded without some turn-level
# backstop. Kept as exactly that: a backstop against the zero-tool-call
# degenerate case, not a second normal-operation fuse. Flagging the
# deviation rather than silently keeping it.
_MAX_TURNS = 40          # backstop only — see OPEN above; _MAX_TOOL_CALLS binds first in practice
_MAX_TOOL_CALLS = 30
_MAX_REPAIR_BOUNCES = 1  # design.md §7.4: "exactly ONE repair bounce" before forcing INVALID_OUTCOME

_SYSTEM = """You are a tie-verification worker in a tax reconciliation system. You are handed ONE dispatch packet: either a two-sided tie (lhs vs rhs) to verify, or a set of hardcoded-cell "targets" to check against their formula-derivable sources (no lhs/rhs — internal consistency only).

Your only job: gather evidence with the tools available, then call submit_outcome. A plain-text reply with no tool call accomplishes nothing and wastes a turn.

Verdicts you may submit:
- MATCHED — exact day-level match (call verify_tie first; every day matches)
- MATCHED_WITH_EXPLANATIONS — residuals fully explained by evidence you gathered (a hypothesis already active in context, or a reverse_lookup hit)
- LABEL_MISMATCH_RESOLVED — matches once a labeling/date-shift quirk is accounted for
- STRUCTURAL_MISPARSE_RESOLVED — an internal_consistency target resolved once you understand the workbook's structure (usually via a human answer already present in the packet's `answers`)
- GENUINE_VARIANCE — a real, unexplained gap after you've tried reverse_lookup on the divergent days
- TAXONOMY_GAP — the residual needs a client/human answer you cannot supply; also call ask_recon_agent

The packet's `context.findings` is what every OTHER recon on this case has already found — each with its verdict and its signed residuals — plus the case-level notes and hypotheses behind them. Read it before concluding: a residual that the sibling recon carries with the opposite sign on the same day is a family-level explanation, not a genuine variance of yours.

Rules: for a two-sided tie, always call resolve_side for both "lhs" and "rhs" before verify_tie. For a divergent day, call reverse_lookup before concluding GENUINE_VARIANCE — do not guess. If something is genuinely ambiguous and only a human can resolve it (e.g. "is this formula intentional or a copy-paste bug"), call ask_recon_agent with a specific question instead of fabricating an answer — parking is a valid, often correct outcome. If the packet's `answers` already contains a human's answer to your question, use it (that's a re-dispatch) rather than asking again."""

_TOOLS = [
    {"type": "function", "function": {
        "name": "resolve_side",
        "description": "Resolve one side (lhs or rhs) of the tie into a date-keyed series of values. Required before verify_tie.",
        "parameters": {"type": "object", "properties": {
            "side": {"type": "string", "enum": ["lhs", "rhs"]}}, "required": ["side"]}}},
    {"type": "function", "function": {
        "name": "verify_tie",
        "description": "Compare the two already-resolved sides day-by-day. Requires resolve_side for both sides first.",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "reverse_lookup",
        "description": "Search the whole case for other cell(s) summing to the given amount — use on a divergent day to find what explains it.",
        "parameters": {"type": "object", "properties": {
            "amount": {"type": "number"}}, "required": ["amount"]}}},
    {"type": "function", "function": {
        "name": "read_cell",
        "description": "Read one cell's value and formula (for internal_consistency targets).",
        "parameters": {"type": "object", "properties": {
            "sheet_name": {"type": "string"}, "addr": {"type": "string"}},
            "required": ["sheet_name", "addr"]}}},
    {"type": "function", "function": {
        "name": "resolve_formula",
        "description": "Follow a cell's formula references up to 5 hops, to see what it's actually derived from (for internal_consistency targets).",
        "parameters": {"type": "object", "properties": {
            "sheet_name": {"type": "string"}, "addr": {"type": "string"}},
            "required": ["sheet_name", "addr"]}}},
    {"type": "function", "function": {
        "name": "ask_recon_agent",
        "description": "Park this tie and ask a human/orchestrator a specific question — use when only human judgment can resolve it, not more evidence.",
        "parameters": {"type": "object", "properties": {
            "question": {"type": "string"}}, "required": ["question"]}}},
    {"type": "function", "function": {
        "name": "submit_outcome",
        "description": "Finish the task with your verdict.",
        "parameters": {"type": "object", "properties": {
            "verdict": {"type": "string", "enum": list(VERDICTS)},
            "match": {"type": "string", "description": "e.g. '28/28'"},
            "lhs_sum": {"type": "number"}, "rhs_sum": {"type": "number"},
            "residuals": {"type": "array", "description":
                         "Divergent days with NO explanation found. Exactly these two keys per "
                         "item — do not add lhs/rhs/delta, just the net diff.",
                         "items": {"type": "object", "properties": {
                             "day": {"type": "string"}, "diff": {"type": "number"}},
                             "required": ["day", "diff"]}},
            "explained": {"type": "array", "description":
                         "Divergent days you DID explain. Exactly these three keys per item.",
                         "items": {"type": "object", "properties": {
                             "day": {"type": "string"}, "diff": {"type": "number"},
                             "explained_by": {"type": "string"}},
                             "required": ["day", "diff", "explained_by"]}},
            "narrative": {"type": "string"},
            "scoped_question": {"type": "string"},
            "recon_working_notes": {"type": "array", "description":
                         "Case knowledge worth keeping beyond this run (a hypothesis, a "
                         "confirmed data-quality quirk) — NOT run narrative ('I checked X then Y'), "
                         "which is discarded. Only scope: 'case' items are promoted; omit this "
                         "entirely if you have nothing case-level to add.",
                         "items": {"type": "object", "properties": {
                             "scope": {"type": "string", "enum": ["case", "run"]},
                             "note_type": {"type": "string", "enum": ["hypothesis", "general_note"]},
                             "pointed_id": {"type": "string", "description":
                                           "what this note is about, e.g. a recon or cell ref_id"},
                             "content": {"type": "string"},
                             "residual_gap": {"type": "string"}},
                             "required": ["scope", "content"]}},
        }, "required": ["verdict", "narrative"]}}},
]

_SUBMITTABLE_VERDICTS = {v for v in VERDICTS if v not in ("INVALID_OUTCOME", "BUDGET_EXHAUSTED", "PARKED")}


def _side_spec(packet, side: str):
    return packet.tie.lhs if side == "lhs" else packet.tie.rhs


def _file_for_sheet(packet, sheet_name: str) -> str:
    for entry in packet.sheets:
        file_name, _, sheet = entry.partition("!")
        if sheet == sheet_name:
            return file_name
    return packet.sheets[0].split("!")[0]


def _task_json(packet) -> dict:
    task: dict = {"tie_id": packet.tie_id, "objective": packet.objective,
                  "guidance": packet.guidance, "sheets": packet.sheets, "answers": packet.answers}
    if packet.tie:
        tie = packet.tie
        task["tie"] = {
            "relationship_type": tie.relationship_type,
            "lhs": {"file": tie.lhs.anchor.file_name, "sheet": tie.lhs.anchor.sheet_name,
                    "columns": tie.lhs.selector.columns},
            "rhs": {"file": tie.rhs.anchor.file_name, "sheet": tie.rhs.anchor.sheet_name,
                    "columns": tie.rhs.selector.columns},
            "composite_day_match_min": tie.composite_day_match_min,
            "tolerance_policy": tie.tolerance_policy,
        }
    if packet.targets:
        task["targets"] = [{"cell": t.cell, "expected_source": t.expected_source,
                            "sheet_name": t.sheet_name} for t in packet.targets]
    return task


def _run_tool(name: str, args: dict, *, packet, cellstore, resolved: dict):
    """Executes one tool call. Returns (result_dict, outcome_or_None,
    park_exception_or_None). `resolved` accumulates resolve_side results
    across turns (side -> SideSeries) — mutated in place."""
    if name == "resolve_side":
        side = args.get("side")
        if side not in ("lhs", "rhs") or not packet.tie:
            return ({"error": "invalid side, or this packet has no tie (internal_consistency "
                              "objective — use read_cell/resolve_formula instead)"}, None, None)
        spec = _side_spec(packet, side)
        series = resolve_side(cellstore, spec, spec.selector.row_start, spec.selector.row_end,
                              file_name=spec.anchor.file_name, sheet_name=spec.anchor.sheet_name,
                              date_column=spec.selector.date_column)
        resolved[side] = series
        return ({"by_date": {d: v[0] for d, v in series.by_date.items()},
                "n_days": len(series.by_date)}, None, None)

    if name == "verify_tie":
        if "lhs" not in resolved or "rhs" not in resolved:
            return {"error": "call resolve_side for both lhs and rhs first"}, None, None
        vr = verify_tie(packet.tie, resolved["lhs"], resolved["rhs"], tie_id=packet.tie_id)
        resolved["_verify_result"] = vr
        return ({"checked": vr.checked, "matched": vr.matched, "score": vr.score,
                "lhs_sum": vr.lhs_sum, "rhs_sum": vr.rhs_sum, "day_grid": vr.day_grid()},
               None, None)

    if name == "reverse_lookup":
        used = resolved.get("_reverse_lookup_count", 0)
        if used >= packet.budgets.reverse_lookups:
            return ({"error": f"reverse_lookup budget ({packet.budgets.reverse_lookups}) "
                              f"exhausted for this dispatch — decide with what you already have"},
                   None, None)
        resolved["_reverse_lookup_count"] = used + 1
        hits = cellstore.reverse_lookup(abs(args.get("amount", 0)))
        return {"hits": [list(h) for h in hits[:10]]}, None, None

    if name == "read_cell":
        try:
            file_name = _file_for_sheet(packet, args["sheet_name"])
            cell = cellstore.read_cell(file_name, args["sheet_name"], args["addr"])
        except Exception as e:
            return {"error": str(e)}, None, None
        return cell, None, None

    if name == "resolve_formula":
        try:
            file_name = _file_for_sheet(packet, args["sheet_name"])
            chain = cellstore.resolve_formula(file_name, args["sheet_name"], args["addr"])
        except Exception as e:
            return {"error": str(e)}, None, None
        return chain, None, None

    if name == "ask_recon_agent":
        question = args.get("question") or "no question given"
        return ({}, None,
               ParkRequested(question=question,
                            state_digest=f"{packet.tie_id}: parked mid-verification by suba_tie_ai"))

    if name == "submit_outcome":
        verdict = args.get("verdict")
        if verdict not in _SUBMITTABLE_VERDICTS:
            return ({"error": f"invalid verdict {verdict!r}; choose one of "
                              f"{sorted(_SUBMITTABLE_VERDICTS)}"}, None, None)
        kwargs = {k: args[k] for k in ("match", "lhs_sum", "rhs_sum", "residuals", "explained",
                                       "narrative", "scoped_question", "recon_working_notes")
                 if args.get(k) is not None}
        # Defensive: the tool schema asks for exactly {day, diff[, explained_by]}, but a model
        # can still return extra/missing keys — drop malformed items rather than let a KeyError
        # in some later consumer (e.g. cross-family residual correlation) take the whole run down.
        if "residuals" in kwargs:
            kwargs["residuals"] = [{"day": r["day"], "diff": r["diff"]}
                                   for r in kwargs["residuals"]
                                   if isinstance(r, dict) and "day" in r and "diff" in r]
        if "explained" in kwargs:
            kwargs["explained"] = [{"day": r["day"], "diff": r["diff"],
                                    "explained_by": r.get("explained_by", "")}
                                   for r in kwargs["explained"]
                                   if isinstance(r, dict) and "day" in r and "diff" in r]
        if "recon_working_notes" in kwargs:
            kwargs["recon_working_notes"] = [n for n in kwargs["recon_working_notes"]
                                             if isinstance(n, dict) and n.get("content")]
        vr = resolved.get("_verify_result")
        if vr is not None:
            kwargs.setdefault("lhs_sum", vr.lhs_sum)
            kwargs.setdefault("rhs_sum", vr.rhs_sum)
            kwargs.setdefault("cell_refs", vr.cell_refs())
            kwargs.setdefault("day_grid", [DayGridRow(day=d["day"], lhs=d["lhs"], rhs=d["rhs"])
                                          for d in vr.day_grid()])
        outcome = Outcome(proposal_id=packet.tie_id, attempt=packet.attempt, verdict=verdict,
                          produced_by="suba_tie_ai", **kwargs)
        return {}, outcome, None

    return {"error": f"unknown tool {name!r}"}, None, None


def diagnose_tie_llm(packet, cellstore, active_hypotheses, *, case_id: str) -> Outcome:
    """The real worker_fn. Raises ParkRequested / BudgetExhausted exactly
    like the heuristic path, so harness.run_subA needs no changes."""
    resolved: dict = {}
    tool_call_count = 0
    repair_bounces = 0

    messages = [
        {"role": "system", "content": _SYSTEM},
        {"role": "user", "content": json.dumps({
            "task": _task_json(packet),
            # `findings` is the wake step's inputs, assembled by code at launch
            # (`recon_adapter._wake_context`): what every other recon on this
            # case has found so far — verdicts and SIGNED residuals — plus the
            # case knowledge behind them. Without it a worker diagnosing one
            # day's variance had no way to know the sibling tie is off by the
            # equal and opposite amount on the same day, and reported a genuine
            # variance that the family as a whole explains.
            "context": {"active_hypotheses": active_hypotheses,
                       "hints_in_scope": packet.context.get("hints_in_scope", []),
                       "findings": packet.context.get("findings", {})},
        }, default=str)},
    ]

    for turn in range(_MAX_TURNS):
        assistant_msg = llm_client.complete_with_tools(
            messages, _TOOLS, case_id=case_id, actor="suba_tie_ai", max_tokens=1500)
        messages.append(assistant_msg)
        tool_calls = assistant_msg.get("tool_calls") or []
        if not tool_calls:
            messages.append({"role": "user", "content":
                             "You must call a tool — resolve_side/verify_tie/reverse_lookup/"
                             "read_cell/resolve_formula to gather more evidence, ask_recon_agent "
                             "to park, or submit_outcome to finish."})
            continue

        for tc in tool_calls:
            tool_call_count += 1
            if tool_call_count > _MAX_TOOL_CALLS:
                raise BudgetExhausted({"turn": turn, "tool_calls": tool_call_count},
                                      recommendation="tool-call budget exceeded")
            name = tc["function"]["name"]
            try:
                args = json.loads(tc["function"]["arguments"] or "{}")
            except json.JSONDecodeError:
                args = {}

            result, outcome, park = _run_tool(name, args, packet=packet, cellstore=cellstore,
                                              resolved=resolved)
            if park is not None:
                raise park
            if outcome is not None:
                errors = gate_schema_check(outcome)
                if not errors:
                    return outcome
                if repair_bounces >= _MAX_REPAIR_BOUNCES:
                    return outcome  # harness's own gate forces INVALID_OUTCOME (EXIT 2)
                repair_bounces += 1
                result = {"gate_errors": errors,
                         "note": "submit_outcome was rejected — fix these specific fields and "
                                 "resubmit. This is your one repair attempt."}

            messages.append({"role": "tool", "tool_call_id": tc["id"],
                             "content": json.dumps(result, default=str)})

    raise BudgetExhausted({"turn": _MAX_TURNS, "tool_calls": tool_call_count},
                          recommendation="turn cap reached without submit_outcome")
