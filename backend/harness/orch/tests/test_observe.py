"""⑥ OBSERVE + findings_log — the tests `notes/agent-task.md` ⑥ specifies.

Run: `python3 -m pytest backend/harness/orch/tests/test_observe.py -q`
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "harness"))

from orch import findings, observe as O, state as S  # noqa: E402
from orch.gate import gate  # noqa: E402
from store import project  # noqa: E402
from store.json_store import JsonStore  # noqa: E402

CASE = "chua-a-2026-02"
SRC = ROOT / "tests" / "fixtures" / "cases" / CASE
SYSTEM = "you are the orchestrator"


@pytest.fixture(scope="module")
def store(tmp_path_factory):
    root = tmp_path_factory.mktemp("sandbox")
    s = JsonStore(root)
    project.run(SRC, s, CASE)
    s.append("turns", {"turn_id": "turn-001", "type": "user",
                       "text": "reconcile the card family for February"},
             case_id=CASE, by_entity="human", session="session-1")
    return s


def _state() -> S.OrchState:
    st = S.OrchState(case_id=CASE, session="session-1", answers_turn="turn-001",
                     user_intent="reconcile the card family for February")
    st.objectives = [S.Objective("obj-01", "reconcile the card family")]
    st.orch_plan = [S.Gap("gap-01", "obj-01", "card family tie")]
    return st


def test_observe_is_deterministic(store):
    st = _state()
    a = O.observe(store, st, round_no=1, user_query="q", system_prompt=SYSTEM)
    b = O.observe(store, st, round_no=1, user_query="q", system_prompt=SYSTEM)
    assert a == b

    st2 = _state()
    c = O.observe(store, st2, round_no=2, user_query="q", system_prompt=SYSTEM)
    d = O.observe(store, st2, round_no=2, user_query="q", system_prompt=SYSTEM)
    assert c == d


def test_round1_contains_no_case_data(store):
    """R-26, and it is easy to violate by 'helpfully' including a summary."""
    st = S.OrchState(case_id=CASE, session="session-1", answers_turn="turn-001")
    msgs = O.observe(store, st, round_no=1,
                     user_query="reconcile the card family for February",
                     system_prompt=SYSTEM)
    blob = " ".join(m["content"] for m in msgs)
    for leak in ("recon-004", "recon-x01", "file-001", "SUMMARY", "E22",
                 "chua-a-Sales-Summary", "27993", "MATCHED"):
        assert leak not in blob, f"round 1 leaked case data: {leak}"
    assert "case_overview" in blob, "round 1 must point at the orientation tool"


def test_round1_is_system_plus_user_and_round_n_is_a_delta(store):
    st = _state()
    r1 = O.observe(store, st, round_no=1, user_query="q", system_prompt=SYSTEM)
    assert [m["role"] for m in r1] == ["system", "user"]

    rn = O.observe(store, st, round_no=2, user_query="q", system_prompt=SYSTEM)
    assert [m["role"] for m in rn] == ["user"]
    assert SYSTEM not in rn[0]["content"], "the system prompt is never re-sent"


def test_gate_verdict_is_injected_with_its_reasons(store):
    """A bare false teaches the model nothing (R-03)."""
    st = _state()
    st.orch_plan[0].status = "blocked_on_user"
    st.orch_plan[0].blocked_on = {"ref_type": "question", "ref_id": "q-02"}
    g = gate(st)
    body = O.observe(store, st, round_no=2, user_query="q", system_prompt=SYSTEM,
                     gate_result=g)[0]["content"]
    assert "verdict =" in body
    assert "gap-01 -> q-02" in body


def test_findings_log_has_no_writer():
    """M-08/M-22: it is a view, recomputed at OBSERVE. Nobody writes to it."""
    src = (ROOT / "backend" / "harness" / "orch" / "findings.py").read_text()
    for bad in ("store.write", "store.append", "def write", "def append"):
        assert bad not in src, f"findings.py must not contain {bad!r}"


def test_findings_log_is_a_view_over_three_sources(store):
    entries = findings.build_findings_log(store, CASE)
    assert {e["source"] for e in entries} == set(findings.SOURCES)
    assert [e["seq"] for e in entries] == list(range(1, len(entries) + 1))


def test_restates_is_set_for_repeat_ref(store):
    """Two results for recon-004 => the later entry carries restates pointing at
    the earlier seq, and NEITHER is marked superseded."""
    store.append("recon_data_results",
                 {"attempt": 2, "verdict": "MATCHED", "gate": {},
                  "created_at": "2099-01-01T00:00:00+00:00"},
                 case_id=CASE, by_entity="subA-recon", id="recon-004")
    entries = findings.build_findings_log(store, CASE)
    r4 = [e for e in entries if e["ref"]["ref_id"] == "recon-004"]
    assert len(r4) == 2
    assert "restates" not in r4[0]
    assert r4[1]["restates"] == r4[0]["seq"]
    assert not any("superseded" in str(e) for e in r4)


def test_cursor_survives_view_rebuild(store):
    """Build the view, advance the cursor, rebuild, assert the same entries are
    considered seen. The build-time seq moves; the per-source cursor does not."""
    st = _state()
    first = findings.entries_since(store, CASE, st.convergence["last_seen"])
    assert first, "everything is new on the first round"

    O.advance_cursor(store, st)
    assert findings.entries_since(store, CASE, st.convergence["last_seen"]) == []

    # A rebuild renumbers the view's seqs; the cursor is unaffected because it
    # records positions in the underlying sources.
    rebuilt = findings.build_findings_log(store, CASE)
    assert rebuilt[-1]["seq"] == len(rebuilt)
    assert findings.entries_since(store, CASE, st.convergence["last_seen"]) == []


def test_cursor_sees_genuinely_new_records(store):
    st = _state()
    O.advance_cursor(store, st)
    assert findings.entries_since(store, CASE, st.convergence["last_seen"]) == []

    store.append("append_note_accrued",
                 {"append_note_id": "note-900", "note_type": "general_note",
                  "note_content": "brand new"},
                 case_id=CASE, by_entity="orchestrator")
    news = findings.entries_since(store, CASE, st.convergence["last_seen"])
    assert [e["ref"]["ref_id"] for e in news] == ["note-900"]


def test_no_news_is_the_convergence_signal(store):
    st = _state()
    O.advance_cursor(store, st)
    assert st.convergence["rounds_without_new_records"] == 0
    O.advance_cursor(store, st)
    assert st.convergence["rounds_without_new_records"] == 1

    body = O.observe(store, st, round_no=3, user_query="q",
                     system_prompt=SYSTEM)[0]["content"]
    assert "New findings (0)" in body
    assert "none" in body


def test_compaction_is_derived_from_turns_not_from_itself(store):
    """Recursive summaries cascade and the loss is invisible."""
    c1 = O.build_chat_compaction(store, CASE, "session-1")
    store.write("chat_compaction", {"decisions": ["a stale decision carried forward"]},
                case_id=CASE, by_entity="system", session="session-1")
    c2 = O.build_chat_compaction(store, CASE, "session-1")
    assert c1 == c2
    assert "a stale decision carried forward" not in str(c2)


def test_compaction_re_resolves_open_questions(store):
    c = O.build_chat_compaction(store, CASE, "session-1")
    assert {"ref_type": "question", "ref_id": "q-02"} in c["open_questions"]


def test_returned_task_result_is_hot_but_headline_only(store):
    """R-29: the result is hot; day_grid and cell_refs stay behind get_recon."""
    st = _state()
    st.tasks = [S.Task("task-001", "gap-01", 1,
                       recon_ids=[{"ref_type": "recon", "ref_id": "recon-004"}],
                       status="returned")]
    body = O.observe(store, st, round_no=2, user_query="q",
                     system_prompt=SYSTEM)[0]["content"]
    assert "Task task-001 returned" in body
    assert "day_grid" not in body
    assert "cell_refs" not in body


def test_observe_makes_no_llm_call():
    src = (ROOT / "backend" / "harness" / "orch" / "observe.py").read_text()
    assert "llm_client" not in src
    assert "complete_with_tools" not in src
