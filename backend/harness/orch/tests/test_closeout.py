"""Tests for building and writing the orchestration close-out.

Run: `python3 -m pytest backend/harness/orch/tests/test_closeout.py -q`
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "harness"))

from orch import closeout as C, state as S  # noqa: E402
from orch.gate import Manifest, gate  # noqa: E402
from orch.tools_action import ActionTools  # noqa: E402
from orch.tools_read import ReadTools  # noqa: E402
from orch.tests.case_seed import seed_case  # noqa: E402
from store.json_store import JsonStore  # noqa: E402

CASE = "chua-a-2026-02"
# A `recon` ref resolves to a MATCH (`repo.get_match`); recon-001 and recon-002
# are the two matches `case_seed.py` writes on relationship-001.
RECON_001 = {"ref_type": "recon", "ref_id": "recon-001"}


@pytest.fixture(scope="module")
def base(tmp_path_factory):
    s = JsonStore(tmp_path_factory.mktemp("sandbox"))
    seed_case(s, CASE)
    return s


@pytest.fixture()
def env(base, tmp_path):
    # A fresh root per test so emitted replies do not leak between them.
    store = JsonStore(tmp_path)
    import shutil
    shutil.copytree(base.root / "cases", store.root / "cases")

    st = S.OrchState(case_id=CASE, session="session-1", answers_turn="turn-001",
                     user_intent="reconcile the card family for February")
    st.objectives = [S.Objective("obj-01", "reconcile the card family")]
    g = S.Gap("gap-01", "obj-01", "card family tie", status="resolved")
    g.resolved_by = [RECON_001]
    st.orch_plan = [g]
    store.append("turns", {"turn_id": "turn-001", "type": "user", "text": "reconcile"},
                 case_id=CASE, by_entity="human", session="session-1")
    reads = ReadTools(store, CASE, session="session-1", thread="turn-001", state=st)
    actions = ActionTools(store, st, session="session-1")
    actions.gate_fired = True
    return store, st, reads, actions


DRAFT = {"draft_reply": "The card family ties for February except Feb 5 and Feb 11.",
         "claims": [{"text": "the card family ties except Feb 5/11", "evidence": [RECON_001]}]}


def _stub_critic(monkeypatch, passed, unsupported=(), unresponsive=False, reason="x"):
    monkeypatch.setattr(C, "critic", lambda *a, **k: C.CriticVerdict(
        passed, tuple(unsupported), unresponsive, reason))


def _stub_draft(monkeypatch, draft=None):
    monkeypatch.setattr(C, "think_and_draft", lambda *a, **k: draft or DRAFT)


def test_critic_rejection_emits_nothing(env, monkeypatch):
    """No orch_submitTo_user, no assistant turn, no partial reply. The user
    must never see a draft the critic refused."""
    store, st, reads, actions = env
    _stub_draft(monkeypatch)
    _stub_critic(monkeypatch, False,
                 [{"claim_index": 0, "why": "no evidence resolves to Feb 11"}])

    out = C.close_out(store, st, manifest=Manifest(), user_query="reconcile",
                      reads_tools=reads, action_tools=actions, messages=[])
    assert out is None
    assert store.list_ids("orch_submitTo_user", case_id=CASE) == []
    assert [t for t in store.read("turns", case_id=CASE, session="session-1")
            if t["type"] == "assistant"] == []
    assert any(g.description.startswith("critic:") for g in st.orch_plan)


def test_critic_rejection_is_idempotent(env, monkeypatch):
    """Reject the same claim twice => one gap, not two."""
    store, st, reads, actions = env
    _stub_draft(monkeypatch)
    _stub_critic(monkeypatch, False, [{"claim_index": 0, "why": "unsupported"}])

    C.close_out(store, st, manifest=Manifest(), user_query="q",
                reads_tools=reads, action_tools=actions, messages=[])
    n_after_first = len(st.orch_plan)
    C.close_out(store, st, manifest=Manifest(), user_query="q",
                reads_tools=reads, action_tools=actions, messages=[])
    assert len(st.orch_plan) == n_after_first, "a repeated rejection minted a duplicate gap"


def test_no_revision_loop():
    """The rejection branch returns; it does not call think_and_draft again.
    If you find yourself writing 'critic attempt 2', re-read."""
    src = (ROOT / "backend" / "harness" / "orch" / "closeout.py").read_text()
    body = src.split("def close_out(")[1]
    assert body.count("think_and_draft(") == 1
    for bad in ("attempt", "retry", "revise", "max_critic"):
        assert bad not in body.lower(), f"close_out contains {bad!r}"


def test_claim_without_evidence_is_rejected_at_tool_layer(env):
    """Before any LLM critic call."""
    _, _, _, actions = env
    out = actions.dispatch("submit_to_critic", {
        "draft_reply": "x", "claims": [{"text": "a claim", "evidence": []}]})
    assert "error" in out


def test_unresolvable_evidence_never_reaches_the_critic(env, monkeypatch):
    """Code verifies resolution; the critic verifies binding. A claim citing
    recon-999 must not consume an LLM call to discover."""
    store, st, reads, actions = env
    bad = {"draft_reply": "x", "claims": [
        {"text": "claim", "evidence": [{"ref_type": "recon", "ref_id": "recon-999"}]}]}
    _stub_draft(monkeypatch, bad)

    called = []
    monkeypatch.setattr(C, "critic", lambda *a, **k: called.append(1))
    out = C.close_out(store, st, manifest=Manifest(), user_query="q",
                      reads_tools=reads, action_tools=actions, messages=[])
    assert out is None
    assert called == [], "the critic was called on evidence code could reject"


def test_references_are_code_assembled(env):
    """A draft whose prose names recon-004 while the state has no such resolved
    gap => recon-004 does NOT appear in references[]."""
    store, st, _, _ = env
    st.orch_plan[0].status = "queued"
    st.orch_plan[0].resolved_by = []
    refs = C.assemble(store, st, Manifest())
    assert refs == []


def test_references_are_stable(env):
    store, st, _, _ = env
    st.orch_plan.append(S.Gap("gap-02", "obj-01", "second", status="resolved"))
    st.orch_plan[1].resolved_by = [{"ref_type": "recon", "ref_id": "recon-002"},
                                   {"ref_type": "file", "ref_id": "file-001"}]
    a = C.assemble(store, st, Manifest())
    b = C.assemble(store, st, Manifest())
    assert a == b
    # ref_type order follows REF_TYPES; ref_id sorts within it.
    assert [r["ref_id"] for r in a] == ["recon-001", "recon-002", "file-001"]


def test_blocked_question_is_cited(env):
    store, st, _, _ = env
    st.orch_plan.append(S.Gap("gap-02", "obj-01", "blocked", status="blocked_on_user"))
    st.orch_plan[1].blocked_on = {"ref_type": "question", "ref_id": "q-02"}
    refs = C.assemble(store, st, Manifest())
    assert {"ref_type": "question", "ref_id": "q-02"} in refs


def test_defect_written_before_assemble(env):
    """A flag with no prior defect record ends with BOTH the record written and
    the reference resolving."""
    store, st, _, _ = env
    # The LIVE append-note shape: `appended_to` is a list of references and the
    # text is `message`. This used to read `pointed_at` / `note_content`, the
    # legacy projection's keys, which is how the same dead shape in `gate.py` and
    # `run._run_notes` went unnoticed.
    notes = store.read("append_note_accrued", case_id=CASE)
    e22 = next(n for n in notes
               if any(r["ref_id"].endswith("!E22") for r in n["appended_to"]))
    manifest = Manifest(flags=({"ref_type": "append-note",
                                "ref_id": e22["append_note_id"],
                                "text": e22["message"]},))
    assert store.list_ids("defects", case_id=CASE) == []
    defects = C.write_missing_defects(store, st, manifest)
    assert defects, "no defect record was written for the flag"
    refs = C.assemble(store, st, manifest, extra_defects=defects)
    assert {"ref_type": "defect", "ref_id": defects[0]} in refs
    # `message`, not `summary` — that is the `software_defects` column. The old
    # spelling could never have reached Postgres (PgStore rejects unknown keys), and
    # `defect_class` / `appears_at` / `empirical_evidence` are not-null besides.
    rec = store.read("defects", case_id=CASE, id=defects[0])
    assert rec["message"]
    assert rec["defect_class"] == "append-note"
    assert rec["derived_from"] == [{"ref_type": "append-note", "ref_id": e22["append_note_id"]}]


def test_unresolvable_reference_fails_assemble(env):
    store, st, _, _ = env
    st.orch_plan[0].resolved_by = [{"ref_type": "recon", "ref_id": "recon-999"}]
    from store.refs import UnresolvableReference
    with pytest.raises(UnresolvableReference):
        C.assemble(store, st, Manifest())


def test_all_three_records_written_and_turn_is_last(env, monkeypatch):
    store, st, reads, actions = env
    _stub_draft(monkeypatch)
    _stub_critic(monkeypatch, True)

    reply_id = C.close_out(store, st, manifest=Manifest(), user_query="reconcile",
                           reads_tools=reads, action_tools=actions, messages=[])
    assert reply_id == "reply-001"
    reply = store.read("orch_submitTo_user", case_id=CASE, id=reply_id)
    assert reply["answers_turn"] == "turn-001"
    assert reply["references"] == [RECON_001]
    assert "critic_checked" not in reply

    details = store.read("orch_submitTo_user_assembler_details", case_id=CASE, id=reply_id)
    assert details["assembled"][0]["kind"] == "reconciliation"
    assert details["assembled"][0]["ref"] == RECON_001

    turns = store.read("turns", case_id=CASE, session="session-1")
    assert turns[-1]["type"] == "assistant"
    assert turns[-1]["reply_id"] == reply_id


def test_stop_during_passing_critic_prevents_closeout_writes(env, monkeypatch):
    store, st, reads, actions = env
    _stub_draft(monkeypatch)

    def critic(*args, **kwargs):
        store.request_stop(case_id=CASE, session=st.session,
                           turn_id=st.answers_turn, requested_by="usr-001")
        return C.CriticVerdict(True, (), False, "supported")

    monkeypatch.setattr(C, "critic", critic)
    token = C.llm_client.bind_turn(store, case_id=CASE, session=st.session,
                                  turn_id=st.answers_turn)
    try:
        with pytest.raises(C.llm_client.StopRequested):
            C.close_out(store, st, manifest=Manifest(), user_query="reconcile",
                        reads_tools=reads, action_tools=actions, messages=[])
    finally:
        C.llm_client.unbind_turn(token)

    assert not actions.critic_passed
    assert store.list_ids("orch_submitTo_user", case_id=CASE) == []
    assert store.list_ids("defects", case_id=CASE) == []
    assert all(turn["type"] != "assistant"
               for turn in store.read("turns", case_id=CASE, session=st.session))


def test_stop_during_fallback_assembly_prevents_reply_writes(env, monkeypatch):
    store, st, _, _ = env
    assemble = C.assemble

    def stopped_assembly(*args, **kwargs):
        references = assemble(*args, **kwargs)
        store.request_stop(case_id=CASE, session=st.session,
                           turn_id=st.answers_turn, requested_by="usr-001")
        return references

    monkeypatch.setattr(C, "assemble", stopped_assembly)
    token = C.llm_client.bind_turn(store, case_id=CASE, session=st.session,
                                  turn_id=st.answers_turn)
    try:
        with pytest.raises(C.llm_client.StopRequested):
            C.emit_fallback(store, st, Manifest())
    finally:
        C.llm_client.unbind_turn(token)

    assert store.list_ids("orch_submitTo_user", case_id=CASE) == []
    assert store.list_ids("orch_submitTo_user_assembler_details", case_id=CASE) == []
    assert all(turn["type"] != "assistant"
               for turn in store.read("turns", case_id=CASE, session=st.session))


def test_fallback_emits_an_evidence_linked_reply_after_critic_exhaustion(env):
    store, st, _, _ = env
    manifest = Manifest(
        require_user_action=({"gap": "gap-01", "description": "provide source files",
                              "question": "q-02"},),
        remaining_require_user_action=({"gap": "gap-02", "why": "no task resolved it"},),
    )
    # Add the records the fallback references to the state/store fixture.
    st.orch_plan.append(S.Gap("gap-02", "obj-01", "second unresolved gap"))
    store.write("questions", {
        "id": "q-02", "question": "Which files?", "status": "open",
        "kind": "decision", "session_id": "session-1", "asked_at": "2026-01-01:00:00Z",
        "answer": None, "blocks": [],
    }, case_id=CASE, by_entity="orchestrator", id="q-02")

    reply_id = C.emit_fallback(store, st, manifest)
    reply = store.read("orch_submitTo_user", case_id=CASE, id=reply_id)
    assert "provide source files" in reply["reply"]
    assert {"ref_type": "question", "ref_id": "q-02"} in reply["references"]
    assert {"ref_type": "gap", "ref_id": "gap-02"} in reply["references"]


def test_fallback_drops_stale_state_evidence_without_inventing_a_reference(env):
    """Legacy state must not make the safe exhaustion response crash."""
    store, st, _, _ = env
    st.orch_plan[0].resolved_by = [{
        "ref_type": "recon", "ref_id": "recon-from-removed-fixture",
    }]

    reply_id = C.emit_fallback(store, st, Manifest())
    reply = store.read("orch_submitTo_user", case_id=CASE, id=reply_id)
    assert reply["references"] == []
    assert "not yet ready" in reply["reply"]


def test_reply_has_no_machinery(env, monkeypatch):
    """Never rounds used, hypotheses tested, tools called, or which gate
    fired. This is a prompt rule AND a test."""
    store, st, reads, actions = env
    _stub_draft(monkeypatch)
    _stub_critic(monkeypatch, True)
    C.close_out(store, st, manifest=Manifest(), user_query="q",
                reads_tools=reads, action_tools=actions, messages=[])
    prose = store.read("orch_submitTo_user", case_id=CASE, id="reply-001")["reply"].lower()
    for bad in ("round", "tool", "gate", "hypothes", "budget"):
        assert bad not in prose


def test_sections_present_only_when_nonempty():
    from orch.prompts import closeout_prompt
    empty = closeout_prompt(Manifest(), "q")
    assert "Worth flagging" not in empty
    assert "I need from you" not in empty

    full = closeout_prompt(Manifest(
        require_user_action=({"gap": "gap-05", "question": "q-02"},),
        flags=({"ref_type": "defect", "ref_id": "def-002", "text": "E22"},),
    ), "q")
    assert "I need from you" in full
    assert "Worth flagging" in full
    assert "Left unresolved" not in full


def test_no_structured_verdict_is_not_a_pass(env, monkeypatch):
    """Failing open would let a malformed critic response ship an unchecked
    reply."""
    store, st, _, _ = env
    monkeypatch.setattr(C.llm_client, "complete_with_tools",
                        lambda *a, **k: {"role": "assistant", "content": "looks fine",
                                         "tool_calls": None})
    v = C.critic(store, st, DRAFT, user_query="q")
    assert v.passed is False


def test_critic_is_one_call(env, monkeypatch):
    """Not a loop, not a conversation."""
    store, st, _, _ = env
    calls = []

    def fake(messages, tools, **kw):
        calls.append(kw.get("actor"))
        return {"role": "assistant", "content": "verdict",
                "tool_calls": [{"id": "c1", "type": "function",
                                "function": {"name": "critique",
                                             "arguments": json.dumps(
                                                 {"passed": True, "reason": "ok"})}}]}

    monkeypatch.setattr(C.llm_client, "complete_with_tools", fake)
    v = C.critic(store, st, DRAFT, user_query="q")
    assert v.passed and calls == ["critic"]


def test_critic_receives_resolved_redacted_evidence_context(env, monkeypatch):
    store, st, _, _ = env
    captured = {}

    def fake(messages, tools, **kw):
        captured["payload"] = json.loads(messages[1]["content"])
        return {"role": "assistant", "content": "verdict", "tool_calls": [
            {"id": "c1", "type": "function", "function": {
                "name": "critique",
                "arguments": json.dumps({"passed": True, "reason": "supported"}),
            }}
        ]}

    monkeypatch.setattr(C.llm_client, "complete_with_tools", fake)
    verdict = C.critic(store, st, DRAFT, user_query="reconcile")

    assert verdict.passed
    context = captured["payload"]["evidence_context"]
    assert context[0]["ref"] == RECON_001
    record = context[0]["record"]
    assert record
    assert "authority" in json.dumps(record)
    assert "100.10" not in json.dumps(record)


def test_unresponsive_reopens_a_gap(env, monkeypatch):
    store, st, reads, actions = env
    _stub_draft(monkeypatch)
    _stub_critic(monkeypatch, False, unresponsive=True, reason="answers a different question")
    before = len(st.orch_plan)
    C.close_out(store, st, manifest=Manifest(), user_query="q",
                reads_tools=reads, action_tools=actions, messages=[])
    assert len(st.orch_plan) == before + 1
    assert st.orch_plan[-1].status == "queued"
