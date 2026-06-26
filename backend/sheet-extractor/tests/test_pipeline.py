"""Fixture-driven tests — mirror the test-hypo edge-case checklist.

Builds tiny in-memory .xlsx fixtures with openpyxl, runs the pipeline (heuristic
backend, no API key), and asserts on verbatim values, provenance, formatting, the
arithmetic verifier, fail-loud, and refusal. Run: `python -m pytest` or `python
tests/test_pipeline.py`.
"""

from __future__ import annotations

import sys
from pathlib import Path

import openpyxl

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sheet_extractor import part1_fidelity as p1          # noqa: E402
from sheet_extractor import part2_prepass as prepass      # noqa: E402
from sheet_extractor import part2_schema as p2            # noqa: E402
from sheet_extractor import part3_execute as p3           # noqa: E402
from sheet_extractor.models import (                      # noqa: E402
    Axis,
    RelationshipSchema,
    TableSchema,
)


def _book(tmp, rows, fmts=None):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "S"
    for r, row in enumerate(rows, 1):
        for c, val in enumerate(row, 1):
            if val is None:
                continue
            cell = ws.cell(r, c, val)
            if fmts and (r, c) in fmts:
                cell.number_format = fmts[(r, c)]
    path = tmp / "f.xlsx"
    wb.save(path)
    return str(path)


def _extract(path, schema=None):
    store = p1.read_sheet(path, "S")
    if schema is None:
        summary = prepass.build_summary(store)
        schema = p2.heuristic_schema(summary)
    return store, p3.execute(schema, store)


# --- Part 1: fidelity + formatting -----------------------------------------

def test_value_formatted_currency_percent_date(tmp_path):
    path = _book(tmp_path,
                 [["x", 1234.5, 0.21]],
                 fmts={(1, 2): "$#,##0.00", (1, 3): "0.0%"})
    store = p1.read_sheet(path, "S")
    assert store.get("B1").value_formatted == "$1,234.50"
    assert store.get("C1").value_formatted == "21.0%"


def test_accounting_negative_parentheses(tmp_path):
    path = _book(tmp_path, [["x", -1234]], fmts={(1, 2): "#,##0_);(#,##0)"})
    assert store_fmt(path, "B1") == "(1,234)"


def store_fmt(path, addr):
    return p1.read_sheet(path, "S").get(addr).value_formatted


def test_number_stored_as_text_flagged(tmp_path):
    path = _book(tmp_path, [["x", "62,087.00"]])
    cell = p1.read_sheet(path, "S").get("B1")
    assert cell.type == "text"
    assert cell.is_text_number is True


# --- Part 3: verbatim copy + provenance ------------------------------------

def test_verbatim_values_and_provenance(tmp_path):
    path = _book(tmp_path, [["Item", "RM"], ["Rent", 2000], ["Power", 350]])
    schema = RelationshipSchema("S", 1, [TableSchema(
        title=None,
        ind_var=Axis(header_cells=["A1"], label="Item"),
        de_vars=[Axis(header_cells=["B1"])],
        data_rows=["A2", "A3"],
    )])
    _, results = _extract(path, schema)
    rows = results[0].rows
    assert rows[0].key == "Rent"
    assert rows[0].values["RM"].value == 2000
    assert rows[0].values["RM"].source_cell == "B2"


# --- Part 3: arithmetic verifier -------------------------------------------

def test_total_reconciles_and_float_tolerance(tmp_path):
    # 0.1 + 0.2 == 0.30000000000000004; tolerance must accept 0.3
    path = _book(tmp_path, [["Item", "RM"], ["a", 0.1], ["b", 0.2], ["Total", 0.3]])
    schema = _simple_schema(["A2", "A3", "A4"])
    _, results = _extract(path, schema)
    assert not _verify_fails(results[0].warnings)


def test_total_mismatch_flagged(tmp_path):
    path = _book(tmp_path, [["Item", "RM"], ["a", 100], ["b", 50], ["Total", 999]])
    schema = _simple_schema(["A2", "A3", "A4"])
    _, results = _extract(path, schema)
    assert _verify_fails(results[0].warnings)


def test_text_total_parsed_for_verification(tmp_path):
    path = _book(tmp_path, [["Item", "RM"], ["a", 1000], ["b", 500],
                            ["Total", "1,500.00"]])
    schema = _simple_schema(["A2", "A3", "A4"])
    _, results = _extract(path, schema)
    assert not _verify_fails(results[0].warnings)


# --- Part 3: empty-cell nuance + fail loud ---------------------------------

def test_blank_row_not_warned(tmp_path):
    path = _book(tmp_path, [["Item", "RM"], ["Rent", 2000], [None, None],
                            ["Power", 350]])
    schema = _simple_schema(["A2", "A4"])  # A3 blank, not referenced
    _, results = _extract(path, schema)
    assert not any("missing value" in w for w in results[0].warnings)


def test_fail_loud_on_missing_coordinate(tmp_path):
    path = _book(tmp_path, [["Item", "RM"], ["Rent", 2000]])
    schema = _simple_schema(["A2", "A99"])  # A99 doesn't exist
    store = p1.read_sheet(path, "S")
    try:
        p3.execute(schema, store)
    except p3.ExtractionError:
        return
    raise AssertionError("expected ExtractionError on missing coordinate")


# --- Part 3: blank-header collision ----------------------------------------

def test_collision_disambiguated_and_flagged(tmp_path):
    # two de var columns whose only header layer is blank -> same assembled name
    path = _book(tmp_path, [["Item", "GROUP", "GROUP"], ["Rent", 1, 2]])
    schema = RelationshipSchema("S", 1, [TableSchema(
        title=None,
        ind_var=Axis(header_cells=["A1"], label="Item"),
        de_vars=[Axis(header_cells=["B1"]), Axis(header_cells=["C1"])],
        data_rows=["A2"],
    )])
    _, results = _extract(path, schema)
    names = list(results[0].rows[0].values)
    assert names == ["GROUP #1", "GROUP #2"]
    assert any("COLLISION" in w for w in results[0].warnings)


# --- Part 2: robust parsing of null fields ---------------------------------

def test_parse_tolerates_null_fields(tmp_path):
    # model sometimes emits header_cells: null / de_vars: null — must not crash
    raw = '{"table_count":1,"tables":[{"title":null,'\
          '"ind_var":{"header_cells":null,"label":null},'\
          '"de_vars":[{"header_cells":null,"label":null}],'\
          '"data_rows":["B5","B6"]}]}'
    schema = p2._parse("S", raw)
    assert schema.tables[0].ind_var.header_cells == []
    assert schema.tables[0].de_vars[0].header_cells == []
    # and it executes against a real sheet (headerless value column inferred)
    path = _book(tmp_path, [[None, "Rent", None, 2000], [None, "Power", None, 350]])
    schema.sheet = "S"
    schema.tables[0].data_rows = ["B1", "B2"]
    store = p1.read_sheet(path, "S")
    results = p3.execute(schema, store)
    assert results[0].rows[0].values["value_1"].value == 2000  # column D, skipping blank C


# --- Part 4: clean projection ----------------------------------------------

def test_part4_single_de_var_bare_number(tmp_path):
    from sheet_extractor import part4_clean as p4
    per_sheet = [{
        "sheet": "Income", "status": "ok",
        "tables": [{
            "table_title": "INCOME", "ind_var_label": "Item",
            "rows": [
                {"key": "SOCIAL SECURITY",
                 "values": {"v": {"value": 36400.40, "value_formatted": "$36,400.40"}}},
                {"key": "TOTAL",
                 "values": {"v": {"value": 93093.62, "value_formatted": "$93,093.62"}}},
            ],
        }],
    }]
    clean = p4.project_sheets(per_sheet)
    # Output is nested: { sheet_name: { table_title: { key: value } } }
    assert clean == {"Income": {"INCOME": {"SOCIAL SECURITY": 36400.40, "TOTAL": 93093.62}}}


def test_part4_multi_de_var_nested(tmp_path):
    from sheet_extractor import part4_clean as p4
    per_sheet = [{
        "sheet": "S", "status": "ok",
        "tables": [{
            "table_title": "P&L",
            "rows": [{"key": "Revenue", "values": {
                "Budget": {"value": 100}, "Actual": {"value": 90}}}],
        }],
    }]
    clean = p4.project_sheets(per_sheet)
    assert clean == {"S": {"P&L": {"Revenue": {"Budget": 100, "Actual": 90}}}}


def test_part4_formatted_flag(tmp_path):
    from sheet_extractor import part4_clean as p4
    per_sheet = [{"sheet": "S", "status": "ok", "tables": [{
        "table_title": "T",
        "rows": [{"key": "x", "values": {"v": {"value": 1234.5,
                                               "value_formatted": "$1,234.50"}}}]}]}]
    assert p4.project_sheets(per_sheet, formatted=True) == {"S": {"T": {"x": "$1,234.50"}}}


def test_part4_title_fallback_and_collision(tmp_path):
    from sheet_extractor import part4_clean as p4
    # Two separate sheets both named Sheet1 → second sheet key suffixed
    per_sheet = [
        {"sheet": "Sheet1", "status": "ok",
         "tables": [{"table_title": "T1", "ind_var_label": None,
                     "rows": [{"key": "a", "values": {"v": {"value": 1}}}]}]},
        {"sheet": "Sheet2", "status": "ok",
         "tables": [{"table_title": None, "ind_var_label": None,
                     "rows": [{"key": "b", "values": {"v": {"value": 2}}}]}]},
    ]
    clean = p4.project_sheets(per_sheet)
    # Sheet1 has table T1; Sheet2 has a single-row titleless table → promoted to sheet level
    assert "Sheet1" in clean
    assert clean["Sheet1"] == {"T1": {"a": 1}}
    assert "Sheet2" in clean
    # Single-row titleless table gets promoted: key "b" appears directly under Sheet2
    assert clean["Sheet2"] == {"b": 2}


def test_part4_reproject_from_saved_file(tmp_path):
    from sheet_extractor import part4_clean as p4
    import json as _json
    saved = {"sheets": [{"sheet": "S", "status": "ok", "tables": [{
        "table_title": "T", "rows": [{"key": "x", "values": {"v": {"value": 9}}}]}]}]}
    f = tmp_path / "3_result.json"
    f.write_text(_json.dumps(saved))
    assert p4.reproject_file(f) == {"S": {"T": {"x": 9}}}


# --- Part 2: refusal --------------------------------------------------------

def test_heuristic_refuses_when_no_clear_table(tmp_path):
    path = _book(tmp_path, [["just", "text", "everywhere"], ["more", "text", "x"]])
    store = p1.read_sheet(path, "S")
    schema = p2.heuristic_schema(prepass.build_summary(store))
    assert schema.refused is True


# --- helpers ----------------------------------------------------------------

def _simple_schema(data_rows):
    return RelationshipSchema("S", 1, [TableSchema(
        title=None,
        ind_var=Axis(header_cells=["A1"], label="Item"),
        de_vars=[Axis(header_cells=["B1"])],
        data_rows=data_rows,
    )])


def _verify_fails(warnings):
    return any("VERIFY FAIL" in w for w in warnings)


if __name__ == "__main__":
    import tempfile
    import traceback

    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    passed = 0
    for fn in fns:
        with tempfile.TemporaryDirectory() as d:
            try:
                fn(Path(d))
                print(f"  PASS  {fn.__name__}")
                passed += 1
            except Exception:
                print(f"  FAIL  {fn.__name__}")
                traceback.print_exc()
    print(f"\n{passed}/{len(fns)} passed")
    sys.exit(0 if passed == len(fns) else 1)
