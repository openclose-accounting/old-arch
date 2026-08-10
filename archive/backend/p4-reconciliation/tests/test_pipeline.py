"""Fixture-driven tests — mirror p4-task.md's Tests checklist and
p4-design.md's Edge cases list. Every test runs backend="heuristic"/agent_fn
— no network / API key needed (p3's discipline, kept).

Run: `python -m pytest` from backend/services/p4-reconciliation/.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent  # p4-reconciliation/
CASES_ROOT = ROOT.parent.parent.parent / "cases"
sys.path.insert(0, str(ROOT))

from recon import facts as facts_mod, graph as graph_mod, harness, operator, orchestrator, pipeline, planner, ties, walk  # noqa: E402
from recon.catalogue import CatalogueError, load_catalogue  # noqa: E402
from recon.tools import ToolContext, ToolError  # noqa: E402

CATALOGUE = load_catalogue("1.0")


# ---------------------------------------------------------------------------
# helpers — minimal hand-built fixtures (no p2a2/p3 dependency) for unit tests
# ---------------------------------------------------------------------------

def _record(tid, *, measure, value, period, file="f.xlsx", tab="Sheet1", outlet="PAV",
            grain="day", flag_type=None, path=None, pattern_id=None):
    return {
        "transaction_id": tid, "source_file_name": file, "source_tab": tab,
        "source_infile_path": path or f"{period}.{tid}", "dims": {"period": period, "grain": grain, "outlet": outlet},
        "value": value, "measure": measure, "pattern_id": pattern_id or tid,
        "flag_type": flag_type, "flag_description": "x" if flag_type else None,
        "note": None, "edit_log": [], "created_at": "2026-01-01T00:00:00+00:00",
        "updated_at": "2026-01-01T00:00:00+00:00",
    }


def _case(files=None, period=("2026-02-01", "2026-02-28")):
    return {
        "case_id": "test-case", "client_id": "test", "entity_type": "sdn_bhd", "country": "Malaysia",
        "period": {"start": period[0], "end": period[1]}, "mode": "accounting", "registry_version": "acct-1.0",
        "files": files or [{"file": "f.xlsx", "outlet": "PAV"}],
        "client_notes": [], "user_notes": [],
    }


def _fact(tid, *, source="A.xlsx", measure="m", period="2026-02-01", grain="day", outlet="PAV",
          value=100.0, usable=True, node_role="leaf", in_period=True):
    return {"transaction_id": tid, "source_file_name": source, "source_tab": "Sheet1",
            "source_infile_path": f"{period}.x", "measure": measure,
            "dims": {"period": period, "grain": grain, "outlet": outlet}, "pattern_id": tid,
            "value": value, "usable": usable, "unusable_reason": None, "in_period": in_period,
            "node_role": node_role}


# ---------------------------------------------------------------------------
# §0 catalogue
# ---------------------------------------------------------------------------

def test_catalogue_loads_real_1_0():
    cat = load_catalogue("1.0")
    assert cat.catalogue_version == "1.0"
    names = {t.tie_type for t in cat.tie_types}
    assert {"completeness", "cash_custody", "balance_roll", "banking", "settlement", "aggregation"} <= names


def test_catalogue_unknown_version_raises():
    try:
        load_catalogue("does-not-exist")
        assert False, "expected CatalogueError"
    except CatalogueError:
        pass


def test_catalogue_tolerance_unknown_policy_raises():
    cat = load_catalogue("1.0")
    try:
        cat.tolerance("no-such-policy")
        assert False, "expected CatalogueError"
    except CatalogueError:
        pass


# ---------------------------------------------------------------------------
# §1 — fact assembly edge cases
# ---------------------------------------------------------------------------

def test_null_value_kept_and_marked_unusable():
    case = _case()
    cat_txns = {"records": [_record("t1", measure="clearing.cash", value=None, period="2026-02-01")]}
    ft = facts_mod.assemble_facts(case, cat_txns)
    f = ft["facts"][0]
    assert f["usable"] is False
    assert f["unusable_reason"] == "null_value"


def test_unresolved_p3_flag_marks_unusable():
    case = _case()
    cat_txns = {"records": [_record("t1", measure=None, value=10.0, period="2026-02-01",
                                     flag_type="conflict")]}
    ft = facts_mod.assemble_facts(case, cat_txns)
    f = ft["facts"][0]
    assert f["usable"] is False
    assert f["unusable_reason"] == "p3_flag:conflict"


def test_measure_null_clean_skip_is_usable():
    case = _case()
    cat_txns = {"records": [_record("t1", measure=None, value=10.0, period="2026-02-01")]}
    ft = facts_mod.assemble_facts(case, cat_txns)
    assert ft["facts"][0]["usable"] is True


def test_out_of_period_kept_and_tagged():
    case = _case(period=("2026-02-01", "2026-02-28"))
    cat_txns = {"records": [_record("t1", measure="clearing.cash", value=5.0, period="2026-01-15")]}
    ft = facts_mod.assemble_facts(case, cat_txns)
    f = ft["facts"][0]
    assert f["in_period"] is False
    assert ft["stats"]["out_of_period"] == 1


def test_fail_loud_on_non_numeric_monetary_value():
    class FakeRegistry:
        def kind_of(self, measure):
            return "monetary"

    case = _case()
    cat_txns = {"records": [_record("t1", measure="clearing.cash", value="not-a-number", period="2026-02-01")]}
    try:
        facts_mod.assemble_facts(case, cat_txns, registry=FakeRegistry())
        assert False, "expected FactAssemblyError"
    except facts_mod.FactAssemblyError:
        pass


# ---------------------------------------------------------------------------
# §2 — derivation graph edge cases
# ---------------------------------------------------------------------------

def test_row_total_verifies_across_all_instances():
    facts = []
    for day, a, b, total in [("2026-02-01", 10.0, 20.0, 30.0), ("2026-02-02", 5.0, 5.0, 10.0)]:
        facts.append({"transaction_id": f"a{day}", "source_file_name": "F.xlsx", "source_tab": "S",
                       "source_infile_path": f"{day}.A", "measure": "clearing.cash",
                       "dims": {"period": day, "grain": "day", "outlet": "PAV"}, "value": a, "usable": True})
        facts.append({"transaction_id": f"b{day}", "source_file_name": "F.xlsx", "source_tab": "S",
                       "source_infile_path": f"{day}.B", "measure": "clearing.card.visa",
                       "dims": {"period": day, "grain": "day", "outlet": "PAV"}, "value": b, "usable": True})
        facts.append({"transaction_id": f"t{day}", "source_file_name": "F.xlsx", "source_tab": "S",
                       "source_infile_path": f"{day}.Total", "measure": None,
                       "dims": {"period": day, "grain": "day", "outlet": "PAV"}, "value": total, "usable": True})
    graph = graph_mod.build_graph("F.xlsx", facts, {"edges": []})
    assert len(graph["edges"]) == 2
    assert graph["rejected_edges"] == []
    assert graph["unplaced"] == []


def test_row_total_one_bad_instance_rejects_whole_pattern():
    facts = []
    for day, a, b, total in [("2026-02-01", 10.0, 20.0, 30.0), ("2026-02-02", 5.0, 5.0, 999.0)]:
        facts.append({"transaction_id": f"a{day}", "source_file_name": "F.xlsx", "source_tab": "S",
                       "source_infile_path": f"{day}.A", "measure": "clearing.cash",
                       "dims": {"period": day, "grain": "day", "outlet": "PAV"}, "value": a, "usable": True})
        facts.append({"transaction_id": f"b{day}", "source_file_name": "F.xlsx", "source_tab": "S",
                       "source_infile_path": f"{day}.B", "measure": "clearing.card.visa",
                       "dims": {"period": day, "grain": "day", "outlet": "PAV"}, "value": b, "usable": True})
        facts.append({"transaction_id": f"t{day}", "source_file_name": "F.xlsx", "source_tab": "S",
                       "source_infile_path": f"{day}.Total", "measure": None,
                       "dims": {"period": day, "grain": "day", "outlet": "PAV"}, "value": total, "usable": True})
    graph = graph_mod.build_graph("F.xlsx", facts, {"edges": []})
    assert graph["edges"] == []
    assert len(graph["rejected_edges"]) == 1
    assert graph["rejected_edges"][0]["instances_checked"] == 2


def test_unusable_leaf_excludes_instance_from_verification():
    facts = [
        {"transaction_id": "a1", "source_file_name": "F.xlsx", "source_tab": "S", "source_infile_path": "d1.A",
         "measure": "clearing.cash", "dims": {"period": "2026-02-01", "grain": "day", "outlet": "PAV"},
         "value": 10.0, "usable": True},
        {"transaction_id": "t1", "source_file_name": "F.xlsx", "source_tab": "S", "source_infile_path": "d1.Total",
         "measure": None, "dims": {"period": "2026-02-01", "grain": "day", "outlet": "PAV"},
         "value": 10.0, "usable": False},  # e.g. unresolved p3 flag -> excluded, not a failure
    ]
    graph = graph_mod.build_graph("F.xlsx", facts, {"edges": []})
    assert graph["edges"] == []
    assert graph["unplaced"] == [{"transaction_id": "t1", "reason": "candidate pattern never verified"}]
    assert graph["rejected_edges"] == []


def test_formula_edge_carried_through_ungated():
    facts = [
        _fact("p1", value=1000.0), _fact("c1", value=999.0),  # deliberately doesn't sum right
    ]
    formula_edges = {"edges": [{"parent": "p1", "children": ["c1"], "op": "sum"}]}
    graph = graph_mod.build_graph("A.xlsx", facts, formula_edges)
    assert len(graph["edges"]) == 1
    assert graph["edges"][0]["origin"] == "formula"
    assert graph["edges"][0]["verified"] is True  # formula is ground truth — never gated


def test_balance_roll_day_link_verifies():
    facts = [
        {"transaction_id": "cf1", "source_file_name": "C.xlsx", "source_tab": "S", "source_infile_path": "d1.CF",
         "measure": "cash_on_hand.balance_cf", "dims": {"period": "2026-02-01", "grain": "day", "outlet": "PAV"},
         "value": 50.0, "usable": True},
        {"transaction_id": "bf2", "source_file_name": "C.xlsx", "source_tab": "S", "source_infile_path": "d2.BF",
         "measure": "cash_on_hand.balance_bf", "dims": {"period": "2026-02-02", "grain": "day", "outlet": "PAV"},
         "value": 50.0, "usable": True},
    ]
    graph = graph_mod.build_graph("C.xlsx", facts, {"edges": []})
    link_edges = [e for e in graph["edges"] if e["op"] == "balance_roll_link"]
    assert len(link_edges) == 1
    assert link_edges[0]["parent"] == "bf2"


def test_apply_node_roles_writes_back():
    facts = [
        {"transaction_id": "a1", "source_file_name": "F.xlsx", "source_tab": "S", "source_infile_path": "d1.A",
         "measure": "clearing.cash", "dims": {"period": "2026-02-01", "grain": "day", "outlet": "PAV"},
         "value": 10.0, "usable": True, "node_role": None},
        {"transaction_id": "t1", "source_file_name": "F.xlsx", "source_tab": "S", "source_infile_path": "d1.Total",
         "measure": None, "dims": {"period": "2026-02-01", "grain": "day", "outlet": "PAV"},
         "value": 10.0, "usable": True, "node_role": None},
    ]
    graph = graph_mod.build_graph("F.xlsx", facts, {"edges": []})
    graph_mod.apply_node_roles(facts, [graph])
    by_id = {f["transaction_id"]: f for f in facts}
    assert by_id["t1"]["node_role"] == "aggregate"
    assert by_id["a1"]["node_role"] == "leaf"


# ---------------------------------------------------------------------------
# §3 — planner (inventory + heuristic pairing + static validation)
# ---------------------------------------------------------------------------

def test_measure_inventory_excludes_stats_and_unusable():
    facts = [
        _fact("t1", measure="clearing.cash", value=1.0),
        _fact("t2", measure="stats.trans_count", value=5.0),
        _fact("t3", measure="clearing.cash", value=None, usable=False),
    ]
    inv = planner.build_measure_inventory(facts)
    measures = {e["measure"] for e in inv}
    assert "stats.trans_count" not in measures
    assert inv[0]["count"] == 1  # the unusable fact excluded from count


def test_heuristic_planner_pairs_cash_custody():
    facts = [
        _fact("a1", source="A.xlsx", measure="clearing.cash", value=100.0, period="2026-02-01"),
        _fact("b1", source="B.xlsx", measure="cash_on_hand.receipts", value=100.0, period="2026-02-01"),
    ]
    inv = planner.build_measure_inventory(facts)
    plan = planner.run_planner(inv, CATALOGUE, _case(), backend="heuristic")
    cash_custody = [ti for ti in plan["tie_instances"] if ti["tie_type"] == "cash_custody"]
    assert len(cash_custody) == 1
    assert plan["unmatched_measures"] == []


def test_heuristic_planner_empty_case_all_unmatched():
    facts = [_fact("a1", source="A.xlsx", measure="schedule_e.income.gross_rents", value=100.0)]
    inv = planner.build_measure_inventory(facts)
    plan = planner.run_planner(inv, CATALOGUE, _case(), backend="heuristic")
    assert plan["tie_instances"] == []
    assert len(plan["unmatched_measures"]) == 1


def test_static_validation_rejects_unknown_measure():
    inv = [{"source_file_name": "A.xlsx", "measure": "clearing.cash", "outlets": ["PAV"],
            "dim_coverage": {"grains": ["day"]}}]
    bad = [{"tie_id": "T1", "tie_type": "x",
            "lhs": {"source_file_name": "A.xlsx", "measures": ["clearing.cash"]},
            "rhs": {"source_file_name": "B.xlsx", "measures": ["does.not.exist"]},
            "align_on": ["period"], "tolerance": {"policy": "exact"}}]
    accepted, rejected = planner.validate_tie_instances(bad, inv, CATALOGUE)
    assert accepted == []
    assert len(rejected) == 1


def test_static_validation_rejects_null_outlet_alignment():
    inv = [
        {"source_file_name": "A.xlsx", "measure": "m1", "outlets": ["PAV"], "dim_coverage": {"grains": ["day"]}},
        {"source_file_name": "B.xlsx", "measure": "m2", "outlets": [], "dim_coverage": {"grains": ["month"]}},
    ]
    bad = [{"tie_id": "T1", "tie_type": "x",
            "lhs": {"source_file_name": "A.xlsx", "measures": ["m1"]},
            "rhs": {"source_file_name": "B.xlsx", "measures": ["m2"]},
            "align_on": ["period", "outlet"], "tolerance": {"policy": "exact"}}]
    accepted, rejected = planner.validate_tie_instances(bad, inv, CATALOGUE)
    assert accepted == []
    assert "outlet" in rejected[0]["error"]


def test_static_validation_rejects_unknown_tolerance():
    inv = [{"source_file_name": "A.xlsx", "measure": "m1", "outlets": [], "dim_coverage": {"grains": ["day"]}}]
    bad = [{"tie_id": "T1", "tie_type": "x",
            "lhs": {"source_file_name": "A.xlsx", "measures": ["m1"]},
            "rhs": {"source_file_name": "A.xlsx", "measures": ["m1"]},
            "align_on": [], "tolerance": {"policy": "no-such-policy"}}]
    accepted, rejected = planner.validate_tie_instances(bad, inv, CATALOGUE)
    assert accepted == []
    assert len(rejected) == 1


def test_plan_and_validate_reprompts_llm_backend_on_violation():
    calls = []

    def bad_then_good(inventory, catalogue, case):
        calls.append(1)
        if len(calls) == 1:
            return {"tie_instances": [{"tie_id": "T1", "tie_type": "cash_custody",
                                        "lhs": {"source_file_name": "A.xlsx", "measures": ["clearing.cash"]},
                                        "rhs": {"source_file_name": "B.xlsx", "measures": ["nope"]},
                                        "align_on": [], "tolerance": {"policy": "exact"}}],
                    "unmatched_measures": []}
        return {"tie_instances": [], "unmatched_measures": [
            {"source_file_name": "A.xlsx", "measure": "clearing.cash", "reason": "gave up"}]}

    inv = [{"source_file_name": "A.xlsx", "measure": "clearing.cash", "outlets": [], "dim_coverage": {"grains": ["day"]}}]
    result = planner.plan_and_validate(inv, CATALOGUE, _case(), backend="ai", agent_fn=bad_then_good)
    assert len(calls) == 2  # agent_fn path always reruns; exercises the retry plumbing
    assert result["tie_plan"]["tie_instances"] == []


# ---------------------------------------------------------------------------
# §4 — tie confirmation
# ---------------------------------------------------------------------------

def _tie(tie_id, lhs_source, lhs_measure, rhs_source, rhs_measure, *, policy="exact",
         align_on=("period", "outlet"), agg=None, period_shift_days=0):
    return {
        "tie_id": tie_id, "tie_type": "test",
        "lhs": {"source_file_name": lhs_source, "measures": [lhs_measure], "agg": agg,
                "period_shift_days": period_shift_days},
        "rhs": {"source_file_name": rhs_source, "measures": [rhs_measure], "agg": None, "period_shift_days": 0},
        "align_on": list(align_on), "tolerance": {"policy": policy}, "rationale": "test",
    }


def test_exact_tolerance_confirms_matching_series():
    facts = []
    for i, day in enumerate(["2026-02-01", "2026-02-02", "2026-02-03"]):
        facts.append(_fact(f"a{i}", source="A.xlsx", measure="m", value=float(i + 1), period=day))
        facts.append(_fact(f"b{i}", source="B.xlsx", measure="n", value=float(i + 1), period=day))
    tie = _tie("T1", "A.xlsx", "m", "B.xlsx", "n")
    result = ties.confirm_ties([tie], facts, CATALOGUE)["ties"][0]
    assert result["status"] == "confirmed"
    assert result["score"] == 1.0


def test_cash_rounding_uses_txn_count():
    facts = [_fact("a1", source="A.xlsx", measure="m", value=100.0, period="2026-02-01"),
             _fact("b1", source="B.xlsx", measure="n", value=100.04, period="2026-02-01")]
    tie = _tie("T1", "A.xlsx", "m", "B.xlsx", "n", policy="cash_rounding")
    inst = ties.confirm_ties([tie], facts, CATALOGUE)["ties"][0]["instances"][0]
    assert inst["status"] == "within_tolerance"
    assert inst["explained_by"] == "cash_rounding"


def test_lag_window_finds_best_offset():
    facts = [_fact("a1", source="A.xlsx", measure="m", value=500.0, period="2026-02-01"),
             _fact("b1", source="B.xlsx", measure="n", value=500.0, period="2026-02-03")]
    tie = _tie("T1", "A.xlsx", "m", "B.xlsx", "n", policy="lag_window", align_on=("period",))
    inst = ties.confirm_ties([tie], facts, CATALOGUE)["ties"][0]["instances"][0]
    assert inst["status"] == "within_tolerance"
    assert inst["lag_offset"] == 2


def test_lag_and_fee_within_rate():
    facts = [_fact("a1", source="A.xlsx", measure="m", value=1000.0, period="2026-02-01"),
             _fact("b1", source="B.xlsx", measure="n", value=980.0, period="2026-02-01")]
    tie = _tie("T1", "A.xlsx", "m", "B.xlsx", "n", policy="lag_and_fee", align_on=("period",))
    inst = ties.confirm_ties([tie], facts, CATALOGUE)["ties"][0]["instances"][0]
    assert inst["status"] == "within_tolerance"
    assert inst["explained_by"] == "lag_and_fee"


def test_period_shift_days_implements_next():
    facts = [_fact("cf0", source="A.xlsx", measure="cash_on_hand.balance_cf", value=50.0, period="2026-02-01"),
             _fact("bf1", source="A.xlsx", measure="cash_on_hand.balance_bf", value=50.0, period="2026-02-02")]
    tie = _tie("T1", "A.xlsx", "cash_on_hand.balance_cf", "A.xlsx", "cash_on_hand.balance_bf",
               period_shift_days=1)
    inst = ties.confirm_ties([tie], facts, CATALOGUE)["ties"][0]["instances"][0]
    assert inst["status"] == "match"


def test_sum_over_period_rolls_day_to_month():
    facts = [
        _fact("d1", source="B.xlsx", measure="m", value=100.0, period="2026-02-01"),
        _fact("d2", source="B.xlsx", measure="m", value=50.0, period="2026-02-02"),
        _fact("m1", source="C.xlsx", measure="n", value=150.0, period="2026-02", grain="month"),
    ]
    tie = _tie("T1", "B.xlsx", "m", "C.xlsx", "n", align_on=("period",), agg="sum_over_period")
    inst = ties.confirm_ties([tie], facts, CATALOGUE)["ties"][0]["instances"][0]
    assert inst["status"] == "match"
    assert set(inst["lhs_ids"]) == {"d1", "d2"}


def test_null_outlet_excluded_when_outlet_in_align_on():
    facts = [_fact("a1", source="A.xlsx", measure="m", value=1.0, period="2026-02-01", outlet=None),
             _fact("b1", source="B.xlsx", measure="n", value=1.0, period="2026-02-01", outlet="PAV")]
    tie = _tie("T1", "A.xlsx", "m", "B.xlsx", "n", align_on=("period", "outlet"))
    result = ties.confirm_ties([tie], facts, CATALOGUE)["ties"][0]
    assert result["status"] == "insufficient"  # both sides excluded -> nothing checked


def test_checked_less_than_min_is_insufficient():
    facts = [_fact("a1", source="A.xlsx", measure="m", value=1.0, period="2026-02-01"),
             _fact("b1", source="B.xlsx", measure="n", value=1.0, period="2026-02-01")]
    tie = _tie("T1", "A.xlsx", "m", "B.xlsx", "n")
    result = ties.confirm_ties([tie], facts, CATALOGUE)["ties"][0]
    assert result["status"] == "insufficient"
    assert result["checked"] == 1


def test_wrong_pairing_rejected_and_retry_once():
    facts = []
    for i, day in enumerate(["2026-02-01", "2026-02-02", "2026-02-03"]):
        facts.append(_fact(f"a{i}", source="A.xlsx", measure="wrong", value=float(i + 1), period=day))
        facts.append(_fact(f"b{i}", source="B.xlsx", measure="right", value=999.0 + i, period=day))
    bad_tie = _tie("T1", "A.xlsx", "wrong", "B.xlsx", "right")
    calls = []

    def replan(rejected):
        calls.append(rejected)
        return []  # no better hypothesis to offer

    result = ties.confirm_ties([bad_tie], facts, CATALOGUE, replan_fn=replan)["ties"][0]
    assert len(calls) == 1
    assert result["status"] == "rejected"  # original result survives, not silently dropped
    assert result["retry"] == "re-planned once, no alternative offered"


def test_one_sided_when_only_one_side_present():
    facts = [_fact("a1", source="A.xlsx", measure="m", value=1.0, period="2026-02-01")]
    tie = _tie("T1", "A.xlsx", "m", "B.xlsx", "n")
    result = ties.confirm_ties([tie], facts, CATALOGUE)["ties"][0]
    assert result["one_sided"] == 1
    assert result["instances"][0]["lhs_ids"] == ["a1"]
    assert result["instances"][0]["rhs_ids"] == []


# ---------------------------------------------------------------------------
# §5 — walk + detectors
# ---------------------------------------------------------------------------

def test_rounding_auto_explains():
    # 9 clean matches + 1 rounding miss -> tie still confirms (score 0.9 >= 0.8),
    # so its one miss is a genuine finding (p4-spec.md §4) worth an exception.
    facts = [_fact("a1", source="A.xlsx", measure="m", value=100.0, period="2026-02-01"),
             _fact("b1", source="B.xlsx", measure="n", value=100.03, period="2026-02-01")]
    for i in range(2, 11):
        facts.append(_fact(f"a{i}", source="A.xlsx", measure="m", value=1.0, period=f"2026-02-{i:02d}"))
        facts.append(_fact(f"b{i}", source="B.xlsx", measure="n", value=1.0, period=f"2026-02-{i:02d}"))
    tie = _tie("T1", "A.xlsx", "m", "B.xlsx", "n")  # exact policy -> mismatch at 0.03
    tr = ties.confirm_ties([tie], facts, CATALOGUE)
    assert tr["ties"][0]["status"] == "confirmed"
    exc = walk.walk_and_detect(tr, [], facts)
    mismatch_exc = next(e for e in exc["exceptions"] if e["dims"]["period"] == "2026-02-01")
    assert mismatch_exc["status"] == "auto_explained"
    assert mismatch_exc["detector_hits"][0]["detector"] == "rounding"


def test_no_detector_hit_needs_interpretation_and_clusters():
    facts = [_fact("a1", source="A.xlsx", measure="m", value=100.0, period="2026-02-01"),
             _fact("b1", source="B.xlsx", measure="n", value=555.0, period="2026-02-01")]
    for i in range(2, 11):
        facts.append(_fact(f"a{i}", source="A.xlsx", measure="m", value=1.0, period=f"2026-02-{i:02d}"))
        facts.append(_fact(f"b{i}", source="B.xlsx", measure="n", value=1.0, period=f"2026-02-{i:02d}"))
    tie = _tie("T1", "A.xlsx", "m", "B.xlsx", "n")
    tr = ties.confirm_ties([tie], facts, CATALOGUE)
    assert tr["ties"][0]["status"] == "confirmed"
    exc = walk.walk_and_detect(tr, [], facts)
    e = next(e for e in exc["exceptions"] if e["dims"]["period"] == "2026-02-01")
    assert e["status"] == "needs_interpretation"
    assert e["cluster_id"] is not None
    assert exc["clusters"][0]["exception_ids"] == [e["exception_id"]]


def test_rejected_tie_generates_no_exceptions():
    # A wrong pairing (score 0.0) must not flood exceptions with noise from a
    # bad hypothesis — p4-spec.md §4: low score means "the pairing was
    # wrong", not "28 genuine findings" (regression: walk_and_detect once
    # processed every tie's instances regardless of tie-level status).
    facts = []
    for i, day in enumerate(["2026-02-01", "2026-02-02", "2026-02-03"]):
        facts.append(_fact(f"a{i}", source="A.xlsx", measure="wrong", value=float(i + 1), period=day))
        facts.append(_fact(f"b{i}", source="B.xlsx", measure="right", value=999.0 + i, period=day))
    tie = _tie("T1", "A.xlsx", "wrong", "B.xlsx", "right")
    tr = ties.confirm_ties([tie], facts, CATALOGUE)
    assert tr["ties"][0]["status"] == "rejected"
    exc = walk.walk_and_detect(tr, [], facts)
    assert exc["exceptions"] == []
    assert exc["clusters"] == []


def test_insufficient_tie_generates_no_exceptions():
    facts = [_fact("a1", source="A.xlsx", measure="m", value=1.0, period="2026-02-01"),
             _fact("b1", source="B.xlsx", measure="n", value=999.0, period="2026-02-01")]
    tie = _tie("T1", "A.xlsx", "m", "B.xlsx", "n")
    tr = ties.confirm_ties([tie], facts, CATALOGUE)
    assert tr["ties"][0]["status"] == "insufficient"
    exc = walk.walk_and_detect(tr, [], facts)
    assert exc["exceptions"] == []


def test_transposition_detector():
    from recon.detectors import run_detectors
    hits = run_detectors(18.0, ["a"], ["b"], {}, [])
    names = {h.detector for h in hits}
    assert "transposition" in names


def test_single_amount_detector_finds_candidate():
    from recon.detectors import run_detectors
    candidate = _fact("c1", value=42.0)
    hits = run_detectors(42.0, ["a"], ["b"], {"c1": candidate}, [candidate])
    names = {h.detector for h in hits}
    assert "single_amount" in names


def test_subset_sum_detector():
    from recon.detectors import run_detectors
    c1, c2 = _fact("c1", value=10.0), _fact("c2", value=15.0)
    hits = run_detectors(25.0, ["a"], ["b"], {}, [c1, c2])
    names = {h.detector for h in hits}
    assert "subset_sum" in names


# ---------------------------------------------------------------------------
# §6 — Sub-R harness, tools, evidence validation
# ---------------------------------------------------------------------------

def _ctx_with_facts(facts):
    return ToolContext(facts, [], [], CATALOGUE)


def test_get_fact_rejects_out_of_scope_id():
    ctx = _ctx_with_facts([_fact("a1")])
    try:
        from recon.tools import get_fact
        get_fact(ctx, "does-not-exist")
        assert False, "expected ToolError"
    except ToolError:
        pass


def test_find_amount_respects_tolerance_and_scope():
    facts = [_fact("a1", value=100.0, period="2026-02-01"), _fact("a2", value=200.0, period="2026-02-02")]
    ctx = _ctx_with_facts(facts)
    from recon.tools import find_amount
    result = find_amount(ctx, 100.005, tolerance=0.01)
    assert len(result["matches"]) == 1
    assert result["matches"][0]["transaction_id"] == "a1"


def test_find_amount_skips_non_numeric_value_without_crashing():
    # facts.py's type-check for non-numeric monetary values can't fire in every
    # case (e.g. a measure=null record slipping through with usable=True still
    # set — seen on a real case's mis-captured date column) — find_amount must
    # not trust `usable` alone and crash abs()-ing a string.
    bad = _fact("bad", value="2/2/2026", measure=None, usable=True)
    good = _fact("a1", value=100.0)
    ctx = _ctx_with_facts([bad, good])
    from recon.tools import find_amount
    result = find_amount(ctx, 100.0, tolerance=0.01)
    assert [m["transaction_id"] for m in result["matches"]] == ["a1"]


def test_drill_reports_no_children_for_true_leaf():
    facts = [_fact("a1")]
    ctx = _ctx_with_facts(facts)
    from recon.tools import drill
    result = drill(ctx, "a1")
    assert result["children"] == []
    assert result["note"] is not None


def test_harness_validate_output_exception_id_out_of_scope():
    ledger = harness.derive_scope(["x-001"])
    accepted, rejected = harness.validate_output(
        {"x-999": {"resolution": "explained", "flag_type": None, "flag_description": None,
                    "client_question": None, "evidence": []}},
        ledger, [],
    )
    assert accepted == {}
    assert rejected[0]["exception_id"] == "x-999"


def test_harness_validate_output_flag_type_resolution_contract():
    ledger = harness.derive_scope(["x-001"])
    # resolution "explained" but flag_type non-null -> invalid
    accepted, rejected = harness.validate_output(
        {"x-001": {"resolution": "explained", "flag_type": "other", "flag_description": "x",
                    "client_question": None, "evidence": []}},
        ledger, [],
    )
    assert accepted == {}
    assert len(rejected) == 1


def test_harness_validate_output_client_question_requires_flag():
    ledger = harness.derive_scope(["x-001"])
    accepted, rejected = harness.validate_output(
        {"x-001": {"resolution": None, "flag_type": "other", "flag_description": "x",
                    "client_question": "why?", "evidence": []}},
        ledger, [],
    )
    assert accepted == {}
    assert "client_question" in rejected[0]["error"]


def test_harness_validate_output_evidence_must_cite_called_tool():
    ledger = harness.derive_scope(["x-001"])
    call_log = [{"tool": "find_amount", "args": {}, "ok": True}]
    accepted, rejected = harness.validate_output(
        {"x-001": {"resolution": "explained", "flag_type": None, "flag_description": "x",
                    "client_question": None, "evidence": ["drill(t-1): found nothing"]}},
        ledger, call_log,
    )
    assert accepted == {}
    assert "evidence cites a tool never called" in rejected[0]["error"]

    accepted2, rejected2 = harness.validate_output(
        {"x-001": {"resolution": "explained", "flag_type": None, "flag_description": "x",
                    "client_question": None, "evidence": ["find_amount(5.00)"]}},
        ledger, call_log,
    )
    assert "x-001" in accepted2
    assert rejected2 == []


def test_turn_cap_force_flags_and_ledger_closes():
    missing = ["x-001", "x-002"]
    forced = harness.force_flag_remaining(missing)
    assert all(v["flag_type"] == "other" for v in forced.values())
    ledger = harness.derive_scope(missing)
    harness.mark_resolved(ledger, forced)
    assert harness.completion_check(ledger) == []


def test_subr_session_completion_check_reprompts_missing():
    exceptions = [
        {"exception_id": "x-001", "tie_id": "T1", "dims": {}, "diff": 5.0,
         "isolated_to": {"lhs_ids": ["a"], "rhs_ids": ["b"]}, "detector_hits": [], "status": "needs_interpretation",
         "cluster_id": "c1"},
        {"exception_id": "x-002", "tie_id": "T1", "dims": {}, "diff": 5.0,
         "isolated_to": {"lhs_ids": ["a"], "rhs_ids": ["b"]}, "detector_hits": [], "status": "needs_interpretation",
         "cluster_id": "c1"},
    ]
    from recon.models import SubRDispatchPacket
    packet = SubRDispatchPacket(sub_agent_id="R-1", case={}, outlets=[], cluster={"cluster_id": "c1", "exceptions": exceptions},
                                 tie_context={}, coverage_context={})

    calls = []

    def flaky_agent_fn(pkt, focus_ids):
        calls.append(list(focus_ids))
        if len(calls) == 1:
            return {"x-001": {"resolution": "explained", "flag_type": None, "flag_description": "ok",
                               "client_question": None, "evidence": []}}
        return {eid: {"resolution": "explained", "flag_type": None, "flag_description": "ok",
                       "client_question": None, "evidence": []} for eid in focus_ids}

    session = pipeline._run_subr_session(packet, _ctx_with_facts([]), backend="heuristic", max_turns=4,
                                          agent_fn=flaky_agent_fn)
    assert set(session["outcomes"]) == {"x-001", "x-002"}
    assert len(calls) == 2  # second turn re-prompted with exactly x-002
    assert calls[1] == ["x-002"]


def test_subr_session_turn_cap_force_flags():
    exceptions = [{"exception_id": "x-001", "tie_id": "T1", "dims": {}, "diff": 5.0,
                   "isolated_to": {"lhs_ids": ["a"], "rhs_ids": ["b"]}, "detector_hits": [],
                   "status": "needs_interpretation", "cluster_id": "c1"}]
    from recon.models import SubRDispatchPacket
    packet = SubRDispatchPacket(sub_agent_id="R-1", case={}, outlets=[], cluster={"cluster_id": "c1", "exceptions": exceptions},
                                 tie_context={}, coverage_context={})

    def never_resolves(pkt, focus_ids):
        return {}

    session = pipeline._run_subr_session(packet, _ctx_with_facts([]), backend="heuristic", max_turns=2,
                                          agent_fn=never_resolves)
    assert session["outcomes"]["x-001"]["flag_type"] == "other"
    assert session["report"]["status"] == "force_flagged"


def test_orchestrator_dispatches_one_packet_per_cluster_skips_auto_explained():
    exceptions_doc = {
        "exceptions": [
            {"exception_id": "x-001", "tie_id": "T1", "dims": {}, "diff": 0.01, "isolated_to": {"lhs_ids": [], "rhs_ids": []},
             "detector_hits": [], "status": "auto_explained", "cluster_id": None},
            {"exception_id": "x-002", "tie_id": "T1", "dims": {}, "diff": 5.0, "isolated_to": {"lhs_ids": [], "rhs_ids": []},
             "detector_hits": [], "status": "needs_interpretation", "cluster_id": "c1"},
        ],
        "clusters": [{"cluster_id": "c1", "exception_ids": ["x-002"], "shared_signature": "x"}],
    }
    tie_results = {"ties": [{"tie_id": "T1", "tie_type": "x", "status": "rejected", "checked": 3, "matched": 0,
                              "within_tolerance": 0, "mismatched": 3, "one_sided": 0, "score": 0.0, "instances": []}],
                   "unmatched_measures": []}
    packets = orchestrator.dispatch(_case(), exceptions_doc, tie_results, {"unmatched_measures": []})
    assert len(packets) == 1
    assert packets[0].sub_agent_id == "R-1"
    assert [e["exception_id"] for e in packets[0].cluster["exceptions"]] == ["x-002"]


# ---------------------------------------------------------------------------
# §7 — Operator
# ---------------------------------------------------------------------------

def test_operator_p3_artifact_stays_byte_identical():
    import copy
    p3_case_all_transactions = {"records": [{"transaction_id": "a1", "flag_type": None, "edit_log": []}]}
    original = copy.deepcopy(p3_case_all_transactions)
    exceptions_doc = {"exceptions": []}
    tie_results = {"ties": [], "unmatched_measures": []}
    recon_report, copy_out = operator.finalize(_case(), p3_case_all_transactions, {}, [], {"unmatched_measures": []}, tie_results,
                                                exceptions_doc, {}, {})
    assert p3_case_all_transactions == original
    assert copy_out is not p3_case_all_transactions


def test_operator_appends_flag_for_unresolved_exception():
    p3_case_all_transactions = {"records": [
        {"transaction_id": "a1", "flag_type": None, "flag_description": None, "edit_log": []},
        {"transaction_id": "b1", "flag_type": None, "flag_description": None, "edit_log": []},
    ]}
    exceptions_doc = {"exceptions": [
        {"exception_id": "x-001", "tie_id": "T1", "dims": {}, "diff": 5.0,
         "isolated_to": {"lhs_ids": ["a1"], "rhs_ids": ["b1"]}, "detector_hits": [],
         "status": "needs_interpretation", "cluster_id": "c1"},
    ]}
    tie_results = {"ties": [{"tie_id": "T1", "tie_type": "x", "status": "rejected", "checked": 3, "matched": 0,
                              "within_tolerance": 0, "mismatched": 3, "one_sided": 0, "score": 0.0, "instances": []}],
                   "unmatched_measures": []}
    outcome_maps = {"x-001": {"resolution": None, "flag_type": "requires_more_information",
                               "flag_description": "need info", "client_question": "why?", "evidence": []}}
    agent_ids = {"x-001": "R-1"}
    recon_report, copy_out = operator.finalize(_case(), p3_case_all_transactions, {}, [], {"unmatched_measures": []}, tie_results,
                                                exceptions_doc, outcome_maps, agent_ids)
    records = {r["transaction_id"]: r for r in copy_out["records"]}
    assert records["a1"]["flag_type"] == "requires_more_information"
    assert records["a1"]["edit_log"][-1]["by"] == "agent:R-1"
    assert records["b1"]["flag_type"] == "requires_more_information"
    assert recon_report["summary"]["needs_human"] == 1
    assert len(recon_report["client_questions"]) == 1


def test_operator_auto_explained_attributed_to_operator():
    p3_case_all_transactions = {"records": []}
    exceptions_doc = {"exceptions": [
        {"exception_id": "x-001", "tie_id": "T1", "dims": {}, "diff": 0.01,
         "isolated_to": {"lhs_ids": [], "rhs_ids": []},
         "detector_hits": [{"detector": "rounding", "confidence": "high", "evidence": "e"}],
         "status": "auto_explained", "cluster_id": None},
    ]}
    tie_results = {"ties": [], "unmatched_measures": []}
    recon_report, _ = operator.finalize(_case(), p3_case_all_transactions, {}, [], {"unmatched_measures": []}, tie_results,
                                         exceptions_doc, {}, {})
    e = recon_report["exceptions"][0]
    assert e["by"] == "operator:p4"
    assert e["explained_by"] == "rounding"
    assert recon_report["summary"]["needs_human"] == 0


# ---------------------------------------------------------------------------
# End-to-end: mike-a degenerate single-file regression + immutability
# ---------------------------------------------------------------------------

def _load_real_case(case_id):
    import json
    case_dir = CASES_ROOT / case_id
    case = json.loads((case_dir / "case.json").read_text())
    case_all_transactions = json.loads((case_dir / "p3" / "6_case_all_transactions.json").read_text())
    formula_edges = json.loads((case_dir / "p2a2" / "5_formula_edges.json").read_text())
    case_shape = json.loads((case_dir / "p2a2" / "5_case_shape.json").read_text())
    return case, case_all_transactions, formula_edges, case_shape


def test_mike_a_degenerate_single_file_no_crash():
    if not (CASES_ROOT / "mike-a-2024" / "p3" / "6_case_all_transactions.json").exists():
        return  # real fixture not present in this checkout — skip gracefully
    case, cat_txns, fe, cs = _load_real_case("mike-a-2024")
    result = pipeline.run(case, cat_txns, fe, cs, backend="heuristic")
    assert result["planner"]["tie_plan"]["tie_instances"] == []
    assert len(result["planner"]["tie_plan"]["unmatched_measures"]) > 0
    assert result["tie_results"]["ties"] == []
    assert result["exceptions"]["exceptions"] == []
    assert result["recon_report"]["status"] == "recon_complete"
    assert result["recon_report"]["summary"]["needs_human"] == 0


def test_chua_end_to_end_no_crash_and_p3_immutable():
    p3_path = CASES_ROOT / "chua-a-2026-02" / "p3" / "6_case_all_transactions.json"
    if not p3_path.exists():
        return
    import json
    before = p3_path.read_text()
    case, cat_txns, fe, cs = _load_real_case("chua-a-2026-02")
    result = pipeline.run(case, cat_txns, fe, cs, backend="heuristic")
    assert p3_path.read_text() == before  # p4 never touches p3's own file
    assert result["recon_report"]["status"] == "recon_complete"
    # at least one genuine confirmed tie is expected from the real data
    assert any(t["status"] == "confirmed" for t in result["tie_results"]["ties"])


def test_prompt_purity_planner_inventory_has_no_values():
    facts = [_fact("a1", value=12345.67)]
    inv = planner.build_measure_inventory(facts)
    dumped = str(inv)
    assert "12345.67" not in dumped


def test_prompt_purity_subr_dispatch_has_no_bulk_values():
    # the dispatch packet itself carries only exception summaries (diff is a
    # single number already surfaced by §5, not a value dump) — values reach
    # Sub-R only through tool results, never the packet.
    exceptions_doc = {
        "exceptions": [{"exception_id": "x-001", "tie_id": "T1", "dims": {}, "diff": 5.0,
                         "isolated_to": {"lhs_ids": ["a"], "rhs_ids": ["b"]}, "detector_hits": [],
                         "status": "needs_interpretation", "cluster_id": "c1"}],
        "clusters": [{"cluster_id": "c1", "exception_ids": ["x-001"], "shared_signature": "x"}],
    }
    tie_results = {"ties": [{"tie_id": "T1", "tie_type": "x", "status": "rejected", "checked": 3, "matched": 0,
                              "within_tolerance": 0, "mismatched": 3, "one_sided": 0, "score": 0.0, "instances": [
                                  {"dims": {}, "lhs_value": 999.99, "rhs_value": 1.0, "diff": 998.99,
                                   "status": "mismatch", "explained_by": None, "lhs_ids": ["a"], "rhs_ids": ["b"],
                                   "lag_offset": 0}]}],
                   "unmatched_measures": []}
    packets = orchestrator.dispatch(_case(), exceptions_doc, tie_results, {"unmatched_measures": []})
    # tie_context strips the values-bearing instances array — packet stays value-free
    assert "instances" not in packets[0].tie_context["T1"]
