"""Shared data models — the contract between the three parts.

The whole pipeline composes as:

    extract(sheet) = execute( ai_schema( fidelity(sheet) ), fidelity(sheet) )
                     └ Part 3 ┘ └─ Part 2 ─┘ └ Part 1 ┘     └── Part 1 ──┘

Part 1 produces a `CellStore`. Part 2 produces a `RelationshipSchema` (the seam Part 3
consumes). Part 3 turns those into `Record`s. Keeping every shape in one module means
the contract is defined exactly once.

See docs/design-sheet-extraction.md.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Optional

CellType = Literal["number", "text", "date", "bool", "empty"]


# ---------------------------------------------------------------------------
# Part 1 — Fidelity read output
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
    string ("I1:K1"), for EVERY member of the range, not just its top-left anchor.
    Kept separate from `cells` because most merge members hold no value at all
    (Excel blanks every cell but the anchor) — they'd never qualify as a
    "populated cell", but their membership is still a real structural fact about
    the sheet (which columns move together as one group), independent of whether
    any of them happen to carry data. See ADR 1.4 / P-32.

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
# Part 2 — Relationship schema (THE CONTRACT)
# ---------------------------------------------------------------------------
# Addresses and structure only — never a value. `header_cells` is always a list
# (top layer first, leaf last); a flat header is a one-element list, a stacked
# multi-layer header lists every layer. See design §2.4.

@dataclass
class Axis:
    """An ind var (key) or de var (value) column, named by its header stack."""

    header_cells: list[str] = field(default_factory=list)
    label: Optional[str] = None   # may be None: Part 3 assembles from header_cells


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
    sheet: str
    table_count: int
    tables: list[TableSchema] = field(default_factory=list)
    # Set when Part 2 cannot confidently map the sheet — Part 3 refuses to run.
    refused: bool = False
    refuse_reason: Optional[str] = None


# ---------------------------------------------------------------------------
# Part 3 — Final records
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
    table_title: Optional[str]
    ind_var_label: Optional[str]
    rows: list[Record]
    source: dict
    warnings: list[str] = field(default_factory=list)
    # The table's true left-to-right de_var order (by column position), as
    # resolved by Part 3 — Part 4 uses this directly instead of inferring
    # order from scanning rows, which breaks on sparse rows (P-30). Empty for
    # table shapes that don't have a fixed column order (uncaptured cells,
    # period-block single-value tables).
    de_var_order: list[str] = field(default_factory=list)
