"""Part 2b — AI relationship schema.

Takes the values-free structural summary (part2_prepass) and produces the
RelationshipSchema — the contract Part 3 consumes. Coordinates and structure only,
never a value (ADR 1.1).

Three backends:
  - `ai_schema`      : calls the Claude API (Anthropic SDK).
  - `openai_schema`  : any OpenAI-compatible Chat Completions endpoint (e.g. ilmu.ai).
                       Stdlib-only (urllib); reads base_url/key/model from env.
  - `heuristic_schema`: pure-code single-table guess, for local testing with no API
                        key. Handles the common "one text key column + numeric value
                        columns under a header row" shape.

Select with backend="ai" | "openai" | "heuristic". The output type is identical, so
Part 3 doesn't care which produced it.
"""

from __future__ import annotations

import json
import os
import socket
import time
import urllib.error
import urllib.request

from openpyxl.utils import column_index_from_string, get_column_letter

from .models import Axis, RelationshipSchema, TableSchema
from .part2_prepass import split_addr

# Read at call-time (not import-time) so a .env loaded at startup is picked up.
def _anthropic_model() -> str:
    return os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-6")


def _openai_cfg() -> tuple[str, str | None, str]:
    base = os.environ.get("OPENAI_BASE_URL", "https://api.ilmu.ai/v1")
    key = os.environ.get("OPENAI_API_KEY") or os.environ.get("ILMU_API_KEY")
    model = os.environ.get("OPENAI_MODEL", "ilmu-glm-5.1")
    return base, key, model


# ---------------------------------------------------------------------------
# Public entry
# ---------------------------------------------------------------------------

def build_schema(summary: dict, *, backend: str = "ai") -> RelationshipSchema:
    if backend == "heuristic":
        return heuristic_schema(summary)
    if backend == "ai":
        return ai_schema(summary)
    if backend == "openai":
        return openai_schema(summary)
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
      "title": {"text_from_cell": "A4"} | null,
      "ind_var": {"header_cells": ["A2"], "label": "Item" | null},
      "de_vars": [ {"header_cells": [], "label": "Amount"} ],
      "data_rows": ["A3","A4"],
      "confidence": 0.0-1.0,
      "warnings": ["..."]
    }
  ],
  "refused": false,
  "refuse_reason": null
}

Rules:
- header_cells is always a list: top header layer first, leaf last. One element for a
  flat header; multiple for a stacked header. Use [] when the axis has NO column header
  in the sheet (the executor will infer the column from data-row positions).
- ind_var is the key axis (independent variable); de_vars are the value series
  (dependent variables). One ind_var, N de_vars per table.
- The ind_var is the leftmost column whose cells actually contain the row LABELS — this
  is NOT always column A. If column A has section headers and the row labels sit in
  column B, the ind_var column is B.
- de_var header_cells must be in the VALUE column, never in the ind_var column. If the
  value column has no explicit column header, use header_cells: [] and optionally
  supply a label. Do NOT reuse ind_var or title cells as de_var header_cells.
- title should be the standalone section-header cell nearest above the data block
  (e.g. "INCOME", "RENTAL PROPERTY EXPENSES"). Do NOT pick a cell listed in
  dimension_labels as the title — those are period/metadata labels (e.g. "YEAR"
  adjacent to a year number), not section headers.
- numeric_columns lists every column letter that has at least one real number or date
  cell. Use this to identify ALL de_var columns — do not rely solely on
  number_format_groups (which only captures non-general formats). If a column letter
  appears in numeric_columns AND that column's cell in the sheet's own header row (see
  header_row_candidates) is in text_anchor_cells, it is a de_var column. The header row
  is whatever header_row_candidates identifies for THIS sheet — it is not a fixed row
  number and varies from sheet to sheet. Map ALL such columns, not just a subset.
- If a text_anchor_cell is the anchor of a merged_anchors entry that spans MULTIPLE
  columns in the SAME row (e.g. a payment-method name merged across 3 columns with no
  sub-header row naming the individual sub-columns), still map exactly ONE de_var to
  that anchor cell (header_cells: [the anchor address]). Do NOT guess which of the
  spanned columns is "the" value column, and do NOT refuse the table over this — the
  executor expands one such de_var into one column per cell in the merge span
  automatically. Refusing an otherwise-mappable table only because one header group has
  unlabeled sub-columns loses every other column's data too; map everything you can.
- data_rows lists the ind-var (key) CELL addresses, one per data row. Every address
  you list MUST appear in either text_anchor_cells (text labels) OR period_anchors
  (date/period cells) — both are valid key cells. Never invent an address for a cell
  not in either list — if a cell isn't in the summary, it's empty.
- TOTAL/SUBTOTAL rows belong in the same table as the data rows they summarize, even if
  separated by a blank separator row, PROVIDED the label cell is in the SAME column as
  the other data_rows AND the total's numeric value appears in the SAME column family as
  the other de_var values (visible from number_format_groups). If the total row's label
  or value is in a DIFFERENT column from the rest, create a separate one-row table for
  it. In that separate table, use the cell that contains the meaningful label text as
  the sole data_row. If the ind_var column cell is blank or whitespace and a nearby cell
  (in the same row) has a meaningful label in text_anchor_cells, use THAT cell as the
  data_row — never prefer a blank/whitespace cell over a populated label cell.
- trailing_anchor_cells are summary/footer rows (e.g. "Subtotal") that appear in the
  same column as a period-keyed data block but AFTER the last date row. If a
  trailing_anchor_cell is in the same column as the ind_var, INCLUDE it in that
  table's data_rows — do NOT create a separate table for it.
- display_footer_rows lists row NUMBERS that are all-text display duplicates of
  summary rows (e.g. a "Grand Total" row where every value is a formatted text string).
  Do NOT use any cell from a display_footer_row as a data_row, title, or de_var
  header. Ignore these rows entirely.
- de_var header_cells MUST come from rows whose row number is LESS THAN the row number
  of the first entry in data_rows (i.e. above the data, not below it). Never pick a
  de_var header from a row that is at the same level or below the data rows. This
  means trailing_anchor_cells and footer rows MUST NEVER be used as de_var header_cells.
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
        model=_anthropic_model(),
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


def openai_schema(summary: dict) -> RelationshipSchema:
    """Call any OpenAI-compatible Chat Completions endpoint (default: ilmu.ai).
    Stdlib-only, so no extra dependency. Requests JSON output via response_format."""
    base_url, api_key, model = _openai_cfg()
    if not api_key:
        raise RuntimeError(
            "no API key: set OPENAI_API_KEY (or ILMU_API_KEY) in .env or the environment. "
            "Or run with backend='heuristic' for no-key local testing."
        )
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": _SYSTEM},
            {"role": "user", "content": "Structural summary (NO values). Respond with "
             "ONLY the JSON object, no prose:\n\n" + json.dumps(summary, indent=2)},
        ],
        "response_format": {"type": "json_object"},
        "temperature": 0,
    }
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=json.dumps(payload).encode(),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    timeout = float(os.environ.get("OPENAI_TIMEOUT", "300"))
    retries = int(os.environ.get("OPENAI_RETRIES", "2"))
    last_err = None
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = json.loads(resp.read().decode())
            text = body["choices"][0]["message"]["content"]
            return _parse(summary["sheet"], text)
        except (TimeoutError, socket.timeout, urllib.error.URLError) as e:
            last_err = e  # transient (slow model / network) — retry
        except urllib.error.HTTPError as e:
            # 429/5xx are worth a retry; 4xx auth/validation are not
            if e.code in (429, 500, 502, 503, 504):
                last_err = e
            else:
                raise
        time.sleep(2 * (attempt + 1))
    raise RuntimeError(
        f"openai backend failed after {retries + 1} attempt(s) "
        f"(timeout={timeout}s): {last_err}"
    )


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
            ind_var=_axis(t.get("ind_var")),
            de_vars=[_axis(d) for d in (t.get("de_vars") or [])],
            data_rows=t.get("data_rows") or [],
            confidence=t.get("confidence"),
            warnings=t.get("warnings") or [],
        )
        for t in (data.get("tables") or [])
    ]
    return RelationshipSchema(
        sheet=sheet, table_count=data.get("table_count", len(tables)), tables=tables,
    )


def _axis(d) -> Axis:
    """Build an Axis, coercing null/missing/malformed fields to safe defaults.
    The model sometimes emits header_cells: null (would otherwise crash
    iteration), or — rarer, seen on chua-a's CR sheet — a bare cell-address
    string instead of the {"header_cells": [...]} object shape, e.g.
    "de_vars": ["B1", "C1"] rather than [{"header_cells": ["B1"]}, ...]. The
    intent is unambiguous (a single header cell), so treat a bare string as
    shorthand rather than raising. (P-15)"""
    if isinstance(d, str):
        return Axis(header_cells=[d], label=None)
    d = d or {}
    return Axis(header_cells=d.get("header_cells") or [], label=d.get("label"))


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
