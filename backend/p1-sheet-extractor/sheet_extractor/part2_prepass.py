"""Part 2a — Structural pre-pass.

Pure code. Reduces the (value-bearing) CellStore to a values-free *shape summary*
that the AI reasons over. The AI must never see values — see design §2.1 and ADR 1.2.

Produces: column type profiles, header-row candidates, blank rows/cols, merged
anchors, number-format groups, and period anchors (date-formatted cells, which often
mark block boundaries — see test-hypo P1).
"""

from __future__ import annotations

import re
from collections import defaultdict

from openpyxl.utils import column_index_from_string

from .models import CellStore

_ADDR = re.compile(r"^([A-Z]+)(\d+)$")


def split_addr(addr: str) -> tuple[str, int]:
    m = _ADDR.match(addr)
    if not m:
        raise ValueError(f"bad address: {addr}")
    return m.group(1), int(m.group(2))


def _col_of(addr: str) -> str:
    return split_addr(addr)[0]


def _row_of(addr: str) -> int:
    return split_addr(addr)[1]


def build_summary(store: CellStore) -> dict:
    """Values-free structural summary of one sheet."""
    by_col: dict[str, list] = defaultdict(list)
    by_row: dict[int, list] = defaultdict(list)
    text_anchor_cells: list[str] = []
    fmt_groups: dict[str, list[str]] = defaultdict(list)
    period_anchors: list[str] = []
    merged_anchors: list[dict] = []

    for addr, cell in store.cells.items():
        col, row = split_addr(addr)
        by_col[col].append(cell)
        by_row[row].append(cell)
        if cell.type == "text":
            text_anchor_cells.append(addr)
        if cell.type == "date" or _looks_like_period(cell.number_format):
            period_anchors.append(addr)
        fmt_groups[_fmt_class(cell.number_format)].append(addr)
        if cell.merged_span:
            merged_anchors.append({"anchor": addr, "span": cell.merged_span})

    columns = {col: _profile(cells) for col, cells in by_col.items()}

    all_cols = {column_index_from_string(c) for c in by_col}
    blank_columns = []  # gaps between populated columns (segmentation hint)
    if all_cols:
        for i in range(min(all_cols), max(all_cols) + 1):
            if i not in all_cols:
                from openpyxl.utils import get_column_letter
                blank_columns.append(get_column_letter(i))

    populated_rows = set(by_row)
    blank_rows = []
    if populated_rows:
        for r in range(min(populated_rows), max(populated_rows) + 1):
            if r not in populated_rows:
                blank_rows.append(r)

    # header-row candidates: rows that are entirely (or mostly) text
    header_row_candidates = [
        r for r, cells in sorted(by_row.items())
        if cells and sum(c.type == "text" for c in cells) / len(cells) >= 0.6
    ]

    # dimension_labels: text cells that sit in the same row as a number in an
    # immediately adjacent column, where that (text_col, number_col) pairing
    # does not repeat elsewhere in the same contiguous block of populated
    # rows. A one-off metadata pair (e.g. "YEAR "|2024) never repeats within
    # its block; a genuine multi-row label:value table (AMEX|109.26,
    # DCARD|476.81, ...) does — even when some rows in it are missing a
    # label, or have extra unrelated cells. Repetition within the block is
    # the signal — no per-row cell-count ceiling — because a repeating
    # pairing is never a one-off label no matter how many other cells share
    # its row (P-01, generalised further in P-12; a fixed cell-count gate
    # here was tuned to one file's 2-cell metadata row and wrongly excluded
    # repeating tables whose rows carry an extra incidental column — removed
    # rather than re-tuned, since repetition already subsumes what the gate
    # was trying to approximate).
    #
    # Blocks are contiguous runs of populated row numbers (a gap of ≥1 blank
    # row splits two blocks). This means a genuine repeating table's TOTAL
    # row, if visually separated by a blank spacer row from its own data
    # rows, lands in a different block and won't benefit from the repetition
    # check — that's fine here: dimension_labels only suppresses TITLE
    # candidacy (see the _SYSTEM prompt rule), and a TOTAL row's own label
    # was never a good title candidate anyway.
    #
    # Exact same-column-adjacency (distance == 1, not "nearest number in the
    # row") is a deliberate, narrower choice, not an oversight: widening it
    # to "nearest number regardless of distance" was tried and reverted — on
    # mike-a's Expenses sheet it paired the TOTAL row's blank ind_var cell
    # and its real label with a value 2-3 columns away (the row's only
    # number), producing two brand-new false positives that don't exist
    # under exact adjacency. A label separated from its value by a blank
    # gutter column (P-01's documented hypothetical) remains undetected —
    # known fragility, not yet safe to widen without a real fixture to
    # validate against.
    blocks: list[list[int]] = []
    for r in sorted(by_row):
        if blocks and r - blocks[-1][-1] == 1:
            blocks[-1].append(r)
        else:
            blocks.append([r])
    block_of: dict[int, int] = {r: i for i, blk in enumerate(blocks) for r in blk}

    pair_count_in_block: dict[tuple[int, str, str], int] = defaultdict(int)
    for row_num, row_cells in by_row.items():
        text_in_row = [c for c in row_cells if c.type == "text"]
        num_in_row = [c for c in row_cells if c.type in ("number", "date")]
        seen_pairs = set()
        for tc in text_in_row:
            tc_col = split_addr(tc.address)[0]
            tc_col_idx = column_index_from_string(tc_col)
            for nc in num_in_row:
                nc_col = split_addr(nc.address)[0]
                nc_col_idx = column_index_from_string(nc_col)
                if abs(tc_col_idx - nc_col_idx) == 1:
                    seen_pairs.add((tc_col, nc_col))
        for pair in seen_pairs:
            pair_count_in_block[(block_of[row_num], *pair)] += 1

    dimension_labels: list[str] = []
    for row_num, row_cells in by_row.items():
        text_in_row = [c for c in row_cells if c.type == "text"]
        num_in_row = [c for c in row_cells if c.type in ("number", "date")]
        if not text_in_row or not num_in_row:
            continue
        block = block_of[row_num]
        for tc in text_in_row:
            tc_col = split_addr(tc.address)[0]
            tc_col_idx = column_index_from_string(tc_col)
            adjacent_pairs = []
            for nc in num_in_row:
                nc_col = split_addr(nc.address)[0]
                nc_col_idx = column_index_from_string(nc_col)
                if abs(tc_col_idx - nc_col_idx) == 1:
                    adjacent_pairs.append((tc_col, nc_col))
            if not adjacent_pairs:
                continue
            # A row can have more than one adjacent number (e.g. a coincidental
            # date in a neighboring column, plus the real value column) — only
            # exclude tc as repeating if AT LEAST ONE of its adjacent pairings
            # repeats in the block; picking just the first pairing (as a plain
            # break would) can pick the one-off one and miss the real repeat.
            if all(pair_count_in_block[(block, *pair)] <= 1 for pair in adjacent_pairs):
                dimension_labels.append(tc.address)

    # trailing_anchor_cells: text cells that appear in the same column as a run of
    # period_anchors (date-keyed rows), but come AFTER the last period_anchor in
    # that column. These are summary/footer rows (e.g. "Subtotal") that follow the
    # date-keyed data block. They belong in the parent table, not as separate tables,
    # and must never be used as de_var header rows. (P-03, P-06)
    #
    # Rows that are entirely text-typed with NO real number cells anywhere in the row
    # (e.g. a "Grand Total" display duplicate row where even Net Total is stored as a
    # formatted string) are excluded — they are display-only copies and add nothing
    # to the data model. Only rows that have at least one real number cell (type=number
    # or type=date) are included.
    trailing_anchor_cells: list[str] = []
    # Find the last period_anchor row per column
    last_period_row_by_col: dict[str, int] = {}
    for addr in period_anchors:
        col, row = split_addr(addr)
        if col not in last_period_row_by_col or row > last_period_row_by_col[col]:
            last_period_row_by_col[col] = row
    # Pre-compute which rows contain at least one real number (not text-number)
    rows_with_real_numbers: set[int] = set()
    for addr, cell in store.cells.items():
        if cell.type in ("number", "date"):
            rows_with_real_numbers.add(split_addr(addr)[1])
    # Text anchors in date-keyed columns that come after the last period anchor,
    # but only if the row contains at least one real numeric cell
    for addr in text_anchor_cells:
        col, row = split_addr(addr)
        if col in last_period_row_by_col and row > last_period_row_by_col[col]:
            if row in rows_with_real_numbers:
                trailing_anchor_cells.append(addr)

    # display_footer_rows: row numbers that appear after the last period_anchor in
    # any date-keyed column AND contain NO real number cells anywhere in the row.
    # These are all-text display duplicates (e.g. a "Grand Total" row where even
    # numeric columns are stored as formatted strings "63,932.15"). All cells in
    # these rows must be excluded from data_rows, titles, and headers. (P-06)
    last_period_row = max(last_period_row_by_col.values()) if last_period_row_by_col else 0
    display_footer_rows: list[int] = [
        r for r in by_row
        if r > last_period_row and r not in rows_with_real_numbers
    ]

    # numeric_columns: column letters that contain at least one real number or
    # date cell (or an is_text_number cell). Lets the AI identify all value
    # columns even when most of them use "general" number format (which is
    # excluded from number_format_groups to keep the summary compact). (P-11)
    numeric_columns = sorted(
        {
            split_addr(addr)[0]
            for addr, cell in store.cells.items()
            if cell.type in ("number", "date") or cell.is_text_number
        },
        key=column_index_from_string,
    )

    return {
        "sheet": store.sheet,
        "columns": columns,
        "text_anchor_cells": sorted(text_anchor_cells, key=_addr_key),
        "header_row_candidates": header_row_candidates,
        "blank_rows": blank_rows,
        "blank_columns": blank_columns,
        "merged_anchors": merged_anchors,
        "number_format_groups": {k: v for k, v in fmt_groups.items() if k != "general"},
        "numeric_columns": numeric_columns,
        "period_anchors": sorted(period_anchors, key=_addr_key),
        "dimension_labels": sorted(set(dimension_labels), key=_addr_key),
        "trailing_anchor_cells": sorted(set(trailing_anchor_cells), key=_addr_key),
        "display_footer_rows": sorted(display_footer_rows),
    }


def _profile(cells: list) -> str:
    # Cells flagged is_text_number (e.g. "1,143", "62,087.00") are numbers stored
    # as text. Count them as numeric so the AI sees the column as a data column,
    # not a text column. Without this, Subtotal rows with text-formatted numbers
    # make genuinely numeric columns appear "mixed". (P-05)
    types: set[str] = set()
    for c in cells:
        if c.type == "empty":
            continue
        if c.type == "text" and c.is_text_number:
            types.add("number")
        else:
            types.add(c.type)
    if not types:
        return "blank"
    if types == {"text"}:
        return "all_text"
    if types <= {"number", "date", "bool"}:
        return "all_numeric"
    return "mixed"


# A short symbol list can never enumerate every currency a future client's
# file might use — kept as a fast-path for the common ones seen so far, but
# NOT the only signal (see _GROUPED_RE below, and P-11: the AI-facing
# numeric_columns field is format-independent precisely so this list being
# incomplete doesn't hide a value column from the model — only from this
# summary's informational "currency" bucket).
_CURRENCY_SYMBOLS = ("$", "rm", "€", "£", "¥", "₹", "₩", "₱",
                     "usd", "myr", "sgd", "aud", "gbp", "eur", "jpy", "cny", "inr")
# Thousands-grouping in a number format (a comma between digit/hash
# placeholders) is currency-agnostic — it doesn't require knowing the
# currency's symbol or code at all, so it catches formats the symbol list
# above misses entirely.
_GROUPED_RE = re.compile(r"[#0],[#0]")


def _fmt_class(number_format: str) -> str:
    f = (number_format or "").lower()
    if "%" in f:
        return "percentage"
    if any(s in f for s in _CURRENCY_SYMBOLS) or _GROUPED_RE.search(f):
        return "currency"
    if any(s in f for s in ("yy", "mm", "dd", "mmm")):
        return "date"
    return "general"


def _looks_like_period(number_format: str) -> bool:
    f = (number_format or "").lower()
    return "mmm" in f or "yy" in f


def _addr_key(addr: str):
    col, row = split_addr(addr)
    return (row, column_index_from_string(col))
