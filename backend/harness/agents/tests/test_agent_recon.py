"""agent-recon — the decider between the orch and the workers (`reAct.md` §8).

The model is stubbed **in these tests only**; the loop, the budgets, the R-21
enforcement and the tool dispatch are the real ones. There is no heuristic
backend inside the module — `complete_fn` is a parameter for exactly this
reason, the same seam `worker` and `decider` are elsewhere in this layer.

Run: `python3 -m pytest backend/harness/agents/tests/test_agent_recon.py -q`
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "harness" / "agents"))

import agent_recon as AR  # noqa: E402


class StubLLM:
    """Scripted assistant turns, plus the transcript it was driven with."""

    def __init__(self, turns):
        self.turns = list(turns)
        self.seen: list[list[dict]] = []

    def __call__(self, messages, tools, *, case_id, actor, max_tokens=0):
        self.seen.append(list(messages))
        if not self.turns:
            return {"role": "assistant", "content": "nothing further", "tool_calls": None}
        return self.turns.pop(0)


def _call(name, args=None, cid=None):
    return {"id": cid or f"call-{name}", "type": "function",
            "function": {"name": name, "arguments": json.dumps(args or {})}}


def _turn(content, calls=None):
    return {"role": "assistant", "content": content, "tool_calls": calls}


def _tools(**overrides):
    """Every declared implementation, each recording what it was asked."""
    log: list[tuple] = []

    def _mk(name, result):
        def _fn(**kw):
            log.append((name, kw))
            return result(**kw) if callable(result) else result
        return _fn

    tools = {
        "get_recon": _mk("get_recon", {"id": "recon-004", "results": []}),
        "query_recons": _mk("query_recons", []),
        "get_recon_plan": _mk("get_recon_plan", []),
        "get_working_notes": _mk("get_working_notes", []),
        "get_file_profile": _mk("get_file_profile", {"file_id": "file-001"}),
        "amend_plan": _mk("amend_plan", {"applied": [], "refused": []}),
        # Approved by default so the existing tests exercise the loop they were
        # written for; the gate itself is tested separately below.
        "propose_recon_plan": _mk("propose_recon_plan",
                                  {"status": "approved", "question_id": "q-01",
                                   "their_answer": "looks right"}),
        "ensure_file_profiled": _mk("ensure_file_profiled", {"status": "already_fresh"}),
        "ensure_measures_assigned": _mk("ensure_measures_assigned",
                                        {"status": "already_assigned", "assigned": True}),
        "propose_recon": _mk("propose_recon", lambda **kw: {"written": True,
                                                            "recon_id": "recon-009",
                                                            "kind": kw.get("kind")}),
        "subA_recon": _mk("subA_recon", lambda **kw: {"recon_id": kw.get("recon_id"),
                                                      "verdict": "MATCHED"}),
        "subA_crosstie": _mk("subA_crosstie", lambda **kw: {"recon_id": kw.get("recon_id"),
                                                            "verdict": "TAXONOMY_GAP"}),
    }
    tools.update(overrides)
    tools["_log"] = log
    return tools


DISPATCH = {"task_id": "task-001", "gap_id": "gap-01", "orch_guidance": "tie the card family",
            "requested_recons": ["recon-004"], "recons": [{"recon_id": "recon-004"}]}


def _propose(recon_id="recon-004"):
    """The turn every task now has to open with. `subA_*` is code-gated on an
    approved plan, so a test that dispatches without one is testing the gate,
    not the thing it means to test."""
    return _turn("proposing the plan", [_call("propose_recon_plan", {
        "summary": "verify the card family", "steps": [{"recon_id": recon_id, "why": "asked"}]})])


def _run(turns, tools=None, *, approved=True):
    """`approved` prepends the proposal turn. Pass False to exercise the gate."""
    if approved:
        turns = [_propose(), *turns]
    tools = tools or _tools()
    llm = StubLLM(turns)
    run = AR.run(case_id="c", dispatch=DISPATCH, tools={k: v for k, v in tools.items()
                                                        if not k.startswith("_")},
                 complete_fn=llm)
    return run, tools["_log"], llm


# --- the layer's boundary --------------------------------------------------


def test_no_tool_at_this_layer_reaches_a_cell():
    """`R-42` — the quarantine sits at subA. This layer dispatches something
    that touches raw data and gets a typed result back; it never reads one
    itself, and the absence of the tool is what enforces that, not a rule in
    the prompt."""
    names = {s["function"]["name"] for s in AR.tool_schemas()}
    assert names == set(AR.TOOL_NAMES)
    assert not names & {"read_cell", "resolve_side", "resolve_formula", "reverse_lookup",
                        "verify_tie", "query_transactions"}


def test_it_cannot_speak_to_the_user():
    """§12.1 — only the orch's close-out speaks. A parked question travels up
    as a working note; there is no `reply` and no `ask_user` here."""
    names = {s["function"]["name"] for s in AR.tool_schemas()}
    assert not names & {"reply", "ask_user", "synthesize_and_reply"}


def test_a_missing_implementation_is_a_programming_error():
    """Not a tool result the model would try to work around."""
    with pytest.raises(ValueError, match="subA_crosstie"):
        AR.run(case_id="c", dispatch=DISPATCH,
               tools={n: (lambda **kw: {}) for n in AR.TOOL_NAMES if n != "subA_crosstie"},
               complete_fn=StubLLM([]))


# --- R-21: think before act ------------------------------------------------


def test_a_dispatch_with_no_stated_reason_is_rejected(): 
    """`R-21` — the same mechanism as the orch's §5.2. A numeric check fired
    without a reason is the model reaching for the tool it has rather than the
    recon the data calls for, which is the failure this layer exists to
    avoid."""
    run, log, llm = _run([
        _turn(None, [_call("subA_recon", {"recon_id": "recon-004", "guidance": "g"})]),
        _turn("recon-004 is the credit half of the card family; firing it first.",
              [_call("subA_recon", {"recon_id": "recon-004", "guidance": "g"})]),
        _turn("done"),
    ])
    assert [name for name, _ in log] == ["propose_recon_plan", "subA_recon"], \
        "the bare turn must not have dispatched"
    nudge = llm.seen[2][-1]   # [0] is the proposal turn, [1] the bare dispatch
    assert nudge["role"] == "user" and "Say why before you act" in nudge["content"]
    assert run.dispatched == [{"recon_id": "recon-004", "verdict": "MATCHED",
                               "tool": "subA_recon"}]


def test_the_narrative_is_kept_and_stays_here():
    """`R-46`/`R-22`: the run narrative is the layer's own, and it does not
    cross upward — `run_task` never puts it in the submission."""
    run, _, _ = _run([
        _turn("firing the credit half first", [_call("subA_recon",
                                                     {"recon_id": "recon-004", "guidance": "g"})]),
        _turn("that residual is unexplained — stopping and reporting"),
    ])
    assert run.narrative == ["proposing the plan",
                             "firing the credit half first",
                             "that residual is unexplained — stopping and reporting"]


# --- budgets: they redirect, they do not abort -----------------------------


def test_the_read_budget_redirects_rather_than_ending_the_task():
    """`R-44` — a task scoped to one family must not spend its whole allowance
    orienting. Exhausting reads forces the next call to be an action; it does
    not end the task (`R-40`'s shape)."""
    reads = [_turn(f"orienting {i}", [_call("query_recons", cid=f"r{i}")])
             for i in range(AR._MAX_READS + 3)]
    reads.append(_turn("now dispatching",
                       [_call("subA_recon", {"recon_id": "recon-004", "guidance": "g"})]))
    reads.append(_turn("done"))
    run, log, _ = _run(reads)

    assert run.reads == AR._MAX_READS + 3
    assert len([n for n, _ in log if n == "query_recons"]) == AR._MAX_READS
    assert run.dispatched, "the task must still be able to dispatch after reads run out"


def test_the_tool_budget_warns_before_it_bites():
    """§11.1 — an answer extracted from unfinished reasoning is worse than no
    answer, so the cap announces itself first and the task lands deliberately."""
    turns = [_turn(f"call {i}", [_call("query_recons", cid=f"c{i}")])
             for i in range(AR._MAX_TOOL_CALLS + 2)]
    turns.append(_turn("stopping"))
    _, _, llm = _run(turns)

    warnings = [m for msgs in llm.seen for m in msgs
                if m.get("role") == "user" and "tool call(s) left" in (m.get("content") or "")]
    assert warnings, "the cap bit with no warning"
    # …and the calls past the cap come back as a refusal the model can read,
    # not an exception that ends the task.
    refusals = [m for msgs in llm.seen for m in msgs
                if m.get("role") == "tool" and "budget spent" in (m.get("content") or "")]
    assert refusals


def test_an_unknown_tool_is_an_answerable_error():
    run, log, _ = _run([
        _turn("trying something", [_call("read_cell", {"addr": "E22"})]),
        _turn("fine, dispatching instead",
              [_call("subA_recon", {"recon_id": "recon-004", "guidance": "g"})]),
        _turn("done"),
    ])
    assert [n for n, _ in log] == ["propose_recon_plan", "subA_recon"]
    assert run.dispatched


def test_a_failing_tool_is_news_not_a_crash():
    def _boom(**kw):
        raise RuntimeError("cellstore unavailable")

    run, _, _ = _run([
        _turn("dispatching", [_call("subA_recon", {"recon_id": "recon-004", "guidance": "g"})]),
        _turn("giving up"),
    ], tools=_tools(subA_recon=_boom))
    assert run.errors and "cellstore unavailable" in run.errors[0]
    assert run.dispatched == [], "a raise is not a verdict"


def test_the_task_ends_when_the_model_stops_calling_tools():
    """There is no `done` tool: claiming done is not this layer's to make
    (§13). The gate decides whether the work was finished."""
    run, _, _ = _run([
        _turn("firing", [_call("subA_recon", {"recon_id": "recon-004", "guidance": "g"})]),
        _turn("recon-004 matched; nothing else in scope"),
    ])
    assert run.turns == 3   # the proposal turn, the dispatch, the stop
    assert not run.budget_hit


# --- the plan gate ---------------------------------------------------------


def test_nothing_dispatches_before_the_user_approves_a_plan():
    """The user sees the plan before any worker runs. Enforced in code, not by
    the prompt: "ask before you act" held only by instruction is held most of
    the time, and the times it is not are the expensive ones."""
    run, log, _ = _run([
        _turn("firing straight away",
              [_call("subA_recon", {"recon_id": "recon-004", "guidance": "g"})]),
        _turn("understood — stopping"),
    ], approved=False)

    assert [n for n, _ in log] == [], "a worker ran with no approved plan"
    assert run.dispatched == []


def test_the_refusal_is_a_tool_result_the_model_can_act_on():
    """Refused, not raised. The model has to SEE the refusal and go propose —
    an exception would end the task instead of redirecting it."""
    run, log, llm = _run([
        _turn("firing", [_call("subA_recon", {"recon_id": "recon-004", "guidance": "g"})]),
        _propose(),
        _turn("approved — firing now",
              [_call("subA_recon", {"recon_id": "recon-004", "guidance": "g"})]),
        _turn("done"),
    ], approved=False)

    refusals = [m for msgs in llm.seen for m in msgs
                if m.get("role") == "tool" and "no approved plan" in (m.get("content") or "")]
    assert refusals, "the model never saw why it was refused"
    assert [n for n, _ in log] == ["propose_recon_plan", "subA_recon"]
    assert run.plan_approved and run.dispatched


def test_an_unapproved_proposal_leaves_the_task_waiting_not_failed():
    """`awaiting_approval` is a task that did the one thing it was allowed to
    do. It is not an error, and it must not read as one."""
    run, _, _ = _run([
        _propose(),
        _turn("the plan is with the user; stopping"),
    ], approved=False, tools=_tools(propose_recon_plan=lambda **kw: {
        "status": "awaiting_approval", "question_id": "q-01"}))

    assert run.plan_question == "q-01"
    assert not run.plan_approved
    assert run.errors == []
    assert run.dispatched == []


def test_the_r21_rejection_answers_every_tool_call_it_rejects():
    """An assistant message carrying `tool_calls` is only a valid history once
    each `tool_call_id` has been answered. Rejecting with a bare user turn left
    them unanswered, so the NEXT request 400s and the task dies on the nudge it
    was supposed to read — the failure this asserts against."""
    run, log, llm = _run([
        _turn(None, [_call("subA_recon", {"recon_id": "recon-004", "guidance": "g"}),
                     _call("subA_recon", {"recon_id": "recon-005", "guidance": "g"})]),
        _turn("recon-004 first: it is the credit half.",
              [_call("subA_recon", {"recon_id": "recon-004", "guidance": "g"})]),
        _turn("done"),
    ])

    sent = llm.seen[2]
    answered = {m["tool_call_id"] for m in sent if m["role"] == "tool"}
    for m in sent:
        if m["role"] == "assistant" and m.get("tool_calls"):
            for c in m["tool_calls"]:
                assert c["id"] in answered, f"{c['id']} left unanswered"
    assert sent[-1]["role"] == "user" and "Say why before you act" in sent[-1]["content"]
    assert [name for name, _ in log] == ["propose_recon_plan", "subA_recon"]


def test_a_task_that_calls_nothing_at_all_is_nudged_before_it_ends():
    """A turn with no tool call ENDS the task, which is right once work has
    been done and wrong when none has: the model has narrated a plan rather
    than making one. The orch loop already nudges for exactly this ("thinking
    out loud — ask it to act"); this layer did not, so a planning task could
    return empty having described everything it intended to do."""
    run, log, llm = _run([
        _turn("I intend to reconcile the card family and the cash."),
        _propose(),
        _turn("firing it", [_call("subA_recon", {"recon_id": "recon-004", "guidance": "g"})]),
        _turn("done"),
    ], approved=False)
    nudge = llm.seen[1][-1]
    assert nudge["role"] == "user" and "not called a tool" in nudge["content"]
    assert [n for n, _ in log] == ["propose_recon_plan", "subA_recon"], \
        "the nudge must let the task go on to do real work"


def test_the_idle_nudge_is_bounded_so_a_silent_model_still_terminates():
    """Bounded, or a model that will not act spins until the turn cap. After
    the limit the task ends and the gate reports what it did not do."""
    run, log, _ = _run([_turn("still thinking") for _ in range(6)], approved=False)
    assert run.tool_calls == 0
    assert not run.budget_hit, "it must end by returning, not by exhausting turns"
