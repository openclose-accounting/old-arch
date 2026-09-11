"""test_space.py — `space()` (`plusminus-range` / recon-crux § 3).

Run: `python3 -m pytest backend/value_recon/tests/test_space.py -q`
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

from value_recon.space import space  # noqa: E402

PARAMS = {
    "columns": {"amount": {"file-001": "Amount", "file-002": "Total"},
               "date": {"file-001": "Date", "file-002": "Invoice Date"},
               "currency": {"file-001": "Ccy", "file-002": "Currency"},
               "counterparty": {"file-001": "Who", "file-002": "Who"}},
    "sum-and-compare": {"field": "amount", "delta-type": "absolute", "delta-range": 0.01},
    "match-exactly": ["currency"],
    "match-within-delta": {"date": {"delta-type": "days", "delta-range": 14}},
    "match-by-name": {"field": "counterparty"},
    "space-nearest": [1, 3, 10], "max-days-before": [3, 7, 14], "max-days-after": [3, 7, 14],
    "batch-size": 20,
}


def _row(tid, day, amount, ccy="USD", who=None):
    return {"transaction_id": tid, "file_id": "file-001", "sheet": "Sheet1", "source_row": 1,
            "columns": {"Amount": amount, "Date": f"2026-01-{day:02d}", "Ccy": ccy,
                       "Who": who}, "note": None, "edit_log": []}


def _cand(tid, day, amount, ccy="USD", who=None):
    return {"transaction_id": tid, "file_id": "file-002", "sheet": "Sheet1", "source_row": 1,
            "columns": {"Total": amount, "Invoice Date": f"2026-01-{day:02d}", "Currency": ccy,
                       "Who": who}, "note": None, "edit_log": []}


def test_no_date_is_refused():
    row = _row("a1111111", 1, 100)
    row["columns"]["Date"] = None
    out = space(row, 1, [], PARAMS, [])
    assert out == {"refused": "row has no date"}


def test_the_wall_excludes_a_different_exact_key():
    row = _row("a1111111", 5, 100, ccy="USD")
    others = [_cand("b1111111", 5, 100, ccy="EUR")]
    out = space(row, 3, others, PARAMS, [])
    assert out == []


def test_the_day_bound_excludes_rows_outside_it():
    row = _row("a1111111", 10, 100)
    far = _cand("b1111111", 10 + 20, 100)   # strike 1: +-3 days, 20 is well outside
    out = space(row, 1, [far], PARAMS, [])
    assert out == []
    # strike 3 widens to +-14 — still outside by 20 days
    out3 = space(row, 3, [far], PARAMS, [])
    assert out3 == []


def test_nearest_n_keeps_only_the_closest():
    row = _row("a1111111", 10, 100)
    near = _cand("b1111111", 11, 999)     # 1 day away
    far = _cand("b2222222", 12, 999)      # 2 days away
    # strike 1 -> nearest = 1
    out = space(row, 1, [far, near], PARAMS, [])
    assert [r["transaction_id"] for r in out] == ["b1111111"]


def test_same_name_row_is_kept_even_outside_nearest_n():
    row = _row("a1111111", 10, 100, who="Acme")
    near = _cand("b1111111", 11, 999, who="Someone Else")   # fills the nearest-1 slot
    named = _cand("b2222222", 13, 999, who="Acme")           # inside the day bound at strike 1 (+-3)
    out = space(row, 1, [near, named], PARAMS, [])
    ids = {r["transaction_id"] for r in out}
    assert ids == {"b1111111", "b2222222"}


def test_matched_rows_are_included_with_their_match_info():
    row = _row("a1111111", 10, 100)
    cand = _cand("b1111111", 11, 100)
    live = [{"id": "recon-001", "by_entity": "agent-recon-001",
            "members": [{"transaction_id": "a1111111", "side": "lhs"},
                        {"transaction_id": "b1111111", "side": "rhs"}]}]
    out = space(row, 1, [cand], PARAMS, live)
    assert len(out) == 1
    assert out[0]["match_id"] == "recon-001"
    assert out[0]["by_entity"] == "agent-recon-001"
    assert out[0]["match_members"] == live[0]["members"]


def test_an_unmatched_row_has_no_match_info():
    row = _row("a1111111", 10, 100)
    cand = _cand("b1111111", 11, 100)
    out = space(row, 1, [cand], PARAMS, [])
    assert out[0]["match_id"] is None and out[0]["match_members"] is None


def test_space_value_band_drops_implausible_amounts():
    params = dict(PARAMS)
    params["space-value-band"] = [0.5, 2.0]
    row = _row("a1111111", 10, 100)
    plausible = _cand("b1111111", 10, 150)     # 1.5x — inside [0.5, 2.0]
    implausible = _cand("b2222222", 10, 1000)  # 10x — outside
    out = space(row, 3, [plausible, implausible], params, [])
    assert {r["transaction_id"] for r in out} == {"b1111111"}


def test_space_value_band_skipped_when_either_amount_is_non_positive():
    """TEMPORARY(value-recon): the band is not applied when either amount is
    <= 0."""
    params = dict(PARAMS)
    params["space-value-band"] = [0.5, 2.0]
    row = _row("a1111111", 10, 0)
    cand = _cand("b1111111", 10, 1000)
    out = space(row, 3, [cand], params, [])
    assert {r["transaction_id"] for r in out} == {"b1111111"}
