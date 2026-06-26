"""Part 2b — AI relationship schema.

Takes the values-free structural summary (part2_prepass) and produces the
RelationshipSchema — the contract Part 3 consumes. Coordinates and structure only,
never a value (ADR 1.1).

Two backends:
  - `ai_schema`      : calls the Claude API (default).
  - `heuristic_schema`: pure-code single-table guess, for local testing with no API
                        key. Handles the common "one text key column + numeric value
                        columns under a header row" shape.

Select with backend="ai" | "heuristic". The output type is identical either way, so
Part 3 doesn't care which produced it.
"""

from __future__ import annotations

import json
import os

from openpyxl.utils import column_index_from_string, get_column_letter

from .models import Axis, RelationshipSchema, TableSchema
from .part2_prepass import split_addr

DEFAULT_MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-6")


# ---------------------------------------------------------------------------
# Public entry
# ---------------------------------------------------------------------------

def build_schema(summary: dict, *, backend: str = "ai") -> RelationshipSchema:
    if backend == "heuristic":
        return heuristic_schema(summary)
    if backend == "ai":
        return ai_schema(summary)
    raise ValueError(f"unknown backend: {backend!r}")


# ---------------------------------------------------------------------------
# AI backend
# ---------------------------------------------------------------------------

_SYSTEM = """You map the STRUCTURE of an accounting spreadsheet. You are given a \
values-free structural summary of one sheet. You output ONLY coordinates and labels \
that describe the tables — never a cell value.

Return strict JSON matching this shape:
{
  "table_count": <int>,
  "tables": [
    {
      "title": {"text_from_cell": "A1"} | null,
      "ind_var": {"header_cells": ["A2"], "label": "Item" | null},
      "de_vars": [ {"header_cells": ["B1","B2"], "label": null} ],
      "data_rows": ["A3","A4"],
      "confidence": 0.0-1.0,
      "warnings": ["..."]
    }
  ],
  "refused": false,
  "refuse_reason": null
}

Rules:
- header_cells is ALWAYS a list, top header layer first, leaf last. Flat header = one
  element. Stacked/merged multi-layer header = many.
- ind_var is the key axis (independent variable); de_vars are the value series
  (dependent variables). One ind_var, N de_vars per table.
- data_rows lists the ind-var (key) CELL addresses, one per data row.
- Do NOT emit any value. Even titles are cell references, not text.
- If you cannot confidently map the sheet, set "refused": true and give a
  "refuse_reason". Refusing is correct and preferred over guessing."""


def ai_schema(summary: dict) -> RelationshipSchema:
    try:
        import anthropic
    except ImportError as e:  # pragma: no cover
        raise RuntimeError(
            "anthropic SDK not installed. `pip install anthropic`, or run with "
            "backend='heuristic' for local testing without the API."
        ) from e

    client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY
    msg = client.messages.create(
        model=DEFAULT_MODEL,
        max_tokens=4096,
        system=_SYSTEM,
        messages=[{
            "role": "user",
            "content": "Structural summary (NO values):\n\n"
                       + json.dumps(summary, indent=2),
        }],
    )
    text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
    return _parse(summary["sheet"], text)


def _parse(sheet: str, text: str) -> RelationshipSchema:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("```", 2)[1]
        text = text[4:] if text.lower().startswith("json") else text
    data = json.loads(text)
    if data.get("refused"):
        return RelationshipSchema(
            sheet=sheet, table_count=0, tables=[],
            refused=True, refuse_reason=data.get("refuse_reason"),
        )
    tables = [
        TableSchema(
            title=t.get("title"),
            ind_var=Axis(**t["ind_var"]),
            de_vars=[Axis(**d) for d in t["de_vars"]],
            data_rows=t["data_rows"],
            confidence=t.get("confidence"),
            warnings=t.get("warnings", []),
        )
        for t in data["tables"]
    ]
    return RelationshipSchema(
        sheet=sheet, table_count=data.get("table_count", len(tables)), tables=tables,
    )


# ---------------------------------------------------------------------------
# Heuristic backend (no API key needed)
# ---------------------------------------------------------------------------

def heuristic_schema(summary: dict) -> RelationshipSchema:
    """Single-table guess: pick the first header-candidate row, treat the first
    all_text column as the ind var and each all_numeric column as a de var. Good
    enough to smoke-test the pipeline end to end without the API.
    """
    sheet = summary["sheet"]
    cols = summary["columns"]
    headers = summary["header_row_candidates"]

    text_cols = [c for c, p in cols.items() if p in ("all_text", "mixed")]
    num_cols = [c for c, p in cols.items() if p == "all_numeric"]
    if not text_cols or not num_cols:
        return RelationshipSchema(
            sheet=sheet, table_count=0, tables=[], refused=True,
            refuse_reason="heuristic: no clear text-key + numeric-value columns",
        )

    ind_col = min(text_cols, key=column_index_from_string)
    header_row = headers[0] if headers else None

    # data rows = ind-var-column cells below the header row that have a numeric
    # neighbour in some de var column.
    data_rows = []
    for addr in summary["text_anchor_cells"]:
        col, row = split_addr(addr)
        if col == ind_col and (header_row is None or row > header_row):
            data_rows.append(addr)

    ind_header = f"{ind_col}{header_row}" if header_row else None
    ind_var = Axis(header_cells=[ind_header] if ind_header else [], label=None)
    de_vars = [
        Axis(header_cells=[f"{c}{header_row}"] if header_row else [], label=None)
        for c in sorted(num_cols, key=column_index_from_string)
    ]

    table = TableSchema(
        title=None, ind_var=ind_var, de_vars=de_vars, data_rows=data_rows,
        confidence=0.4,
        warnings=["heuristic backend: single-table guess, not AI-mapped"],
    )
    return RelationshipSchema(sheet=sheet, table_count=1, tables=[table])
