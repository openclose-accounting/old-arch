"""test_rows.py — a table p1 found, turned into transaction rows (`rows.py`).

Run: `python3 -m pytest backend/pipeline/tests/test_rows.py -q`

Two kinds of input: the real p1 output for `chua-a-2026-02` (proves the
range-expansion reading of `data_rows` against real, AI-produced schemas —
see `rows.py`'s module docstring), and small synthetic fidelity/schema dicts
shaped exactly like `sheet_extractor.pipeline.phases()`'s output, for the
column-naming edge cases a four-file real case does not happen to exercise
(a blank header, a header repeated across two axes).
"""

from __future__ import annotations

import json
import sys
from decimal import Decimal
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

from pipeline.rows import RowBuildError, build_rows  # noqa: E402

CASE = "chua-a-2026-02"
P1_DIR = ROOT / "tests" / "fixtures" / "cases" / CASE / "p1"


def _load(dirname: str) -> tuple[dict, dict]:
    d = P1_DIR / dirname
    fidelity = json.loads((d / "1_fidelity.json").read_text())
    schema = json.loads((d / "2_schema.json").read_text())
    return fidelity, schema


def _cell(value, ctype="text", **kw):
    return {"address": None, "value": value, "type": ctype, **kw}


def _fidelity(sheet: str, cells: dict, hidden_rows: list[int] | None = None) -> dict:
    return {"sheets": {sheet: {"sheet": sheet, "cells": cells,
                               "hidden_rows": hidden_rows or [], "hidden_cols": []}}}


def _schema(sheet: str, tables: list[dict]) -> dict:
    return {"sheets": [{"sheet": sheet, "status": "ok",
                        "schema": {"sheet": sheet, "table_count": len(tables),
                                   "tables": tables, "refused": False}}]}


# ------------------------------------------------------------ real fixtures --

FIXTURE_DIRS = sorted(p.name for p in P1_DIR.iterdir())


@pytest.mark.parametrize("dirname", FIXTURE_DIRS)
def test_rows_are_built_from_every_real_fixture(dirname):
    fidelity, schema = _load(dirname)
    rows = build_rows(CASE, "file-001", fidelity, schema)
    assert rows, f"{dirname}: no rows built"
    for r in rows:
        assert r["file_id"] == "file-001"
        assert r["source_row"] >= 1
        assert r["note"] is None and r["edit_log"] == []
        assert isinstance(r["columns"], dict) and r["columns"]


def test_no_duplicate_transaction_ids_across_the_case():
    seen = set()
    for i, dirname in enumerate(FIXTURE_DIRS, start=1):
        fidelity, schema = _load(dirname)
        rows = build_rows(CASE, f"file-{i:03d}", fidelity, schema)
        ids = {r["transaction_id"] for r in rows}
        assert len(ids) == len(rows), f"{dirname}: a collision within one file"
        assert not (ids & seen), f"{dirname}: id collides with an earlier file"
        seen |= ids


def test_dates_come_back_iso_not_the_stores_own_format():
    fidelity, schema = _load("r_chua-a-Sales-Summary-Feb'26")
    rows = build_rows(CASE, "file-001", fidelity, schema)
    dated = [r for r in rows if isinstance(r["columns"].get("Business Date"), str)
             and r["columns"]["Business Date"][:1].isdigit()]
    assert dated, "no dated row found"
    for r in dated:
        v = r["columns"]["Business Date"]
        assert len(v) == 10 and v[4] == "-" and v[7] == "-", v


def test_transaction_id_is_stable_and_content_derived():
    fidelity, schema = _load("r_chua-a-Sales-Summary-Feb'26")
    a = build_rows(CASE, "file-001", fidelity, schema)
    b = build_rows(CASE, "file-001", fidelity, schema)
    assert a == b, "the same input must build the same rows"


def test_header_row_stays_out_of_the_data_rows():
    """Row 7 (the header) is outside `data_rows`'s B9..B38 span — never
    extracted as if it were a transaction."""
    fidelity, schema = _load("r_chua-a-Sales-Summary-Feb'26")
    rows = build_rows(CASE, "file-001", fidelity, schema)
    assert all(r["source_row"] != 7 for r in rows)
    assert {r["source_row"] for r in rows} == set(range(9, 39))


def test_exact_projection_has_no_float_authority():
    cells = {
        "A1": _cell("Date"), "B1": _cell("Amount"),
        "A9": _cell("2026-01-01", "date"), "B9": _cell(0.3, "number"),
    }
    table = {"ind_var": {"header_cells": ["A1"]},
             "de_vars": [{"header_cells": ["B1"]}], "data_rows": ["A9"]}
    row = build_rows("case-x", "file-001", _fidelity("Sheet1", cells),
                     _schema("Sheet1", [table]))[0]
    assert isinstance(row["columns"]["Amount"], float)  # legacy UI projection
    assert row["canonical_columns"]["Amount"] == Decimal("0.3")


def test_exact_projection_reads_numeric_text_without_binary_float_round_trip():
    cells = {
        "A1": _cell("Date"), "B1": _cell("Amount"),
        "A9": _cell("2026-01-01", "date"),
        "B9": _cell("0.10", "text", is_text_number=True),
    }
    table = {"ind_var": {"header_cells": ["A1"]},
             "de_vars": [{"header_cells": ["B1"]}], "data_rows": ["A9"]}
    row = build_rows("case-x", "file-001", _fidelity("Sheet1", cells),
                     _schema("Sheet1", [table]))[0]
    assert row["columns"]["Amount"] == 0.1  # compatibility projection
    assert row["canonical_columns"]["Amount"] == Decimal("0.10")
    assert not isinstance(row["canonical_columns"]["Amount"], float)


# --------------------------------------------------------- header-naming rules --

def test_blank_header_falls_back_to_the_column_letter():
    cells = {
        "A1": _cell("Date"), "B1": None,   # B's header cell simply has no text
        "A9": _cell("2026-01-01", "date"), "B9": _cell(100, "number"),
        "A10": _cell("2026-01-02", "date"), "B10": _cell(200, "number"),
    }
    cells = {k: v for k, v in cells.items() if v is not None}
    table = {
        "ind_var": {"header_cells": ["A1"]},
        "de_vars": [{"header_cells": ["B1"]}],   # B1 not in `cells` -> blank text
        "data_rows": ["A9", "A10"],
    }
    rows = build_rows("case-x", "file-001", _fidelity("Sheet1", cells),
                      _schema("Sheet1", [table]))
    assert len(rows) == 2
    assert set(rows[0]["columns"]) == {"Date", "B"}
    assert rows[0]["columns"]["B"] == 100


def test_a_header_repeated_across_axes_disambiguates_by_column():
    cells = {
        "A1": _cell("Key"), "B1": _cell("Amount"), "C1": _cell("Amount"),
        "A9": _cell("k1"), "B9": _cell(10, "number"), "C9": _cell(20, "number"),
    }
    table = {
        "ind_var": {"header_cells": ["A1"]},
        "de_vars": [{"header_cells": ["B1"]}, {"header_cells": ["C1"]}],
        "data_rows": ["A9"],
    }
    rows = build_rows("case-x", "file-001", _fidelity("Sheet1", cells),
                      _schema("Sheet1", [table]))
    assert len(rows) == 1
    assert rows[0]["columns"] == {"Key": "k1", "Amount (B)": 10, "Amount (C)": 20}


def test_stacked_header_uses_the_leaf_layer():
    """`header_cells` is top-layer-first, leaf-last (`models.py`) — the leaf's
    text names the column, not the layer above it."""
    cells = {
        "B5": _cell("Tender"), "B7": _cell("VISA"),
        "A7": _cell("Date"),
        "A9": _cell("2026-01-01", "date"), "B9": _cell(50, "number"),
    }
    table = {
        "ind_var": {"header_cells": ["A7"]},
        "de_vars": [{"header_cells": ["B5", "B7"]}],
        "data_rows": ["A9"],
    }
    rows = build_rows("case-x", "file-001", _fidelity("Sheet1", cells),
                      _schema("Sheet1", [table]))
    assert rows[0]["columns"] == {"Date": "2026-01-01", "VISA": 50}


# ------------------------------------------------------------- cell addresses --

def test_cell_addrs_names_the_column_letter_each_value_came_from():
    cells = {
        "A1": _cell("Date"), "B1": _cell("Amount"),
        "A9": _cell("2026-01-01", "date"), "B9": _cell(10, "number"),
    }
    table = {"ind_var": {"header_cells": ["A1"]}, "de_vars": [{"header_cells": ["B1"]}],
             "data_rows": ["A9"]}
    rows = build_rows("case-x", "file-001", _fidelity("Sheet1", cells),
                      _schema("Sheet1", [table]))
    assert rows[0]["cell_addrs"] == {"Date": "A9", "Amount": "B9"}


def test_cell_addrs_covers_a_column_blank_on_this_row_too():
    """A row missing one column's value still names where that column WOULD
    have been read from — `values[name]` can be `None`, but the address is a
    property of the column/row, not of whether a value happened to land."""
    cells = {
        "A1": _cell("Date"), "B1": _cell("Amount"),
        "A9": _cell("2026-01-01", "date"), "B9": _cell(None, "empty"),
    }
    table = {"ind_var": {"header_cells": ["A1"]}, "de_vars": [{"header_cells": ["B1"]}],
             "data_rows": ["A9"]}
    rows = build_rows("case-x", "file-001", _fidelity("Sheet1", cells),
                      _schema("Sheet1", [table]))
    assert rows[0]["cell_addrs"] == {"Date": "A9", "Amount": "B9"}


# ------------------------------------------------------------------- filters --

def test_hidden_rows_are_skipped():
    cells = {
        "A1": _cell("Date"), "B1": _cell("Amount"),
        "A9": _cell("2026-01-01", "date"), "B9": _cell(10, "number"),
        "A10": _cell("2026-01-02", "date"), "B10": _cell(20, "number"),
    }
    table = {"ind_var": {"header_cells": ["A1"]}, "de_vars": [{"header_cells": ["B1"]}],
             "data_rows": ["A9", "A10"]}
    rows = build_rows("case-x", "file-001", _fidelity("Sheet1", cells, hidden_rows=[10]),
                      _schema("Sheet1", [table]))
    assert [r["source_row"] for r in rows] == [9]


def test_a_row_empty_in_every_mapped_column_is_skipped():
    cells = {
        "A1": _cell("Date"), "B1": _cell("Amount"),
        "A9": _cell("2026-01-01", "date"), "B9": _cell(10, "number"),
        # row 10: nothing at all under either mapped column
        "A11": _cell("2026-01-03", "date"), "B11": _cell(30, "number"),
    }
    table = {"ind_var": {"header_cells": ["A1"]}, "de_vars": [{"header_cells": ["B1"]}],
             "data_rows": ["A9", "A11"]}
    rows = build_rows("case-x", "file-001", _fidelity("Sheet1", cells),
                      _schema("Sheet1", [table]))
    assert [r["source_row"] for r in rows] == [9, 11]


# ----------------------------------------------------------------- value types --

def test_a_text_number_has_its_thousands_separator_stripped():
    cells = {
        "A1": _cell("Date"), "B1": _cell("Amount"),
        "A9": _cell("2026-01-01", "date"),
        "B9": _cell("62,087.00", "text", is_text_number=True),
    }
    table = {"ind_var": {"header_cells": ["A1"]}, "de_vars": [{"header_cells": ["B1"]}],
             "data_rows": ["A9"]}
    rows = build_rows("case-x", "file-001", _fidelity("Sheet1", cells),
                      _schema("Sheet1", [table]))
    assert rows[0]["columns"]["Amount"] == 62087.0


def test_empty_cell_type_is_null_not_the_column_missing():
    cells = {
        "A1": _cell("Date"), "B1": _cell("Amount"),
        "A9": _cell("2026-01-01", "date"), "B9": _cell(None, "empty"),
    }
    table = {"ind_var": {"header_cells": ["A1"]}, "de_vars": [{"header_cells": ["B1"]}],
             "data_rows": ["A9"]}
    rows = build_rows("case-x", "file-001", _fidelity("Sheet1", cells),
                      _schema("Sheet1", [table]))
    assert rows[0]["columns"] == {"Date": "2026-01-01", "Amount": None}


# ------------------------------------------------------------------ collisions --

def test_two_tables_sharing_a_source_row_is_an_error():
    cells = {
        "A1": _cell("Date"), "B1": _cell("Amount"),
        "D1": _cell("Date2"), "E1": _cell("Amount2"),
        "A9": _cell("2026-01-01", "date"), "B9": _cell(10, "number"),
        "D9": _cell("2026-02-01", "date"), "E9": _cell(20, "number"),
    }
    t1 = {"ind_var": {"header_cells": ["A1"]}, "de_vars": [{"header_cells": ["B1"]}],
          "data_rows": ["A9"]}
    t2 = {"ind_var": {"header_cells": ["D1"]}, "de_vars": [{"header_cells": ["E1"]}],
          "data_rows": ["D9"]}
    with pytest.raises(RowBuildError, match="both claim source row"):
        build_rows("case-x", "file-001", _fidelity("Sheet1", cells),
                  _schema("Sheet1", [t1, t2]))
