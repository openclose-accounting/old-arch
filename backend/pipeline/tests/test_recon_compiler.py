"""The symbolic -> coordinates compiler (`pipeline/recon_compiler.py`).

Run: `python3 -m pytest backend/pipeline/tests/test_recon_compiler.py -q`

The transactions here are synthetic but shaped exactly like the real ones —
including the two things that broke the first working version against live
data: a workbook that stores its dates as TEXT rather than as datetimes, and
rows whose `source_cell` is null.
"""

from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

from pipeline import recon_compiler as C  # noqa: E402

SS = "Sales Summary.xlsx"


def _txn(col, row, measure, period, *, file=SS, tab="Sheet1"):
    return {"measure": measure, "source_file_name": file, "source_tab": tab,
            "source_cell": None if col is None else f"{col}{row}",
            "dims": {"period": period}}


def _month(col, measure, *, start_row=9, days=28, file=SS, tab="Sheet1"):
    return [_txn(col, start_row + i, measure, f"2026-02-{i + 1:02d}", file=file, tab=tab)
            for i in range(days)]


class _FakeCellStore:
    """Columns as `{(role, sheet, column): {row: value}}`."""

    def __init__(self, columns):
        self.columns = columns

    def read_column(self, role, sheet, column, row_start, row_end):
        values = self.columns.get((role, sheet, column))
        if values is None:
            raise KeyError(column)
        return [{"addr": f"{column}{r}", "value": values.get(r)}
                for r in range(row_start, row_end + 1)]


# --- geometry ---------------------------------------------------------------

def test_a_measure_becomes_its_columns_and_row_range():
    """The whole premise: p2a2 already recorded where every extracted value
    came from, so a measure's coordinates are arithmetic over `source_cell`
    rather than something a model has to be trusted to know."""
    out = C.measure_cells(_month("AL", "clearing.card.visa"), filename=SS,
                          measure="clearing.card.visa")
    assert out["sheet"] == "Sheet1"
    assert out["columns"] == ["AL"]
    assert out["rows"] == {"start": 9, "end": 36}
    assert out["row_dates"][9] == "2026-02-01"


def test_rows_with_no_source_cell_are_skipped_not_counted():
    """42% of a real case has a null `source_cell` — a subtotal maps to no
    single cell. Those must not stretch the row range or the range covers rows
    the measure was never read from."""
    txns = _month("AL", "clearing.card.visa") + [
        _txn(None, 99, "clearing.card.visa", "2026-02-28")]
    out = C.measure_cells(txns, filename=SS, measure="clearing.card.visa")
    assert out["rows"]["end"] == 36, "the null-cell row must not extend the range"


def test_a_measure_on_two_sheets_is_reported_not_guessed():
    """Picking the bigger pile would point a tie at the wrong tab and nothing
    downstream would catch it, so ambiguity comes back as a reason."""
    txns = _month("E", "sales.cash", tab="CASH COLLECTION") + \
        _month("E", "sales.cash", tab="POS SALES REPORT")
    with pytest.raises(C.CompileError, match="appears on 2 sheets"):
        C.measure_cells(txns, filename=SS, measure="sales.cash")
    picked = C.measure_cells(txns, filename=SS, measure="sales.cash",
                             sheet="POS SALES REPORT")
    assert picked["sheet"] == "POS SALES REPORT"


def test_an_unknown_measure_says_which_one_and_where():
    with pytest.raises(C.CompileError, match="no transactions carry measure"):
        C.measure_cells(_month("AL", "clearing.card.visa"), filename=SS,
                        measure="sales.cash")


# --- the date column --------------------------------------------------------

def _dates(start_row=9, days=28, fmt=None):
    out = {}
    for i in range(days):
        day = dt.date(2026, 2, i + 1)
        out[start_row + i] = day if fmt is None else day.strftime(fmt)
    return out


def test_the_date_column_is_verified_against_the_transactions():
    """`source_cell` cannot name it — a date is a dimension, so no transaction
    is extracted from the date cell. It is found by checking candidates against
    the row->period map the transactions already carry."""
    cs = _FakeCellStore({("SS", "Sheet1", "A"): {r: "junk" for r in range(9, 37)},
                         ("SS", "Sheet1", "B"): _dates()})
    assert C.resolve_date_column(cs, "SS", "Sheet1", rows={"start": 9, "end": 36},
                                 row_dates={r: f"2026-02-{r - 8:02d}"
                                            for r in range(9, 37)}) == "B"


def test_a_text_date_column_in_day_first_format_still_resolves():
    """SPA stores `2/2/2026` as TEXT. The layout is not assumed from the
    client's locale — every candidate layout is tried and one wins only by
    agreeing with the transactions on every row it can be checked against."""
    cs = _FakeCellStore({("SS", "Sheet1", "B"): _dates(fmt="%-d/%-m/%Y")})
    assert C.resolve_date_column(cs, "SS", "Sheet1", rows={"start": 9, "end": 36},
                                 row_dates={r: f"2026-02-{r - 8:02d}"
                                            for r in range(9, 37)}) == "B"


def test_a_column_that_agrees_only_partly_is_rejected():
    """A column right about half the month is a coincidence, not a date column,
    and a day-grain tie aligned on it would compare the wrong days in silence."""
    partial = _dates()
    for row in list(partial)[14:]:
        partial[row] = dt.date(2020, 1, 1)
    cs = _FakeCellStore({("SS", "Sheet1", "B"): partial})
    with pytest.raises(C.CompileError, match="no column of"):
        C.resolve_date_column(cs, "SS", "Sheet1", rows={"start": 9, "end": 36},
                              row_dates={r: f"2026-02-{r - 8:02d}" for r in range(9, 37)})


def test_too_few_known_dates_to_identify_anything():
    cs = _FakeCellStore({("SS", "Sheet1", "B"): _dates()})
    with pytest.raises(C.CompileError, match="too few"):
        C.resolve_date_column(cs, "SS", "Sheet1", rows={"start": 9, "end": 36},
                              row_dates={9: "2026-02-01"})


# --- whole recons -----------------------------------------------------------

@pytest.fixture()
def case():
    """Two files, four measures, and a CellStore that knows both date columns."""
    txns = (_month("T", "sales.cash")
            + _month("AL", "clearing.card.visa")
            + _month("Z", "clearing.card.master")
            + _month("E", "sales.cash", file="Cash In Hand.xlsx", tab="CASH COLLECTION")
            + _month("P", "clearing.card.visa", file="Payment Analysis.xlsx")
            + _month("H", "clearing.card.master", file="Payment Analysis.xlsx"))
    roles = {"SS": SS, "CIH": "Cash In Hand.xlsx", "SPA": "Payment Analysis.xlsx"}
    cs = _FakeCellStore({("SS", "Sheet1", "B"): _dates(),
                         ("SPA", "Sheet1", "B"): _dates(fmt="%-d/%-m/%Y"),
                         ("CIH", "CASH COLLECTION", "A"): _dates()})
    return {"transactions": txns, "roles": roles, "cellstore": cs}


def test_ai_simple_compiles_to_the_shape_the_pack_hand_writes(case):
    spec = C.compile_recon(None, "c", kind="ai_simple", about="cash <-> cash book",
                           relationship_type="cash<->cash_book",
                           lhs={"role": "SS", "measures": ["sales.cash"]},
                           rhs={"role": "CIH", "measures": ["sales.cash"]}, **case)
    assert spec["sheets"] == ["SS!Sheet1", "CIH!CASH COLLECTION"]
    assert spec["tie"]["lhs"] == {"file": "SS", "sheet": "Sheet1", "columns": ["T"],
                                  "rows": {"start": 9, "end": 36}, "date_column": "B"}
    assert spec["tie"]["rhs"]["date_column"] == "A"


def test_a_composite_side_declares_what_it_sums(case):
    """Several measures on one side means they are summed before comparison.
    Without `combine` the executor would compare against only one of them."""
    spec = C.compile_recon(None, "c", kind="ai_composite_paired", about="card-credit",
                           composite_day_match_min=0.9,
                           lhs={"role": "SS", "measures": ["clearing.card.visa",
                                                           "clearing.card.master"]},
                           rhs={"role": "SPA", "measures": ["clearing.card.visa",
                                                            "clearing.card.master"]},
                           **case)
    lhs = spec["tie"]["lhs"]
    assert lhs["columns"] == ["AL", "Z"] and lhs["combine"] == ["AL", "Z"]
    assert spec["tie"]["composite_day_match_min"] == 0.9


def test_per_tender_pairs_each_measure_column_to_column(case):
    spec = C.compile_recon(None, "c", kind="per_tender", about="SS <-> SPA",
                           lhs={"role": "SS"}, rhs={"role": "SPA"},
                           tenders=["clearing.card.visa", "clearing.card.master"], **case)
    assert spec["per_tender"]["tenders"] == {"VISA": ["AL", "P"], "MASTER": ["Z", "H"]}
    assert spec["per_tender"]["lhs"]["row_start"] == 9


def test_a_cross_recon_needs_members_and_never_opens_a_workbook(case):
    spec = C.compile_recon(None, "c", kind="cross_recon", about="cross-tie escalation",
                           members=["recon-004", "recon-005"], **case)
    assert spec["members"] == ["recon-004", "recon-005"] and spec["sheets"] == []
    with pytest.raises(C.CompileError, match="needs `members`"):
        C.compile_recon(None, "c", kind="cross_recon", about="x", **case)


def test_the_two_kinds_that_cannot_be_derived_say_why(case):
    """A refusal the model can act on, not an unexplained rejection. These
    leave `_UNCOMPILABLE` when the compiler learns to derive them."""
    for kind in ("lag", "internal_consistency"):
        with pytest.raises(C.CompileError, match="cannot be compiled"):
            C.compile_recon(None, "c", kind=kind, about="x", **case)


def test_a_role_the_case_does_not_have_is_named(case):
    with pytest.raises(C.CompileError, match="no document matching role 'CCR'"):
        C.compile_recon(None, "c", kind="ai_simple", about="x",
                        lhs={"role": "SS", "measures": ["sales.cash"]},
                        rhs={"role": "CCR", "measures": ["sales.cash"]}, **case)


def test_one_side_may_not_straddle_two_sheets(case):
    """Two measures on different tabs are not one side of one comparison."""
    case["transactions"] = case["transactions"] + _month(
        "Q", "sales.card", tab="Other Tab")
    with pytest.raises(C.CompileError, match="spans sheets"):
        C.compile_recon(None, "c", kind="ai_composite_paired", about="x",
                        lhs={"role": "SS", "measures": ["sales.cash", "sales.card"]},
                        rhs={"role": "CIH", "measures": ["sales.cash"]}, **case)


# --- roll-ups ---------------------------------------------------------------

def test_a_subtotal_row_never_widens_the_range():
    """The bug this exists to prevent, found on real data: `SS!T37` is a
    `subtotal` and `T38` a `grand_total`, both labelled `clearing.cash` like
    the 28 day rows above. Taking min..max over everything gave rows 9-38, so
    the side would have summed the month AND the month's own total — roughly
    double, silently. `build_measure_inventory` already filters these."""
    txns = _month("T", "clearing.cash") + [
        {**_txn("T", 37, "clearing.cash", None), "flag_type": "subtotal"},
        {**_txn("T", 38, "clearing.cash", None), "flag_type": "grand_total"},
    ]
    out = C.measure_cells(txns, filename=SS, measure="clearing.cash")
    assert out["rows"] == {"start": 9, "end": 36}, "the roll-ups must be excluded"


def test_an_unflagged_total_below_the_last_day_does_not_extend_the_range():
    """Not every total is flagged. One carrying the measure but NO period sits
    below the last real day and holds the sum of the rows above it, so the
    dated block is what bounds the range."""
    txns = _month("F", "clearing.cash") + [_txn("F", 37, "clearing.cash", None)]
    out = C.measure_cells(txns, filename=SS, measure="clearing.cash")
    assert out["rows"]["end"] == 36


def test_an_interior_row_without_a_period_is_still_inside_the_range():
    """Clamping the ENDS is not filtering the middle — a gap day inside the
    month stays covered, or the range would skip real data."""
    txns = _month("T", "clearing.cash") + [_txn("T", 20, "clearing.cash", None)]
    out = C.measure_cells(txns, filename=SS, measure="clearing.cash")
    assert out["rows"] == {"start": 9, "end": 36}
