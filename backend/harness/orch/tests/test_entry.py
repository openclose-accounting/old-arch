"""⑩ Entry point + turn routing — the tests `notes/agent-task.md` ⑩ specifies.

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
from store import project  # noqa: E402
from store.json_store import JsonStore  # noqa: E402

CASE = "chua-a-2026-02"
SRC = ROOT / "tests" / "fixtures" / "cases" / CASE


@pytest.fixture(scope="module")
def base(tmp_path_factory):
    s = JsonStore(tmp_path_factory.mktemp("sandbox"))
    project.run(SRC, s, CASE)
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
            return {"role": "assistant", "content": "recon-004 settles it.",
                    "tool_calls": [_tool("update_gap", {
                        "gap_id": "gap-01", "status": "resolved",
                        "resolved_by": [{"ref_type": "recon", "ref_id": "recon-004"}]})]}
        return {"role": "assistant", "content": "Drafting.",
                "tool_calls": [_tool("submit_to_critic", {
                    "draft_reply": "The card family ties for February except Feb 5 and Feb 11.",
                    "claims": [{"text": "the cards tie except Feb 5/11",
                                "evidence": [{"ref_type": "recon", "ref_id": "recon-004"}]}]})]}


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
    """R-13/⑨: close_out returning None (critic rejected, gaps reopened) must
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
    g.resolved_by = [{"ref_type": "recon", "ref_id": "recon-004"}]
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
    assert back.gap("gap-01").resolved_by == [{"ref_type": "recon", "ref_id": "recon-004"}]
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
    """At-least-once delivery is safe by construction (R-37)."""
    turn_id = R.write_turn(store, CASE, text="reconcile the card family")
    R.trigger(store, CASE, turn_id)
    assert R._is_handled(store, CASE, turn_id)
    threads_after_first = store.list_threads(case_id=CASE, session=R.SESSION)

    R.trigger(store, CASE, turn_id)
    assert store.list_threads(case_id=CASE, session=R.SESSION) == threads_after_first
    assert len(store.list_ids("orch_submitTo_user", case_id=CASE)) <= 2


def test_llm_calls_land_in_bucket_5(store):
    """The sink itself, not a run: a stubbed complete_with_tools never reaches
    llm_client's logging, so asserting on a scripted run would only prove the
    stub ran."""
    R._wire_audit_sink(store, CASE)
    R.llm_client._log_call(case_id=CASE, actor="orchestrator",
                           request={"model": "gpt-4.1"}, response="ok")
    rows = store.read("llm_calls", case_id=CASE, session=R.SESSION)
    assert [r["actor"] for r in rows] == ["orchestrator"]
    assert rows[0]["seq"] == 1


def test_audit_sink_never_breaks_a_call(store):
    """Logging must never break the actual call."""
    R.llm_client.set_audit_sink(lambda row: 1 / 0)
    R.llm_client._log_call(case_id=CASE, actor="orchestrator", request={}, response="ok")
    R.llm_client.set_audit_sink(None)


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
    """reAct.md § 6.1: every terminating path emits an orch_submitTo_user. The
    original bug was answering too early; the opposite failure is working and
    saying nothing."""
    turn_id = R.write_turn(store, CASE, text="reconcile")
    out = R.drive(store,
                  _fresh_state(store, "turn-001"),
                  user_query="reconcile", max_rounds=1)
    assert out["reply"] is not None, "a budget-limited run still has to speak"


def _fresh_state(store, thread):
    return S.OrchState(case_id=CASE, session=R.SESSION, answers_turn=thread,
                       user_intent="reconcile")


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
