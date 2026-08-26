"""⑧ agent-recon adapter — the tests `notes/agent-task.md` ⑧ specifies.

Run: `python3 -m pytest backend/harness/agents/tests/test_recon_adapter.py -q`
"""

from __future__ import annotations

import inspect
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "harness"))
sys.path.insert(0, str(ROOT / "backend" / "harness" / "agents"))
sys.path.insert(0, str(ROOT / "backend" / "services" / "p3-reconciliation"))

import recon_adapter as A  # noqa: E402
from orch import state as S  # noqa: E402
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


def _task(recon_ids=("recon-004",)):
    return S.Task("task-001", "gap-01", 1,
                  recon_ids=[{"ref_type": "recon", "ref_id": r} for r in recon_ids],
                  dispatch="check the swap-netting pairing")


def _ok_worker(verdict="MATCHED_WITH_EXPLANATIONS", **extra):
    def worker(recon_id, definition, guidance, budgets):
        return {"verdict": verdict, "match": "22/28", "lhs_sum": 1.0, "rhs_sum": 2.0,
                "produced_by": "suba_tie_ai", "residuals": [{"day": "2026-02-05"}],
                **extra}
    return worker


def test_adapter_takes_an_id_not_a_definition(store):
    """R-43: agent-recon fetches the definition itself, so a re-dispatch reads
    what is current."""
    seen = {}

    def worker(recon_id, definition, guidance, budgets):
        seen["recon_id"] = recon_id
        seen["definition_from_store"] = definition
        return {"verdict": "MATCHED", "produced_by": "suba_tie_ai"}

    A.run_task(store, CASE, _task(), session="session-1", worker=worker)
    assert seen["recon_id"] == "recon-004"
    assert seen["definition_from_store"]["id"] == "recon-004"
    # the task carried References only, never a copy of the definition
    assert _task().recon_ids == [{"ref_type": "recon", "ref_id": "recon-004"}]


def test_submit_record_has_no_prose(store):
    """R-22: References and a verdict, and no narrative field."""
    sub = A.run_task(store, CASE, _task(), session="session-1", worker=_ok_worker())
    rec = store.read("recon_agent_submitTo_orch", case_id=CASE, id="task-001",
                     session="session-1")
    assert rec["produced"] == [{"ref_type": "recon", "ref_id": "recon-004"}]
    # `{passed, checks}` is the STORED shape — `recon_agent_submitto_orch_j_gate`
    # requires it, and `{verdict, errors}` (which the dataclass still uses in-process)
    # was rejected by the domain. Lossless: `verdict` only ever takes two values.
    assert rec["gate"]["passed"] is True
    assert rec["gate"]["checks"] == [{"check": "subA gate", "result": "pass"}]
    # ...and the in-process view is unchanged for callers that read it.
    assert sub.verdict == "returned"
    for banned in ("narrative", "reply", "prose", "explanation", "summary"):
        assert banned not in rec
    assert sub.verdict == "returned"


def test_write_is_the_trigger(store):
    """The orch's subscriber fires on the write, with no separate signal."""
    fired = []
    store.subscribe(lambda artifact, ref: fired.append(artifact),
                    artifact="recon_agent_submitTo_orch")
    A.run_task(store, CASE, _task(), session="session-1", worker=_ok_worker())
    assert fired == ["recon_agent_submitTo_orch"]


def test_results_are_appended_to_the_recon(store):
    before = len(store.read("recon_data_results", case_id=CASE, id="recon-004"))
    A.run_task(store, CASE, _task(), session="session-1", worker=_ok_worker())
    after = store.read("recon_data_results", case_id=CASE, id="recon-004")
    assert len(after) == before + 1
    assert after[-1]["attempt"] == before + 1
    assert after[-1]["by_entity"] == "subA-recon"


def test_budget_exhausted_redispatches_once(store):
    """Exactly one re-dispatch, carrying partial_call_log; a second exhaustion
    fails up."""
    calls = []

    def worker(recon_id, definition, guidance, budgets):
        calls.append(budgets)
        return {"verdict": "BUDGET_EXHAUSTED", "partial_call_log": ["a", "b"],
                "produced_by": "suba_tie_ai"}

    sub = A.run_task(store, CASE, _task(), session="session-1", worker=worker)
    assert len(calls) == 2, "exactly one re-dispatch"
    assert calls[1]["tool_calls"] > calls[0]["tool_calls"], "the retry needs a bigger budget"
    assert calls[1]["partial_call_log"] == ["a", "b"]
    assert sub.verdict == "failed"
    assert "budget exhausted twice" in sub.gate_errors[0]


def test_budget_exhausted_then_success_is_not_a_failure(store):
    seq = ["BUDGET_EXHAUSTED", "MATCHED"]

    def worker(recon_id, definition, guidance, budgets):
        return {"verdict": seq.pop(0), "produced_by": "suba_tie_ai"}

    sub = A.run_task(store, CASE, _task(), session="session-1", worker=worker)
    assert sub.verdict == "returned"
    assert sub.gate_errors == []


def test_invalid_outcome_fails_up_immediately(store):
    """No local retry, and gate_errors reaches the task so the orch knows WHY
    before it re-plans."""
    calls = []

    def worker(recon_id, definition, guidance, budgets):
        calls.append(1)
        return {"verdict": "INVALID_OUTCOME",
                "gate_errors": ["re-execution lhs_sum mismatch"],
                "produced_by": "suba_tie_ai"}

    sub = A.run_task(store, CASE, _task(), session="session-1", worker=worker)
    assert len(calls) == 1, "INVALID_OUTCOME must not be retried locally"
    assert sub.verdict == "failed"
    assert "re-execution lhs_sum mismatch" in sub.gate_errors[0]


def test_gate_asks_for_a_valid_outcome_not_matching_numbers(store):
    """GENUINE_VARIANCE is a perfectly good completion — 'do the numbers match'
    is one level down."""
    sub = A.run_task(store, CASE, _task(), session="session-1",
                     worker=_ok_worker("GENUINE_VARIANCE"))
    assert sub.verdict == "returned"
    assert sub.gate_errors == []


def test_warn_fires_before_the_cap_bites(store):
    seen = {}

    def worker(recon_id, definition, guidance, budgets):
        seen.update(budgets)
        return {"verdict": "MATCHED", "produced_by": "suba_tie_ai"}

    A.run_task(store, CASE, _task(), session="session-1", worker=worker)
    assert seen["warn_at"] < seen["tool_calls"], "the wrap-up notice must precede the cap"


def test_reexecute_fn_is_required():
    """R-56: the None default is deleted, so forgetting is a TypeError rather
    than a silently skipped gate."""
    import harness
    sig = inspect.signature(harness.run_subA)
    assert sig.parameters["reexecute_fn"].default is inspect._empty

    with pytest.raises(TypeError):
        harness.run_subA(None, worker_fn=None, cellstore=None, active_hypotheses=[])


def test_not_applicable_is_expressible():
    """Deciding not to check must stay expressible; only FORGETTING becomes an
    error."""
    import harness
    assert harness.NOT_APPLICABLE is not None
    assert isinstance(harness.NOT_APPLICABLE, harness._NotApplicable)


def test_recon_runtime_passes_a_real_check():
    """The stale `reexecute_fn=None` path is gone from every CALL SITE.

    Scanned as code, not text — the comment recording why the default was
    removed necessarily quotes the thing it removed.

    Reads `recon_adapter.py`, not `recon_runtime.py`. This guard used to scan
    recon_runtime, where the wiring lived in `_ToolContext._reexecute_fn` — but
    that whole tool loop was only ever reached through the archived
    `session_loop.drain_session`, so the guard was policing dead code while the
    live worker's wiring (`_reexecute_for`, dispatched from `orch/run.py`) went
    unchecked. Both files are scanned for the stale default; only the live one is
    required to carry the wiring.
    """
    import io
    import tokenize

    def code_of(path):
        with path.open("rb") as f:
            toks = [t.string for t in tokenize.tokenize(io.BytesIO(f.read()).readline)
                    if t.type not in (tokenize.COMMENT, tokenize.STRING)]
        return " ".join(toks).replace(" ", "")

    agents = ROOT / "backend" / "harness" / "agents"
    adapter = code_of(agents / "recon_adapter.py")
    assert "reexecute_fn=None" not in adapter
    assert "reexecute_fn=None" not in code_of(agents / "recon_runtime.py")
    assert "_reexecute_for" in adapter


def test_one_fuse_not_two():
    """tie-007 died at 19 tool calls on turn 6 of 14 — the turn cap never
    bound, so it was measuring nothing while looking like a safeguard."""
    import suba_tie_ai
    assert suba_tie_ai._MAX_TOOL_CALLS == 30
    assert suba_tie_ai._MAX_TURNS > suba_tie_ai._MAX_TOOL_CALLS, (
        "the turn cap must not be the binding constraint"
    )


def test_promotion_filters(store):
    """R-46: case knowledge promotes, run narrative is discarded."""
    def worker(recon_id, definition, guidance, budgets):
        return {"verdict": "MATCHED", "produced_by": "suba_tie_ai",
                "recon_working_notes": [
                    {"scope": "case", "note_type": "hypothesis",
                     "content": "swap-netting explains Feb 6/7/16"},
                    {"scope": "run", "content": "dispatched tie-004, took 3 calls"},
                ]}

    before = set(store.list_ids("case_state_working_notes", case_id=CASE))
    A.run_task(store, CASE, _task(), session="session-1", worker=worker)
    after = set(store.list_ids("case_state_working_notes", case_id=CASE))
    new = after - before
    assert len(new) == 1, "exactly the case-knowledge note promotes"
    entries = store.read("case_state_working_notes", case_id=CASE, id=new.pop())
    assert "swap-netting" in str(entries[0]["note_content"])
    assert "took 3 calls" not in str(entries)


def test_ensure_file_profiled_returns_status_only(store):
    """A status, never cell data — that is what keeps it inside the
    quarantine."""
    out = A.ensure_file_profiled(store, CASE, "file-001", budget=A.ProfileBudget())
    assert out == {"file_id": "file-001", "status": "already_fresh", "fresh": True}
    assert "value" not in out and "cells" not in out and "rows" not in out


def test_ensure_file_profiled_is_idempotent(store):
    b = A.ProfileBudget()
    a1 = A.ensure_file_profiled(store, CASE, "file-001", budget=b)
    a2 = A.ensure_file_profiled(store, CASE, "file-001", budget=b)
    assert a1 == a2
    assert b.used == 0, "a fresh file must not spend the profiling budget"


def test_staleness_is_a_hash_comparison_not_a_model_decision(store):
    """Code decides and the model only asks."""
    prof = store.read("file_profiles", case_id=CASE, id="file-001")
    store.write("file_profiles", {**prof, "content_hash": "0" * 64},
                case_id=CASE, by_entity="profiler", id="file-001")
    out = A.ensure_file_profiled(store, CASE, "file-001", budget=A.ProfileBudget())
    assert out["fresh"] is False
    assert out["status"] == "stale_no_profiler"


def test_profile_budget_is_separate_and_exhaustion_does_not_abort(store):
    """p1 is one LLM call per sheet, so sharing the pool would make the recon
    budget depend on whether a file happened to be stale."""
    prof = store.read("file_profiles", case_id=CASE, id="file-001")
    store.write("file_profiles", {**prof, "content_hash": "0" * 64},
                case_id=CASE, by_entity="profiler", id="file-001")

    budget = A.ProfileBudget(limit=1)
    calls = []

    def profiler(file_id, path):
        calls.append(file_id)
        return {"sheets": {}}

    first = A.ensure_file_profiled(store, CASE, "file-001", budget=budget,
                                   profiler=profiler)
    assert first["status"] == "reprofiled"

    store.write("file_profiles", {**prof, "content_hash": "0" * 64},
                case_id=CASE, by_entity="profiler", id="file-001")
    second = A.ensure_file_profiled(store, CASE, "file-001", budget=budget,
                                    profiler=profiler)
    assert second["status"] == "profiling_budget_spent"
    assert second["fresh"] is False
    assert len(calls) == 1
    assert A._MAX_PROFILE_RUNS == 2


def test_no_cellstore_import():
    """The raw-file ban is enforced by construction; this is what keeps it that
    way."""
    for mod in ("recon_adapter.py", "agent_recon.py"):
        src = (ROOT / "backend" / "harness" / "agents" / mod).read_text()
        assert "import cellstore" not in src
        assert "from cellstore" not in src
        assert "CellStore(" not in src


def test_adapter_returns_no_cell_data(store):
    """The adapter must not become the place raw access leaks up."""
    sub = A.run_task(store, CASE, _task(), session="session-1",
                     worker=_ok_worker(cell_refs=[{"cell": "AL9", "value": 123.45}]))
    blob = str(sub.as_dict())
    assert "123.45" not in blob, "a cell value crossed the boundary in the submission"
    assert set(sub.as_dict()) == {"task_id", "produced", "gate", "profiled"}


def test_multiple_recons_in_one_task(store):
    """One task can cover a family."""
    sub = A.run_task(store, CASE, _task(("recon-004", "recon-005")),
                     session="session-1", worker=_ok_worker())
    assert sub.produced == [{"ref_type": "recon", "ref_id": "recon-004"},
                            {"ref_type": "recon", "ref_id": "recon-005"}]


# --- turn-0 hypothesis prework ---------------------------------------------
#
# `run_subA`'s transcript has always labelled turn 0 "deterministic hypothesis
# prework", and every caller passed `active_hypotheses=[]` into it. These pin
# the wiring that closes that gap: a paired tie forms its family's hypothesis
# from arithmetic before the model is asked anything, and the model is handed
# it. Without this, card-credit and card-debit each reported three days as
# unexplained genuine variances that their own residuals jointly explain.


def test_swap_netting_is_discovered_from_paired_diffs():
    """The pattern is equal-and-opposite residuals on the same day. Two are
    needed — one coincidence is not a hypothesis."""
    import suba_tie

    credit = {"2026-02-05": -521.0, "2026-02-06": -118.8,
              "2026-02-07": -72.6, "2026-02-16": -24.0}
    debit = {"2026-02-05": -253.0, "2026-02-06": 118.8,
             "2026-02-07": 72.6, "2026-02-16": 24.0}

    hyp = suba_tie.discover_swap_netting_hypothesis(
        tie_id="tie-004", own_diffs_by_day=credit, sibling_diffs_by_day=debit)

    assert hyp["id"] == "hyp-card-swap-netting"
    assert hyp["days"] == ["2026-02-06", "2026-02-07", "2026-02-16"]
    # 02-05 diverges on both sides but does NOT net — a real variance stays one.
    assert "2026-02-05" not in hyp["days"]


def test_prework_hypothesis_reaches_the_worker_and_promotes(store, monkeypatch):
    """The two things the empty literals cost: the model never saw the
    hypothesis, and nothing kept it once the dispatch ended.

    Only the arithmetic is faked — `_diffs_by_day` and the real
    `discover_swap_netting_hypothesis` both run, so this covers the whole
    prework chain rather than asserting a stub was returned.
    """
    import recon_runtime
    import verifier

    # The real chua-a residuals: three days net to zero across the pair,
    # 02-05 diverges on both sides without netting.
    diffs = {
        "card-credit": {"2026-02-05": -521.0, "2026-02-06": -118.8,
                        "2026-02-07": -72.6, "2026-02-16": -24.0},
        "card-debit": {"2026-02-05": -253.0, "2026-02-06": 118.8,
                       "2026-02-07": 72.6, "2026-02-16": 24.0},
    }

    def fake_verify_tie(tie, lhs, rhs, *, tie_id=""):
        instances = [type("I", (), {"day": d, "diff": v, "status": "mismatch"})()
                     for d, v in diffs[tie.relationship_type].items()]
        return type("R", (), {"instances": instances})()

    seen = {}

    def fake_run_subA(packet, *, worker_fn, cellstore, active_hypotheses, reexecute_fn):
        seen["packet"] = packet.context.get("hypotheses")
        seen["harness"] = active_hypotheses

        class _R:
            outcome = type("O", (), {"as_dict": lambda self: {
                "verdict": "MATCHED_WITH_EXPLANATIONS", "match": "25/28",
                "lhs_sum": 1.0, "rhs_sum": 2.0, "produced_by": "suba_tie_ai",
                "explained": [{"day": d, "diff": 0.0,
                               "explained_by": "hyp-card-swap-netting"}
                              for d in ("2026-02-06", "2026-02-07", "2026-02-16")]}})()
            transcript = []
            exit_name, exit_code = "submit_outcome", 1
        return _R()

    monkeypatch.setattr(recon_runtime, "_cellstore", lambda *a, **k: object())
    monkeypatch.setattr(verifier, "resolve_side", lambda *a, **k: None)
    monkeypatch.setattr(verifier, "verify_tie", fake_verify_tie)
    monkeypatch.setattr("harness.run_subA", fake_run_subA)

    worker = A.live_worker(store, CASE)
    out = worker("recon-004", {"_legacy_id": "tie-004"}, "", {})

    # 1 — the model is handed it, in the packet AND in the harness call.
    assert seen["harness"], "run_subA was still called with []"
    assert seen["packet"] == seen["harness"], "packet and harness disagree"
    hyp = seen["harness"][0]
    assert hyp["id"] == "hyp-card-swap-netting"
    assert hyp["days"] == ["2026-02-06", "2026-02-07", "2026-02-16"]
    assert "2026-02-05" not in hyp["days"], "a non-netting variance was absorbed"

    # 2 — it survives the dispatch as case knowledge, not run narrative.
    notes = out["recon_working_notes"]
    assert [n["scope"] for n in notes] == ["case"]
    assert notes[0]["note_type"] == "hypothesis"
    assert "2026-02-06" in notes[0]["content"]

    before = set(store.list_ids("case_state_working_notes", case_id=CASE))
    A.promote_notes(store, CASE, notes, session="session-1")
    new = set(store.list_ids("case_state_working_notes", case_id=CASE)) - before
    assert len(new) == 1
    entries = store.read("case_state_working_notes", case_id=CASE, id=new.pop())
    assert "hyp-card-swap-netting" in str(entries[0]["note_content"])


def test_unpaired_tie_does_no_prework(store, monkeypatch):
    """Prework is per-family. A tie with no `pair` must not pay for cell reads
    it cannot use — and must not invent a hypothesis out of one side."""
    import recon_runtime

    called = []
    monkeypatch.setattr(recon_runtime, "_cellstore", lambda *a, **k: object())
    monkeypatch.setattr("suba_tie.discover_swap_netting_hypothesis",
                        lambda **kw: called.append(kw) or None)

    def fake_run_subA(packet, *, worker_fn, cellstore, active_hypotheses, reexecute_fn):
        assert active_hypotheses == []

        class _R:
            outcome = type("O", (), {"as_dict": lambda self: {
                "verdict": "MATCHED", "match": "28/28", "lhs_sum": 1.0,
                "rhs_sum": 1.0, "produced_by": "suba_tie_ai"}})()
            transcript = []
            exit_name, exit_code = "submit_outcome", 1
        return _R()

    monkeypatch.setattr("harness.run_subA", fake_run_subA)

    worker = A.live_worker(store, CASE)
    out = worker("recon-001", {"_legacy_id": "tie-001"}, "", {})

    assert called == [], "an unpaired tie reached the discovery function"
    assert "recon_working_notes" not in out
