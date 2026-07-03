"""Fixture-driven tests — mirror the p2a-task.md edge-case checklist.

Builds small in-memory `p1_clean` dicts (mimicking p1's 4_clean.json `data`
tree) and asserts on extract_shape / init_position_map / pipeline.run. Run:
`python tests/test_pipeline.py` or `python -m pytest`.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from shape_board.extract_shape import extract_shape          # noqa: E402
from shape_board.pipeline import run                          # noqa: E402
from shape_board.position_map import CollisionError, init_position_map  # noqa: E402


def _clean(data, file="mike-a.xlsx"):
    return {"file": file, "phase": "4_clean", "data": data}


# --- bare-number leaf --------------------------------------------------------

def test_bare_number_leaf_one_record_path_below_tab():
    clean = _clean({"Income": {"INCOME": {"SOCIAL_SECURITY": 0, "TOTAL": 100}}})
    _, leaves = extract_shape(clean)
    assert leaves == [("Income", "INCOME.SOCIAL_SECURITY"), ("Income", "INCOME.TOTAL")]
    records = init_position_map(leaves, "mike-a", "mike-a.xlsx")
    assert len(records) == 2
    assert records[0].source_tab == "Income"
    assert records[0].source_infile_path == "INCOME.SOCIAL_SECURITY"
    assert records[0].board_position is None
    assert records[0].edit_log == []


# --- promoted single-row titleless leaf --------------------------------------

def test_promoted_orphan_total_no_table_segment():
    clean = _clean({"Expenses": {"TOTAL RENTAL PROPERTY EXPENSES": 9519.94}})
    tree, leaves = extract_shape(clean)
    assert leaves == [("Expenses", "TOTAL_RENTAL_PROPERTY_EXPENSES")]
    assert tree["Expenses"]["TOTAL_RENTAL_PROPERTY_EXPENSES"] is None


# --- id collision -------------------------------------------------------------

def test_two_labels_same_token_collision_surfaced():
    # "Rent, Jan" and "Rent Jan" both normalize to "Rent_Jan"
    clean = _clean({"Income": {"INCOME": {"Rent, Jan": 1, "Rent Jan": 2}}})
    _, leaves = extract_shape(clean)
    try:
        init_position_map(leaves, "mike-a", "mike-a.xlsx")
    except CollisionError:
        return
    raise AssertionError("expected CollisionError on normalized-token collision")


# --- idempotent ids ------------------------------------------------------------

def test_rerun_same_input_identical_transaction_ids():
    clean = _clean({"Income": {"INCOME": {"SOCIAL_SECURITY": 0}}})
    _, pm1, board1 = run(clean, "mike-a", 2024, "individual", "ID")
    _, pm2, board2 = run(clean, "mike-a", 2024, "individual", "ID")
    assert [r.transaction_id for r in pm1] == [r.transaction_id for r in pm2]
    assert board1.columns["unassigned"] == board2.columns["unassigned"]


# --- multi-de-var (dict) leaf --------------------------------------------------

def test_multi_de_var_leaf_one_record_per_de_var():
    clean = _clean({"S": {"PL": {"Revenue": {"Budget": 100, "Actual": 90}}}})
    _, leaves = extract_shape(clean)
    assert leaves == [("S", "PL.Revenue.Budget"), ("S", "PL.Revenue.Actual")]
    records = init_position_map(leaves, "mike-a", "mike-a.xlsx")
    assert len(records) == 2
    assert {r.transaction_id for r in records} == {r.transaction_id for r in records}  # distinct ids
    assert len({r.transaction_id for r in records}) == 2


# --- empty tab / empty sheet ---------------------------------------------------

def test_empty_tab_no_phantom_records():
    clean = _clean({"Income": {}, "Expenses": {"RENTAL": {}}})
    tree, leaves = extract_shape(clean)
    assert leaves == []
    assert tree == {"Income": {}, "Expenses": {"RENTAL": []}}
    _, pm, board = run(clean, "mike-a", 2024, "individual", "ID")
    assert pm == []
    assert board.columns == {"unassigned": [], "flagged": [], "skip": []}


# --- state: null entity --------------------------------------------------------

def test_state_null_carried_through():
    clean = _clean({"Income": {"INCOME": {"SOCIAL_SECURITY": 0}}})
    shape, _, _ = run(clean, "acme-corp", 2024, "s_corp", None)
    assert shape.state is None


# --- no value ever reaches shape.json ------------------------------------------

def test_no_value_in_shape_across_all_fixtures():
    fixtures = [
        {"Income": {"INCOME": {"SOCIAL_SECURITY": 0, "TOTAL": 100}}},
        {"Expenses": {"TOTAL RENTAL PROPERTY EXPENSES": 9519.94}},
        {"S": {"PL": {"Revenue": {"Budget": 100, "Actual": 90}}}},
        {"Income": {}, "Expenses": {"RENTAL": {}}},
    ]
    for data in fixtures:
        shape, _, _ = run(_clean(data), "mike-a", 2024, "individual", "ID")
        _assert_no_numbers(shape.tree)


def _assert_no_numbers(node):
    if isinstance(node, dict):
        for v in node.values():
            _assert_no_numbers(v)
    elif isinstance(node, list):
        for v in node:
            assert isinstance(v, str)
    else:
        assert node is None


if __name__ == "__main__":
    import traceback

    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    passed = 0
    for fn in fns:
        try:
            fn()
            print(f"  PASS  {fn.__name__}")
            passed += 1
        except Exception:
            print(f"  FAIL  {fn.__name__}")
            traceback.print_exc()
    print(f"\n{passed}/{len(fns)} passed")
    sys.exit(0 if passed == len(fns) else 1)
