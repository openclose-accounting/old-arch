"""⑦ orch-gate — the module `notes/agent-task.md` ⑦ says deserves the most
tests in the build, because it is the oracle everything else rests on.

Run: `python3 -m pytest backend/harness/orch/tests/test_gate.py -q`
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "harness"))

from orch import state as S  # noqa: E402
from orch.gate import VERDICTS, gate  # noqa: E402


def _state(*gaps, tasks=(), rounds_used=1) -> S.OrchState:
    st = S.OrchState(case_id="c", session="session-1", answers_turn="turn-042",
                     user_intent="reconcile")
    st.objectives = [S.Objective("obj-01", "reconcile the card family")]
    st.orch_plan = list(gaps)
    st.tasks = list(tasks)
    st.budget["rounds_used"] = rounds_used
    return st


def _gap(gid, status, **kw) -> S.Gap:
    g = S.Gap(gid, "obj-01", f"description for {gid}", status=status)
    for k, v in kw.items():
        setattr(g, k, v)
    return g


REC4 = {"ref_type": "recon", "ref_id": "recon-004"}


# --- one test per row of the status -> manifest table -----------------------

def test_blocked_on_user_goes_to_require_user_action():
    g = _gap("gap-01", "blocked_on_user", blocked_on={"ref_type": "question", "ref_id": "q-02"})
    m = gate(_state(g)).manifest
    assert m.require_user_action == ({"gap": "gap-01", "description": "description for gap-01",
                                      "question": "q-02"},)


def test_queued_goes_to_remaining():
    m = gate(_state(_gap("gap-01", "queued"))).manifest
    assert [e["gap"] for e in m.remaining_require_user_action] == ["gap-01"]


def test_assigned_goes_to_remaining():
    m = gate(_state(_gap("gap-01", "assigned"))).manifest
    assert [e["gap"] for e in m.remaining_require_user_action] == ["gap-01"]


def test_resolved_is_cited_as_evidence():
    m = gate(_state(_gap("gap-01", "resolved", resolved_by=[REC4]))).manifest
    assert m.evidence == (REC4,)
    assert m.remaining_require_user_action == ()


def test_abandoned_is_dropped():
    m = gate(_state(_gap("gap-01", "abandoned"))).manifest
    assert m.require_user_action == ()
    assert m.remaining_require_user_action == ()
    assert m.evidence == ()


# --- verdicts ---------------------------------------------------------------

def test_goal_met():
    r = gate(_state(_gap("gap-01", "resolved", resolved_by=[REC4])))
    assert r.verdict == "goal_met"
    assert r.should_close


def test_flags_come_from_defects_not_gaps():
    """A defect with every gap resolved still populates flags, and the verdict
    is goal_met_with_exceptions (R-15)."""
    r = gate(_state(_gap("gap-01", "resolved", resolved_by=[REC4])),
             defects=[{"id": "def-002", "message": "SUMMARY!E22 is hardcoded"}])
    assert r.verdict == "goal_met_with_exceptions"
    assert [f["ref_id"] for f in r.manifest.flags] == ["def-002"]
    # `message` is the `software_defects` column. The gate read `text`/`summary`,
    # which no live defect has — and this test fed it `text`, so it never noticed.
    assert r.manifest.flags[0]["text"] == "SUMMARY!E22 is hardcoded"
    assert r.manifest.remaining_require_user_action == ()


def test_append_notes_also_flag():
    r = gate(_state(_gap("gap-01", "resolved", resolved_by=[REC4])),
             notes=[{"append_note_id": "note-004", "type": "correction",
                     "message": "E22 = '=D5-D21'"}])
    assert r.verdict == "goal_met_with_exceptions"
    assert r.manifest.flags[0]["ref_type"] == "append-note"
    # The live append-note text column is `message`; this used to be fed
    # `note_content`, the legacy key the gate also read, so both halves agreed on
    # a shape nothing in production writes.
    assert r.manifest.flags[0]["text"] == "E22 = '=D5-D21'"


def test_converged_when_only_the_user_can_unblock():
    g1 = _gap("gap-01", "resolved", resolved_by=[REC4])
    g2 = _gap("gap-02", "blocked_on_user", blocked_on={"ref_type": "question", "ref_id": "q-02"})
    r = gate(_state(g1, g2))
    assert r.verdict == "converged"
    assert r.should_close


def test_budget_hit():
    r = gate(_state(_gap("gap-01", "queued"), rounds_used=8))
    assert r.verdict == "budget_hit"
    assert "8/8" in r.render()


def test_loop_continues_while_work_remains():
    """The only non-terminal result: queued work, budget left, nothing stalled."""
    r = gate(_state(_gap("gap-01", "queued"), rounds_used=1))
    assert r.verdict is None
    assert not r.should_close


def test_stall_forces_converged():
    st = _state(_gap("gap-01", "queued"), rounds_used=2)
    st._stalled = True
    assert gate(st).verdict == "converged"


def test_converged_can_carry_all_three_manifest_fields():
    """The case that proves the two axes must stay separate: one verdict column
    cannot express it, which is what produced the earlier duplicate goal_met
    row."""
    st = _state(
        _gap("gap-01", "resolved", resolved_by=[REC4]),
        _gap("gap-02", "resolved", resolved_by=[{"ref_type": "recon", "ref_id": "recon-005"}]),
        _gap("gap-03", "blocked_on_user",
             blocked_on={"ref_type": "question", "ref_id": "q-02"}),
        _gap("gap-04", "queued"),
        rounds_used=3,
    )
    # The loop stopped making progress with work still outstanding — which is
    # the only way a *terminal* verdict coexists with a non-empty
    # remaining_require_user_action.
    st._stalled = True
    r = gate(st, defects=[{"id": "def-002", "message": "E22"}])
    assert r.verdict == "converged"
    m = r.manifest
    assert len(m.require_user_action) == 1
    assert len(m.remaining_require_user_action) == 1
    assert len(m.flags) == 1
    assert len(m.evidence) == 2


def test_verdicts_are_exhaustive():
    """Every reachable combination of statuses yields exactly one verdict; no
    state produces two, and none produces an unknown one."""
    import itertools
    seen = set()
    for combo in itertools.product(S.GAP_STATUSES, repeat=2):
        gaps = []
        for i, stt in enumerate(combo, start=1):
            kw = {}
            if stt == "resolved":
                kw["resolved_by"] = [REC4]
            if stt == "blocked_on_user":
                kw["blocked_on"] = {"ref_type": "question", "ref_id": "q-02"}
            gaps.append(_gap(f"gap-{i:02d}", stt, **kw))
        for rounds in (1, 8):
            r = gate(_state(*gaps, rounds_used=rounds))
            assert r.verdict is None or r.verdict in VERDICTS, r.verdict
            seen.add(r.verdict)
    assert {"goal_met", "converged", "budget_hit", None} <= seen


def test_unresolvable_reference_fails_the_gate():
    """A resolved_by pointing at a nonexistent recon-999 must not pass. ①'s
    registry is what makes this checkable."""
    known = {"recon-004"}

    def resolver(ref):
        return {"id": ref["ref_id"]} if ref["ref_id"] in known else None

    good = gate(_state(_gap("gap-01", "resolved", resolved_by=[REC4])), resolver=resolver)
    assert good.verdict == "goal_met"

    bad_ref = {"ref_type": "recon", "ref_id": "recon-999"}
    bad = gate(_state(_gap("gap-01", "resolved", resolved_by=[bad_ref])), resolver=resolver)
    assert bad.verdict != "goal_met"
    assert bad.errors and "recon-999" in bad.errors[0]
    assert bad.manifest.evidence == ()


def test_resolved_with_no_evidence_fails_the_gate():
    r = gate(_state(_gap("gap-01", "resolved", resolved_by=[])))
    assert r.verdict != "goal_met"
    assert "no evidence" in r.errors[0]


def test_wake_guard_is_a_counting_barrier():
    """On wake, if any task has not returned, exit — another wake is coming.
    No TTL, no clock."""
    st = _state(_gap("gap-01", "assigned"),
                tasks=[S.Task("task-001", "gap-01", 1, status="dispatched")])
    r = gate(st)
    assert r.verdict is None
    assert "waiting on: task-001" in r.render()

    st.tasks[0].status = "returned"
    assert gate(st).verdict is None  # still work to do, but no longer barred
    assert "waiting on" not in gate(st).render()


def test_reasons_are_grounded():
    """A bare false teaches the model nothing (R-03)."""
    st = _state(
        _gap("gap-03", "queued"),
        _gap("gap-05", "blocked_on_user", blocked_on={"ref_type": "question", "ref_id": "q-02"}),
        rounds_used=8,
    )
    out = gate(st).render()
    assert "gap-05 -> q-02" in out
    assert "gap-03 (no task resolved it)" in out
    assert "obj-01" in out


def test_gate_is_pure():
    """Call it twice, assert nothing was written and nothing mutated."""
    st = _state(_gap("gap-01", "resolved", resolved_by=[REC4]))
    before = st.as_dict()
    a, b = gate(st), gate(st)
    assert a == b
    assert st.as_dict() == before


def test_gate_module_does_no_io():
    """Purity is checkable by grep, so check it by grep."""
    src = (ROOT / "backend" / "harness" / "orch" / "gate.py").read_text()
    for bad in ("open(", "Path(", "llm_client", "import store", "store.read"):
        assert bad not in src, f"gate.py must not contain {bad!r}"


# --- the gate chain: orch-gate composes the task gates below it -------------


def _task(tid, gap_id, status, errors=()):
    return S.Task(tid, gap_id, 1, status=status, gate_errors=list(errors))


def test_a_resolved_gap_whose_task_failed_the_agent_recon_gate_is_not_evidence():
    """`reAct.md` §13's chain: three gates, all programmatic, each composing
    the one below. Without this the chain broke at the last link — a gap could
    be claimed resolved citing a recon that exists, while the task meant to
    verify it came back `failed`, and the reference resolving was enough to
    pass."""
    g = _gap("gap-01", "resolved", resolved_by=[REC4])
    st = _state(g, tasks=[_task("task-001", "gap-01", "failed",
                                ["recon-004: budget exhausted twice"])])
    res = gate(st, resolver=lambda ref: {"id": ref["ref_id"]})

    assert res.verdict is None, "a failed task must not close the run"
    assert res.manifest.evidence == ()
    assert res.manifest.remaining_require_user_action == (
        {"gap": "gap-01", "why": "its task failed the agent-recon-gate"},)
    assert "budget exhausted twice" in res.errors[0]


def test_a_later_returned_task_supersedes_the_failed_one():
    """R-45's route working: fail up, orch re-plans, re-dispatch. A successful
    retry staying blocked by the attempt it replaced would be perverse."""
    g = _gap("gap-01", "resolved", resolved_by=[REC4])
    st = _state(g, tasks=[_task("task-001", "gap-01", "failed", ["recon-004: invalid outcome"]),
                          _task("task-002", "gap-01", "returned")])
    res = gate(st, resolver=lambda ref: {"id": ref["ref_id"]})

    assert res.manifest.evidence == (REC4,)
    assert res.errors == []


def test_a_failed_task_on_a_different_gap_does_not_block_this_one():
    g1 = _gap("gap-01", "resolved", resolved_by=[REC4])
    g2 = _gap("gap-02", "blocked_on_user",
              blocked_on={"ref_type": "question", "ref_id": "q-01"})
    st = _state(g1, g2, tasks=[_task("task-001", "gap-02", "failed", ["recon-005: bad"])])
    res = gate(st, resolver=lambda ref: {"id": ref["ref_id"]})

    assert res.manifest.evidence == (REC4,)
    assert not any("gap-01" in e for e in res.errors)

