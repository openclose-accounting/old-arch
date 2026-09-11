"""test_combos.py — Phase 3 step 1 pre-prepared combinations (`combos.py`).

Run: `python3 -m pytest backend/value_recon/tests/test_combos.py -q`
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

from value_recon.combos import prepare  # noqa: E402

PARAMS = {
    "columns": {"amount": {"file-001": "Amount", "file-002": "Total"},
               "date": {"file-001": "Date", "file-002": "Invoice Date"},
               "currency": {"file-001": "Ccy", "file-002": "Currency"}},
    "sum-and-compare": {"field": "amount", "delta-type": "absolute", "delta-range": 0.01},
    "match-exactly": ["currency"],
    "match-within-delta": {"date": {"delta-type": "days", "delta-range": 5}},
    "space-nearest": [50, 50, 50], "max-days-before": [5, 5, 5], "max-days-after": [5, 5, 5],
    "batch-size": 20,
}


def _lhs(tid, day, amount, ccy="USD"):
    return {"transaction_id": tid, "file_id": "file-001", "sheet": "Sheet1", "source_row": 1,
            "columns": {"Amount": amount, "Date": f"2026-01-{day:02d}", "Ccy": ccy},
            "note": None, "edit_log": []}


def _rhs(tid, day, amount, ccy="USD"):
    return {"transaction_id": tid, "file_id": "file-002", "sheet": "Sheet1", "source_row": 1,
            "columns": {"Total": amount, "Invoice Date": f"2026-01-{day:02d}", "Currency": ccy},
            "note": None, "edit_log": []}


def test_finds_500_equals_485_plus_15():
    rows = {
        "lhs": [_lhs("a1111111", 10, 500)],
        "rhs": [_rhs("b1111111", 10, 485), _rhs("b2222222", 10, 15),
               _rhs("b3333333", 10, 999)],   # a decoy that must not appear
    }
    combos = prepare(rows, PARAMS)
    assert len(combos) == 1
    c = combos[0]
    assert c["lhs"] == ["a1111111"]
    assert sorted(c["rhs"]) == ["b1111111", "b2222222"]
    assert c["total"] == 500.0


def test_finds_every_set_when_two_work():
    rows = {
        "lhs": [_lhs("a1111111", 10, 500)],
        "rhs": [_rhs("b1111111", 10, 485), _rhs("b2222222", 10, 15),
               _rhs("b3333333", 10, 300), _rhs("b4444444", 10, 200)],
    }
    combos = prepare(rows, PARAMS)
    sets = {tuple(sorted(c["rhs"])) for c in combos}
    assert sets == {("b1111111", "b2222222"), ("b3333333", "b4444444")}


def test_no_set_when_nothing_sums_close_enough():
    rows = {
        "lhs": [_lhs("a1111111", 10, 500)],
        "rhs": [_rhs("b1111111", 10, 100), _rhs("b2222222", 10, 100)],
    }
    combos = prepare(rows, PARAMS)
    assert combos == []


def test_single_candidate_rows_are_not_a_combo_of_one():
    """Phase 2 handles exact single-row matches; a combo needs 2+ members."""
    rows = {
        "lhs": [_lhs("a1111111", 10, 500)],
        "rhs": [_rhs("b1111111", 10, 500)],
    }
    combos = prepare(rows, PARAMS)
    assert combos == []


def test_searches_from_both_sides():
    rows = {
        "lhs": [_lhs("a1111111", 10, 300), _lhs("a2222222", 10, 200)],
        "rhs": [_rhs("b1111111", 10, 500)],
    }
    combos = prepare(rows, PARAMS)
    assert len(combos) == 1
    assert sorted(combos[0]["lhs"]) == ["a1111111", "a2222222"]
    assert combos[0]["rhs"] == ["b1111111"]


def test_the_wall_excludes_a_different_currency_from_the_pool():
    rows = {
        "lhs": [_lhs("a1111111", 10, 500)],
        "rhs": [_rhs("b1111111", 10, 485, ccy="EUR"), _rhs("b2222222", 10, 15)],
    }
    combos = prepare(rows, PARAMS)
    assert combos == []
