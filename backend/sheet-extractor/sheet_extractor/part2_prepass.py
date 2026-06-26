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
    # immediately adjacent column, and the row has ≤ 3 populated cells total.
    # These are period/metadata labels (e.g. "YEAR" next to 2024), NOT table
    # titles or data-row labels. Signal for the AI to skip them as title candidates.
    dimension_labels: list[str] = []
    for row_num, row_cells in by_row.items():
        if len(row_cells) > 3:
            continue
        text_in_row = [c for c in row_cells if c.type == "text"]
        num_in_row = [c for c in row_cells if c.type in ("number", "date")]
        if not text_in_row or not num_in_row:
            continue
        for tc in text_in_row:
            tc_col_idx = column_index_from_string(split_addr(tc.address)[0])
            for nc in num_in_row:
                nc_col_idx = column_index_from_string(split_addr(nc.address)[0])
                if abs(tc_col_idx - nc_col_idx) == 1:
                    dimension_labels.append(tc.address)
                    break

    return {
        "sheet": store.sheet,
        "columns": columns,
        "text_anchor_cells": sorted(text_anchor_cells, key=_addr_key),
        "header_row_candidates": header_row_candidates,
        "blank_rows": blank_rows,
        "blank_columns": blank_columns,
        "merged_anchors": merged_anchors,
        "number_format_groups": {k: v for k, v in fmt_groups.items() if k != "general"},
        "period_anchors": sorted(period_anchors, key=_addr_key),
        "dimension_labels": sorted(set(dimension_labels), key=_addr_key),
    }


def _profile(cells: list) -> str:
    types = {c.type for c in cells if c.type != "empty"}
    if not types:
        return "blank"
    if types == {"text"}:
        return "all_text"
    if types <= {"number", "date", "bool"}:
        return "all_numeric"
    return "mixed"


def _fmt_class(number_format: str) -> str:
    f = (number_format or "").lower()
    if "%" in f:
        return "percentage"
    if any(s in f for s in ("$", "rm", "€", "£", "#,##0")):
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
