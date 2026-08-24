"""③ Orch state — the tests `notes/agent-task.md` ③ specifies.

Run: `python3 -m pytest backend/harness/orch/tests/test_state.py -q`
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "harness"))

from orch import state as S  # noqa: E402
from store.json_store import JsonStore  # noqa: E402

CASE = "case-test"
SESSION = "session-1"
THREAD = "turn-042"


@pytest.fixture()
def store(tmp_path):
    return JsonStore(tmp_path)


def _state() -> S.OrchState:
    st = S.OrchState(case_id=CASE, session=SESSION, answers_turn=THREAD,
                     user_intent="reconcile the card family for February")
    st.objectives = [S.Objective("obj-01", "reconcile the card family")]
    st.orch_plan = [
        S.Gap("gap-01", "obj-01", "tie between SS.VISA and MBB!L"),
        S.Gap("gap-02", "obj-01", "tie between SS.MYDEBIT and MBB!F+I"),
    ]
    return st


def test_objective_status_is_computed(store):
    """Writing it directly is impossible through the API — the dataclass field
    is ignored on load and recomputed on serialise."""
    st = _state()
    assert st.objective_status("obj-01") == "open"

    st.orch_plan[0].status = "resolved"
    assert st.objective_status("obj-01") == "open"
    st.orch_plan[1].status = "resolved"
    assert st.objective_status("obj-01") == "met"

    # A model-set status does not survive a round trip.
    st.objectives[0].status = "met"
    st.orch_plan[0].status = "queued"
    S.save(store, st)
    back = S.load(store, CASE, SESSION, THREAD)
    assert back.objective_status("obj-01") == "open"
    assert back.as_dict()["goal"]["objectives"][0]["status"] == "open"


def test_blocked_objective_is_blocked():
    st = _state()
    st.orch_plan[0].status = "blocked_on_user"
    assert st.objective_status("obj-01") == "blocked"


def test_abandoned_gaps_do_not_hold_an_objective_open():
    st = _state()
    st.orch_plan[0].status = "resolved"
    st.orch_plan[1].status = "abandoned"
    assert st.objective_status("obj-01") == "met"


def test_state_hash_ignores_time(store):
    """Same gaps, different timestamps => same hash. Same gaps, one status
    changed => different hash. (M-14)"""
    a, b = _state(), _state()
    b.created_at = "2099-01-01T00:00:00+00:00"
    b.updated_at = "2099-01-01T00:00:00+00:00"
    b.budget["rounds_used"] = 5
    b.fetched.append({"ref_type": "recon", "ref_id": "recon-004"})
    assert a.state_hash() == b.state_hash()

    b.orch_plan[0].status = "resolved"
    assert a.state_hash() != b.state_hash()


def test_state_hash_tracks_dispatched_tasks():
    a, b = _state(), _state()
    b.tasks = [S.Task("task-001", "gap-01", 1, status="queued")]
    assert a.state_hash() == b.state_hash(), "a queued task has changed nothing yet"
    b.tasks[0].status = "dispatched"
    assert a.state_hash() != b.state_hash()


def test_is_stalled_compares_live_state_to_last_logged_round(store):
    """`is_stalled` is called mid-round, BEFORE that round's own row is
    appended (`run.py`'s `drive`): live state already carries this round's
    edits, and the log holds every round up to but not including it. A prior
    version compared `rows[-1]` to `rows[-2]` — two rounds that both predate
    the current one — which is one round stale by construction."""
    st = _state()
    S.save(store, st)
    assert S.is_stalled(store, st) is False, "nothing logged yet"

    S.append_round(store, st, round_no=1, verdict="continue", manifest={},
                   tasks_dispatched=[], notes_added=0)
    # Round 2 is about to run with no plan change yet — live state still
    # matches what round 1 logged.
    assert S.is_stalled(store, st) is True, "round 2 would change nothing vs round 1"
    S.append_round(store, st, round_no=2, verdict="converged", manifest={},
                   tasks_dispatched=[], notes_added=0)

    # Round 3 DOES move a gap before the check runs.
    st.orch_plan[0].status = "resolved"
    assert S.is_stalled(store, st) is False, "round 3 changed a gap status"
    S.append_round(store, st, round_no=3, verdict="continue", manifest={},
                   tasks_dispatched=[], notes_added=0)


def test_is_stalled_false_while_plan_is_still_empty(store):
    """An empty `orch_plan` compared against another empty `orch_plan` is not
    evidence of stalling — it is evidence that planning has not started. Two
    rounds that only set objectives (no gaps yet) must not be flagged, even
    though their `state_hash` — gap ids/statuses only — is trivially
    identical on both. This is the exact shape that used to force a run to
    converge in round 3, the round that created its first gaps, before a
    task could ever be dispatched against them."""
    st = S.OrchState(case_id=CASE, session=SESSION, answers_turn=THREAD,
                     user_intent="what files are on this case?")
    S.save(store, st)
    assert S.is_stalled(store, st) is False

    S.append_round(store, st, round_no=1, verdict="continue", manifest={},
                   tasks_dispatched=[], notes_added=0)
    st.objectives = [S.Objective("obj-01", "list the files")]
    assert S.is_stalled(store, st) is False, "no plan yet — nothing to be stalled on"
    S.append_round(store, st, round_no=2, verdict="continue", manifest={},
                   tasks_dispatched=[], notes_added=0)

    st.orch_plan = [S.Gap("gap-01", "obj-01", "fetch the file list")]
    assert S.is_stalled(store, st) is False, "round 3 just created the first gap"


def test_thread_resume(store):
    """M-03, and ⑩ depends on it: save with a gap blocked_on_user, reload by the
    same answers_turn, assert the plan and resolved_by evidence survive."""
    st = _state()
    st.orch_plan[0].status = "resolved"
    st.orch_plan[0].resolved_by = [{"ref_type": "recon", "ref_id": "recon-004"}]
    st.orch_plan[1].status = "blocked_on_user"
    st.orch_plan[1].blocked_on = {"ref_type": "question", "ref_id": "q-02"}
    st.tasks = [S.Task("task-001", "gap-01", 1, status="returned")]
    S.save(store, st)

    back = S.load(store, CASE, SESSION, THREAD)
    assert back.answers_turn == THREAD
    assert back.gap("gap-01").resolved_by == [{"ref_type": "recon", "ref_id": "recon-004"}]
    assert back.gap("gap-02").status == "blocked_on_user"
    assert back.gap("gap-02").blocked_on["ref_id"] == "q-02"
    assert back.task("task-001").status == "returned"
    assert back.user_intent == st.user_intent


def test_render_plan_omits_detail():
    """Detail is fetched, not injected (R-35)."""
    st = _state()
    st.orch_plan[0].resolution_plan = "agent-recon reconciles a<->b in detail"
    st.orch_plan[0].status = "resolved"
    st.orch_plan[0].resolved_by = [{"ref_type": "recon", "ref_id": "recon-004"}]
    out = st.render_plan()
    assert "resolution_plan" not in out
    assert "agent-recon reconciles" not in out
    assert "recon-004" not in out, "full resolved_by must not be injected"
    assert "gap-01" in out and "resolved" in out


def test_render_plan_stays_terse():
    """Under ~40 lines for a 12-gap case; past that, something that should be a
    read tool is being injected."""
    st = _state()
    st.orch_plan = [S.Gap(f"gap-{i:02d}", "obj-01", f"gap number {i}") for i in range(1, 13)]
    assert len(st.render_plan().splitlines()) < 40


def test_gap_and_task_statuses_are_closed():
    with pytest.raises(ValueError):
        S.Gap("gap-01", "obj-01", status="done")
    with pytest.raises(ValueError):
        S.Task("task-001", "gap-01", 1, status="complete")
    assert S.GAP_STATUSES == ("queued", "assigned", "resolved", "blocked_on_user", "abandoned")
    assert S.TASK_STATUSES == ("queued", "dispatched", "returned", "failed")


def test_task_has_no_result_ref():
    """recon_agent_submitTo_orch is keyed BY task_id, so the result is found
    from the task's own id."""
    t = S.Task("task-001", "gap-01", 1)
    assert not hasattr(t, "result_ref")


def test_a2_snapshot_is_status_only(store):
    st = _state()
    st.orch_plan[0].description = "a very long description that must not be copied into A2"
    S.save(store, st)
    S.append_round(store, st, round_no=1, verdict="converged",
                   manifest={"flags": []}, tasks_dispatched=["task-001"], notes_added=2)
    rows = store.read("orch_state_accrued", case_id=CASE, session=SESSION, thread=THREAD)
    assert rows[0]["gaps_snapshot"] == [{"id": "gap-01", "status": "queued"},
                                        {"id": "gap-02", "status": "queued"}]
    assert "description" not in str(rows[0]["gaps_snapshot"])
    assert rows[0]["state_hash"] == st.state_hash()


def test_last_seen_is_a_per_source_cursor():
    """Never a single seq (R-05): findings_log is a view rebuilt each round, so
    a build-time seq is not durable."""
    st = _state()
    assert st.convergence["last_seen"] == {}
    st.convergence["last_seen"] = {
        "recon_data.results": {"recon-004": 3},
        "case_state_working_notes": "wn-014",
    }
    assert isinstance(st.convergence["last_seen"], dict)


def test_orch_state_is_a_singleton_per_thread(store):
    st = _state()
    S.save(store, st)
    st.orch_plan[0].status = "resolved"
    S.save(store, st)
    back = S.load(store, CASE, SESSION, THREAD)
    assert back.gap("gap-01").status == "resolved"


def test_two_threads_do_not_collide(store):
    a = _state()
    b = S.OrchState(case_id=CASE, session=SESSION, answers_turn="turn-099",
                    user_intent="a different question")
    S.save(store, a)
    S.save(store, b)
    assert S.load(store, CASE, SESSION, "turn-042").user_intent.startswith("reconcile")
    assert S.load(store, CASE, SESSION, "turn-099").user_intent == "a different question"
