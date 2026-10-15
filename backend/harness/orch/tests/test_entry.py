"""Tests for the orchestration entry point and turn routing.

The LLM is stubbed here; the real end-to-end run lives in test_acceptance.py
behind the `acceptance` marker because it costs real spend.

Run: `python3 -m pytest backend/harness/orch/tests/test_entry.py -q`
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "harness"))

from orch import intent, run as R, state as S  # noqa: E402
from orch.tests.case_seed import seed_case  # noqa: E402
from store.json_store import JsonStore  # noqa: E402

CASE = "chua-a-2026-02"


@pytest.fixture(scope="module")
def base(tmp_path_factory):
    s = JsonStore(tmp_path_factory.mktemp("sandbox"))
    seed_case(s, CASE)
    return s


@pytest.fixture()
def store(base, tmp_path):
    import shutil
    s = JsonStore(tmp_path)
    shutil.copytree(base.root / "cases", s.root / "cases")
    return s


def _tool(name, args):
    return {"id": f"c-{name}", "type": "function",
            "function": {"name": name, "arguments": json.dumps(args)}}


def test_conclude_turn_rejects_unknown_outcome_before_writing():
    class NoWriteStore:
        def claim_turn(self, **_kwargs):
            pytest.fail("invalid turn outcome must be rejected before the store write")

    with pytest.raises(ValueError, match="unknown turn outcome"):
        R._conclude_turn(
            NoWriteStore(), CASE, "turn-001", thread="turn-001", outcome="unknown",
        )


class ScriptedOrch:
    """A minimal but complete run: orient, plan, resolve, draft."""

    def __init__(self):
        self.n = 0

    def __call__(self, messages, tools, *, case_id, actor, max_tokens=2048):
        # Only orchestrator calls advance the script. Counting the classifier
        # and critic turns shifted every step by one, so set_objectives never
        # ran and the gate correctly refused to close a run with no objectives.
        if actor == "orchestrator":
            self.n += 1
        if actor == "intent-classifier":
            return {"role": "assistant", "content": "routing",
                    "tool_calls": [_tool("classify", {"intent": "new_query",
                                                      "confidence": "high"})]}
        if actor == "critic":
            return {"role": "assistant", "content": "checked",
                    "tool_calls": [_tool("critique", {"passed": True, "reason": "ok"})]}
        if self.n == 1:
            return {"role": "assistant", "content": "Planning the work.",
                    "tool_calls": [_tool("set_objectives",
                                         {"objectives": [{"text": "reconcile the cards"}]})]}
        if self.n == 2:
            return {"role": "assistant", "content": "Adding a gap.",
                    "tool_calls": [_tool("amend_gaps", {"add": [
                        {"objective_id": "obj-01", "description": "card family tie"}]})]}
        if self.n == 3:
            return {"role": "assistant", "content": "recon-001 settles it.",
                    "tool_calls": [_tool("update_gap", {
                        "gap_id": "gap-01", "status": "resolved",
                        "resolved_by": [{"ref_type": "recon", "ref_id": "recon-001"}]})]}
        return {"role": "assistant", "content": "Drafting.",
                "tool_calls": [_tool("submit_to_critic", {
                    "draft_reply": "The card family ties for February except Feb 5 and Feb 11.",
                    "claims": [{"text": "the cards tie except Feb 5/11",
                                "evidence": [{"ref_type": "recon", "ref_id": "recon-001"}]}]})]}


@pytest.fixture(autouse=True)
def _no_real_title_call(monkeypatch):
    """The session titler (`run._maybe_title_session`) calls `complete`, not
    `complete_with_tools`, and runs on every non-pleasantry `trigger` — so a test
    that stubs only `complete_with_tools` still made one REAL model call for a
    title. With no credits that was minutes of 429 backoff before the titler
    swallowed the failure and the test passed anyway; with credits it was real
    spend on every `make test`. Autouse, because the failure mode is exactly
    "a test forgot the titler". Titling has its own tests in
    `test_session_title.py`."""
    monkeypatch.setattr(R.llm_client, "complete", lambda *a, **k: "Test session")


@pytest.fixture()
def scripted(monkeypatch):
    stub = ScriptedOrch()
    monkeypatch.setattr(R.llm_client, "complete_with_tools", stub)
    monkeypatch.setattr(intent.llm_client, "complete_with_tools", stub)
    from orch import closeout, loop
    monkeypatch.setattr(loop.llm_client, "complete_with_tools", stub)
    monkeypatch.setattr(closeout.llm_client, "complete_with_tools", stub)
    return stub


def test_turn_is_written_before_trigger(store, scripted):
    """And the trigger receives an ID, never the text."""
    seen = {}
    real = R.trigger

    def spy(st, case_id, turn_id, **kw):
        seen["turn_id"] = turn_id
        seen["exists_at_trigger_time"] = any(
            t["turn_id"] == turn_id
            for t in st.read("turns", case_id=case_id, session=R.SESSION))
        return real(st, case_id, turn_id, **kw)

    turn_id = R.write_turn(store, CASE, text="reconcile the card family")
    spy(store, CASE, turn_id)
    assert seen["turn_id"] == "turn-001"
    assert seen["exists_at_trigger_time"], "the record must exist before the trigger"


def test_full_turn_reaches_a_reply(store, scripted):
    turn_id = R.write_turn(store, CASE, text="reconcile the card family for February")
    out = R.trigger(store, CASE, turn_id)
    assert out["reply"] == "reply-001"
    assert out["verdict"] in ("goal_met", "goal_met_with_exceptions", "converged")
    assert store.read("orch_submitTo_user", case_id=CASE, id="reply-001")["reply"]


def test_critic_rejection_retries_instead_of_silently_returning(store, scripted, monkeypatch):
    """R-13/: close_out returning None (critic rejected, gaps reopened) must
    cost a round and retry — drive() used to call close_out exactly once,
    after the round loop, so a rejection just returned reply=None with no
    further rounds. Caught by a real end-to-end run hitting it live."""
    calls = {"n": 0}

    def flaky_close_out(*args, **kwargs):
        calls["n"] += 1
        return None if calls["n"] == 1 else "reply-999"

    monkeypatch.setattr(R.closeout, "close_out", flaky_close_out)
    turn_id = R.write_turn(store, CASE, text="reconcile the card family for February")
    out = R.trigger(store, CASE, turn_id)
    assert calls["n"] == 2, "a rejection must trigger a retry, not end the run"
    assert out["reply"] == "reply-999"


def test_zero_open_questions_makes_no_llm_call(store, monkeypatch):
    """The deterministic majority must not cost a call."""
    for qid in store.list_ids("questions", case_id=CASE):
        q = store.read("questions", case_id=CASE, id=qid)
        store.write("questions", {**q, "status": "answered"},
                    case_id=CASE, by_entity="human", id=qid)

    called = []
    monkeypatch.setattr(intent.llm_client, "complete_with_tools",
                        lambda *a, **k: called.append(1))
    r = intent.classify(store, CASE, text="reconcile the cards")
    assert r.intent == "new_query" and r.used_llm is False
    assert called == []


def test_status_query_is_deterministic_even_with_open_questions(store, monkeypatch):
    """A progress request must not spend the agent/critic budget."""
    calls = []
    monkeypatch.setattr(intent.llm_client, "complete_with_tools",
                        lambda *a, **k: calls.append("intent"))
    monkeypatch.setattr(R.llm_client, "complete", lambda *a, **k: calls.append("title"))

    routing = intent.classify(store, CASE, text="what's done and what's left?")
    assert routing.intent == "status"
    assert routing.used_llm is False
    assert calls == []

    turn_id = R.write_turn(store, CASE, text="what's done and what's left?")
    out = R.trigger(store, CASE, turn_id)
    assert out["routing"] == "status"
    assert out["rounds"] == 0
    reply = store.read("orch_submitTo_user", case_id=CASE, id=out["reply"])
    assert "Case status:" in reply["reply"]
    assert "Next step:" in reply["reply"]


def test_current_status_wording_is_also_deterministic(store, monkeypatch):
    """Common status wording must not fall into the model path."""
    monkeypatch.setattr(intent.llm_client, "complete_with_tools",
                        lambda *a, **k: (_ for _ in ()).throw(
                            AssertionError("status must not call the model")))
    routing = intent.classify(store, CASE, text="What is the current status?")
    assert routing.intent == "status"
    assert routing.used_llm is False

    turn_id = R.write_turn(store, CASE, text="What is the current status?")
    out = R.trigger(store, CASE, turn_id)
    assert out["routing"] == "status"
    classified = [row for row in store.read("orch_trace", case_id=CASE,
                                             session=R.SESSION)
                  if row.get("thread") == turn_id
                  and row.get("event") == "intent_classified"]
    assert len(classified) == 1
    assert classified[0]["phase"] == "observe"
    assert classified[0]["output"]["intent"] == "status"


def test_explicit_answer_bypasses_classification(store, monkeypatch):
    called = []
    monkeypatch.setattr(intent.llm_client, "complete_with_tools",
                        lambda *a, **k: called.append(1))
    r = intent.classify(store, CASE, text="it's a copy-paste bug",
                        explicit_question_id="q-02")
    assert r.intent == "answer" and r.question_id == "q-02"
    assert called == []


def test_ambiguous_answer_asks_which(store, monkeypatch):
    """Two open questions and an unbound answer gets a clarification, not a
    guess. A misrouted answer corrupts a thread's evidence invisibly."""
    store.write("questions", {"id": "q-03", "text": "another open one", "status": "open"},
                case_id=CASE, by_entity="orchestrator", id="q-03")

    def low_confidence(*a, **k):
        return {"role": "assistant", "content": "unsure",
                "tool_calls": [_tool("classify", {"intent": "answer",
                                                  "confidence": "low"})]}

    monkeypatch.setattr(intent.llm_client, "complete_with_tools", low_confidence)
    monkeypatch.setattr(R.llm_client, "complete_with_tools", low_confidence)

    turn_id = R.write_turn(store, CASE, text="yes")
    out = R.trigger(store, CASE, turn_id)
    assert out["routing"] == "ambiguous"
    asked = store.read("questions", case_id=CASE, id=out["asked"])
    assert asked["status"] == "open"
    assert asked["by_entity"] == "intent-classifier"


def test_answer_resumes_thread(store, monkeypatch):
    """THE MOST IMPORTANT TEST IN v1 (M-03): the orch that starts again is not
    a fresh run — answers_turn still points at the original query, so the plan
    and evidence survive and no second thread is created."""
    st = S.OrchState(case_id=CASE, session=R.SESSION, answers_turn="turn-001",
                     user_intent="reconcile the card family")
    st.objectives = [S.Objective("obj-01", "reconcile")]
    g = S.Gap("gap-01", "obj-01", "card family", status="resolved")
    g.resolved_by = [{"ref_type": "recon", "ref_id": "recon-001"}]
    g2 = S.Gap("gap-02", "obj-01", "the E22 question", status="blocked_on_user")
    g2.blocked_on = {"ref_type": "question", "ref_id": "q-02"}
    st.orch_plan = [g, g2]
    S.save(store, st)
    R.write_turn(store, CASE, text="reconcile the card family")

    stub = ScriptedOrch()
    stub.n = 3  # skip planning: the thread already has a plan
    for mod in (R, intent):
        monkeypatch.setattr(mod.llm_client, "complete_with_tools", stub)
    from orch import closeout, loop
    for mod in (loop, closeout):
        monkeypatch.setattr(mod.llm_client, "complete_with_tools", stub)

    turn_id = R.write_turn(store, CASE, text="it was a fire-drill day")
    out = R.trigger(store, CASE, turn_id, explicit_question_id="q-02")

    assert out["thread"] == "turn-001", "the answer must resume the original thread"
    threads = store.list_threads(case_id=CASE, session=R.SESSION)
    assert threads == ["turn-001"], f"a second thread was created: {threads}"

    back = S.load(store, CASE, R.SESSION, "turn-001")
    assert back.gap("gap-01").resolved_by == [{"ref_type": "recon", "ref_id": "recon-001"}]
    assert back.gap("gap-02").status != "blocked_on_user", "the answer must unblock the gap"
    assert back.user_intent == "reconcile the card family", "the original ask survives"
    assert any(r["ref_id"] == turn_id for r in back.resumed_by)


def test_new_query_while_blocked_makes_a_new_thread(store, scripted):
    """The converse, and the one a naive implementation gets wrong."""
    st = S.OrchState(case_id=CASE, session=R.SESSION, answers_turn="turn-001",
                     user_intent="the first question")
    g = S.Gap("gap-01", "obj-01", "blocked", status="blocked_on_user")
    g.blocked_on = {"ref_type": "question", "ref_id": "q-02"}
    st.orch_plan = [g]
    S.save(store, st)
    R.write_turn(store, CASE, text="the first question")

    turn_id = R.write_turn(store, CASE, text="now check the cash tie instead")
    out = R.trigger(store, CASE, turn_id)
    assert out["thread"] == turn_id != "turn-001"
    assert set(store.list_threads(case_id=CASE, session=R.SESSION)) == {"turn-001", turn_id}


def test_retrigger_is_idempotent(store, scripted):
    """At-least-once delivery is safe by construction ()."""
    turn_id = R.write_turn(store, CASE, text="reconcile the card family")
    R.trigger(store, CASE, turn_id)
    assert R._is_handled(store, CASE, turn_id)
    threads_after_first = store.list_threads(case_id=CASE, session=R.SESSION)

    replies_after_first = store.list_ids("orch_submitTo_user", case_id=CASE)

    out = R.trigger(store, CASE, turn_id)
    assert out["routing"] == "already_handled"
    assert store.list_threads(case_id=CASE, session=R.SESSION) == threads_after_first
    assert store.list_ids("orch_submitTo_user", case_id=CASE) == replies_after_first


# ---------------------------------------- the turn's terminal point (R-37) --

def test_turn_concludes_the_moment_the_reply_lands(store, scripted, monkeypatch):
    """The incident: a reply was emitted, then something after it threw
    (`S.save`), so `drive()` never returned, the claim never ran, and the worker
    re-closed-out the same already-answered turn every poll. The claim must not
    depend on anything that runs after the emit."""
    real_save = R.S.save
    sent = {"reply": False}
    real_close_out = R.closeout.close_out

    def close_out(*a, **kw):
        rid = real_close_out(*a, **kw)
        sent["reply"] = rid is not None
        return rid

    def save(st, state):
        if sent["reply"]:
            raise RuntimeError("connection dropped")
        return real_save(st, state)

    monkeypatch.setattr(R.closeout, "close_out", close_out)
    monkeypatch.setattr(R.S, "save", save)
    turn_id = R.write_turn(store, CASE, text="reconcile the card family for February")
    out = R.trigger(store, CASE, turn_id)

    assert out["reply"] == "reply-001"
    assert R._is_handled(store, CASE, turn_id), "a turn with a reply on disk is done"
    events = [r["event"] for r in store.read("orch_trace", case_id=CASE, session=R.SESSION)]
    assert "turn.concluded" in events
    assert "state.save_failed_after_reply" in events


def test_crash_before_any_reply_leaves_the_turn_pending(store, scripted, monkeypatch):
    """The other half of the contract: nothing reached the user, so the turn
    must stay claimable and the next trigger resumes it."""
    def boom(*a, **kw):
        raise RuntimeError("model call died")

    monkeypatch.setattr(R.closeout, "close_out", boom)
    turn_id = R.write_turn(store, CASE, text="reconcile the card family for February")
    with pytest.raises(RuntimeError):
        R.trigger(store, CASE, turn_id)
    assert not R._is_handled(store, CASE, turn_id)
    assert store.list_ids("orch_submitTo_user", case_id=CASE) == []


def test_exhausted_budget_with_a_rejected_draft_fails_loudly_and_concludes(store, scripted,
                                                                         monkeypatch):
    """Last-chance close-out rejected: there are no rounds left to reopen gaps
    into. It used to return `reply: None` — silent, or (if anything threw) a
    turn left pending that re-ran this close-out forever. Now: an honest
    failure reply, and the turn concludes `failed`."""
    monkeypatch.setattr(R.closeout, "close_out", lambda *a, **kw: None)
    turn_id = R.write_turn(store, CASE, text="reconcile the card family for February")
    out = R.trigger(store, CASE, turn_id, max_rounds=2)

    assert out["reply"] is not None
    assert "couldn't reach an answer" in store.read(
        "orch_submitTo_user", case_id=CASE, id=out["reply"])["reply"]
    assert R._is_handled(store, CASE, turn_id)
    concluded = [r for r in store.read("orch_trace", case_id=CASE, session=R.SESSION)
                 if r["event"] == "turn.concluded"]
    assert [c["output"]["outcome"] for c in concluded] == ["failed"]

    # And a stray re-trigger does not run close-out again.
    monkeypatch.setattr(R.closeout, "close_out",
                        lambda *a, **kw: pytest.fail("re-ran a concluded turn"))
    assert R.trigger(store, CASE, turn_id)["routing"] == "already_handled"


def test_llm_calls_land_in_bucket_5(store):
    """The sink itself, not a run: a stubbed complete_with_tools never reaches
    llm_client's logging, so asserting on a scripted run would only prove the
    stub ran.

    Every key here is a real `llm_calls` COLUMN. The row used to be
    `{ts, actor, request, response, error}`, of which only two were, so on Postgres
    every append raised `no such column(s) actor, error, ts` and the sink swallowed
    it — the table was empty on every case that had ever run. JsonStore accepted the
    same row happily, which is why no test caught it: this one now asserts the shape
    the relational store requires, so the two stores cannot disagree again.
    """
    R._wire_audit_sink(store, CASE, thread="turn-001")
    R.llm_client._log_call(case_id=CASE, actor="orchestrator", model="gpt-4.1",
                           request={"model": "gpt-4.1"}, response="ok",
                           usage={"total_tokens": 12}, latency_ms=34)
    rows = store.read("llm_calls", case_id=CASE, session=R.SESSION)
    assert [r["by_entity"] for r in rows] == ["orchestrator"]
    assert rows[0]["thread"] == "turn-001"
    assert rows[0]["model"] == "gpt-4.1"
    assert rows[0]["usage"] == {"total_tokens": 12}
    assert rows[0]["latency_ms"] == 34
    assert rows[0]["seq"] == 1
    assert not {"ts", "actor", "error"} & set(rows[0]), "not columns on llm_calls"


def test_llm_call_actor_becomes_a_valid_entity(store):
    """`actor` is a module name, `by_entity` is an `entity_ref` — a domain with a
    closed pattern. `suba_tie_ai` and `agent_recon` match nothing in it, so writing
    the actor through unchanged was a CheckViolation for every sub-agent call."""
    import re
    entity_ref = re.compile(
        r"^(intent-classifier|chat|orchestrator|critic|human|system|profiler"
        r"|agent-recon(-[0-9]{3})?|subA-recon(-[0-9]{3})?|subA-crosstie(-[0-9]{3})?)$")
    for actor, expected in (("suba_tie_ai", "subA-recon"),
                            ("agent_recon", "agent-recon"),
                            ("intent-classifier", "intent-classifier"),
                            ("title-generator", "system")):
        got = R.llm_client._ENTITY_OF[actor]
        assert got == expected
        assert entity_ref.match(got), f"{actor} -> {got} is not an entity_ref"


def test_a_failed_call_is_still_logged(store):
    """`response` is NOT NULL, so an error has to be recorded AS the response
    rather than dropping the row — a call that raised is exactly the one worth
    having in the log."""
    R._wire_audit_sink(store, CASE, thread="turn-001")
    before = len(store.read("llm_calls", case_id=CASE, session=R.SESSION))
    R.llm_client._log_call(case_id=CASE, actor="orchestrator", model="gpt-4.1",
                           request={"model": "gpt-4.1"}, error="rate limited",
                           latency_ms=7)
    rows = store.read("llm_calls", case_id=CASE, session=R.SESSION)
    assert len(rows) == before + 1
    assert rows[-1]["response"] == {"error": "rate limited"}
    assert rows[-1]["usage"] == {}


def test_audit_sink_never_breaks_a_call(store):
    """Logging must never break the actual call."""
    R.llm_client.set_audit_sink(lambda row: 1 / 0)
    R.llm_client._log_call(case_id=CASE, actor="orchestrator", request={},
                           model="gpt-4.1", latency_ms=1, response="ok")
    R.llm_client.set_audit_sink(None)


def test_correction_notes_reach_the_gate_as_flags(store):
    """ — a data-quality correction blocks nothing but must be reported.

    `_run_notes` is what feeds the orch-gate's `flags`, and so the reply's "Worth
    flagging" section. It selected on `note_type`, a key no live append-note has
    (the column is `type`), so on every real case it returned nothing and the
    E22 copy-paste bug — the example was written for — was never flagged.
    """
    st = S.OrchState(case_id=CASE, session="session-1", answers_turn="turn-001")
    notes = R._run_notes(store, st)
    assert [n["append_note_id"] for n in notes] == ["note-001"]
    assert "E22" in notes[0]["message"]


def test_reset_levels_are_nested(store):
    case = store.root / "cases" / CASE
    # Levels are buckets now, not directory names — the directories are
    # derived from the registry so the two stores cannot disagree.
    from store.layout import RESET_LEVELS
    assert RESET_LEVELS["session"] == frozenset({4, 5})
    assert RESET_LEVELS["session"] < RESET_LEVELS["state"] < RESET_LEVELS["derived"]
    assert 1 not in RESET_LEVELS["derived"], "no level may reach Bucket 1"

    class A:
        root = str(store.root)
        organization = None      # --root selects JsonStore; see run.open_store
        case = CASE
        level = "state"
        debug_dir = None

    R.cmd_reset(A())
    assert (case / "b1-raw").is_dir(), "reset must never touch b1-raw"
    assert (case / "b2-derived").is_dir(), "level=state must leave derived data"
    assert not (case / "b3-state").exists()
    assert not (case / "b4-session").exists()


def test_reset_requires_an_explicit_level():
    with pytest.raises(SystemExit):
        R.main(["--root", "x", "--case", CASE, "reset"])


def test_no_silent_exit(store, scripted):
    """: every terminating path emits an orch_submitTo_user. The
    original bug was answering too early; the opposite failure is working and
    saying nothing."""
    turn_id = R.write_turn(store, CASE, text="reconcile")
    out = R.drive(store,
                  _fresh_state(store, "turn-001"), turn_id=turn_id,
                  user_query="reconcile", max_rounds=1)
    assert out["reply"] is not None, "a budget-limited run still has to speak"
    assert R._is_handled(store, CASE, turn_id)


def test_durable_stop_prevents_model_work_and_emits_one_reply(store, monkeypatch):
    turn_id = R.write_turn(store, CASE, text="reconcile the statement")
    stopped = R.stop_session(store, CASE, session=R.SESSION)
    model_calls = []

    def unexpected_model_call(*args, **kwargs):
        model_calls.append((args, kwargs))
        raise AssertionError("a stopped turn reached the model")

    monkeypatch.setattr(R.llm_client, "complete_with_tools", unexpected_model_call)

    assert stopped == [turn_id]
    result = R.trigger(store, CASE, turn_id, session=R.SESSION)
    repeated_stop = R.stop_session(store, CASE, session=R.SESSION)

    replies = [
        store.read("orch_submitTo_user", case_id=CASE, id=reply_id)
        for reply_id in store.list_ids("orch_submitTo_user", case_id=CASE)
    ]
    matching_replies = [reply for reply in replies if reply["answers_turn"] == turn_id]

    assert result["routing"] == "already_handled"
    assert repeated_stop == []
    assert model_calls == []
    assert len(matching_replies) == 1
    assert matching_replies[0]["reply_id"] == store.list_ids("orch_submitTo_user", case_id=CASE)[0]
    assert matching_replies[0]["reply"] == R.STOPPED_REPLY


def test_stop_targets_running_turn_and_retires_queued_messages(store, monkeypatch):
    first = R.write_turn(store, CASE, text="first request")
    assert store.claim_turn(case_id=CASE, session=R.SESSION, turn_id=first, by_thread=first)
    second = R.write_turn(store, CASE, text="queued request")

    outcome = R.stop_session(store, CASE, session=R.SESSION)

    assert outcome == [first, second]
    replies = [store.read("orch_submitTo_user", case_id=CASE, id=reply_id)
               for reply_id in store.list_ids("orch_submitTo_user", case_id=CASE)]
    assert sorted(reply["answers_turn"] for reply in replies) == [first, second]
    assert all(turn.get("handled_by") for turn in store.read("turns", case_id=CASE, session=R.SESSION)
               if turn["type"] == "user")
    assert R.stop_session(store, CASE, session=R.SESSION) == []

    from orch import worker
    from types import SimpleNamespace

    monkeypatch.setattr(worker, "lease_expired", lambda *args: True)
    read = SimpleNamespace(list_questions=lambda *args, **kwargs: [])
    assert worker.pending_turns(store, read, CASE, R.SESSION) == []


def test_stop_conclusion_survives_a_real_process_restart(tmp_path):
    import subprocess

    script = r'''
import json, socket, sys
sys.path[:0] = [sys.argv[2], sys.argv[3]]
def no_network(*args, **kwargs):
    raise AssertionError("unexpected network access")
socket.socket.connect = no_network
from orch import run, worker
from store.json_store import JsonStore
from types import SimpleNamespace
store = JsonStore(sys.argv[1])
case, session = "case-process", "session-1"
run.llm_client._openai_client = no_network
if sys.argv[4] == "stop":
    store.write("case_metadata", {"case_id": case, "name": "Synthetic case"}, case_id=case, by_entity="system")
    turn = run.write_turn(store, case, text="reconcile", session=session)
    result = run.stop_session(store, case, session=session)
    assert result == [turn]
    result = {"reply": store.list_ids("orch_submitTo_user", case_id=case)[0]}
else:
    assert run._is_handled(store, case, "turn-001", session=session)
    result = {"reply": store.list_ids("orch_submitTo_user", case_id=case)[0]}
    assert worker.pending_turns(store, SimpleNamespace(list_questions=lambda *a, **k: []), case, session) == []
assert store.list_ids("orch_submitTo_user", case_id=case) == [result["reply"]]
print(json.dumps({"reply": result["reply"], "assistant_turns": sum(t["type"] == "assistant" for t in store.read("turns", case_id=case, session=session))}))
'''
    results = []
    for phase in ("stop", "restart"):
        child = subprocess.run(
            [sys.executable, "-c", script, str(tmp_path), str(ROOT / "backend"),
             str(ROOT / "backend" / "harness"), phase],
            check=True, capture_output=True, text=True, timeout=20,
        )
        results.append(json.loads(child.stdout))

    assert results == [{"reply": "reply-001", "assistant_turns": 1}] * 2


def test_stop_is_scoped_to_session_when_turn_ids_overlap(store):
    first = R.write_turn(store, CASE, text="first session", session="session-1")
    completed = R.stop_session(store, CASE, session="session-1")
    second = R.write_turn(store, CASE, text="second session", session="session-2")
    assert first == second

    stopped = R.stop_session(store, CASE, session="session-2")

    assert completed == [first]
    assert stopped == [second]
    for session in ("session-1", "session-2"):
        turns = store.read("turns", case_id=CASE, session=session)
        assert len([t for t in turns if t["type"] == "assistant"]) == 1


def _fresh_state(store, thread):
    return S.OrchState(case_id=CASE, session=R.SESSION, answers_turn=thread,
                       user_intent="reconcile")


def test_stop_concludes_open_turns_immediately(store):
    """Stop = conclude. No loop has to notice anything: the button's own write
    is what ends the turn, so the spinner (`handled_by is null`) and the worker's
    queue (same column) both see it the instant it lands."""
    turn_id = R.write_turn(store, CASE, text="reconcile")
    assert R.stop_session(store, CASE, session=R.SESSION) == [turn_id]

    assert R._is_handled(store, CASE, turn_id)
    replies = store.list_ids("orch_submitTo_user", case_id=CASE)
    assert [store.read("orch_submitTo_user", case_id=CASE, id=r)["reply"]
            for r in replies] == [R.STOPPED_REPLY]
    # A second click has nothing left to stop, and the worker nothing to run.
    assert R.stop_session(store, CASE, session=R.SESSION) == []
    assert R.trigger(store, CASE, turn_id)["routing"] == "already_handled"


def test_stop_mid_run_spends_nothing_more(store, scripted, monkeypatch):
    """The live bug: Stop was a note the round loop might read, and a turn
    crashing BEFORE the loop (it was the intent classifier, every 10s) never
    read it. Now Stop concludes the turn and the very next model call —
    wherever it is — refuses to run."""
    calls = {"after_stop": 0}
    stopped = {"yes": False}
    real = scripted.__call__

    def counting(messages, tools, *, case_id, actor, max_tokens=2048):
        if stopped["yes"]:
            calls["after_stop"] += 1
        return real(messages, tools, case_id=case_id, actor=actor, max_tokens=max_tokens)

    turn_id = R.write_turn(store, CASE, text="reconcile the card family for February")
    # Press Stop from inside the run — after the first orchestrator round's
    # observe, i.e. with the loop genuinely in flight.
    real_round = R.L.run_round

    def run_round(*a, **kw):
        if not stopped["yes"]:
            R.stop_session(store, CASE, session=R.SESSION)
            stopped["yes"] = True
        return real_round(*a, **kw)

    monkeypatch.setattr(R.L, "run_round", run_round)
    # Route the stubbed model through the real wrapper's check.
    from orch import closeout, intent, loop
    guarded = lambda *a, **kw: (R.llm_client.check_stop(), counting(*a, **kw))[1]
    for mod in (R.llm_client, intent.llm_client, loop.llm_client, closeout.llm_client):
        monkeypatch.setattr(mod, "complete_with_tools", guarded)

    out = R.trigger(store, CASE, turn_id)

    assert out == {"routing": "stopped"}
    assert calls["after_stop"] == 0
    replies = [store.read("orch_submitTo_user", case_id=CASE, id=r)["reply"]
               for r in store.list_ids("orch_submitTo_user", case_id=CASE)]
    assert replies == [R.STOPPED_REPLY], "nothing may reach the chat after Stop"


def test_stop_requeues_a_task_left_mid_dispatch(store, monkeypatch):
    """`_run_dispatched_tasks` flips a task to "dispatched" BEFORE calling
    `agent_recon.run_task` — if the stop lands inside that call, the task must
    not stay stuck between "queued" (would retry) and "returned"/"failed"
    (would report an outcome it never reached)."""
    monkeypatch.setattr(R.llm_client, "check_stop",
                        lambda *a, **k: (_ for _ in ()).throw(R.llm_client.StopRequested()))

    state = _fresh_state(store, "turn-001")
    state.tasks.append(S.Task(id="task-01", gap_id="gap-01", round=1, status="dispatched"))

    turn_id = R.write_turn(store, CASE, text="reconcile")
    with pytest.raises(R.llm_client.StopRequested):
        R.drive(store, state, turn_id=turn_id, user_query="reconcile", max_rounds=5)
    assert state.tasks[0].status == "queued"


# ------------------------------------------------- C1: which store to use --

class _Args:
    def __init__(self, root=None, organization=None):
        self.root = root
        self.organization = organization


def test_root_selects_the_file_store(tmp_path):
    st = R.open_store(_Args(root=str(tmp_path)))
    assert isinstance(st, R.JsonStore) and st.root == tmp_path


def test_neither_flag_falls_back_to_the_default_root():
    assert R.open_store(_Args()).root == Path(R.DEFAULT_ROOT)


def test_root_and_organization_are_mutually_exclusive():
    """A silent precedence rule is how a mistyped --organization ends up
    writing to a local directory instead of failing."""
    with pytest.raises(SystemExit, match="mutually exclusive"):
        R.open_store(_Args(root="sandbox", organization="organization-dev"))


def test_organization_routes_through_the_router(monkeypatch):
    """The organization path must go through `Router.store_for` and nowhere
    else — that is what makes one process able to serve N organizations."""
    seen = []

    class _Router:
        def store_for(self, organization_id):
            seen.append(organization_id)
            return "the-pg-store"

    import store.onboarding as onboarding
    monkeypatch.setattr(onboarding, "router", lambda: _Router())
    assert R.open_store(_Args(organization="organization-dev")) == "the-pg-store"
    assert seen == ["organization-dev"]
