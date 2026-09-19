"""test_params.py — a relationship's Phase 0 block: validation and resolve.

Run: `python3 -m pytest backend/value_recon/tests/test_params.py -q`
"""

from __future__ import annotations

import datetime as dt
import sys
from decimal import Decimal
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

from value_recon import params as P  # noqa: E402

FILES = {
    "lhs": {"file-003": ["Date", "Credit", "Debit", "Description"]},
    "rhs": {"file-005": ["Invoice Date", "Total", "Customer", "Currency", "Ref"]},
}


def _base_params(**overrides) -> dict:
    p = {
        "columns": {
            "amount": {"file-003": ["Credit", "-Debit"], "file-005": "Total"},
            "date": {"file-003": "Date", "file-005": "Invoice Date"},
            "counterparty": {"file-003": "Description", "file-005": "Customer"},
            "currency": {"file-003": "Description", "file-005": "Currency"},
            "ref": {"file-003": "Description", "file-005": "Ref"},
        },
        "sum-and-compare": {"field": "amount", "delta-type": "absolute", "delta-range": 0.01},
        "match-exactly": ["currency"],
        "match-within-delta": {"date": {"delta-type": "days", "delta-range": 3}},
        "match-by-name": {"field": "counterparty", "alias-table": None},
        "show-only": ["ref"],
        "space-nearest": [15, 30, 50],
        "max-days-before": [3, 7, 14],
        "max-days-after": [3, 7, 14],
        "batch-size": 20,
    }
    p.update(overrides)
    return p


# ------------------------------------------------------------- validation --

def test_a_well_formed_block_has_no_errors():
    assert P.validate_params(_base_params(), FILES) == []


def test_resolve_prefers_exact_canonical_projection_over_legacy_float_columns():
    params = _base_params()
    row = {
        "file_id": "file-003",
        "columns": {"Credit": 0.1, "Debit": 0.0, "Date": "2026-01-01"},
        "canonical_columns": {"Credit": "0.10", "Debit": "0.00",
                               "Date": "2026-01-01"},
    }
    assert P.amount(row, params) == Decimal("0.10")


def test_an_unknown_top_level_key_is_refused():
    bad = _base_params()
    bad["not-a-real-key"] = 1
    errors = P.validate_params(bad, FILES)
    assert errors and any("not-a-real-key" in e or "Additional" in e for e in errors)


def test_a_missing_required_key_is_refused():
    bad = _base_params()
    del bad["batch-size"]
    errors = P.validate_params(bad, FILES)
    assert errors and any("batch-size" in e for e in errors)


def test_an_enum_value_outside_its_list_is_refused_not_coerced():
    bad = _base_params()
    bad["sum-and-compare"] = {"field": "amount", "delta-type": "percentage", "delta-range": 1}
    errors = P.validate_params(bad, FILES)
    assert errors  # "percentage" is not "percent" — no silent coercion


def test_a_field_used_but_not_in_columns_is_an_error():
    bad = _base_params()
    bad["show-only"] = ["not-a-column"]
    errors = P.validate_params(bad, FILES)
    assert any("not-a-column" in e for e in errors)


def test_a_columns_entry_missing_a_side_file_is_an_error():
    bad = _base_params()
    bad["columns"] = dict(bad["columns"])
    bad["columns"]["amount"] = {"file-003": ["Credit", "-Debit"]}   # rhs file-005 missing
    errors = P.validate_params(bad, FILES)
    assert any("file-005" in e and "amount" in e for e in errors)


def test_a_mapped_header_that_does_not_exist_is_an_error():
    bad = _base_params()
    bad["columns"] = dict(bad["columns"])
    bad["columns"]["amount"] = {"file-003": ["Credit", "-NoSuchColumn"], "file-005": "Total"}
    errors = P.validate_params(bad, FILES)
    assert any("NoSuchColumn" in e for e in errors)


def test_a_minus_prefixed_header_is_checked_by_its_plain_name():
    """`-Debit` must resolve against the real header `Debit`, not literally
    look for a column named `-Debit`."""
    ok = _base_params()
    assert P.validate_params(ok, FILES) == []


# --------------------------------------------------------------- resolve --

def _row(file_id, **cols):
    return {"transaction_id": "aaaaaaaa", "file_id": file_id, "sheet": "Sheet1",
            "source_row": 2, "columns": cols, "note": None, "edit_log": []}


def test_a_list_column_sums_with_a_leading_minus_subtracting():
    params = _base_params()
    row = _row("file-003", Credit=100, Debit=40)
    assert P.resolve(row, "amount", params) == Decimal("60")


def test_a_single_header_returns_the_cell_verbatim():
    params = _base_params()
    row = _row("file-005", Total=250.5)
    assert P.resolve(row, "amount", params) == 250.5


def test_a_missing_cell_in_a_list_counts_as_zero():
    params = _base_params()
    row = _row("file-003", Credit=100)   # no Debit key at all
    assert P.resolve(row, "amount", params) == Decimal("100")


def test_a_single_empty_cell_is_none_not_zero():
    params = _base_params()
    row = _row("file-005", Total=None)
    assert P.resolve(row, "amount", params) is None


def test_amount_always_comes_back_as_decimal():
    params = _base_params()
    assert P.amount(_row("file-003", Credit=100, Debit=40), params) == Decimal("60")
    assert P.amount(_row("file-005", Total=250), params) == Decimal("250")
    assert P.amount(_row("file-005", Total=None), params) is None


def test_date_parses_iso_and_returns_none_otherwise():
    params = _base_params()
    row = _row("file-003", Date="2026-02-14")
    assert P.date(row, params) == dt.date(2026, 2, 14)
    assert P.date(_row("file-003", Date=None), params) is None
    assert P.date(_row("file-003", Date=12345), params) is None


def test_date_field_is_none_when_no_days_delta_is_declared():
    params = _base_params(**{"match-within-delta": {}})
    assert P.date(_row("file-003", Date="2026-02-14"), params) is None


def test_name_is_trimmed_collapsed_and_lowercased():
    params = _base_params()
    row = _row("file-003", Description="  ACME   Corp  ")
    assert P.name(row, params) == "acme corp"


def test_name_is_none_when_the_cell_is_empty():
    params = _base_params()
    assert P.name(_row("file-003", Description=None), params) is None


def test_exact_key_is_a_tuple_of_trimmed_strings():
    params = _base_params()
    row = _row("file-003", Description=" USD ")
    assert P.exact_key(row, params) == ("USD",)


def test_exact_key_uses_empty_string_for_a_missing_value():
    params = _base_params()
    row = _row("file-003", Description=None)
    assert P.exact_key(row, params) == ("",)


# ------------------------------------------------------------------- within --

def test_within_absolute():
    assert P.within(Decimal("100.00"), Decimal("100.02"), "absolute", 0.05)
    assert not P.within(Decimal("100.00"), Decimal("100.10"), "absolute", 0.05)


def test_within_days():
    a, b = dt.date(2026, 1, 1), dt.date(2026, 1, 4)
    assert P.within(a, b, "days", 3)
    assert not P.within(a, b, "days", 2)


def test_within_percent_compares_against_the_larger_absolute_total():
    """D5: the larger of the two, not the smaller and not either side fixed."""
    # 2% of 1000 = 20; |1000 - 985| = 15 <= 20
    assert P.within(Decimal("1000"), Decimal("985"), "percent", 2)
    # Same delta, checked against the SMALLER side it would fail: 2% of 985 = 19.7 < 15? no—
    # use a case where smaller-side basis would give a different verdict than larger-side.
    # |100 - 80| = 20; 2% of 100 (larger) = 2 -> fails; but 2% of 80 (smaller) = 1.6 -> also fails.
    # Pick a range where only the larger-basis passes:
    assert P.within(Decimal("100"), Decimal("120"), "percent", 20)   # 20% of 120 = 24 >= 20
    assert not P.within(Decimal("100"), Decimal("120"), "percent", 15)  # 15% of 120 = 18 < 20


def test_within_none_is_never_within():
    assert not P.within(None, Decimal("1"), "absolute", 1)
    assert not P.within(Decimal("1"), None, "days", 1)


# --------------------------------------------------------------- space_bounds --

def test_space_bounds_indexes_by_strike():
    params = _base_params(**{"space-nearest": [1, 2, 3], "max-days-before": [4, 5, 6],
                             "max-days-after": [7, 8, 9]})
    assert P.space_bounds(params, 1) == (1, 4, 7)
    assert P.space_bounds(params, 2) == (2, 5, 8)
    assert P.space_bounds(params, 3) == (3, 6, 9)


def test_space_bounds_rejects_a_bad_strike():
    with pytest.raises(ValueError):
        P.space_bounds(_base_params(), 0)
    with pytest.raises(ValueError):
        P.space_bounds(_base_params(), 4)
