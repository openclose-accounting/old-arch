"""Fixture-driven tests — mirror p3-task.md's Tests checklist and
p3-design.md's Edge cases list. Every test runs backend="heuristic" — no
network / ANTHROPIC_API_KEY needed (p2b discipline, kept).

Run: `python -m pytest` from backend/p3-categorization/.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent  # p3-categorization/
CASES_ROOT = ROOT.parent.parent / "cases"
sys.path.insert(0, str(ROOT))

from categorize import agent, harness, hints as hints_mod, operator, orchestrator, pipeline, residual, review  # noqa: E402
from categorize.registry import Registry, Measure, RegistryError, load_registry  # noqa: E402

TEST_REGISTRY = Registry(registry_version="test-1.0", mode="accounting", measures=[
    Measure(path="sales.gross", kind="monetary", normal_side="credit", description="Gross sales"),
    Measure(path="clearing.cash", kind="monetary", normal_side="debit", description="Cash tender"),
    Measure(path="stats.trans_count", kind="count", normal_side=None, description="Trans count"),
])


# ---------------------------------------------------------------------------
# helpers — minimal hand-built case (no p2a2 dependency) for unit-level tests
# ---------------------------------------------------------------------------

def _pattern(pattern_id, template, member_ids, *, file="f.xlsx", tab="Sheet1",
             leaf_count=None, grain="month", period_min="2026-01", period_max="2026-01",
             samples=None):
    return {
        "pattern_id": pattern_id, "source_file_name": file, "source_tab": tab,
        "template": template, "leaf_count": leaf_count or len(member_ids),
        "dims_coverage": {"grain": grain, "period_min": period_min, "period_max": period_max, "outlet": None},
        "member_ids": member_ids, "samples": samples or [template],
    }


def _record(tid, pattern_id, value, *, period="2026-01", file="f.xlsx", tab="Sheet1", path=None):
    return {
        "transaction_id": tid, "source_file_name": file, "source_tab": tab,
        "source_infile_path": path or tid, "dims": {"period": period, "grain": "month", "outlet": None},
        "dim_segment_index": 0, "dim_flags": [], "value": value, "value_formatted": None,
        "source_cell": None, "number_format": None, "measure": None, "pattern_id": pattern_id,
        "flag_type": None, "flag_description": None, "note": None, "edit_log": [],
        "created_at": "2026-01-01T00:00:00+00:00", "updated_at": "2026-01-01T00:00:00+00:00",
    }


def _case(files=None):
    # mode/registry_version point at the real checked-in acct-1.0 registry
    # (sales.gross/clearing.cash/stats.trans_count all exist there) so
    # pipeline.run()'s own load_registry() call resolves without a fixture file.
    return {
        "case_id": "test-case", "client_id": "test", "entity_type": "sole_prop",
        "country": "United States", "period": {"start": "2026-01-01", "end": "2026-01-31"},
        "mode": "accounting", "registry_version": "acct-1.0",
        "files": files or [{"file": "f.xlsx", "outlet": None}],
        "client_notes": [], "user_notes": [],
    }


# ---------------------------------------------------------------------------
# §1 — registry
# ---------------------------------------------------------------------------

def test_registry_unknown_version_raises(tmp_path):
    try:
        load_registry("accounting", "does-not-exist", root=tmp_path)
        assert False, "expected RegistryError"
    except RegistryError:
        pass


def test_registry_loads_real_acct_1_0():
    registry = load_registry("accounting", "acct-1.0")
    assert registry.is_leaf("clearing.cash")
    assert not registry.is_leaf("not.a.real.measure")
    assert registry.kind_of("stats.trans_count") == "count"


def test_registry_loads_real_tax_1_0():
    registry = load_registry("tax", "tax-1.0")
    assert registry.is_leaf("schedule_e.income.gross_rents")


# ---------------------------------------------------------------------------
# §2 — hints: junk detection must not mistake a short real label for junk
# ---------------------------------------------------------------------------

def test_short_real_label_is_not_junk():
    assert not hints_mod.is_junk("{period}.AMEX")
    assert not hints_mod.is_junk("{period}.TNG")


def test_paren_wrapped_label_is_junk():
    signals = hints_mod.junk_signals("{period}.(J16)")
    assert "paren_wrapped" in signals


def test_structural_anomaly_marker_is_junk():
    signals = hints_mod.junk_signals("(uncaptured cells).(M40)")
    assert "structural_anomaly" in signals


def test_hints_evidence_never_contains_raw_amounts():
    folded = {"patterns": [
        _pattern("junk", "{period}.(X1)", ["m1"], period_min="2026-02", period_max="2026-02"),
        _pattern("sib", "{period}.REVENUE", ["m2"], period_min="2026-01", period_max="2026-01"),
    ]}
    cat = {"records": [
        _record("m1", "junk", 500.25, period="2026-02"),
        _record("m2", "sib", 250.0, period="2026-01"),
    ]}
    result = hints_mod.build_hints(folded, cat)
    for h in result["hints"]:
        for hyp in h["hypotheses"]:
            assert not re.search(r"\d+\.\d{2}\b", hyp["evidence"]), hyp["evidence"]


# ---------------------------------------------------------------------------
# §3 — orchestrator packet purity
# ---------------------------------------------------------------------------

def test_dispatch_one_packet_per_file_no_values_no_cross_file_leakage():
    case = _case(files=[{"file": "a.xlsx", "outlet": None}, {"file": "b.xlsx", "outlet": None}])
    folded = {"patterns": [
        _pattern("pa", "REVENUE", ["ma"], file="a.xlsx"),
        _pattern("pb", "EXPENSE", ["mb"], file="b.xlsx"),
    ]}
    packets = orchestrator.dispatch(case, folded, {"hints": []}, TEST_REGISTRY)
    assert [p.sub_agent_id for p in packets] == ["C-1", "C-2"]
    assert packets[0].source_file_name == "a.xlsx"
    assert {p["pattern_id"] for p in packets[0].patterns} == {"pa"}
    assert {p["pattern_id"] for p in packets[1].patterns} == {"pb"}
    for p in packets:
        blob = json.dumps(p.patterns)
        assert "member_ids" not in blob and "value" not in blob


# ---------------------------------------------------------------------------
# §3 — harness validation
# ---------------------------------------------------------------------------

def test_validate_rejects_pattern_id_outside_scope():
    ledger = {"p1": "pending"}
    accepted, rejected = harness.validate_output(
        {"p1": {"measure": "sales.gross", "flag_type": None, "flag_description": None},
         "p-outside": {"measure": None, "flag_type": None, "flag_description": None}},
        ledger, TEST_REGISTRY)
    assert "p1" in accepted
    assert rejected == [{"pattern_id": "p-outside", "error": "pattern_id outside dispatch scope"}]


def test_validate_rejects_non_leaf_measure():
    ledger = {"p1": "pending"}
    _, rejected = harness.validate_output(
        {"p1": {"measure": "not.a.measure", "flag_type": None, "flag_description": None}},
        ledger, TEST_REGISTRY)
    assert len(rejected) == 1 and "not a registry leaf" in rejected[0]["error"]


def test_validate_rejects_flag_description_mismatch():
    ledger = {"p1": "pending"}
    _, rejected = harness.validate_output(
        {"p1": {"measure": None, "flag_type": "other", "flag_description": None}},
        ledger, TEST_REGISTRY)
    assert len(rejected) == 1
    _, rejected2 = harness.validate_output(
        {"p1": {"measure": None, "flag_type": None, "flag_description": "shouldn't be here"}},
        ledger, TEST_REGISTRY)
    assert len(rejected2) == 1


def test_completion_check_and_turn_cap_force_flag():
    ledger = {"p1": "pending", "p2": "pending"}
    harness.mark_resolved(ledger, {"p1": {}})
    assert harness.completion_check(ledger) == ["p2"]
    assert harness.cap_hit(4, 4)
    forced = harness.force_flag_remaining(["p2"])
    assert forced["p2"] == {"measure": None, "flag_type": "other", "flag_description": "turn cap hit"}


def test_pipeline_reprompts_missing_ids_then_completes():
    """agent_fn answers only the first pattern on turn 1; the harness must
    re-prompt with exactly the missing id, never re-asking about the first."""
    case = _case()
    folded = {"patterns": [_pattern("p1", "REVENUE", ["m1"]), _pattern("p2", "EXPENSE", ["m2"])]}
    cat = {"case_id": "test-case", "records": [_record("m1", "p1", 100.0), _record("m2", "p2", 50.0)]}

    calls = []

    def agent_fn(packet, focus_ids):
        calls.append(list(focus_ids))
        if "p1" in focus_ids and len(focus_ids) == 2:
            return {"p1": {"measure": "sales.gross", "flag_type": None, "flag_description": None}}
        return {pid: {"measure": None, "flag_type": None, "flag_description": None} for pid in focus_ids}

    result = pipeline.run(case, folded, cat, agent_fn=agent_fn, max_turns=4)
    assert calls[0] == ["p1", "p2"]
    assert calls[1] == ["p2"]  # re-prompted with exactly the missing id
    assert result["case_all_transactions"]["records"][0]["measure"] == "sales.gross"


def test_turn_cap_hit_force_flags_and_persists_report():
    case = _case()
    folded = {"patterns": [_pattern("p1", "MYSTERY", ["m1"])]}
    cat = {"case_id": "test-case", "records": [_record("m1", "p1", 1.0)]}

    def agent_fn(packet, focus_ids):
        return {}  # never resolves -> forces the cap

    result = pipeline.run(case, folded, cat, agent_fn=agent_fn, max_turns=2)
    session = result["sessions"][0]
    assert session["report"]["status"] == "force_flagged"
    assert result["case_all_transactions"]["records"][0]["flag_type"] == "other"


def test_count_measure_is_valid_and_never_monetary():
    registry = load_registry("accounting", "acct-1.0")
    assert registry.is_leaf("stats.trans_count")
    assert registry.kind_of("stats.trans_count") == "count"
    ledger = {"p1": "pending"}
    accepted, rejected = harness.validate_output(
        {"p1": {"measure": "stats.trans_count", "flag_type": None, "flag_description": None}},
        ledger, registry)
    assert accepted and not rejected
    assert registry.kind_of(accepted["p1"]["measure"]) == "count"


def test_unhinted_junk_flows_through_flag_to_residual_repair():
    """A junk-labeled pattern with no surviving §2 hypothesis reaches the
    agent bare, gets flagged, and only then becomes a §5 candidate."""
    folded = {"patterns": [
        _pattern("junk", "{period}.(Z9)", ["m1"], period_min="2026-05", period_max="2026-05"),
        _pattern("other", "REVENUE", ["m2"], period_min="2026-01", period_max="2026-01"),
    ]}
    cat = {"records": [
        _record("m1", "junk", 12345.67, period="2026-05"),
        _record("m2", "other", 1.0, period="2026-01"),
    ]}
    hint_result = hints_mod.build_hints(folded, cat)
    assert hint_result["unhinted"] == [{"pattern_id": "junk", "reason": "junk signals present, no hypothesis survived"}]

    decisions = {"decisions": [
        {"pattern_id": "junk", "template": "{period}.(Z9)", "leaf_count": 1,
         "outcome": {"measure": None, "flag_type": "other", "flag_description": "no registry measure covers this"},
         "decided_by": "agent:C-1", "hinted": False, "samples": ["(Z9)"]},
    ]}
    suggestions = residual.build_suggestions(cat, decisions, folded)
    assert suggestions["unrepaired"] == [{"pattern_id": "junk", "reason": "no consistent numeric identity found"}]


def test_operator_reapply_never_silently_skips_appends_new_edit_log_entry():
    folded = {"patterns": [_pattern("p1", "REVENUE", ["m1"])]}
    cat = {"case_id": "t", "records": [_record("m1", "p1", 1.0)]}
    outcome = {"p1": {"measure": "sales.gross", "flag_type": None, "flag_description": None}}

    cat, _ = operator.apply(outcome, folded, cat, {"hints": []}, {"p1": "C-1"})
    assert len(cat["records"][0]["edit_log"]) == 1

    cat, _ = operator.apply(outcome, folded, cat, {"hints": []}, {"p1": "C-2"})
    assert len(cat["records"][0]["edit_log"]) == 2
    assert cat["records"][0]["edit_log"][0]["by"] == "agent:C-1"
    assert cat["records"][0]["edit_log"][1]["by"] == "agent:C-2"


# ---------------------------------------------------------------------------
# §4 — operator: coverage + record mismatch + clean-skip terminal
# ---------------------------------------------------------------------------

def test_operator_coverage_gap_hard_fails():
    folded = {"patterns": [_pattern("p1", "REVENUE", ["m1"]), _pattern("p2", "EXPENSE", ["m2"])]}
    cat = {"case_id": "t", "records": [_record("m1", "p1", 1.0), _record("m2", "p2", 1.0)]}
    outcomes = {"p1": {"measure": "sales.gross", "flag_type": None, "flag_description": None}}
    try:
        operator.apply(outcomes, folded, cat, {"hints": []}, {"p1": "C-1"})
        assert False, "expected CoverageError"
    except operator.CoverageError:
        pass


def test_operator_record_pattern_id_mismatch_raises():
    folded = {"patterns": [_pattern("p1", "REVENUE", ["m1"])]}
    cat = {"case_id": "t", "records": [_record("m1", "WRONG_PATTERN", 1.0)]}
    outcomes = {"p1": {"measure": "sales.gross", "flag_type": None, "flag_description": None}}
    try:
        operator.apply(outcomes, folded, cat, {"hints": []}, {"p1": "C-1"})
        assert False, "expected RecordMismatchError"
    except operator.RecordMismatchError:
        pass


def test_operator_clean_skip_is_terminal_and_passes_coverage():
    folded = {"patterns": [_pattern("p1", "TOTAL", ["m1"])]}
    cat = {"case_id": "t", "records": [_record("m1", "p1", 500.0)]}
    outcomes = {"p1": {"measure": None, "flag_type": None, "flag_description": None}}
    updated, decisions = operator.apply(outcomes, folded, cat, {"hints": []}, {"p1": "C-1"})
    assert updated["records"][0]["measure"] is None
    assert updated["records"][0]["flag_type"] is None
    assert len(updated["records"][0]["edit_log"]) == 1
    assert decisions["summary"]["skips"] == 1


def test_operator_attribution_every_write_has_edit_log_entry():
    folded = {"patterns": [_pattern("p1", "REVENUE", ["m1", "m2"])]}
    cat = {"case_id": "t", "records": [_record("m1", "p1", 1.0), _record("m2", "p1", 2.0)]}
    outcomes = {"p1": {"measure": "sales.gross", "flag_type": None, "flag_description": None}}
    updated, _ = operator.apply(outcomes, folded, cat, {"hints": []}, {"p1": "C-2"})
    for r in updated["records"]:
        assert r["edit_log"][-1]["by"] == "agent:C-2"
        assert r["edit_log"][-1]["action"] == "categorize"


def test_operator_hinted_flag_derived_mechanically_not_agent_reported():
    folded = {"patterns": [_pattern("p1", "{period}.(X1)", ["m1"])]}
    cat = {"case_id": "t", "records": [_record("m1", "p1", 1.0)]}
    hints = {"hints": [{"pattern_id": "p1", "template": "{period}.(X1)", "junk_signals": ["paren_wrapped"],
                         "hypotheses": [], "confidence": "medium"}]}
    outcomes = {"p1": {"measure": "sales.gross", "flag_type": None, "flag_description": None}}
    _, decisions = operator.apply(outcomes, folded, cat, hints, {"p1": "C-1"})
    assert decisions["decisions"][0]["hinted"] is True


# ---------------------------------------------------------------------------
# §5 — residual repair: proposed-only, never writes a measure
# ---------------------------------------------------------------------------

def test_residual_repair_is_always_proposed_only():
    folded = {"patterns": [
        _pattern("clean", "REVENUE", ["m1"], period_min="2026-01", period_max="2026-01"),
        _pattern("flagged", "{period}.(X1)", ["m2"], period_min="2026-01", period_max="2026-01"),
    ]}
    cat = {"case_id": "t", "records": [
        {**_record("m1", "clean", 100.0), "measure": "sales.gross", "flag_type": None},
        _record("m2", "flagged", 100.0),
    ]}
    decisions = {"decisions": [
        {"pattern_id": "flagged", "template": "{period}.(X1)", "leaf_count": 1,
         "outcome": {"measure": None, "flag_type": "other", "flag_description": "gap"},
         "decided_by": "agent:C-1", "hinted": False, "samples": ["X1"]},
    ]}
    suggestions = residual.build_suggestions(cat, decisions, folded)
    assert len(suggestions["suggestions"]) == 1
    s = suggestions["suggestions"][0]
    assert s["status"] == "proposed"
    assert s["suggested_measure"] == "sales.gross"
    assert s["evidence"][0]["value"] == 100.0  # human-facing suggestions DO carry the value


def test_residual_repair_no_identity_lands_in_unrepaired():
    folded = {"patterns": [_pattern("flagged", "{period}.(X1)", ["m1"])]}
    cat = {"case_id": "t", "records": [_record("m1", "flagged", 999999.0)]}
    decisions = {"decisions": [
        {"pattern_id": "flagged", "template": "{period}.(X1)", "leaf_count": 1,
         "outcome": {"measure": None, "flag_type": "other", "flag_description": "gap"},
         "decided_by": "agent:C-1", "hinted": False, "samples": ["X1"]},
    ]}
    suggestions = residual.build_suggestions(cat, decisions, folded)
    assert suggestions["suggestions"] == []
    assert suggestions["unrepaired"][0]["pattern_id"] == "flagged"


# ---------------------------------------------------------------------------
# §6 — review write path
# ---------------------------------------------------------------------------

def test_review_reject_suggestion_keeps_pattern_flagged():
    folded = {"patterns": [_pattern("p1", "{period}.(X1)", ["m1"])]}
    cat = {"case_id": "t", "records": [{**_record("m1", "p1", 1.0), "flag_type": "other"}]}
    suggestions = {"suggestions": [{"pattern_id": "p1", "template": "x", "suggested_measure": "sales.gross",
                                     "confidence": "medium", "evidence": [], "status": "proposed"}]}
    review.review_action(cat, folded, "p1", {"type": "reject_suggestion"}, by="user:alice", suggestions=suggestions)
    assert suggestions["suggestions"][0]["status"] == "rejected"
    assert cat["records"][0]["flag_type"] == "other"  # untouched — pattern stays flagged


def test_review_accept_suggestion_writes_measure_via_operator_path():
    folded = {"patterns": [_pattern("p1", "{period}.(X1)", ["m1"])]}
    cat = {"case_id": "t", "records": [{**_record("m1", "p1", 1.0), "flag_type": "other"}]}
    suggestions = {"suggestions": [{"pattern_id": "p1", "template": "x", "suggested_measure": "sales.gross",
                                     "confidence": "high", "evidence": [], "status": "proposed"}]}
    review.review_action(cat, folded, "p1", {"type": "accept_suggestion"}, by="user:alice", suggestions=suggestions)
    assert cat["records"][0]["measure"] == "sales.gross"
    assert cat["records"][0]["flag_type"] is None
    assert cat["records"][0]["edit_log"][-1]["by"] == "user:alice"
    assert suggestions["suggestions"][0]["status"] == "accepted"


def test_review_complete_condition_exactly_no_nonnull_flags():
    cat = {"records": [{"flag_type": None}, {"flag_type": None}]}
    assert review.is_review_complete(cat)
    cat2 = {"records": [{"flag_type": None}, {"flag_type": "other"}]}
    assert not review.is_review_complete(cat2)


# ---------------------------------------------------------------------------
# Golden run — chua case end-to-end, heuristic backend, against real p2a2 output
# ---------------------------------------------------------------------------

def _load_real_case(case_id: str):
    p2a2_dir = CASES_ROOT / case_id / "p2a2"
    case = json.loads((p2a2_dir / "0_case.json").read_text())
    folded = json.loads((p2a2_dir / "4_folded_shape.json").read_text())
    cat = json.loads((p2a2_dir / "5_case_all_transactions.json").read_text())
    return case, folded, cat


def test_golden_chua_j16_hinted_clean_amex():
    case, folded, cat = _load_real_case("chua-a-2026-02")
    result = pipeline.run(case, folded, cat, backend="heuristic")
    decisions = {d["pattern_id"]: d for d in result["pattern_decisions"]["decisions"]}
    j16 = decisions["40098169"]
    assert j16["hinted"] is True
    assert j16["outcome"]["flag_type"] is None
    assert j16["outcome"]["measure"] == "bank.settlements.card.amex"


def test_golden_chua_end_to_end_coverage():
    case, folded, cat = _load_real_case("chua-a-2026-02")
    result = pipeline.run(case, folded, cat, backend="heuristic")
    summary = result["pattern_decisions"]["summary"]
    assert summary["patterns"] == 320
    assert summary["clean"] + summary["skips"] + summary["flagged"] == 320
    # every case_all_transactions record reached a terminal state
    for r in result["case_all_transactions"]["records"]:
        terminal = r["measure"] is not None or r["flag_type"] is not None or (
            r["measure"] is None and r["flag_type"] is None and r["edit_log"])
        assert terminal


def test_golden_mike_a_tax_regression_known_assignments():
    case, folded, cat = _load_real_case("mike-a-2024")
    result = pipeline.run(case, folded, cat, backend="heuristic")
    by_template = {d["template"]: d["outcome"]["measure"] for d in result["pattern_decisions"]["decisions"]}
    assert by_template["REAL ESTATE 1099"] == "schedule_e.income.gross_rents"
    assert by_template["RENTAL INCOME"] == "schedule_e.income.gross_rents"
    assert by_template["Internet and TV.Amount"] == "schedule_e.expenses.utilities"
    assert by_template["Homeowners Insurance.Amount"] == "schedule_e.expenses.insurance"
    assert by_template["Property Taxes.Amount"] == "schedule_e.expenses.taxes"
    assert by_template["Supplies.Amount"] == "schedule_e.expenses.supplies"
    assert by_template["Other Maint.Amount"] == "schedule_e.expenses.repairs"


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
