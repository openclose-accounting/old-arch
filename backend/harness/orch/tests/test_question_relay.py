"""test_question_relay.py — the § 10.5 relay: agent-recon raises, the orch
authors and asks one question at a time, the answered set goes back raw.

Built from scratch rather than from `store.project.run` (the pattern
`test_match_review.py` uses), so these do not depend on the legacy projection.

Run: `python3 -m pytest backend/harness/orch/tests/test_question_relay.py -q`
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "harness"))
sys.path.insert(0, str(ROOT / "backend" / "harness" / "agents"))

import recon_adapter  # noqa: E402
from orch import run as R, state as S  # noqa: E402
from orch.tools_action import ActionTools  # noqa: E402
from store.json_store import JsonStore  # noqa: E402
from store.recon_repo import JsonReconRepo  # noqa: E402

CASE = "case-01"
USER_ID = "usr-001"


@pytest.fixture()
def env(tmp_path):
    store = JsonStore(tmp_path)
    store.write("case_metadata", {
        "name": "Case One", "mode": "accounting", "registry_version": "v1", "measures": [],
        "period_start": "2026-01-01", "period_end": "2026-01-31",
    }, case_id=CASE, by_entity="system")
    st = S.OrchState(case_id=CASE, session=R.SESSION, answers_turn="turn-001",
                     user_intent="reconcile the card family")
    st.objectives = [S.Objective("obj-01", "reconcile the card family")]
    st.orch_plan = [S.Gap("gap-01", "obj-01", "card family tie"),
                    S.Gap("gap-02", "obj-01", "amex leg")]
    actions = ActionTools(store, st, session=R.SESSION)
    return store, st, actions


# ------------------------------------------------------------ R-136 --------

def test_a_compound_question_is_refused_and_nothing_is_written(env):
    """R-136. Two questions in one entry get one answer that addresses half of
    it and reports itself fully answered — so the refusal is at the tool, not a
    line in a prompt."""
    store, st, actions = env
    out = actions.dispatch("ask_user", {"questions": [
        {"question": "Is E22 a real check, and should the leg target D12/D20?",
         "kind": "fact", "gap_ids": ["gap-01"]}]})
    assert "error" in out
    assert "more than one question" in out["error"]
    # ONE question mark, two questions — which is why counting '?' is not enough
    # on its own, and this exact sentence is what proved it.
    assert "'and should'" in out["error"]
    assert store.list_ids("questions", case_id=CASE) == []
    assert st.gap("gap-01").status != "blocked_on_user"


def test_the_whole_set_is_validated_before_any_of_it_is_written(env):
    """A set is ONE act of assembly (R-128). Half-writing it would leave the
    human answering into a set that was never whole."""
    store, st, actions = env
    out = actions.dispatch("ask_user", {"questions": [
        {"question": "Is E22 a real check?", "kind": "fact", "gap_ids": ["gap-01"]},
        {"question": "Is it A? Or B?", "kind": "fact", "gap_ids": ["gap-01"]}]})
    assert "error" in out
    assert store.list_ids("questions", case_id=CASE) == [], "the first must not survive"


@pytest.mark.parametrize("text", [
    "Is E22 a real check or a copy-paste bug?",      # `or` joins alternatives
    "Is this a check or is it a bug?",               # so does `or is` — one question
    "Is the total of cash and card takings right?",  # `and` joining nouns, not clauses
    "Which bank account is this?",
])
def test_a_single_question_is_not_refused(env, text):
    """The guard must not make the orch write worse questions to get past it."""
    _, _, actions = env
    out = actions.dispatch("ask_user", {"questions": [
        {"question": text, "kind": "fact", "gap_ids": ["gap-01"]}]})
    assert out["ok"], out
    assert len(out["questions"]) == 1


@pytest.mark.parametrize("text", [
    "Is it A? Or B?",                                    # two question marks
    "Did you upload the SS and did you upload the SPA?",  # `and did`
    "Is E22 a check, and what should the leg target?",    # `and what`
])
def test_a_compound_question_is_refused(env, text):
    _, _, actions = env
    out = actions.dispatch("ask_user", {"questions": [
        {"question": text, "kind": "fact", "gap_ids": ["gap-01"]}]})
    assert "error" in out, out


# ------------------------------------------------------------ R-128 --------

def test_one_call_mints_the_whole_set_sharing_raised_by(env):
    store, st, actions = env
    out = actions.dispatch("ask_user", {
        "raised_by": [{"ref_type": "working-note", "ref_id": "wn-014"}],
        "questions": [
            {"question": "Is E22 a real check or a copy-paste bug?",
             "kind": "fact", "gap_ids": ["gap-01"]},
            {"question": "Should the Amex leg target D12/D20 instead?",
             "kind": "decision", "gap_ids": ["gap-01", "gap-02"]}]})
    assert out["ok"]
    q1, q2 = out["questions"]
    rows = [store.read("questions", case_id=CASE, id=q) for q in (q1, q2)]
    # The shared `raised_by` IS the set — no separate set id.
    for row in rows:
        assert row["raised_by"] == [{"ref_type": "working-note", "ref_id": "wn-014"}]
        assert row["status"] == "open" and row["answer"] is None
    assert rows[0]["kind"] == "fact" and rows[1]["kind"] == "decision"
    # gap-01 is named by both, and takes the LAST question that blocks it; gap-02
    # only by the second. Either way both are blocked, which is what the manifest
    # derives from (R-82).
    assert st.gap("gap-01").status == "blocked_on_user"
    assert st.gap("gap-02").blocked_on == {"ref_type": "question", "ref_id": q2}


def test_a_question_may_block_several_gaps(env):
    """The old signature was one gap per question, which made "these gaps all
    wait on one fact" inexpressible."""
    store, st, actions = env
    out = actions.dispatch("ask_user", {"questions": [
        {"question": "Is E22 a real check?", "kind": "fact",
         "gap_ids": ["gap-01", "gap-02"]}]})
    qid = out["questions"][0]
    row = store.read("questions", case_id=CASE, id=qid)
    assert row["blocks"] == [{"ref_type": "gap", "ref_id": "gap-01"},
                             {"ref_type": "gap", "ref_id": "gap-02"}]
    assert st.gap("gap-01").status == st.gap("gap-02").status == "blocked_on_user"


def test_an_orch_raised_question_has_no_set(env):
    """`raised_by` is NULL, not [], when the orch asked on its own account: []
    would claim assembly from an empty set of raises."""
    store, _, actions = env
    out = actions.dispatch("ask_user", {"questions": [
        {"question": "Which bank account is this?", "kind": "fact",
         "gap_ids": ["gap-01"]}]})
    row = store.read("questions", case_id=CASE, id=out["questions"][0])
    assert row["raised_by"] is None


def test_repeated_match_review_reuses_the_open_question(env):
    """Repeated close-out rounds must not create duplicate review cards."""
    store, st, actions = env
    first = actions.dispatch("ask_user", {"questions": [
        {"question": "Accept the identified match?", "kind": "match_review",
         "gap_ids": ["gap-01"]}]})
    second = actions.dispatch("ask_user", {"questions": [
        {"question": "Please accept or reject the identified match.",
         "kind": "match_review", "gap_ids": ["gap-01"]}]})

    assert second["questions"] == first["questions"]
    rows = [store.read("questions", case_id=CASE, id=qid)
            for qid in store.list_ids("questions", case_id=CASE)]
    assert len(rows) == 1
    assert st.gap("gap-01").blocked_on == {
        "ref_type": "question", "ref_id": first["questions"][0]
    }


def test_match_review_reuses_the_single_relationship_card(env):
    """The orchestrator must re-present agent-recon's one review card."""
    store, st, actions = env
    store.write("questions", {
        "id": "q-01", "kind": "match_review", "status": "open",
        "question": "One match needs your review", "proposal": None,
        "session_id": R.SESSION, "asked_at": None, "answer": None,
        "blocks": [{"ref_type": "file-relationship", "ref_id": "relationship-001"}],
    }, case_id=CASE, by_entity="agent-recon", id="q-01")

    out = actions.dispatch("ask_user", {"questions": [
        {"question": "Please accept or reject the match.", "kind": "match_review",
         "gap_ids": ["gap-01"]}]})

    assert out["questions"] == ["q-01"]
    assert store.list_ids("questions", case_id=CASE) == ["q-01"]
    assert st.gap("gap-01").blocked_on == {
        "ref_type": "question", "ref_id": "q-01"
    }


def test_a_question_blocking_nothing_is_refused(env):
    _, _, actions = env
    out = actions.dispatch("ask_user", {"questions": [
        {"question": "Anything else?", "kind": "fact", "gap_ids": []}]})
    assert "error" in out and "flag, not a question" in out["error"]


def test_an_unknown_gap_is_refused_before_anything_is_written(env):
    store, _, actions = env
    out = actions.dispatch("ask_user", {"questions": [
        {"question": "Is E22 a real check?", "kind": "fact", "gap_ids": ["gap-01"]},
        {"question": "And the other one?", "kind": "fact", "gap_ids": ["gap-99"]}]})
    assert "error" in out and "gap-99" in out["error"]
    assert store.list_ids("questions", case_id=CASE) == []


# ------------------------------------------------------------ R-135 --------

def test_the_hand_back_waits_for_the_whole_set(env, monkeypatch):
    """R-135 — a COUNT, not a timer. An answer that leaves siblings open
    records itself and exits; the last one runs the round.

    `drive` and the session titler are stubbed because both make model calls and
    neither is what this asserts: the question is whether the ROUND runs, which
    is exactly "was `drive` reached".
    """
    store, _, actions = env
    out = actions.dispatch("ask_user", {
        "raised_by": [{"ref_type": "working-note", "ref_id": "wn-014"}],
        "questions": [
            {"question": "Is E22 a real check or a copy-paste bug?",
             "kind": "fact", "gap_ids": ["gap-01"]},
            {"question": "Should the Amex leg target D12/D20 instead?",
             "kind": "decision", "gap_ids": ["gap-02"]}]})
    q1, q2 = out["questions"]

    drove: list = []
    monkeypatch.setattr(R, "_maybe_title_session", lambda *a, **k: None)
    monkeypatch.setattr(R, "drive",
                        lambda *a, **k: drove.append(k.get("user_query")) or {"rounds": 1})

    def _answer(qid, text):
        turn = R.write_turn(store, CASE, text=text, by_entity="human",
                            extra={"answers_question": qid})
        return R.trigger(store, CASE, turn)

    first = _answer(q1, "copy-paste bug")
    assert first["rounds"] == 0
    assert first["awaiting"] == "the rest of the question set"
    assert drove == [], "a set with an open sibling must not run a round"
    # The answer is still RECORDED before the exit — held back is not dropped.
    row = store.read("questions", case_id=CASE, id=q1)
    assert row["status"] == "answered"
    assert row["answer"]["text"] == "copy-paste bug"      # verbatim

    second = _answer(q2, "yes, D12 and D20")
    assert "awaiting" not in second, "the last answer must not be held back"
    assert len(drove) == 1, "the closing answer runs exactly one round"


def test_a_withdrawn_sibling_releases_the_set(env):
    """`withdrawn` closes a question as surely as `answered`, which is what
    stops a lightning round the human never finished from wedging the thread."""
    store, _, actions = env
    out = actions.dispatch("ask_user", {
        "raised_by": [{"ref_type": "working-note", "ref_id": "wn-014"}],
        "questions": [
            {"question": "Is E22 a real check?", "kind": "fact", "gap_ids": ["gap-01"]},
            {"question": "Should the leg target D12?", "kind": "decision",
             "gap_ids": ["gap-02"]}]})
    q1, q2 = out["questions"]
    row = store.read("questions", case_id=CASE, id=q2)
    store.write("questions", {**row, "status": "withdrawn"},
                case_id=CASE, by_entity="orchestrator", id=q2)
    assert R._set_still_open(store, CASE,
                            store.read("questions", case_id=CASE, id=q1)) is False


def test_a_question_with_no_set_never_waits(env):
    store, _, actions = env
    out = actions.dispatch("ask_user", {"questions": [
        {"question": "Which account?", "kind": "fact", "gap_ids": ["gap-01"]}]})
    row = store.read("questions", case_id=CASE, id=out["questions"][0])
    assert R._set_still_open(store, CASE, row) is False


# --------------------------------------------- R-126 · R-127 · R-130 -------

@pytest.fixture()
def recon_env(tmp_path):
    store = JsonStore(tmp_path)
    store.write("case_metadata", {
        "name": "Case One", "mode": "accounting", "registry_version": "v1", "measures": [],
        "period_start": "2026-01-01", "period_end": "2026-01-31",
    }, case_id=CASE, by_entity="system")
    return store, JsonReconRepo(tmp_path)


def _raise(repo, *, task_id="task-001", question="Is SUMMARY!E22 a real check?"):
    return recon_adapter._add_case_state_working_note(
        repo, CASE, task_id, note_type="question_request",
        question=question, why_blocking="E22 is the only target for the Amex leg",
        residual_gap="relationship-007 cannot run until this is settled",
        by_entity="agent-recon-001", session=R.SESSION)["id"]


def test_a_raise_is_a_working_note_carrying_no_question_id(recon_env):
    """R-126 — a question_request PRECEDES any question, so it cannot carry a
    `question_id`. That is the whole difference from `user_question`."""
    _, repo = recon_env
    wid = _raise(repo)
    note = [n for n in repo.get_case_state_working_notes(CASE, task_id="task-001")
            if n["id"] == wid][0]
    assert note["note_type"] == "question_request"
    content = note["note_content"][-1]
    assert set(content) == {"question", "why_blocking", "residual_gap"}
    assert "question_id" not in content
    # Tagged with the task, which is what the hand-back routes back to.
    assert {"ref_type": "task", "ref_id": "task-001"} in note["pointed_id"]


def test_a_question_request_with_no_question_is_refused(recon_env):
    _, repo = recon_env
    with pytest.raises(ValueError):
        recon_adapter._add_case_state_working_note(
            repo, CASE, "task-001", note_type="question_request",
            question="   ", residual_gap=None,
            by_entity="agent-recon-001", session=R.SESSION)


def test_the_gate_blocks_on_the_note_while_the_raise_is_unasked(recon_env):
    """R-127 — `blocked_on` names the NOTE, because no question exists yet.
    `blocked` is PASS with a reference (R-98), never a failure."""
    store, repo = recon_env
    wid = _raise(repo)
    gate = recon_adapter.agent_recon_gate(store, repo, CASE, [], session=R.SESSION,
                                          by_entity="agent-recon-001", task_id="task-001")
    assert gate["passed"] is True
    assert gate["blocked_on"] == {"ref_type": "working-note", "ref_id": wid}
    assert any(c["result"] == "blocked" for c in gate["checks"])


def test_the_gate_stops_blocking_once_the_orch_has_asked(recon_env):
    """"Asked" is decided from the `questions` side — the note is append-only
    and nobody may edit it to mark it consumed."""
    store, repo = recon_env
    wid = _raise(repo)
    store.write("questions", {
        "id": "q-01", "kind": "fact", "status": "open",
        "question": "Is SUMMARY!E22 a real check or a copy-paste bug?",
        "proposal": None, "session_id": R.SESSION, "asked_at": None, "answer": None,
        "blocks": [{"ref_type": "gap", "ref_id": "gap-01"}],
        "raised_by": [{"ref_type": "working-note", "ref_id": wid}],
    }, case_id=CASE, by_entity="orchestrator", id="q-01")
    gate = recon_adapter.agent_recon_gate(store, repo, CASE, [], session=R.SESSION,
                                          by_entity="agent-recon-001", task_id="task-001")
    assert "blocked_on" not in gate


def test_observe_carries_the_answered_set_verbatim_and_unmapped(recon_env):
    """R-130 — the human's words unedited, and NO field saying which answer
    settles which problem. That mapping is agent-recon's own job (R-133)."""
    store, repo = recon_env
    wid = _raise(repo)
    for qid, kind, text, answer in [
        ("q-01", "fact", "Is SUMMARY!E22 a real check or a copy-paste bug?",
         "copy-paste bug — should reference D12/D20"),
        ("q-02", "decision", "Should the Amex leg target D12/D20 instead?",
         "yes, D12 and D20"),
    ]:
        store.write("questions", {
            "id": qid, "kind": kind, "status": "answered", "question": text,
            "proposal": None, "session_id": R.SESSION, "asked_at": None,
            "answer": {"text": answer, "answered_at": "2026-09-17T22:50:33Z",
                       "by_entity": "human"},
            "blocks": [{"ref_type": "gap", "ref_id": "gap-01"}],
            "raised_by": [{"ref_type": "working-note", "ref_id": wid}],
        }, case_id=CASE, by_entity="orchestrator", id=qid)

    obs = recon_adapter.observe(store, repo, CASE, task_id="task-001", gap_id="gap-01",
                                dispatch="pick this back up", requested=[])
    answered = obs["questions_answered"]
    assert [a["question_id"] for a in answered] == ["q-01", "q-02"], "the orch's order"
    assert answered[0]["answer"] == "copy-paste bug — should reference D12/D20"
    assert answered[0]["question"] == "Is SUMMARY!E22 a real check or a copy-paste bug?"
    # Unmapped: `raised_by` names the RAISE, never the problem inside it.
    for a in answered:
        assert a["raised_by"] == [{"ref_type": "working-note", "ref_id": wid}]
        assert not any(k in a for k in ("resolves", "settles", "maps_to"))


def test_questions_answered_is_mandatory_and_empty_not_absent(recon_env):
    """R-106's rule: an absent block and an empty block must never be
    confusable."""
    store, repo = recon_env
    obs = recon_adapter.observe(store, repo, CASE, task_id="task-001", gap_id="gap-01",
                                dispatch="go", requested=[])
    assert obs["questions_answered"] == []


def test_an_unanswered_question_is_not_handed_back(recon_env):
    store, repo = recon_env
    wid = _raise(repo)
    store.write("questions", {
        "id": "q-01", "kind": "fact", "status": "open", "question": "Is E22 a check?",
        "proposal": None, "session_id": R.SESSION, "asked_at": None, "answer": None,
        "blocks": [], "raised_by": [{"ref_type": "working-note", "ref_id": wid}],
    }, case_id=CASE, by_entity="orchestrator", id="q-01")
    obs = recon_adapter.observe(store, repo, CASE, task_id="task-001", gap_id="gap-01",
                                dispatch="go", requested=[])
    assert obs["questions_answered"] == []


def test_another_tasks_answers_are_not_handed_to_this_task(recon_env):
    store, repo = recon_env
    other = _raise(repo, task_id="task-002")
    store.write("questions", {
        "id": "q-01", "kind": "fact", "status": "answered", "question": "Is E22 a check?",
        "proposal": None, "session_id": R.SESSION, "asked_at": None,
        "answer": {"text": "yes", "answered_at": "2026-09-17T22:50:33Z",
                   "by_entity": "human"},
        "blocks": [], "raised_by": [{"ref_type": "working-note", "ref_id": other}],
    }, case_id=CASE, by_entity="orchestrator", id="q-01")
    obs = recon_adapter.observe(store, repo, CASE, task_id="task-001", gap_id="gap-01",
                                dispatch="go", requested=[])
    assert obs["questions_answered"] == []
