"""⑧ agent-recon adapter — the tests `notes/agent-task.md` ⑧ specifies.

Run: `python3 -m pytest backend/harness/agents/tests/test_recon_adapter.py -q`
"""

from __future__ import annotations

import inspect
import json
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
    # ONE CHECK PER REQUESTED RECON, naming the verdict and the subA gate's own
    # exit — the agent-recon-gate composes the gate below it rather than
    # restating a single pass/fail (`R-56`: the gate result lives on the record
    # of the thing it judged, and one read says why).
    assert rec["gate"]["checks"] == [
        {"check": "recon-004 returned a valid Outcome", "result": "pass",
         "note": "MATCHED_WITH_EXPLANATIONS · subA gate: not_gated"}]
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
        # NOT `== []` any more: a dispatch now carries the hypotheses already
        # promoted to case knowledge, whatever tie formed them. What "no
        # prework" means is that nothing here was computed from THIS tie's
        # cells — every hypothesis present was read back out of a working note.
        assert all(h.get("promoted_from") for h in active_hypotheses), active_hypotheses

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


# ------------------------------------------------- internal_consistency (tie-007)


def _internal_consistency_worker(monkeypatch, outcome_dict, seen):
    """Drive `live_worker` for tie-007 with everything below `run_subA` faked.

    The CellStore and the model call are the only things stubbed — the packet
    is assembled by the real `assemble_internal_consistency_packet`, so
    `DispatchPacket.__post_init__`'s tie/targets invariant is genuinely
    exercised rather than asserted around.
    """
    import recon_adapter
    import recon_runtime

    monkeypatch.setattr(recon_runtime, "_cellstore", lambda store, case_id: object())

    def fake_run_subA(packet, *, worker_fn, cellstore, active_hypotheses, reexecute_fn):
        seen["packet"] = packet
        seen["reexecute_fn"] = reexecute_fn

        class _R:
            outcome = type("O", (), {"as_dict": lambda self: dict(outcome_dict)})()
            transcript = [{"turn": 1, "proposed_outcome": dict(outcome_dict)},
                          {"turn": 2, "exit": "gate_accepted"}]
            exit_code = 1
            exit_name = "accepted"

        return _R()

    monkeypatch.setattr("harness.run_subA", fake_run_subA)
    return recon_adapter


def test_internal_consistency_dispatches_a_targets_packet(store, monkeypatch):
    """tie-007 used to return INVALID_OUTCOME purely because it has no `Tie`.
    It has `targets`, and `suba_tie_ai` has supported that objective all
    along — the only thing missing was a caller."""
    seen = {}
    outcome = {"verdict": "STRUCTURAL_MISPARSE_RESOLVED", "match": "2/2",
               "narrative": "E13/E22 point at D5 where the adjacent block was meant.",
               "produced_by": "suba_tie_ai"}
    _internal_consistency_worker(monkeypatch, outcome, seen)

    worker = A.live_worker(store, CASE)
    out = worker("recon-007", {"_legacy_id": "tie-007"}, "decode the hardcoded cells", {})

    assert out["verdict"] == "STRUCTURAL_MISPARSE_RESOLVED"
    packet = seen["packet"]
    assert packet.objective == "internal_consistency"
    assert packet.tie is None
    assert [(t.cell, t.expected_source) for t in packet.targets] == [
        ("E22", "D5-D21"), ("E13", "D5-D12")]
    assert "decode the hardcoded cells" in packet.guidance


def test_internal_consistency_reports_reexecution_as_not_applicable(store, monkeypatch):
    """`NOT_APPLICABLE` is passed because there is no two-sided day grid to
    re-derive. The gate record has to SAY that — reporting a check that never
    ran as "pass" is the exact failure R-56 was raised to kill."""
    from harness import NOT_APPLICABLE

    seen = {}
    outcome = {"verdict": "STRUCTURAL_MISPARSE_RESOLVED", "match": "2/2",
               "narrative": "resolved", "produced_by": "suba_tie_ai"}
    _internal_consistency_worker(monkeypatch, outcome, seen)

    worker = A.live_worker(store, CASE)
    out = worker("recon-007", {"_legacy_id": "tie-007"}, "", {})

    assert seen["reexecute_fn"] is NOT_APPLICABLE
    reexec = [c for c in out["gate"]["checks"] if c["check"] == "reexecution"]
    assert len(reexec) == 1
    assert reexec[0]["result"] == "not_applicable"


def test_recon_with_no_spec_fails_up(store):
    """A recon can exist without being executable — proposed, but nothing has
    said how to run it. Every kind that HAS a spec has a dispatch path, so what
    the guard still has to catch is a row carrying no spec at all."""
    worker = A.live_worker(store, CASE)
    out = worker("recon-099", {"_legacy_id": "tie-099"}, "", {})
    assert out["verdict"] == "INVALID_OUTCOME"
    assert "no executable spec" in out["gate_errors"][0]


# ---------------------------------------------------------------- lag (tie-006)


class _FakeCellStore:
    """Enough CellStore for the lag rule: `read_column` over a dict of
    `{(file, sheet, col): [values]}`, with dates on the LHS date column."""

    def __init__(self, columns: dict, dates: list[str]):
        self._columns = columns
        self._dates = dates

    def read_column(self, file_name, sheet_name, column, row_start, row_end):
        key = (file_name, sheet_name, column)
        if key == ("SS", "Sheet1", "B"):
            values = self._dates
        else:
            values = self._columns.get(key, [])
        out = []
        for row in range(row_start, row_end + 1):
            i = row - row_start
            out.append({"value": values[i] if i < len(values) else None,
                        "addr": f"{column}{row}"})
        return out


def _lag_store(monkeypatch, *, lhs, comp_f, comp_c, comp_o, days):
    import recon_runtime
    from pipeline.recon_specs import load_specs
    spec = load_specs(CASE)["tie-006"]["lag"]
    lhs_start = spec["lhs"]["row_start"]
    rhs_start = spec["rhs"]["row_start"]
    assert spec["lhs"]["column"] == "AH" and spec["lhs"]["date_column"] == "B"
    cs = _FakeCellStore({
        ("SS", "Sheet1", "AH"): lhs,
        ("CCR", "SINOPAY MERCHANT STATEMENT", "F"): comp_f,
        ("CCR", "SINOPAY MERCHANT STATEMENT", "C"): comp_c,
        ("CCR", "SINOPAY MERCHANT STATEMENT", "O"): comp_o,
    }, days)
    monkeypatch.setattr(recon_runtime, "_cellstore", lambda store, case_id: cs)
    return lhs_start, rhs_start


def _pad(head, n=28):
    return list(head) + [0] * (n - len(head))


def test_lag_dispatch_returns_a_gated_outcome(store, monkeypatch):
    """tie-006 used to return INVALID_OUTCOME. `diagnose_lag_tie` was intact
    the whole time — only a caller was missing."""
    days = [f"2026-02-{d:02d}" for d in range(1, 29)]
    # day 1: naive match. day 2: closed only by C at +1 -> explained.
    # day 3: nothing closes it -> residual.
    _lag_store(monkeypatch,
               lhs=_pad([100.0, 50.0, 70.0]),
               comp_f=_pad([100.0, 0.0, 0.0]),
               comp_c=_pad([0.0, 0.0, 50.0]),
               comp_o=_pad([0.0, 0.0, 0.0]),
               days=days)

    worker = A.live_worker(store, CASE)
    out = worker("recon-006", {"_legacy_id": "tie-006"}, "check the wallet lag", {})

    assert out["verdict"] == "MATCHED_WITH_EXPLANATIONS"
    assert [r["day"] for r in out["residuals"]] == ["2026-02-03"]
    assert [e["day"] for e in out["explained"]] == ["2026-02-02"]
    assert all(e["explained_by"] == "hyp-alipay-lag" for e in out["explained"])
    # It went through the gate rather than being hand-assembled.
    assert out["gate"]["exit"] == "accepted"
    assert [c["result"] for c in out["gate"]["checks"] if c["check"] == "schema"] == ["pass"]


def test_lag_reexecution_is_reported_as_not_applicable(store, monkeypatch):
    """No executable `Tie`, so no two-sided day grid to re-derive. Saying
    "pass" here would claim a verification that never ran."""
    _lag_store(monkeypatch, lhs=_pad([100.0]), comp_f=_pad([100.0]),
               comp_c=_pad([]), comp_o=_pad([]),
               days=[f"2026-02-{d:02d}" for d in range(1, 29)])
    worker = A.live_worker(store, CASE)
    out = worker("recon-006", {"_legacy_id": "tie-006"}, "", {})
    reexec = [c for c in out["gate"]["checks"] if c["check"] == "reexecution"]
    assert [c["result"] for c in reexec] == ["not_applicable"]


def test_lag_promotes_its_hypothesis_only_when_it_fires(store, monkeypatch):
    """The lag rule IS hyp-alipay-lag. A run where nothing needed explaining
    has discovered nothing about the books, so it promotes nothing."""
    days = [f"2026-02-{d:02d}" for d in range(1, 29)]

    # Everything ties naively — no lag needed.
    _lag_store(monkeypatch, lhs=_pad([100.0]), comp_f=_pad([100.0]),
               comp_c=_pad([]), comp_o=_pad([]), days=days)
    quiet = A.live_worker(store, CASE)("recon-006", {"_legacy_id": "tie-006"}, "", {})
    assert quiet["verdict"] == "MATCHED"
    assert not quiet.get("recon_working_notes")

    # Now a day only the lag closes.
    _lag_store(monkeypatch, lhs=_pad([100.0, 50.0]), comp_f=_pad([100.0, 0.0]),
               comp_c=_pad([0.0, 0.0, 50.0]), comp_o=_pad([]), days=days)
    fired = A.live_worker(store, CASE)("recon-006", {"_legacy_id": "tie-006"}, "", {})
    notes = fired["recon_working_notes"]
    assert len(notes) == 1
    assert notes[0]["note_type"] == "hypothesis"
    assert "hyp-alipay-lag" in notes[0]["content"]
    assert notes[0]["pointed_id"] == ["recon-006"]


def test_parked_question_survives_the_dispatch(store, monkeypatch):
    """`recon_data_results` has no column for a PARKED outcome's `question`,
    so without promotion the orch can see THAT a dispatch parked but never
    what it asked — which makes the ask-a-human path unreachable from above.
    """
    parked = {"verdict": "PARKED", "produced_by": "suba_tie_ai",
              "question": "Is E22's D5 reference a real check or a copy-paste bug?",
              "state_digest": "4/4 other SUMMARY cells decoded cleanly."}

    A.run_task(store, CASE, _task(recon_ids=("recon-007",)),
               session="session-1",
               worker=lambda *_: dict(parked))

    notes = [store.read("case_state_working_notes", case_id=CASE, id=w)
             for w in store.list_ids("case_state_working_notes", case_id=CASE)]
    flat = [entry for note in notes for entry in note]
    asked = [e for e in flat if "copy-paste bug" in str(e.get("note_content", e))]
    assert asked, f"the parked question was not promoted; got {flat}"


# ---------------------------------------------------------------- cross-tie (xtie-001)


def test_cross_tie_reproduces_the_demo_taxonomy_gap(store):
    """`store` is migrated straight from `p3/session-9` — real recon-004/005/006
    results, real workbook bytes in `case_workbooks`. No faking anywhere in
    this test: `_dispatch_cross_tie` reads the real residuals, nets them, and
    `diagnose_cross_tie` runs a REAL `reverse_lookup` against the real
    CellStore. If this doesn't reproduce the session, the mechanism doesn't
    work — there is nowhere left to hide a mistake.

    `escalation_candidates`' own arithmetic, not asserted separately:
    -521 + -253 + -962 = -1736 (Feb 5); -947 + -275 + -829 = -2051 (Feb 11).
    """
    out = A.live_worker(store, CASE)("recon-x01", {"_legacy_id": "xtie-001"},
                                     "check for cross-family correlation", {})

    assert out["verdict"] == "TAXONOMY_GAP"
    assert {(r["day"], r["diff"]) for r in out["residuals"]} == {
        ("2026-02-05", -1736.0), ("2026-02-11", -2051.0)}
    assert "2026-02-05" in out["scoped_question"] and "2026-02-11" in out["scoped_question"]
    # TAXONOMY_GAP requires scoped_question (VERDICT_REQUIRED_FIELDS) — it went
    # through the real gate, not a hand-built dict.
    assert out["gate"]["checks"][0] == {
        "check": "schema",
        "description": "verdict-conditional required fields present (contracts/outcome.py VERDICT_REQUIRED_FIELDS)",
        "verdict_checked": "TAXONOMY_GAP", "required_fields": ["scoped_question"], "result": "pass"}


def test_cross_tie_promotes_its_scoped_question(store):
    """TAXONOMY_GAP's `scoped_question` is exactly the kind of thing PARKED's
    `question` is — it needs to reach the accountant — but it is a valid,
    non-blocking verdict, not an exit path `run_task`'s PARKED-only
    promotion recognises. It has to be promoted at the source instead."""
    out = A.live_worker(store, CASE)("recon-x01", {"_legacy_id": "xtie-001"}, "", {})
    notes = out["recon_working_notes"]
    assert len(notes) == 1
    assert notes[0]["note_type"] == "user_question"
    assert notes[0]["content"] == out["scoped_question"]
    assert notes[0]["pointed_id"] == ["recon-x01"]


def _reseed_members(store, *, r004, r005, r006):
    """Overwrite the three members' LATEST result with a fabricated one, for
    the two scenarios `session-9`'s real data cannot exercise: nothing
    correlates, and a member has not run yet.
    """
    for recon_id, residuals in (("recon-004", r004), ("recon-005", r005), ("recon-006", r006)):
        if residuals is None:
            continue
        attempt = len(store.read("recon_data_results", case_id=CASE, id=recon_id)) + 1
        store.append("recon_data_results", {"attempt": attempt, "verdict": "MATCHED",
                                             "residuals": residuals},
                     case_id=CASE, by_entity="subA-recon", id=recon_id)


def test_cross_tie_matched_when_nothing_correlates(store):
    """A day in only one or two families is not an escalation — that's the
    swap-netting hypothesis's job (`escalation_candidates`' own
    `min_families=3` docstring). MATCHED still needs match/lhs_sum/rhs_sum
    (VERDICT_REQUIRED_FIELDS) same as any other clean tie; 0.0 is a real
    "no net residual" value here, not a placeholder standing in for a
    missing one."""
    _reseed_members(store, r004=[{"day": "2026-02-20", "diff": -5.0}], r005=[], r006=[])
    out = A.live_worker(store, CASE)("recon-x01", {"_legacy_id": "xtie-001"}, "", {})
    assert out["verdict"] == "MATCHED"
    assert out["lhs_sum"] == out["rhs_sum"] == 0.0
    assert not out.get("recon_working_notes")


def test_cross_tie_fails_up_when_a_member_has_not_run(store, tmp_path):
    """Dispatching xtie-001 before its members have any result is not
    'nothing correlates' — that would misreport a books-are-clean verdict
    the run never actually checked. It's 'not ready yet', same as
    `run_p3_for_case`'s own waiting_on_files state, and it has to fail up
    loudly enough that the orch retries after running the members instead of
    concluding anything."""
    import shutil
    from store.json_store import JsonStore
    fresh = JsonStore(tmp_path / "fresh")
    shutil.copytree(store.root / "cases", fresh.root / "cases")
    # Drop recon-006's results entirely — its definition still exists (from
    # the migration), it has simply never been dispatched.
    results_path = (fresh.root / "cases" / CASE / "b2-derived" / "recon_data" / "recon-006"
                    / "results.jsonl")
    assert results_path.exists(), f"fixture layout moved — {results_path} not found"
    results_path.unlink()

    out = A.live_worker(fresh, CASE)("recon-x01", {"_legacy_id": "xtie-001"}, "", {})
    assert out["verdict"] == "INVALID_OUTCOME"
    assert "recon-006" in out["gate_errors"][0]
    assert "waiting on results" in out["gate_errors"][0]


def test_cross_tie_with_no_spec_fails_up(store):
    """An unrecognised cross-recon id must not silently fall through to the
    tie-execution branch, which has nothing to run for it either."""
    out = A.live_worker(store, CASE)("recon-x99", {"_legacy_id": "xtie-099"}, "", {})
    assert out["verdict"] == "INVALID_OUTCOME"
    assert "no executable spec" in out["gate_errors"][0]


# ------------------------------------------------- DispatchPacket contract itself


def test_cross_tie_resolve_packet_takes_neither_tie_nor_targets():
    """The widened invariant this branch relies on. `cross_tie_resolve` is the
    one objective with no single lhs/rhs pair — `assemble_cross_tie_packet`
    puts member recon_ids in `context` instead, which the packet contract
    must accept."""
    from contracts.dispatch import DispatchPacket

    packet = DispatchPacket(tie_id="xtie-001", attempt=1, objective="cross_tie_resolve",
                            sheets=[], context={"recon_ids": ["recon-004"]})
    assert packet.tie is None and packet.targets is None


def test_cross_tie_resolve_still_rejects_a_tie_or_targets():
    """Widening the invariant for the no-tie/no-targets case must not also
    open it to accepting them — cross_tie_resolve compares OTHER RECONS'
    outcomes, never cells, so a `tie` here would be silently unexecuted."""
    from contracts.dispatch import Anchor, DispatchPacket, Selector, SideSpec, TargetSpec, Tie

    tie = Tie(relationship_type="x", lhs=SideSpec(Anchor("h", "S"), Selector(["A"])),
             rhs=SideSpec(Anchor("h", "S"), Selector(["B"])))
    with pytest.raises(ValueError, match="neither `tie` nor `targets`"):
        DispatchPacket(tie_id="xtie-001", attempt=1, objective="cross_tie_resolve",
                       sheets=[], tie=tie)
    with pytest.raises(ValueError, match="neither `tie` nor `targets`"):
        DispatchPacket(tie_id="xtie-001", attempt=1, objective="cross_tie_resolve",
                       sheets=[], targets=[TargetSpec(cell="A1", expected_source="B1")])


def test_verify_and_diagnose_still_requires_exactly_one_of_tie_or_targets():
    """The two pre-existing shapes are unchanged by widening the invariant
    for the third one."""
    from contracts.dispatch import DispatchPacket

    with pytest.raises(ValueError, match="exactly one of tie/targets"):
        DispatchPacket(tie_id="tie-001", attempt=1, objective="verify_and_diagnose", sheets=[])


# ---------------------------------------------------------------- per_tender (tie-002)


def _per_tender_definition():
    """recon-002 as `run_task` would hand it over.

    The spec is passed in rather than read back off a row because tie-002 is
    NOT in the migrated fixture: the legacy `session-9` these tests project
    from never ran it. It used to dispatch anyway, because the tie catalogue
    was global and every case had all seven whether or not the case's own data
    said so — which is precisely the coupling that was removed.
    """
    from pipeline.recon_specs import load_specs
    return {"_legacy_id": "tie-002", "spec": load_specs(CASE)["tie-002"]}


def test_per_tender_dispatches_against_the_real_workbooks(store):
    """`store` is migrated from the real `p3/session-9` fixture — genuinely
    computed, not asserted: the historical caller always wrote `verdict:
    "MATCHED"` regardless of what its own loop found, because nothing there
    ever checked. `224 = 8 tenders x 28 days`."""
    out = A.live_worker(store, CASE)("recon-002", _per_tender_definition(),
                                     "check the tender cross-check", {})
    assert out["verdict"] == "MATCHED"
    assert out["match"] == "224/224"
    assert out["lhs_sum"] == out["rhs_sum"]
    assert not out.get("residuals")
    assert out["gate"]["checks"][0]["result"] == "pass"


def test_per_tender_reexecution_is_reported_as_not_applicable(store):
    """No model claim to re-verify here — the numbers were computed once,
    directly. Saying "pass" would claim a check that never ran."""
    out = A.live_worker(store, CASE)("recon-002", _per_tender_definition(), "", {})
    reexec = [c for c in out["gate"]["checks"] if c["check"] == "reexecution"]
    assert [c["result"] for c in reexec] == ["not_applicable"]


class _PerTenderMismatchCS:
    """AMEX mismatches on day 1 (2026-02-01); every other tender/day agrees.
    Enough CellStore for `_dispatch_per_tender`: `read_column` keyed on
    (file, column), dates on each side's own date column.
    """

    def read_column(self, file_name, sheet_name, column, row_start, row_end):
        import datetime as _dt
        out = []
        for row in range(row_start, row_end + 1):
            addr = f"{column}{row}"
            if column == "B":  # date column, both files
                offset = row - row_start
                out.append({"value": _dt.date(2026, 2, min(offset + 1, 28)), "addr": addr})
            elif file_name == "SS" and column == "R" and row == row_start:
                out.append({"value": 999.0, "addr": addr})  # AMEX, day 1 — mismatch
            elif file_name == "SPA" and column == "D" and row == row_start:
                out.append({"value": 100.0, "addr": addr})
            else:
                out.append({"value": 5.0, "addr": addr})  # every other tender/day agrees
        return out


def test_per_tender_reports_genuine_variance_with_the_diverging_tender_named(store, monkeypatch):
    """A real mismatch must not be swallowed into a blanket MATCHED the way
    the historical caller always reported it. `recon_results_j_residuals`
    only allows `{day, diff}` (`additionalProperties: false`) — no room for
    WHICH tender — so that breakdown has to survive in `narrative` instead of
    being silently dropped."""
    import recon_runtime
    monkeypatch.setattr(recon_runtime, "_cellstore", lambda store, case_id: _PerTenderMismatchCS())

    out = A.live_worker(store, CASE)("recon-002", _per_tender_definition(), "", {})
    assert out["verdict"] == "GENUINE_VARIANCE"
    assert out["match"] == "223/224"
    assert out["residuals"] == [{"day": "2026-02-01", "diff": 899.0}]
    assert "AMEX" in out["narrative"]
    # Only the diverging tender is named — everything else genuinely agreed.
    for tender in ("CASH", "MASTER", "MYDEBIT", "ONLINETRANSFER", "TNG", "VISA", "CV50"):
        assert tender not in out["narrative"]


def test_per_tender_gate_rejects_a_verdict_missing_its_required_fields():
    """A hand-built `MATCHED` outcome carrying `residuals` but no
    `match`/`lhs_sum`/`rhs_sum` — the shape a deterministic dispatch that
    skipped the gate could produce — must fail schema, same discipline as
    lag's R-56 check."""
    from contracts.outcome import Outcome, gate_schema_check

    bad = Outcome(proposal_id="tie-002", attempt=1, verdict="MATCHED", residuals=[])
    assert gate_schema_check(bad) == [
        "verdict 'MATCHED' requires 'match'",
        "verdict 'MATCHED' requires 'lhs_sum'",
        "verdict 'MATCHED' requires 'rhs_sum'",
    ]


# --------------------------------------------------- the wake context (⑧/⑨)


def _capture_packet(monkeypatch, seen, *, verdict="MATCHED"):
    """Everything below `run_subA` faked, the packet kept. The packet is
    assembled by the real assembler, so what these tests read is what a
    sub-agent would actually be handed."""
    import recon_runtime

    monkeypatch.setattr(recon_runtime, "_cellstore", lambda *a, **k: object())

    def fake_run_subA(packet, *, worker_fn, cellstore, active_hypotheses, reexecute_fn):
        seen["packet"] = packet
        seen["active_hypotheses"] = active_hypotheses

        class _R:
            outcome = type("O", (), {"as_dict": lambda self: {
                "verdict": verdict, "match": "28/28", "lhs_sum": 1.0, "rhs_sum": 1.0,
                "produced_by": "suba_tie_ai"}})()
            transcript = []
            exit_name, exit_code = "submit_outcome", 1

        return _R()

    monkeypatch.setattr("harness.run_subA", fake_run_subA)
    return seen


def test_dispatch_carries_the_findings_the_wake_step_used_to_assemble(store, monkeypatch):
    """The `wake` step is gone: guidance is whatever the orch model typed into
    `assign_task(dispatch=...)`, with nothing forcing it to have called
    `get_findings_log` first. So the packet assembles the same inputs in code.

    What matters is the SIGNED residuals: recon-005 and recon-006 are both off
    on 2026-02-05, and a worker that can see that is looking at a family-level
    variance rather than at its own tie in isolation.
    """
    seen = _capture_packet(monkeypatch, {})
    A.live_worker(store, CASE)("recon-004", {"_legacy_id": "tie-004"}, "check it", {})

    findings = seen["packet"].context["findings"]
    rows = {r["id"]: r for r in findings["recons"]}
    assert "recon-004" not in rows, "a dispatch does not need its own prior result quoted at it"
    assert "recon-005" in rows and "recon-006" in rows

    feb5 = [r["diff"] for r in rows["recon-005"]["residuals"] if r["day"] == "2026-02-05"]
    assert feb5 == [-253.0], "the sibling's residual arrived without its amount"

    # The other half of the pair sorts to the front — an equal-and-opposite
    # residual only means anything against the sibling that carries it.
    assert findings["related"] == ["recon-005"]
    assert findings["recons"][0]["id"] == "recon-005"


def test_wake_context_carries_case_knowledge(store, monkeypatch):
    """The second half of what `wake` saw: the notes already promoted to case
    knowledge, whichever dispatch formed them."""
    store.append("case_state_working_notes", {
        "id": "wn-900", "note_type": "hypothesis", "session_id": "session-1",
        "pointed_id": [{"ref_type": "recon", "ref_id": "recon-006"}],
        "note_content": [{"hypothesis": "hyp-tng-lag-001 (26/28): TNG settles at T+1.",
                          "findings": [], "residual_gap": 0.0}],
    }, case_id=CASE, by_entity="agent-recon", id="wn-900")

    seen = _capture_packet(monkeypatch, {})
    A.live_worker(store, CASE)("recon-004", {"_legacy_id": "tie-004"}, "", {})

    notes = seen["packet"].context["findings"]["working_notes"]
    assert any(n["id"] == "wn-900" and "T+1" in " ".join(n["content"]) for n in notes)


def test_promoted_hypotheses_come_back_as_active_ones(store, monkeypatch):
    """⑨: `promote_notes` has always written case-level hypotheses and nothing
    ever read them back, so a hypothesis confirmed on one tie was invisible to
    the next. The old `HypothesisStore` had an explicit `apply_to` step; this
    is its equivalent — parsed back out of the note text this module writes."""
    store.append("case_state_working_notes", {
        "id": "wn-901", "note_type": "hypothesis", "session_id": "session-1",
        "pointed_id": [{"ref_type": "recon", "ref_id": "recon-006"}],
        "note_content": [{"hypothesis": "hyp-tng-lag-001 (26/28): TNG settles at T+1.",
                          "findings": [], "residual_gap": 0.0}],
    }, case_id=CASE, by_entity="agent-recon", id="wn-901")

    seen = _capture_packet(monkeypatch, {})
    A.live_worker(store, CASE)("recon-004", {"_legacy_id": "tie-004"}, "", {})

    active = {h["id"]: h for h in seen["active_hypotheses"]}
    assert "hyp-tng-lag-001" in active
    lag = active["hyp-tng-lag-001"]
    assert lag["support"] == "26/28"
    assert lag["statement"] == "TNG settles at T+1."
    assert lag["promoted_from"] == {"ref_type": "working-note", "ref_id": "wn-901"}
    # …and it reaches the model, not just the packet.
    assert active.keys() == {h["id"] for h in seen["packet"].context["hypotheses"]}


def test_reading_a_hypothesis_back_does_not_re_promote_it(store, monkeypatch):
    """A hypothesis read back out of case knowledge is not a new finding. Only
    what THIS dispatch computed promotes, or every re-dispatch would write
    another copy of every note the case already carries."""
    store.append("case_state_working_notes", {
        "id": "wn-902", "note_type": "hypothesis", "session_id": "session-1",
        "pointed_id": [{"ref_type": "recon", "ref_id": "recon-006"}],
        "note_content": [{"hypothesis": "hyp-unrelated-001 (2/2): something else entirely.",
                          "findings": [], "residual_gap": 0.0}],
    }, case_id=CASE, by_entity="agent-recon", id="wn-902")

    seen = _capture_packet(monkeypatch, {})
    out = A.live_worker(store, CASE)("recon-001", {"_legacy_id": "tie-001"}, "", {})

    assert any(h["id"] == "hyp-unrelated-001" for h in seen["active_hypotheses"])
    assert "recon_working_notes" not in out


def test_an_unparseable_note_still_reaches_the_dispatch(store, monkeypatch):
    """A note written by something other than this module's own format is
    still case knowledge. Losing it because a string did not match a regex is
    the worse failure, so it arrives as a statement under the working-note id."""
    store.append("case_state_working_notes", {
        "id": "wn-903", "note_type": "hypothesis", "session_id": "session-1",
        "pointed_id": None,
        "note_content": [{"hypothesis": "the CCR file double-counts refunds",
                          "findings": [], "residual_gap": 0.0}],
    }, case_id=CASE, by_entity="agent-recon", id="wn-903")

    seen = _capture_packet(monkeypatch, {})
    A.live_worker(store, CASE)("recon-004", {"_legacy_id": "tie-004"}, "", {})

    loose = next(h for h in seen["active_hypotheses"] if h["id"] == "wn-903")
    assert loose["statement"] == "the CCR file double-counts refunds"
    assert loose["support"] == ""


# ================================ agent-recon: the five phases (reAct.md §8)


def _decider_from(script):
    """A decider that runs `script(tools) -> None`, standing in for the loop.

    The loop itself is tested in `test_agent_recon.py`; what these tests are
    about is the layer around it — OBSERVE assembling the dispatch, the tool
    implementations, the gate, and SUBMIT.
    """
    import agent_recon

    def _decide(*, case_id, dispatch, tools):
        run = agent_recon.TaskRun()
        script(dispatch, tools, run)
        return run

    return _decide


def test_observe_resolves_the_ids_the_orch_sent(store):
    """Phase 1 — code assembles the dispatch (§9.1), and `R-43` is honoured
    HERE: the task carries ids, and this layer resolves them, so a re-dispatch
    reads whatever the row says now."""
    seen = {}

    def script(dispatch, tools, run):
        seen["dispatch"] = dispatch

    A.run_task(store, CASE, _task(("recon-004", "recon-x01")), session="session-1",
               worker=_ok_worker(), decider=_decider_from(script))

    d = seen["dispatch"]
    assert d["task_id"] == "task-001" and d["gap_id"] == "gap-01"
    assert d["orch_guidance"] == "check the swap-netting pairing"
    assert [r["recon_id"] for r in d["recons"]] == ["recon-004", "recon-x01"]
    assert d["recons"][1]["recon_type"] == "cross-recon"
    # Prior state travels: what has already been measured is what makes
    # "which recon next" a decision rather than a list.
    assert d["recons"][0]["attempts"] >= 1
    assert "latest_verdict" in d["recons"][0] and "residuals" in d["recons"][0]
    # …and no cell, at this layer or above it.
    assert "cells" not in json.dumps(d)


def test_observe_carries_what_the_case_already_knows(store):
    """A decider that cannot see the last session's verdicts will re-run them.

    Folded into OBSERVE rather than left to `query_recons`: it costs none of
    `R-44`'s 15 reads, and it cannot be missed by a model that did not think to
    look — which is exactly how the wake step's absence failed one layer down.
    """
    seen = {}
    A.run_task(store, CASE, _task(("recon-004",)), session="session-1",
               worker=_ok_worker(), decider=_decider_from(lambda d, t, r: seen.update(d=d)))

    directory = {row["recon_id"]: row for row in seen["d"]["case_state"]["directory"]}
    assert set(directory) == set(store.list_ids("recon_data_definition", case_id=CASE))
    assert directory["recon-004"]["in_this_task"] is True
    # …and the recons NOT in this task, which is the half a decider has to see
    # to know what it does not need to repeat.
    assert directory["recon-005"]["in_this_task"] is False
    assert directory["recon-005"]["latest_verdict"]
    assert directory["recon-005"]["plan_phase"], "plan phase is what makes 'done' legible"
    # Signed amounts: whether a sibling's residual NETS against this one is the
    # difference between a family explanation and two genuine variances.
    feb5 = [r["diff"] for r in directory["recon-005"]["residuals"] if r["day"] == "2026-02-05"]
    assert feb5 == [-253.0]


def test_the_plan_is_drafted_before_the_task_thinks(store):
    """agent-recon's plan artifact. `recon_plan` is writable by this layer,
    read by the orch through `get_recon_plan`, and was written by nothing —
    that tool returned an empty table on every case."""
    A.run_task(store, CASE, _task(), session="session-1", worker=_ok_worker(),
               decider=_decider_from(lambda d, t, r: None))

    entries = [store.read("recon_plan", case_id=CASE, id=pid)
               for pid in store.list_ids("recon_plan", case_id=CASE)]
    planned = {e["recon_id"] for e in entries}
    # A SUPERSET, not an equality: this case was projected from a legacy tree
    # that already carries plan rows, one of which (`plan-08`) deliberately has
    # no recon at all — a planned line item with no counterpart yet. Drafting is
    # additive and idempotent; what it guarantees is that no recon is missing.
    assert set(store.list_ids("recon_data_definition", case_id=CASE)) <= planned, \
        "every recon must be visible in the plan the orch reads"
    assert all(e["about"] for e in entries), "`about` is not null, even for recon-x01"

    before = len(entries)
    A.run_task(store, CASE, _task(), session="session-1", worker=_ok_worker(),
               decider=_decider_from(lambda d, t, r: None))
    assert len(store.list_ids("recon_plan", case_id=CASE)) == before, "drafting is not idempotent"


def test_a_new_plan_entry_does_not_land_on_an_id_already_in_use(store):
    """`plan-08` on this case is a planned line item with NO recon behind it,
    which is exactly the shape that breaks a counter derived from how many
    recons are planned: the next write lands on an id that already exists and
    silently replaces a real entry."""
    before = {pid: store.read("recon_plan", case_id=CASE, id=pid)
              for pid in store.list_ids("recon_plan", case_id=CASE)}
    unplanned = [p for p, e in before.items() if not e.get("recon_id")]
    assert unplanned, "fixture no longer has a recon-less plan entry — rewrite this test"

    store.write("recon_data_definition", {
        "id": "recon-009", "recon_type": "primary-recon", "about": "a new recon",
        "side_a": {}, "side_b": {}}, case_id=CASE, by_entity="system", id="recon-009")
    A.draft_plan_entries(store, CASE)

    after = {pid: store.read("recon_plan", case_id=CASE, id=pid)
             for pid in store.list_ids("recon_plan", case_id=CASE)}
    for pid, entry in before.items():
        assert after[pid]["recon_id"] == entry.get("recon_id"), f"{pid} was overwritten"
    assert A._plan_entry_for(store, CASE, "recon-009") is not None


def test_the_gate_moves_the_plan_phase_from_the_verdict(store):
    """§11.1's one write. From a VERDICT, and only by code."""
    def script(dispatch, tools, run):
        tools["subA_recon"](recon_id="recon-004", guidance="g")

    A.run_task(store, CASE, _task(), session="session-1",
               worker=_ok_worker("MATCHED"), decider=_decider_from(script))
    entry = A._plan_entry_for(store, CASE, "recon-004")
    assert entry["phase"] == "tied"

    A.run_task(store, CASE, _task(), session="session-1",
               worker=_ok_worker("GENUINE_VARIANCE"), decider=_decider_from(script))
    assert A._plan_entry_for(store, CASE, "recon-004")["phase"] == "open_exception"


def test_the_model_cannot_set_a_phase_that_reports_an_outcome(store):
    """The same rule that keeps `declare_goal_achieved` out of the orch's
    catalogue: a layer does not grade its own work."""
    refused = {}

    def script(dispatch, tools, run):
        refused["tied"] = tools["amend_plan"](entries=[
            {"recon_id": "recon-004", "phase": "tied"}])
        refused["ok"] = tools["amend_plan"](entries=[
            {"recon_id": "recon-004", "phase": "waived", "rationale": "no counterpart file"}])

    A.run_task(store, CASE, _task(), session="session-1", worker=_ok_worker(),
               decider=_decider_from(script))

    assert refused["tied"]["applied"] == []
    assert "code sets it from the verdict" in refused["tied"]["refused"][0]["why"]
    assert refused["ok"]["applied"] == [{"recon_id": "recon-004", "phase": "waived"}]
    entry = A._plan_entry_for(store, CASE, "recon-004")
    assert entry["phase"] == "waived" and entry["rationale"] == "no counterpart file"


def test_the_two_dispatch_tools_refuse_each_other_s_kind(store):
    """Typed calls, not one tool with a mode flag: a cross-recon nets other
    recons' OUTCOMES and a primary recon resolves cells, and sending one to
    the other is a mistake worth naming."""
    seen = {}

    def script(dispatch, tools, run):
        seen["wrong_way"] = tools["subA_crosstie"](recon_id="recon-004", guidance="g")
        seen["other_way"] = tools["subA_recon"](recon_id="recon-x01", guidance="g")

    A.run_task(store, CASE, _task(), session="session-1", worker=_ok_worker(),
               decider=_decider_from(script))

    assert "use subA_recon" in seen["wrong_way"]["error"]
    assert "use subA_crosstie" in seen["other_way"]["error"]


def test_a_dispatch_returns_typed_fields_and_no_prose(store):
    """`R-22` — thoughts do not cross a layer boundary. The verdict, the sums
    and the residuals are measurements; the worker's narrative is its own
    reasoning about its own run, and it stays there."""
    seen = {}

    def script(dispatch, tools, run):
        seen["result"] = tools["subA_recon"](recon_id="recon-004", guidance="g")

    A.run_task(store, CASE, _task(), session="session-1",
               worker=_ok_worker(narrative="I checked X and then Y"),
               decider=_decider_from(script))

    result = seen["result"]
    assert result["verdict"] == "MATCHED_WITH_EXPLANATIONS"
    assert result["residuals"] == [{"day": "2026-02-05"}]
    assert "narrative" not in result


def test_a_requested_recon_that_was_never_dispatched_fails_the_gate(store):
    """§11.1 — the gate asks whether the work was DONE. A decider that decided
    not to fire something the orch asked for does not get to call the task
    returned; it fails up and the orch re-plans (`R-45`)."""
    def script(dispatch, tools, run):
        tools["subA_recon"](recon_id="recon-004", guidance="g")

    sub = A.run_task(store, CASE, _task(("recon-004", "recon-005")), session="session-1",
                     worker=_ok_worker(), decider=_decider_from(script))

    assert sub.verdict == "failed"
    assert "recon-005" in sub.gate_errors[0] and "never dispatched" in sub.gate_errors[0]
    assert sub.gate["passed"] is False
    assert [c["result"] for c in sub.gate["checks"]] == ["pass", "fail"]


def test_the_gate_records_one_check_per_recon_with_the_suba_gate_s_exit(store):
    """The composition `reAct.md` §13 describes: this gate does not re-do the
    numbers, it records what the gate below it decided, so one read of the
    submission says what happened and why."""
    def script(dispatch, tools, run):
        tools["subA_recon"](recon_id="recon-004", guidance="g")

    sub = A.run_task(store, CASE, _task(), session="session-1",
                     worker=_ok_worker(gate={"exit": "accepted", "checks": []}),
                     decider=_decider_from(script))
    assert sub.gate["checks"][0]["note"].endswith("subA gate: accepted")


def test_guidance_comes_from_agent_recon_not_the_orch(store):
    """§14: *how to read a residual* is this layer's decision. The orch's own
    reasoning reaches it in OBSERVE; what reaches the worker is what
    agent-recon decided to tell it."""
    seen = {}

    def worker(recon_id, definition, guidance, budgets):
        seen["guidance"] = guidance
        return {"verdict": "MATCHED", "produced_by": "suba_tie_ai"}

    def script(dispatch, tools, run):
        tools["subA_recon"](recon_id="recon-004",
                            guidance="tie-005 is off by the opposite amount on Feb 5")

    A.run_task(store, CASE, _task(), session="session-1", worker=worker,
               decider=_decider_from(script))
    assert seen["guidance"] == "tie-005 is off by the opposite amount on Feb 5"


def test_dispatch_as_listed_is_the_decider_when_none_is_given(store):
    """The deterministic decider, named rather than implied: a caller that has
    not chosen gets the behaviour it can predict, not a model call it did not
    ask for. Cross-recons still route to the right tool."""
    fired = []

    def worker(recon_id, definition, guidance, budgets):
        fired.append((recon_id, guidance))
        return {"verdict": "MATCHED", "produced_by": "suba_tie_ai"}

    A.run_task(store, CASE, _task(("recon-004", "recon-x01")), session="session-1",
               worker=worker)
    assert [r for r, _ in fired] == ["recon-004", "recon-x01"]
    assert all(g == "check the swap-netting pairing" for _, g in fired)



# ------------------------------------------------------- the plan-approval gate


def test_a_task_waiting_on_plan_approval_is_blocked_not_failed():
    """Nothing was dispatched, and that is correct — the plan is with the user.
    Reporting it as a failure would send the orch off to re-plan work that is
    simply waiting on a human."""
    gate = A.agent_recon_gate(["recon-004"], {}, awaiting_plan="q-01")
    assert gate["passed"]
    assert gate["errors"] == []
    assert gate["blocked_on"] == {"ref_type": "question", "ref_id": "q-01"}
    assert gate["checks"][0]["result"] == "blocked"


def test_a_task_that_dispatched_is_gated_normally_even_with_a_plan_question():
    """The block is about having dispatched NOTHING. Once outcomes exist the
    ordinary question — did every requested recon return a valid Outcome —
    is the one that matters again."""
    gate = A.agent_recon_gate(["recon-004"], {"recon-004": {"verdict": "MATCHED"}},
                              awaiting_plan="q-01")
    assert gate["passed"]
    assert "blocked_on" not in gate
    assert gate["checks"][0]["result"] == "pass"


def test_propose_recon_plan_writes_a_plan_approval_question(store):
    """The proposal lands as a question the user answers — the same write path
    every other question uses, so approving a plan is a chat turn and not a
    second notion of user input."""
    tools = A._task_tools(store, CASE, _task(), session="session-1",
                          worker=_ok_worker(), profiler=None, budget=A.ProfileBudget(),
                          sub=A.Submission(task_id="task-001"), notes=[], outcomes={})
    out = tools["propose_recon_plan"](
        summary="tie the card family",
        steps=[{"recon_id": "recon-004", "why": "the credit half, first"}])

    assert out["status"] == "awaiting_approval"
    q = store.read("questions", case_id=CASE, id=out["question_id"])
    assert q["kind"] == "plan_approval"
    assert q["status"] == "open" and q["answer"] is None
    assert q["proposal"]["summary"] == "tie the card family"
    assert q["proposal"]["steps"][0]["recon_id"] == "recon-004"


def test_an_answered_proposal_counts_as_approval_and_carries_their_words(store):
    """The user answering at all is the signal — their actual words go back to
    the model rather than being reduced to a truthy check, so "run the debit
    half first" is read as the instruction it is."""
    tools = A._task_tools(store, CASE, _task(), session="session-1",
                          worker=_ok_worker(), profiler=None, budget=A.ProfileBudget(),
                          sub=A.Submission(task_id="task-001"), notes=[], outcomes={})
    first = tools["propose_recon_plan"](summary="s", steps=[{"recon_id": "recon-004",
                                                             "why": "w"}])
    qid = first["question_id"]
    q = store.read("questions", case_id=CASE, id=qid)
    store.write("questions", {**q, "status": "answered",
                              "answer": {"text": "run the debit half first",
                                         "answered_at": "2026-02-01T00:00:00+00:00",
                                         "by_entity": "usr-001"}},
                case_id=CASE, by_entity="human", id=qid)

    again = tools["propose_recon_plan"](summary="s", steps=[{"recon_id": "recon-004",
                                                             "why": "w"}])
    assert again["status"] == "approved"
    assert again["their_answer"] == "run the debit half first"


def _answer(store, qid: str, text: str) -> None:
    q = store.read("questions", case_id=CASE, id=qid)
    store.write("questions", {**q, "status": "answered",
                              "answer": {"text": text,
                                         "answered_at": "2026-02-01T00:00:00+00:00",
                                         "by_entity": "usr-001"}},
                case_id=CASE, by_entity="human", id=qid)


def test_a_revised_plan_after_an_answer_opens_a_new_round(store):
    """The answer goes back to the model, the model decides whether that
    settled it, and a revision is a NEW question — not an edit applied in place
    under the old approval. The plan the gate later checks the dispatch against
    has to be a record the user actually signed."""
    tools = A._task_tools(store, CASE, _task(), session="session-1",
                          worker=_ok_worker(), profiler=None, budget=A.ProfileBudget(),
                          sub=A.Submission(task_id="task-001"), notes=[], outcomes={})
    first = tools["propose_recon_plan"](summary="s", steps=[{"recon_id": "recon-004",
                                                             "why": "w"}])
    _answer(store, first["question_id"], "do recon-005 as well")

    revised = tools["propose_recon_plan"](
        summary="s", steps=[{"recon_id": "recon-004", "why": "w"},
                            {"recon_id": "recon-005", "why": "they asked"}])

    assert revised["status"] == "awaiting_approval"
    assert revised["question_id"] != first["question_id"]
    assert revised["round"] == 2
    q = store.read("questions", case_id=CASE, id=revised["question_id"])
    assert q["status"] == "open" and q["answer"] is None
    assert [s["recon_id"] for s in q["proposal"]["steps"]] == ["recon-004", "recon-005"]


def test_the_second_round_is_what_approves_the_revised_plan(store):
    """The loop closes: answer, revise, ask again, answer, propose the same and
    go. The approval that comes back names the REVISED plan."""
    tools = A._task_tools(store, CASE, _task(), session="session-1",
                          worker=_ok_worker(), profiler=None, budget=A.ProfileBudget(),
                          sub=A.Submission(task_id="task-001"), notes=[], outcomes={})
    first = tools["propose_recon_plan"](summary="s", steps=[{"recon_id": "recon-004",
                                                             "why": "w"}])
    _answer(store, first["question_id"], "do recon-005 as well")
    revised_steps = [{"recon_id": "recon-004", "why": "w"},
                     {"recon_id": "recon-005", "why": "they asked"}]
    second = tools["propose_recon_plan"](summary="s", steps=revised_steps)
    _answer(store, second["question_id"], "yes")

    out = tools["propose_recon_plan"](summary="s", steps=revised_steps)

    assert out["status"] == "approved"
    assert out["question_id"] == second["question_id"]
    assert out["their_answer"] == "yes"
    assert [s["recon_id"] for s in out["approved_plan"]["steps"]] == ["recon-004", "recon-005"]


def test_rewording_the_rationale_is_not_a_revision(store):
    """Plan identity is the ordered recon_id sequence — what the user agreed to
    and what the gate checks. Sending a reworded `why` back for a second
    signature would teach the model to say less rather than to plan better."""
    tools = A._task_tools(store, CASE, _task(), session="session-1",
                          worker=_ok_worker(), profiler=None, budget=A.ProfileBudget(),
                          sub=A.Submission(task_id="task-001"), notes=[], outcomes={})
    first = tools["propose_recon_plan"](summary="tie the card family",
                                        steps=[{"recon_id": "recon-004", "why": "w"}])
    _answer(store, first["question_id"], "go ahead")

    out = tools["propose_recon_plan"](
        summary="establish the card family ties",
        steps=[{"recon_id": "recon-004", "why": "the credit half, first"}])

    assert out["status"] == "approved"
    assert out["question_id"] == first["question_id"]


def test_an_unanswered_proposal_is_not_re_asked(store):
    """A second card asking the same thing of the same person is not a round —
    it is a duplicate. The model stops and waits instead."""
    tools = A._task_tools(store, CASE, _task(), session="session-1",
                          worker=_ok_worker(), profiler=None, budget=A.ProfileBudget(),
                          sub=A.Submission(task_id="task-001"), notes=[], outcomes={})
    first = tools["propose_recon_plan"](summary="s", steps=[{"recon_id": "recon-004",
                                                             "why": "w"}])
    again = tools["propose_recon_plan"](summary="s", steps=[{"recon_id": "recon-005",
                                                             "why": "different"}])

    assert again["status"] == "awaiting_approval"
    assert again["question_id"] == first["question_id"]
    assert len([q for q in store.list_ids("questions", case_id=CASE)
                if store.read("questions", case_id=CASE, id=q)["kind"] == "plan_approval"]) == 1


def test_q_ordinal_orders_past_ninety_nine():
    """`q-9` before `q-10`: the latest plan_approval is the live round, and a
    lexical sort gets that wrong exactly when a case has had enough turns to
    need the distinction."""
    assert sorted(["q-10", "q-9", "q-100", "q-2"], key=A._q_ordinal) == [
        "q-2", "q-9", "q-10", "q-100"]


# --- the planner: authoring recons that do not exist yet ---------------------

def _planner_tools(store, monkeypatch, spec=None, *, fail=None):
    """`_task_tools` with the COMPILER stubbed.

    The compile path has its own tests (`pipeline/tests/test_recon_compiler.py`)
    and needs real workbooks; what is under test here is the write path — what
    lands in the store when a compile succeeds, and what comes back when it
    does not.
    """
    from pipeline import recon_compiler as RC

    def _compile(*a, **kw):
        if fail:
            raise RC.CompileError(fail)
        return spec or {"kind": "ai_simple", "family": "cash <-> cash book",
                        "sheets": ["SS!Sheet1", "CIH!CASH COLLECTION"],
                        "tie": {"relationship_type": "cash<->cash_book",
                                "tolerance_policy": "exact", "align_on": ["period"],
                                "grain": "day", "composite_day_match_min": None,
                                "lhs": {"file": "SS", "sheet": "Sheet1", "columns": ["T"],
                                        "rows": {"start": 9, "end": 36}, "date_column": "B"},
                                "rhs": {"file": "CIH", "sheet": "CASH COLLECTION",
                                        "columns": ["E"], "rows": {"start": 8, "end": 35},
                                        "date_column": "A"}}}

    monkeypatch.setattr(RC, "compile_recon", _compile)
    monkeypatch.setattr(RC, "role_filenames", lambda *a, **kw: {})
    monkeypatch.setattr(RC, "case_transactions", lambda *a, **kw: [])
    monkeypatch.setattr(RC, "open_cellstore", lambda *a, **kw: None)
    sub = A.Submission(task_id="task-001")
    tools = A._task_tools(store, CASE, _task(recon_ids=()), session="session-1",
                          worker=_ok_worker(), profiler=None, budget=A.ProfileBudget(),
                          sub=sub, notes=[], outcomes={})
    return tools, sub


def test_propose_recon_writes_a_row_and_puts_it_in_the_plan(store, monkeypatch):
    """A recon the planner authors is indistinguishable from one the pack
    seeded — same shape, same `spec`, same plan entry. Nothing downstream
    should be able to tell which made it."""
    tools, sub = _planner_tools(store, monkeypatch)
    out = tools["propose_recon"](about="cash <-> cash book", kind="ai_simple",
                                 lhs={"role": "SS", "measures": ["sales.cash"]},
                                 rhs={"role": "CIH", "measures": ["sales.cash"]})

    assert out["written"] is True
    recon_id = out["recon_id"]
    row = store.read("recon_data_definition", case_id=CASE, id=recon_id)
    assert row["recon_type"] == "primary-recon"
    assert row["about"] == "cash <-> cash book"
    assert row["spec"]["kind"] == "ai_simple"
    # side_a/side_b came off the same helpers `run_p3_for_case` uses, so the
    # role mnemonic has been resolved to a real file_id.
    assert row["side_a"]["columns"] == ["T"] and row["side_a"]["sheet"] == "Sheet1"
    # Visible in the plan the moment it exists — `draft_plan_entries`' invariant
    # held for rows created mid-task, not just at task start.
    planned = {store.read("recon_plan", case_id=CASE, id=p).get("recon_id")
               for p in store.list_ids("recon_plan", case_id=CASE)}
    assert recon_id in planned
    assert {"ref_type": "recon", "ref_id": recon_id} in sub.produced


def test_the_recon_row_is_system_written_and_the_decision_is_not(store, monkeypatch):
    """`recon_data` is Bucket 2 — what is TRUE about the case, which here is
    what the compiler established from the extraction. That agent-recon WANTED
    this check is a decision, and it lives one bucket up on the plan entry.
    Collapsing the two would let an agent write a case fact."""
    tools, _ = _planner_tools(store, monkeypatch)
    recon_id = tools["propose_recon"](about="cash <-> cash book",
                                      kind="ai_simple")["recon_id"]

    entry = A._plan_entry_for(store, CASE, recon_id)
    assert "agent-recon" in entry["rationale"]
    assert "cash <-> cash book" in entry["rationale"]


def test_a_recon_that_cannot_be_compiled_is_not_written(store, monkeypatch):
    """The reason goes back so the model can revise. Writing a spec-less row
    instead would leave a recon on the case that looks plannable and fails at
    dispatch."""
    before = set(store.list_ids("recon_data_definition", case_id=CASE))
    tools, sub = _planner_tools(store, monkeypatch,
                                fail="no transactions carry measure 'sales.cash' in SS")

    out = tools["propose_recon"](about="x", kind="ai_simple",
                                 lhs={"role": "SS", "measures": ["sales.cash"]},
                                 rhs={"role": "CIH", "measures": ["sales.cash"]})

    assert out["written"] is False
    assert "no transactions carry measure" in out["error"]
    assert set(store.list_ids("recon_data_definition", case_id=CASE)) == before
    assert sub.produced == []


def test_a_new_recon_never_reuses_a_live_id(store, monkeypatch):
    """Ids come from the ids that EXIST, not from a count — a case projected
    from a legacy tree carries gaps, and counting lands the next write on top
    of one already in use."""
    tools, _ = _planner_tools(store, monkeypatch)
    existing = set(store.list_ids("recon_data_definition", case_id=CASE))
    first = tools["propose_recon"](about="a", kind="ai_simple")["recon_id"]
    second = tools["propose_recon"](about="b", kind="ai_simple")["recon_id"]
    assert first not in existing and second not in existing and first != second


# --- the gate on a planning task --------------------------------------------

def test_a_planning_task_is_judged_on_what_it_produced():
    """"Did every requested recon return a verdict" is vacuously true when
    nothing was requested, so it is worthless as a gate. What the task was
    actually for is deciding what the case needs."""
    gate = A.agent_recon_gate([], {}, awaiting_plan="q-01",
                              produced=[{"ref_type": "recon", "ref_id": "recon-009"}])
    assert gate["passed"] is True
    assert gate["blocked_on"] == {"ref_type": "question", "ref_id": "q-01"}
    assert any("recon-009" in (c.get("note") or "") for c in gate["checks"])


def test_a_planning_task_that_created_nothing_fails():
    gate = A.agent_recon_gate([], {}, produced=[])
    assert gate["passed"] is False
    assert "created none" in gate["errors"][0]


def test_recons_created_but_never_put_to_the_user_is_a_failure():
    """Created and unproposed means none of them can ever dispatch, which is
    not a task that did its job."""
    gate = A.agent_recon_gate([], {}, produced=[{"ref_type": "recon",
                                                 "ref_id": "recon-009"}])
    assert gate["passed"] is False
    assert "never put them to the user" in gate["errors"][0]


# --- measures ----------------------------------------------------------------

def test_ensure_measures_assigned_is_idempotent_and_returns_a_status(store):
    """Same posture as `ensure_file_profiled`: a status, never data. The
    inventory reaches the model through OBSERVE, assembled by code — returning
    it here too would put the same thing in front of the model twice."""
    calls = []

    def _assigner(s, *, case_id):
        records = s.read("case_all_transactions", case_id=case_id)["records"]
        for r in records:
            r["measure"] = "sales.cash"
        s.write("case_all_transactions", {"records": records}, case_id=case_id,
                by_entity="system")
        calls.append(case_id)
        return {"patterns": 3, "flagged": []}

    store.write("case_all_transactions",
                {"records": [{"measure": None, "source_cell": "T9"}]},
                case_id=CASE, by_entity="system")

    first = A.ensure_measures_assigned(store, CASE, budget=A.MeasureBudget(),
                                       assigner=_assigner)
    assert first["status"] == "assigned" and first["labelled"] == 1
    assert "records" not in first, "a status, never the data"

    second = A.ensure_measures_assigned(store, CASE, budget=A.MeasureBudget(),
                                        assigner=_assigner)
    assert second["status"] == "already_assigned"
    assert calls == [CASE], "already-labelled must not pay for a second run"


def test_the_measure_budget_reports_rather_than_aborting(store):
    store.write("case_all_transactions", {"records": [{"measure": None}]},
                case_id=CASE, by_entity="system")
    budget = A.MeasureBudget()
    budget.spend()
    out = A.ensure_measures_assigned(store, CASE, budget=budget,
                                     assigner=lambda *a, **k: {})
    assert out["status"] == "measure_budget_spent" and out["assigned"] is False


def test_the_stored_gate_matches_the_column_and_loses_nothing():
    """`agent_recon_gate` returns `errors` beside `passed`/`checks`, and the
    column is `{passed, checks, blocked_on?}` with `additionalProperties:
    false` — so passing the result through verbatim was a CheckViolation on
    every submission carrying a gate. Unnoticed because no agent-recon task had
    ever reached a Postgres submission write."""
    sub = A.Submission(task_id="task-001")
    sub.gate = A.agent_recon_gate(["recon-004"], {})   # never dispatched -> fail
    row = sub.as_row()["gate"]

    assert set(row) <= {"passed", "checks", "blocked_on"}, "extra keys the column rejects"
    assert row["passed"] is False
    flat = [e for c in row["checks"] for e in (c.get("errors") or [])]
    assert any("never dispatched" in e for e in flat), "the reason must survive"


def test_a_blocked_gate_keeps_the_question_it_is_blocked_on():
    """`blocked` is the state §11.1 designs — neither pass nor fail. Squashing
    it would tell an auditor the check was passed over rather than that it is
    waiting on a human."""
    sub = A.Submission(task_id="task-001")
    sub.gate = A.agent_recon_gate([], {}, awaiting_plan="q-01",
                                  produced=[{"ref_type": "recon", "ref_id": "recon-009"}])
    row = sub.as_row()["gate"]

    assert row["passed"] is True
    assert row["blocked_on"] == {"ref_type": "question", "ref_id": "q-01"}
    assert any(c["result"] == "blocked" for c in row["checks"])


def test_the_plan_entry_write_names_its_fields(store, monkeypatch):
    """`{**entry}` round-tripped every column the read returned, including
    `exception` — whose domain requires `{days, question_id}` and rejects the
    empty value a fresh entry carries. JsonStore does not validate domains, so
    this only ever failed against Postgres; asserting the SHAPE catches it here."""
    tools, _ = _planner_tools(store, monkeypatch)
    recon_id = tools["propose_recon"](about="cash <-> cash book",
                                      kind="ai_simple")["recon_id"]

    entry = A._plan_entry_for(store, CASE, recon_id)
    # Exactly the field set `draft_plan_entries` writes — nothing carried over
    # from the read that nobody meant to touch.
    assert entry.get("exception") in (None, {}), "no exception value was invented"
    assert entry["phase"] == "proposed"
    assert entry["recon_id"] == recon_id
