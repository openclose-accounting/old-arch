"""Fixture-driven tests — mirror the test-hypo edge-case checklist.

Builds tiny in-memory .xlsx fixtures with openpyxl, runs the pipeline (heuristic
backend, no API key), and asserts on verbatim values, provenance, formatting, the
arithmetic verifier, fail-loud, and refusal. Run: `python -m pytest` or `python
tests/test_pipeline.py`.
"""

from __future__ import annotations

import json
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


def test_fail_loud_on_missing_title_coordinate(tmp_path):
    # A structural coordinate (title) pointing at a missing cell still fails loud.
    path = _book(tmp_path, [["Item", "RM"], ["Rent", 2000]])
    schema = RelationshipSchema("S", 1, [TableSchema(
        title={"text_from_cell": "Z99"}, ind_var=Axis(["A1"]),
        de_vars=[Axis(["B1"])], data_rows=["A2"])])
    store = p1.read_sheet(path, "S")
    try:
        p3.execute(schema, store)
    except p3.ExtractionError:
        return
    raise AssertionError("expected ExtractionError on missing title coordinate")


def test_missing_data_row_skipped_not_fatal(tmp_path):
    # A hallucinated data_row is skipped with a warning; the rest still extract.
    path = _book(tmp_path, [["Item", "RM"], ["Rent", 2000]])
    schema = _simple_schema(["A2", "A99"])  # A99 doesn't exist
    store = p1.read_sheet(path, "S")
    res = p3.execute(schema, store)
    keys = {r.key for r in res[0].rows}
    assert "Rent" in keys                       # real row survives
    assert any("A99" in w and "skipped" in w for w in res[0].warnings)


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


# --- Part 3: row-completion, column-band, coverage net ---------------------

def test_row_completion_recovers_unlisted_rows(tmp_path):
    # Schema lists only the first data row; the executor must enumerate the rest
    # of the block from the key column mechanically (fixes AI under-listing rows).
    path = _book(tmp_path, [["Item", "RM"], ["Rent", 2000], ["Power", 350], ["Water", 120]])
    store = p1.read_sheet(path, "S")
    schema = RelationshipSchema("S", 1, [TableSchema(
        title=None, ind_var=Axis(["A1"]), de_vars=[Axis(["B1"])], data_rows=["A2"])])
    res = p3.execute(schema, store)
    keys = {r.key for r in res[0].rows}
    assert {"Rent", "Power", "Water"} <= keys  # Power/Water recovered though only A2 listed


def test_side_by_side_no_column_bleed(tmp_path):
    # Two independent blocks share row numbers, separated by a 2-column blank gap.
    # Table A's headerless value column must resolve to B (its own block), never F. (P-16)
    rows = [["AMEX", 100, None, None, "X", 900],
            ["DCARD", 200, None, None, "Y", 800],
            ["TNG", 300, None, None, None, None]]
    path = _book(tmp_path, rows)
    store = p1.read_sheet(path, "S")
    schema = RelationshipSchema("S", 1, [TableSchema(
        title=None, ind_var=Axis([]), de_vars=[Axis([])], data_rows=["A1", "A2", "A3"])])
    res = p3.execute(schema, store)
    amex = [r for r in res[0].rows if r.key == "AMEX"][0]
    vals = [v.value for v in amex.values.values()]
    assert 100 in vals and 900 not in vals  # never reaches across the blank gutter


def test_single_gutter_still_bridged(tmp_path):
    # A single cosmetic blank column between label and value IS crossed.
    path = _book(tmp_path, [[None, "Rent", None, 2000], [None, "Power", None, 350]])
    store = p1.read_sheet(path, "S")
    schema = RelationshipSchema("S", 1, [TableSchema(
        title=None, ind_var=Axis([]), de_vars=[Axis([])], data_rows=["B1", "B2"])])
    res = p3.execute(schema, store)
    assert res[0].rows[0].values["value_1"].value == 2000  # col D, across the single-gap C


def test_keyless_table_value_column_not_used_as_key(tmp_path):
    # A bare matrix with NO label column at all — data_rows are cell addresses
    # that necessarily land in a value column (A), same as the AI does on a
    # genuinely keyless side-block. A must be treated as a de_var, not promoted
    # to the key (its own numbers must never become row KEYS). (P-29)
    rows = [[100, 0], [200, 0], [300, 0]]
    path = _book(tmp_path, rows)
    store = p1.read_sheet(path, "S")
    schema = RelationshipSchema("S", 1, [TableSchema(
        title=None, ind_var=Axis([]), de_vars=[Axis([]), Axis([])],
        data_rows=["A1", "A2", "A3"])])
    res = p3.execute(schema, store)
    main = [r for r in res if r.table_title != "(uncaptured cells)"][0]
    values_seen = [v.value for row in main.rows for v in row.values.values()]
    assert 100 in values_seen and 200 in values_seen and 300 in values_seen
    keys = {r.key for r in main.rows}
    assert 100 not in keys and 200 not in keys and 300 not in keys  # not used as a key


def test_de_vars_ordered_left_to_right_not_declaration_order(tmp_path):
    # The AI declared Beta (column D) before Alpha (column B), and left a third,
    # headerless de_var. Column C is genuinely unclaimed by any EXPLICIT de_var,
    # so positional inference (excluding B and D, already explicitly claimed —
    # see the race-condition fix this guards) resolves it directly to C. The
    # row's values must come out in the sheet's own left-to-right column order
    # (Alpha, value_3/C, Beta), not the AI's declared order (Beta, Alpha) with
    # the inferred column tacked on at the end. (P-30)
    path = _book(tmp_path, [["Item", "Alpha", None, "Beta"], ["Rent", 100, 50, 200]])
    store = p1.read_sheet(path, "S")
    schema = RelationshipSchema("S", 1, [TableSchema(
        title=None, ind_var=Axis(["A1"]),
        de_vars=[Axis(["D1"], label="Beta"), Axis(["B1"], label="Alpha"), Axis([])],
        data_rows=["A2"])])
    res = p3.execute(schema, store)
    main = [r for r in res if r.table_title != "(uncaptured cells)"][0]
    assert list(main.rows[0].values.keys()) == ["Alpha", "value_3", "Beta"]
    assert main.de_var_order == ["Alpha", "value_3", "Beta"]
    assert main.rows[0].values["value_3"].value == 50


def test_de_var_completion_adds_unmapped_column(tmp_path):
    # The schema maps only B, but C is a headed numeric column in the same band —
    # it must be folded into the table as a de_var, not left orphaned.
    path = _book(tmp_path, [["Item", "B", "C"], ["Rent", 1, 10], ["Power", 2, 20]])
    store = p1.read_sheet(path, "S")
    schema = RelationshipSchema("S", 1, [TableSchema(
        title=None, ind_var=Axis(["A1"]), de_vars=[Axis(["B1"])], data_rows=["A2", "A3"])])
    res = p3.execute(schema, store)
    main = [r for r in res if r.table_title != "(uncaptured cells)"][0]
    rent = [r for r in main.rows if r.key == "Rent"][0]
    assert rent.values["C"].value == 10          # column C recovered as a de_var
    assert all(r.table_title != "(uncaptured cells)" for r in res)  # nothing orphaned


def test_merge_span_extended_by_formula(tmp_path):
    # A merged group header ("GROUP", B1:C1) covers Gross/Fee. Column D has no
    # header of its own but is a Net = Gross - Fee formula referencing two columns
    # already inside the span — it must be absorbed as "GROUP #3", not orphaned as
    # "col_D" (the MBB "DEBIT CARD (DR)" / column K bug). Column E has its own real
    # header ("OTHER") and must NOT be swallowed into the group.
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "S"
    ws.append(["Item", "GROUP", None, None, "OTHER"])
    ws.merge_cells("B1:C1")
    for r, (item, gross, fee, val) in enumerate(
            [("x", 100, 20, 5), ("y", 200, 30, 6), ("z", 300, 40, 7)], start=2):
        ws.cell(r, 1, item)
        ws.cell(r, 2, gross)
        ws.cell(r, 3, fee)
        ws.cell(r, 4, f"=+B{r}-C{r}")
        ws.cell(r, 5, val)
    path = tmp_path / "f.xlsx"
    wb.save(path)
    store = p1.read_sheet(str(path), "S")
    # openpyxl never evaluates formulas it writes (only a real Excel save caches a
    # result), and Part 1's post-pass only auto-evaluates =SUM(...) (ADR 14.1) — not
    # this difference formula. Patch in the cached result a real .xlsx would already
    # carry, so this fixture matches what MBB's actual file looked like on disk.
    for r, gross, fee in [(2, 100, 20), (3, 200, 30), (4, 300, 40)]:
        d = store.get(f"D{r}")
        d.value, d.type, d.value_formatted = gross - fee, "number", str(gross - fee)
    schema = RelationshipSchema("S", 1, [TableSchema(
        title=None, ind_var=Axis(["A1"]),
        de_vars=[Axis(["B1"], label="GROUP"), Axis(["E1"])],
        data_rows=["A2", "A4"])])
    res = p3.execute(schema, store)
    main = [r for r in res if r.table_title != "(uncaptured cells)"][0]
    row_x = [r for r in main.rows if r.key == "x"][0]
    assert row_x.values["GROUP #1"].value == 100        # B — Gross
    assert row_x.values["GROUP #2"].value == 20          # C — Fee
    assert row_x.values["GROUP #3"].value == 80          # D — Net, absorbed into the group
    assert row_x.values["OTHER"].value == 5              # E — its own real header, not absorbed
    assert "col_D" not in row_x.values


def test_headerless_devar_does_not_steal_later_merge_anchor_column(tmp_path):
    # Two headerless de_vars are declared BEFORE a merged group's anchor de_var
    # in the schema's own list (observed on SINOPAY: two headerless slots
    # preceded the "Alipay+ - Wallet (EDC)" anchor, and positional inference —
    # which only sees "the next numeric column," nothing about what a later
    # list entry needs — claimed the anchor's own column for itself; the merge
    # then collided on that column and lost, leaving a stray "value_3" and a
    # missing "Alipay+ #1"). Explicitly-claimed columns (plain or merge-span)
    # must be off-limits to positional inference regardless of declaration order.
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "S"
    ws.append(["Item", "Group1", None, None])
    ws.merge_cells("B1:D1")
    ws.append(["x", 10, 20, 30])
    path = tmp_path / "f.xlsx"
    wb.save(path)
    store = p1.read_sheet(str(path), "S")
    schema = RelationshipSchema("S", 1, [TableSchema(
        title=None, ind_var=Axis(["A1"]),
        de_vars=[Axis([]), Axis([]), Axis(["B1"], label="Group1")],
        data_rows=["A2"])])
    res = p3.execute(schema, store)
    main = [r for r in res if r.table_title != "(uncaptured cells)"][0]
    row = main.rows[0]
    assert row.values["Group1 #1"].value == 10
    assert row.values["Group1 #2"].value == 20
    assert row.values["Group1 #3"].value == 30
    assert not any(n.startswith("value_") for n in row.values)


def test_declared_header_row_dropped_not_treated_as_data(tmp_path):
    # The AI sometimes declares data_rows as [header_row, last_row] — the header
    # row itself, not a real row of data (observed on MBB/SINOPAY:
    # `data_rows: ["A1", "A705"]`). Row 1 must never become an output record
    # keyed by its own header text, but dropping it must NOT shrink the row
    # span for the rest of the table (a real regression hit while building this
    # fix: the header row was anchoring which row-BLOCK the span covered).
    rows = [["DATE", "Amount"]] + [[f"2024-0{i}-01", i * 10] for i in range(1, 6)]
    path = _book(tmp_path, rows)
    store = p1.read_sheet(path, "S")
    schema = RelationshipSchema("S", 1, [TableSchema(
        title=None, ind_var=Axis(["A1"], label="DATE"),
        de_vars=[Axis(["B1"], label="Amount")],
        data_rows=["A1", "A6"])])
    res = p3.execute(schema, store)
    main = [r for r in res if r.table_title != "(uncaptured cells)"][0]
    keys = [row.key for row in main.rows]
    assert "DATE" not in keys                    # header row never becomes a record
    assert len(main.rows) == 5                   # all 5 real data rows still present
    assert any("own header row" in w for w in main.warnings)


def test_coverage_recovers_isolated_orphan(tmp_path):
    # A stray numeric cell in its own block (blank-row separated, no header) can't
    # be folded into any table — the coverage net must still surface it.
    path = _book(tmp_path, [["Item", "RM"], ["Rent", 2000], [None, None], [None, 999]])
    store = p1.read_sheet(path, "S")
    schema = RelationshipSchema("S", 1, [TableSchema(
        title=None, ind_var=Axis(["A1"]), de_vars=[Axis(["B1"])], data_rows=["A2"])])
    res = p3.execute(schema, store)
    unc = [r for r in res if r.table_title == "(uncaptured cells)"]
    assert unc, "isolated B4=999 should be recovered"
    allvals = [v.value for row in unc[0].rows for v in row.values.values()]
    assert 999 in allvals


def test_clean_schema_has_no_uncaptured_table(tmp_path):
    # When every value column is mapped, the coverage net stays silent.
    path = _book(tmp_path, [["Item", "RM"], ["Rent", 2000], ["Power", 350]])
    store = p1.read_sheet(path, "S")
    schema = RelationshipSchema("S", 1, [TableSchema(
        title=None, ind_var=Axis(["A1"]), de_vars=[Axis(["B1"])], data_rows=["A2", "A3"])])
    res = p3.execute(schema, store)
    assert all(r.table_title != "(uncaptured cells)" for r in res)


def test_large_summary_stays_small_by_construction(tmp_path):
    # A region summary describes SHAPE, not cells, so a 800-row key column is a
    # `count` int + a first/last sample, not 800 addresses — the summary is tiny
    # regardless of row count, and _compact_summary trims labels but keeps the
    # key extent and value rectangle intact.
    import datetime
    import os
    rows = [["DATE", "AMT"]] + [[datetime.datetime(2024, 1, 1) + datetime.timedelta(days=d), d]
                                for d in range(800)]
    store = p1.read_sheet(_book(tmp_path, rows), "S")
    summary = prepass.build_summary(store)
    assert len(json.dumps(summary, default=str)) < 4000     # 800+ rows, still tiny
    reg = summary["regions"][0]
    assert reg["key"]["count"] >= 800                       # true row count kept
    assert len(reg["key"]["labels"]) <= 12                  # labels only sampled
    assert reg["values"]["rows"][1] - reg["values"]["rows"][0] > 700  # full extent

    os.environ["P1_SUMMARY_CHAR_CAP"] = "10"                # force the trim path
    try:
        c = p2._compact_summary(summary)
    finally:
        del os.environ["P1_SUMMARY_CHAR_CAP"]
    creg = c["regions"][0]
    assert len(creg["key"]["labels"]) == 2                  # trimmed to first+last
    assert creg["key"]["count"] >= 800                      # extent/count untouched
    assert creg["values"]["cols"]                           # value rectangle kept


def test_region_carries_header_text(tmp_path):
    # The summary must carry the TEXT of headers (never numbers) so the AI can
    # reason about which column is the key vs the value series.
    path = _book(tmp_path, [["DATE", "GRAB MART", "TOTAL"], ["x", 5, 5]])
    store = p1.read_sheet(path, "S")
    summary = prepass.build_summary(store)
    reg = summary["regions"][0]
    headers = reg["header_rows"]["1"]
    assert headers.get("A") == "DATE"
    assert headers.get("B") == "GRAB MART"
    assert headers.get("C") == "TOTAL"
    # numbers never leak into the header/label text context
    def _texts(s):
        out = []
        for r in s["regions"]:
            for h in (r.get("header_rows") or {}).values():
                out += list(h.values())
            out += list((r.get("titles") or {}).values())
            out += list(((r.get("key") or {}).get("labels") or {}).values())
        return out
    assert "5" not in _texts(summary)                       # the value 5 never appears


def test_formula_signal_sanitized_and_sampled(tmp_path):
    # A formula's REFERENCE structure (which columns it derives from) is surfaced to
    # the AI, sanitized of any literal constant (a 5% fee rate here) — coordinates,
    # never a value, even one hiding inside a formula (ADR 1.1/1.2). A formula
    # copied down a column repeats the same relative shape on every row, so the
    # sample truncates to 3 examples instead of listing every row.
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "S"
    ws.append(["Item", "Gross", "Fee", "Net"])
    for r, (item, gross) in enumerate(
            [("a", 100), ("b", 200), ("c", 300), ("d", 400), ("e", 500)], start=2):
        ws.cell(r, 1, item)
        ws.cell(r, 2, gross)
        ws.cell(r, 3, f"=ROUND(B{r}*0.05,2)")
        ws.cell(r, 4, f"=+B{r}-C{r}")
    path = tmp_path / "f.xlsx"
    wb.save(path)
    store = p1.read_sheet(str(path), "S")
    summary = prepass.build_summary(store)
    formulas = summary["regions"][0]["formulas"]
    assert formulas["C"]["count"] == 5
    assert len(formulas["C"]["sample"]) == 3                # truncated, not all 5 rows
    assert all("0.05" not in f for f in formulas["C"]["sample"].values())  # literal stripped
    assert formulas["C"]["sample"]["C2"] == "=ROUND(B2*#,#)"  # cell refs kept intact
    assert formulas["D"]["count"] == 5
    assert len(formulas["D"]["sample"]) == 3
    assert formulas["D"]["sample"]["D2"] == "=+B2-C2"


def test_period_block_tables_titled_by_date_with_formula_totals(tmp_path):
    import datetime
    d1, d2 = datetime.datetime(2025, 1, 1), datetime.datetime(2025, 2, 1)
    rows = [
        [d1, "AMEX", 100, None],
        [None, "DCARD", 200, None],
        [None, None, None, "=SUM(C1:C2)"],   # block total in column D
        [d2, "AMEX", 50, None],
        [None, "TNG", 25, None],
    ]
    store = p1.read_sheet(_book(tmp_path, rows), "S")
    summary = prepass.build_summary(store)
    schema = p2.heuristic_schema(summary)          # AI schema irrelevant; period-blocks are deterministic
    res = p3.execute(schema, store)
    titles = {r.table_title for r in res}
    assert "2025-01-01" in titles and "2025-02-01" in titles
    jan = [r for r in res if r.table_title == "2025-01-01"][0]
    body = {rr.key: next(iter(rr.values.values())).value for rr in jan.rows}
    assert body["AMEX"] == 100 and body["DCARD"] == 200
    assert body["Total"] == 300                    # named from the =SUM formula


def test_dense_date_table_not_period_blocked(tmp_path):
    # A date on every row is a row-KEY table, not stacked period-blocks.
    import datetime
    rows = [["DATE", "AMT"]] + [[datetime.datetime(2025, 1, d), d * 10] for d in range(1, 6)]
    store = p1.read_sheet(_book(tmp_path, rows), "S")
    pblocks, _ = p3._period_block_tables(store, p3._row_blocks(store))
    assert pblocks == []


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


def test_part4_uses_de_var_order_not_row_scan_order(tmp_path):
    # A sparse first row (only the LAST column populated) must not push the
    # earlier columns to the end of the key order. The old approach inferred
    # order by scanning rows and appending each name the first time it was
    # seen — a sparse leading row broke that. Part 3 now reports the table's
    # true left-to-right column order as `de_var_order`; Part 4 must use it
    # directly rather than re-deriving order from row content. (P-30)
    from sheet_extractor import part4_clean as p4
    per_sheet = [{
        "sheet": "S", "status": "ok",
        "tables": [{
            "table_title": "T",
            "de_var_order": ["X", "Y", "Z"],
            "rows": [
                {"key": "R1", "values": {"Z": {"value": 30}}},
                {"key": "R2", "values": {"X": {"value": 10}, "Y": {"value": 20},
                                         "Z": {"value": 30}}},
            ],
        }],
    }]
    clean = p4.project_sheets(per_sheet)
    assert list(clean["S"]["T"]["R2"].keys()) == ["X", "Y", "Z"]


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
