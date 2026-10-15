"""Tests for the agent loop's thinking and write steps.

The LLM is stubbed **in tests only** — never in the runtime path. There is no
mock backend in the harness; `llm_client` is the one wrapper and the real model
is what a run exercises.

Run: `python3 -m pytest backend/harness/orch/tests/test_loop.py -q`
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "harness"))

from orch import loop as L, state as S  # noqa: E402
from orch.activity import ActivityFeed  # noqa: E402
from orch.tools_action import ACTION_TOOL_NAMES, ActionTools, action_tool_schemas  # noqa: E402
from orch.tools_read import ReadTools  # noqa: E402
from orch.tests.case_seed import seed_case  # noqa: E402
from store.json_store import JsonStore  # noqa: E402

CASE = "chua-a-2026-02"


class StubLLM:
    """Returns scripted assistant turns. Test-only."""

    def __init__(self, turns):
        self.turns = list(turns)
        self.calls = 0

    def __call__(self, messages, tools, *, case_id, actor, max_tokens=2048):
        self.calls += 1
        return self.turns.pop(0) if self.turns else {
            "role": "assistant", "content": "done", "tool_calls": None}


def _call(name, args=None, cid=None):
    return {"id": cid or f"call-{name}", "type": "function",
            "function": {"name": name, "arguments": json.dumps(args or {})}}


def _turn(content, calls=None):
    return {"role": "assistant", "content": content, "tool_calls": calls}


@pytest.fixture(scope="module")
def store(tmp_path_factory):
    s = JsonStore(tmp_path_factory.mktemp("sandbox"))
    seed_case(s, CASE)
    s.append("turns", {"turn_id": "turn-001", "type": "user", "text": "reconcile"},
             case_id=CASE, by_entity="human", session="session-1")
    return s


@pytest.fixture()
def env(store, monkeypatch):
    st = S.OrchState(case_id=CASE, session="session-1", answers_turn="turn-001",
                     user_intent="reconcile the card family")
    st.objectives = [S.Objective("obj-01", "reconcile the card family")]
    st.orch_plan = [S.Gap("gap-01", "obj-01", "card family tie")]
    reads = ReadTools(store, CASE, session="session-1", thread="turn-001", state=st)
    actions = ActionTools(store, st, session="session-1")
    feed = ActivityFeed.load(store, CASE, "session-1", "turn-001")
    return store, st, reads, actions, feed


def _run(env, turns, monkeypatch, **kw):
    store, st, reads, actions, feed = env
    stub = StubLLM(turns)
    monkeypatch.setattr(L.llm_client, "complete_with_tools", stub)
    res = L.run_round(store, st, round_no=kw.pop("round_no", 1), user_query="reconcile",
                      messages=[], reads_tools=reads, action_tools=actions,
                      activity_feed=feed, **kw)
    return res, stub


@pytest.mark.parametrize("stop_before_round", [True, False])
def test_stop_prevents_the_next_think_call(env, monkeypatch, stop_before_round):
    store, st, reads, actions, feed = env
    calls = []

    def request_stop():
        store.request_stop(case_id=CASE, session=st.session,
                           turn_id=st.answers_turn, requested_by="usr-001")

    def model(*args, **kwargs):
        calls.append(kwargs["actor"])
        if stop_before_round or len(calls) > 1:
            pytest.fail("the think loop called the model after a stop request")
        request_stop()
        return _turn("reading", [_call("case_overview")])

    monkeypatch.setattr(L.llm_client, "complete_with_tools", model)
    token = L.llm_client.bind_turn(store, case_id=CASE, session=st.session,
                                  turn_id=st.answers_turn)
    try:
        if stop_before_round:
            request_stop()
        with pytest.raises(L.llm_client.StopRequested):
            L.run_round(store, st, round_no=1, user_query="reconcile", messages=[],
                        reads_tools=reads, action_tools=actions, activity_feed=feed)
    finally:
        store.clear_stop_request(case_id=CASE, session=st.session, turn_id=st.answers_turn)
        L.llm_client.unbind_turn(token)

    assert calls == ([] if stop_before_round else ["orchestrator"])


def test_bare_tool_call_is_nudged(env, monkeypatch):
    """content: None beside a tool call gets the correction appended and is
    called again. This is and ⓪ proved it fires on real models."""
    turns = [
        _turn(None, [_call("case_overview")]),
        _turn("I need to see what is on this case first.", [_call("case_overview")]),
        _turn("Now I will plan.", [_call("set_objectives",
                                         {"objectives": [{"text": "tie the cards"}]})]),
    ]
    res, stub = _run(env, turns, monkeypatch)
    assert stub.calls == 3, "the nudged turn must be retried, not accepted"
    assert res.committed


def test_stop_during_think_prevents_returned_action(env, monkeypatch):
    store, st, reads, actions, feed = env
    original_objectives = [(objective.id, objective.text) for objective in st.objectives]

    def model(*args, **kwargs):
        store.request_stop(case_id=CASE, session=st.session,
                           turn_id=st.answers_turn, requested_by="usr-001")
        return _turn("planning", [_call("set_objectives", {"objectives": [{"text": "new goal"}]})])

    monkeypatch.setattr(L.llm_client, "complete_with_tools", model)
    token = L.llm_client.bind_turn(store, case_id=CASE, session=st.session, turn_id=st.answers_turn)
    try:
        with pytest.raises(L.llm_client.StopRequested):
            L.run_round(store, st, round_no=1, user_query="reconcile", messages=[],
                        reads_tools=reads, action_tools=actions, activity_feed=feed)
    finally:
        store.clear_stop_request(case_id=CASE, session=st.session, turn_id=st.answers_turn)
        L.llm_client.unbind_turn(token)

    assert [(objective.id, objective.text) for objective in st.objectives] == original_objectives


def test_read_tools_stay_in_think(env, monkeypatch):
    turns = [
        _turn("orienting", [_call("case_overview")]),
        _turn("checking the relationships", [_call("query_relationships")]),
        _turn("one in detail", [_call("get_relationship", {"id": "relationship-001"})]),
        _turn("now planning", [_call("set_objectives",
                                     {"objectives": [{"text": "tie the cards"}]})]),
    ]
    res, stub = _run(env, turns, monkeypatch)
    assert res.reads == 3
    assert stub.calls == 4
    assert res.committed


def test_first_action_tool_ends_think(env, monkeypatch):
    turns = [
        _turn("planning", [_call("set_objectives", {"objectives": [{"text": "x"}]})]),
        _turn("should not be reached", [_call("case_overview")]),
    ]
    res, stub = _run(env, turns, monkeypatch)
    assert stub.calls == 1
    assert res.actions == ["set_objectives"]


def test_commit_captures_orch_working_note(env, monkeypatch):
    """OPEN (): no action tool writes orch_working_notes, so loop.py
    code-captures the model's own reasoning at COMMIT instead."""
    store, st, _, _, _ = env
    turns = [
        _turn("because the case has no plan yet, set one",
              [_call("set_objectives", {"objectives": [{"text": "x"}]})]),
    ]
    _run(env, turns, monkeypatch)
    # The FULL note shape — `orch_state_j_working_notes` requires all six fields, and a
    # two-key note made every `S.save` a CheckViolation. `created_at` is a clock, so it
    # is asserted for presence and the rest by value.
    assert len(st.orch_working_notes) == 1
    note = st.orch_working_notes[0]
    assert note.pop("created_at")
    assert note == {
        "round": 1,
        "by_entity": "orchestrator",
        "type": "observation",
        "pointed_id": [],
        "content": "because the case has no plan yet, set one",
    }


def test_nothing_in_think_mutates_state(env, monkeypatch):
    store, st, _, _, _ = env
    before = st.as_dict()
    turns = [
        _turn("reading", [_call("case_overview")]),
        _turn("reading more", [_call("query_relationships")]),
        _turn("acting", [_call("set_objectives", {"objectives": [{"text": "x"}]})]),
    ]
    _run(env, turns, monkeypatch)
    # fetched[] is the one permitted mutation; the plan must be untouched
    # until COMMIT.
    assert before["orch_plan"] == st.as_dict()["orch_plan"]


def test_read_budget_forces_commit(env, monkeypatch):
    """At 40 reads the next tool result is the budget error and the round still
    commits and records. A fuse, not an optimiser.

    Every read has DISTINCT arguments. serves a repeat read from the memo
    without spending the fuse, so 45 identical calls could never exhaust it —
    which is the point of, and why this used to ask for one tool 45 times
    and no longer can. Most of these ids do not exist; an uncached read that
    errors still spends the budget, exactly as a real runaway would."""
    turns = [_turn(f"read {i}", [_call("get_question", {"id": f"q-{i:02d}"}, cid=f"c{i}")])
             for i in range(45)]
    turns.append(_turn("committing", [_call("set_objectives",
                                            {"objectives": [{"text": "x"}]})]))
    res, _ = _run(env, turns, monkeypatch)
    assert res.reads == L._MAX_READS == 40
    assert res.budget_hit
    assert res.committed, "exhaustion forces COMMIT; it must not abort the round"


def test_synthesize_before_gate_is_rejected(env, monkeypatch):
    """Returns a tool-result error, does NOT raise, and writes no reply."""
    store, st, _, actions, _ = env
    out = actions.dispatch("synthesize_and_reply", {"reply": "all done"})
    assert "error" in out
    assert "gate has not fired" in out["error"]
    assert not actions.replied
    assert store.list_ids("orch_submitTo_user", case_id=CASE) == []


def test_synthesize_allowed_once_gate_and_critic_pass(env):
    _, _, _, actions, _ = env
    actions.gate_fired = True
    assert "error" in actions.dispatch("synthesize_and_reply", {"reply": "x"})
    actions.critic_passed = True
    assert actions.dispatch("synthesize_and_reply", {"reply": "x"}) == {"ok": True}


def test_synthesize_stays_in_the_static_array():
    """Gated at the dispatcher so the schema list never churns and the model
    cannot argue its way into submitting early."""
    names = [s["function"]["name"] for s in action_tool_schemas()]
    assert "synthesize_and_reply" in names
    assert len(names) == 8


def test_action_catalogue_matches_tools_md():
    assert set(ACTION_TOOL_NAMES) == {
        "set_objectives", "amend_gaps", "update_gap", "assign_task",
        "cancel_task", "ask_user", "submit_to_critic", "synthesize_and_reply",
    }


def test_ask_user_does_not_block(env):
    """: a state-setter, not a pause. If you find yourself writing a wait,
    re-read."""
    store, st, _, actions, _ = env
    # One call mints the whole assembled set now (), one question per entry.
    out = actions.dispatch("ask_user", {"questions": [
        {"question": "is E22 a real check?", "kind": "decision", "gap_ids": ["gap-01"]}]})
    assert out["ok"]
    qid, = out["questions"]
    assert st.gap("gap-01").status == "blocked_on_user"
    assert st.gap("gap-01").blocked_on == {"ref_type": "question", "ref_id": qid}
    q = store.read("questions", case_id=CASE, id=qid)
    assert q["status"] == "open" and q["kind"] == "decision"


def test_ask_user_reuses_identical_open_decision(tmp_path):
    """Repeated rounds must not create duplicate answer cards."""
    store = JsonStore(tmp_path)
    st = S.OrchState(case_id="case-questions", session="session-1",
                     answers_turn="turn-001", user_intent="review")
    st.objectives = [S.Objective("obj-01", "review")]
    st.orch_plan = [S.Gap("gap-01", "obj-01", "review the evidence")]
    actions = ActionTools(store, st, session="session-1")
    question = "Is the statement the operating account?"

    first = actions.dispatch("ask_user", {"questions": [
        {"question": question, "kind": "decision", "gap_ids": ["gap-01"]}
    ]})
    second = actions.dispatch("ask_user", {"questions": [
        {"question": question, "kind": "decision", "gap_ids": ["gap-01"]}
    ]})

    assert first["questions"] == second["questions"]
    assert store.list_ids("questions", case_id="case-questions") == first["questions"]


def test_ask_user_rejects_plan_approval_without_a_persisted_proposal(env):
    store, st, _, actions, _ = env
    out = actions.dispatch("ask_user", {"questions": [
        {"question": "Which relationship type should I use?",
         "kind": "plan_approval", "gap_ids": ["gap-01"]}]})
    assert "error" in out and "propose-plan" in out["error"]
    assert store.list_ids("questions", case_id=CASE) == ["q-01", "q-02", "q-03"]
    assert st.gap("gap-01").status != "blocked_on_user"


def test_loop_has_no_pause_primitive():
    src = (ROOT / "backend" / "harness" / "orch" / "loop.py").read_text()
    for bad in ("time.sleep", "asyncio", "await ", "threading.Event", "wait("):
        assert bad not in src, f"loop.py must not contain {bad!r}"


def test_amend_gaps_supports_merge(env):
    """A re-plan that discovers two gaps are one needs to say so, and the
    merged-away gap becomes abandoned, not deleted."""
    _, st, _, actions, _ = env
    actions.dispatch("amend_gaps", {"add": [
        {"objective_id": "obj-01", "description": "credit side"},
        {"objective_id": "obj-01", "description": "debit side"},
    ]})
    assert len(st.orch_plan) == 3
    out = actions.dispatch("amend_gaps", {"merge": [{"into": "gap-02", "from": ["gap-03"]}]})
    assert out["merged"] == ["gap-03"]
    assert st.gap("gap-03").status == "abandoned"
    assert st.gap("gap-03") in st.orch_plan, "abandoned, not deleted"
    assert "debit side" in st.gap("gap-02").description


def test_malformed_action_is_rejected_not_coerced(env):
    _, _, _, actions, _ = env
    assert "error" in actions.dispatch("update_gap", {"gap_id": "gap-01",
                                                      "status": "finished"})
    assert "error" in actions.dispatch("set_objectives", {"objectives": []})
    # An UNKNOWN gap is still malformed; an empty `relationship_ids` is not —
    # see `test_a_task_may_be_assigned_with_no_relationships`.
    assert "error" in actions.dispatch("assign_task", {"gap_id": "gap-99",
                                                       "relationship_ids": ["relationship-001"],
                                                       "dispatch": "go"})
    assert "error" in actions.dispatch("nonexistent_tool", {})


def test_a_task_may_be_assigned_with_no_relationships(env):
    """An empty `relationship_ids` is the accurate message on a case nothing
    has planned yet, not a missing argument: the orch is saying it knows of
    no relationship that serves this gap, and deciding what the gap needs is
    the reconciliation agent's job. The guard that rejected this forced
    the orch to reason about coverage before it was allowed to delegate."""
    _, st, _, actions, _ = env
    out = actions.dispatch("assign_task", {"gap_id": "gap-01", "relationship_ids": [],
                                           "dispatch": "nothing exists yet — work out "
                                                       "what this case needs"})
    assert out["ok"] and out["relationships"] == []
    task = st.tasks[-1]
    assert task.relationship_ids == []
    assert st.gap("gap-01").status == "assigned"


def test_plan_only_run_fails_its_queued_tasks(env):
    """A dispatch nothing can execute must FAIL, not sit queued.

    `worker.py::_build_worker` returns None whenever `live_worker` cannot build a
    CellStore for the case — the normal state of a case still being uploaded — and
    `--no-recon` does the same on purpose. Both used to print one line to stdout and
    return, leaving the task `queued` forever. Its gap then came back unresolved,
    which is indistinguishable from a task that RAN and found nothing.

    That ambiguity is what sent the orch off-altitude: reading its own dispatch as
    rejected, it went and planned recons itself. The failure has to be legible in
    `gate_errors`, which is the channel the gate and close-out already read.
    """
    from orch import run as R

    _, st, _, actions, _ = env
    actions.dispatch("assign_task", {"gap_id": "gap-01", "relationship_ids": [],
                                     "dispatch": "work out what this case needs"})
    assert st.tasks[-1].status == "queued"

    R._run_dispatched_tasks(actions.store, st, actions, worker=None)

    task = st.tasks[-1]
    assert task.status == "failed"
    assert any("plan-only" in e for e in task.gate_errors), task.gate_errors
    # The dispatch itself was correct — the error must not read as "re-plan this".
    assert any("dispatch was correct" in e for e in task.gate_errors), task.gate_errors


def test_pdf_source_enables_reconciliation_dispatch(tmp_path):
    """A PDF-only case must not be downgraded to plan-only execution.

    PDF sources are intentionally stored outside the historical workbook
    bucket.  The readiness sentinel used by the embedded worker must recognize
    that source family before the orchestrator dispatches reconciliation work.
    """
    from orch import run as R

    store = JsonStore(tmp_path)
    store.ingest_raw(
        "case_documents",
        {"document_id": "doc-001", "filename": "statement.pdf", "content": b"%PDF"},
        case_id="case-pdf",
        id="doc-001",
    )

    assert R._worker(
        store,
        SimpleNamespace(case="case-pdf", no_recon=False),
    ) is True


def test_assign_task_survives_an_omitted_relationship_ids(env):
    """OMITTED must mean EMPTY, because that is the case the tool exists for.

    `relationship_ids` was `required` in the schema and positional in the
    signature, so on a case nothing had planned yet — the exact situation the
    empty list is FOR — a model with no ids to send sent none and got
    `TypeError: ... missing 1 required positional argument:
    'relationship_ids'` back as a tool RESULT. It read that as "you must
    create a relationship before you may delegate", stopped dispatching, and
    started planning one itself.

    case-004 burned 8 rounds and produced no reconciliation this way: four
    assign_task calls, every gap left `queued`, `tasks` empty, `state_hash`
    unchanged round to round until the stall detector converged it.
    """
    _, st, _, actions, _ = env
    out = actions.dispatch("assign_task", {"gap_id": "gap-01",
                                           "dispatch": "nothing exists yet — work out "
                                                       "what this case needs"})
    assert "error" not in out, out
    assert out["ok"] and out["relationships"] == []
    assert st.tasks[-1].relationship_ids == []
    assert st.gap("gap-01").status == "assigned"


def test_resolved_gap_needs_evidence(env):
    _, _, _, actions, _ = env
    out = actions.dispatch("update_gap", {"gap_id": "gap-01", "status": "resolved"})
    assert "error" in out and "no evidence" in out["error"]

    ok = actions.dispatch("update_gap", {
        "gap_id": "gap-01", "status": "resolved",
        "resolved_by": [{"ref_type": "recon", "ref_id": "recon-001"}]})
    assert ok["ok"]


def test_blocked_on_user_must_go_through_ask_user(env):
    """Otherwise a gap is blocked with no question behind it, and the manifest
    points at nothing."""
    _, _, _, actions, _ = env
    out = actions.dispatch("update_gap", {"gap_id": "gap-01", "status": "blocked_on_user"})
    assert "error" in out and "ask_user" in out["error"]


def test_assign_task_takes_ids_not_definitions(env):
    """: agent-recon fetches the definition itself, so a re-dispatch reads
    what is current."""
    _, st, _, actions, _ = env
    out = actions.dispatch("assign_task", {"gap_id": "gap-01",
                                           "relationship_ids": ["relationship-001",
                                                               "relationship-002"],
                                           "dispatch": "check the swap-netting pairing"})
    t = st.task(out["task"])
    assert t.relationship_ids == [{"ref_type": "file-relationship", "ref_id": "relationship-001"},
                                  {"ref_type": "file-relationship", "ref_id": "relationship-002"}]
    assert st.gap("gap-01").status == "assigned"
    assert not hasattr(t, "result_ref")


def test_claims_without_evidence_rejected_at_tool_layer(env):
    """Before the critic ever sees it — the critic is the second line of
    defence, not the first."""
    _, _, _, actions, _ = env
    out = actions.dispatch("submit_to_critic", {
        "draft_reply": "the cards tie",
        "claims": [{"text": "the cards tie", "evidence": []}]})
    assert "error" in out and "no evidence" in out["error"]


def test_tool_array_is_static_across_phases():
    a = L.all_tool_schemas()
    b = L.all_tool_schemas()
    assert a == b
    assert len(a) == 30, "22 read + 8 action"
    names = [s["function"]["name"] for s in a]
    assert len(names) == len(set(names))


def _code_only(path: Path) -> str:
    """Source with comments and string literals stripped.

    A raw substring scan trips over its own documentation — observe.py's
    docstring says a round is 'replayable', which is the opposite of a recorded
    -response mode and exactly the property the ban protects. Scan the code.
    """
    import io
    import tokenize
    out = []
    with path.open("rb") as f:
        for tok in tokenize.tokenize(io.BytesIO(f.read()).readline):
            if tok.type in (tokenize.COMMENT, tokenize.STRING):
                continue
            out.append(tok.string)
    return " ".join(out)


def test_no_mock_backend_in_the_runtime_path():
    """Constraint 2: real OpenAI, always. No mock model, no heuristic backend,
    no recorded-response mode anywhere in the agent path."""
    for mod in ("loop.py", "tools_action.py", "tools_read.py", "observe.py",
                "gate.py", "findings.py", "state.py"):
        code = _code_only(ROOT / "backend" / "harness" / "orch" / mod).lower()
        for bad in ("mock", "fake_llm", "heuristic", "recorded_response", "replay"):
            assert bad not in code, f"{mod} contains {bad!r} in code"


def test_llm_client_is_the_only_wrapper():
    """Do not construct a second client, and do not add an offline branch."""
    for mod in ("loop.py", "closeout.py"):
        p = ROOT / "backend" / "harness" / "orch" / mod
        if not p.exists():
            continue
        code = _code_only(p)
        assert "openai" not in code.lower(), f"{mod} constructs its own client"
