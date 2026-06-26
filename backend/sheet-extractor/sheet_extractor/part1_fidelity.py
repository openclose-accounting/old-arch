"""Part 1 — Fidelity read.

Pure code. The only component that touches the real .xlsx. It copies, never
interprets. Dual-pass openpyxl: pass 1 (data_only=False) for formula text, pass 2
(data_only=True) for cached values.

See docs/design-sheet-extraction.md §Part 1.
"""

from __future__ import annotations

import datetime as _dt

import openpyxl
from openpyxl.utils import get_column_letter

from .models import Cell, CellStore


def _cell_type(value) -> str:
    if value is None:
        return "empty"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, (_dt.datetime, _dt.date)):
        return "date"
    return "text"


def _merged_anchor_map(ws) -> dict[str, str]:
    """Map each merge's top-left anchor address -> the full range string."""
    out: dict[str, str] = {}
    for rng in ws.merged_cells.ranges:
        anchor = f"{get_column_letter(rng.min_col)}{rng.min_row}"
        out[anchor] = str(rng)
    return out


def read_sheet(path: str, sheet: str) -> CellStore:
    """Read one sheet into a CellStore. Values copied verbatim with provenance."""
    wb_vals = openpyxl.load_workbook(path, data_only=True)
    wb_fmla = openpyxl.load_workbook(path, data_only=False)
    ws_vals = wb_vals[sheet]
    ws_fmla = wb_fmla[sheet]

    merges = _merged_anchor_map(ws_vals)
    store = CellStore(sheet=sheet)

    for row in ws_vals.iter_rows():
        for c in row:
            value = c.value
            fmla_cell = ws_fmla.cell(c.row, c.column)
            formula = fmla_cell.value if isinstance(fmla_cell.value, str) and \
                str(fmla_cell.value).startswith("=") else None
            if value is None and formula is None:
                continue
            addr = f"{get_column_letter(c.column)}{c.row}"
            store.cells[addr] = Cell(
                address=addr,
                value=value,
                type=_cell_type(value),
                number_format=c.number_format or "General",
                value_formatted=_format_value(value, c.number_format),
                formula=formula,
                merged_span=merges.get(addr),
            )
    return store


def read_workbook(path: str) -> dict[str, CellStore]:
    """Read every sheet in the workbook into its own CellStore."""
    names = openpyxl.load_workbook(path, read_only=True).sheetnames
    return {name: read_sheet(path, name) for name in names}


def _format_value(value, number_format: str | None) -> str | None:
    """Best-effort human-rendered form. Deliberately conservative — when in doubt,
    fall back to str(value). The raw value is always preserved separately, so this
    never loses information; it only mirrors what a human sees.
    """
    if value is None:
        return None
    if isinstance(value, (_dt.datetime, _dt.date)):
        return value.strftime("%Y-%m-%d")
    # NOTE: full Excel number-format emulation is deferred. For now we keep the raw
    # string; downstream consumers have the raw value + number_format to render.
    return str(value)
