"""Shared data models used by spreadsheet extraction.

Extraction follows three steps:

1. Read populated cells and sheet layout.
2. Map headers and rows into a table shape.
3. Use that shape and the captured cells to create records.

The records below define the shared data shapes for those steps.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Optional

CellType = Literal["number", "text", "date", "bool", "empty"]


# ---------------------------------------------------------------------------
# Captured spreadsheet cells
# ---------------------------------------------------------------------------

@dataclass
class Cell:
    """One populated cell, captured verbatim. No interpretation."""

    address: str               # e.g. "B3"
    value: object              # raw stored value (number / str / datetime)
    type: CellType
    number_format: str = "General"
    value_formatted: Optional[str] = None   # value with number_format applied
    formula: Optional[str] = None            # formula text if any (e.g. "=B3+B4")
    merged_span: Optional[str] = None        # e.g. "A2:C2" if this cell anchors a merge
    is_text_number: bool = False             # a numeric-looking string (e.g. "62,087.00")


@dataclass
class CellStore:
    """The fidelity read of one sheet: every populated cell, by address.

    `merges`: every cell ADDRESS that sits inside a merged range -> that range's
    string ("I1:K1"), for every member of the range, not just its top-left anchor.
    Kept separate from `cells` because most merge members hold no value at all
    (Excel blanks every cell but the anchor) — they'd never qualify as a
    "populated cell", but their membership is still a real structural fact about
    the sheet (which columns move together as one group), even when only the
    top-left cell contains a value.

    `hidden_rows`/`hidden_cols`: row numbers / column letters the sheet's author
    hid (Excel's row/column hide, not a filter) — informational only for now, not
    acted on anywhere downstream. Captured because "hidden" is a real structural
    fact from the file (often means "supporting detail the author collapsed away,
    not part of the intended visible report") that would otherwise be invisible:
    openpyxl still returns a hidden cell's value like any other, so `cells` alone
    can't tell a reader which rows/columns were actually meant to be seen."""

    sheet: str
    cells: dict[str, Cell] = field(default_factory=dict)
    merges: dict[str, str] = field(default_factory=dict)
    hidden_rows: list[int] = field(default_factory=list)
    hidden_cols: list[str] = field(default_factory=list)

    def get(self, address: str) -> Optional[Cell]:
        return self.cells.get(address)

    def __contains__(self, address: str) -> bool:
        return address in self.cells


# ---------------------------------------------------------------------------
# Table layout inferred from headers
# ---------------------------------------------------------------------------
# This schema holds addresses and structure, never cell values. `header_cells` is always a list
# (top layer first, leaf last); a flat header is a one-element list, a stacked
# multi-layer header lists every layer.

@dataclass
class Axis:
    """A key or value column, named from its header cells."""

    header_cells: list[str] = field(default_factory=list)
    label: Optional[str] = None   # May be assembled from header_cells later.


@dataclass
class TableSchema:
    title: Optional[dict]          # {"text_from_cell": "A1"} or None
    ind_var: Axis                  # the key axis
    de_vars: list[Axis]            # the value series
    data_rows: list[str]           # ind-var (key) cell addresses
    confidence: Optional[float] = None
    warnings: list[str] = field(default_factory=list)


@dataclass
class RelationshipSchema:
    """Mapped tables and any reason the sheet layout was refused."""

    sheet: str
    table_count: int
    tables: list[TableSchema] = field(default_factory=list)
    # Set when the sheet layout cannot be mapped with enough confidence.
    refused: bool = False
    refuse_reason: Optional[str] = None


# ---------------------------------------------------------------------------
# Extracted records
# ---------------------------------------------------------------------------

@dataclass
class ValueSlot:
    value: object
    value_formatted: Optional[str]
    source_cell: str


@dataclass
class Record:
    key: object                          # ind var value (copied verbatim)
    values: dict[str, ValueSlot]         # de var label -> slot
    source: dict                         # {"sheet": ..., "ind_var_cell": ...}


@dataclass
class TableResult:
    """Rows and source mapping produced for one spreadsheet table."""

    table_title: Optional[str]
    ind_var_label: Optional[str]
    rows: list[Record]
    source: dict
    warnings: list[str] = field(default_factory=list)
    # The table's left-to-right measure order, based on column position. Later
    # processing uses this order instead of scanning rows, which fails on sparse
    # rows. This is empty for
    # table shapes that don't have a fixed column order (uncaptured cells,
    # period-block single-value tables).
    de_var_order: list[str] = field(default_factory=list)
