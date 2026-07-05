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

from openpyxl.utils import column_index_from_string

from .models import Axis, RelationshipSchema, TableSchema
from .part2_prepass import split_addr


def _addr_key(addr: str):
    col, row = split_addr(addr)
    return (row, column_index_from_string(col))

# Read at call-time (not import-time) so a .env loaded at startup is picked up.
def _anthropic_model() -> str:
    return os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-6")


def _openai_cfg() -> tuple[str, str | None, str]:
    base = os.environ.get("OPENAI_BASE_URL", "https://api.ilmu.ai/v1")
    key = os.environ.get("OPENAI_API_KEY") or os.environ.get("ILMU_API_KEY")
    model = os.environ.get("OPENAI_MODEL", "ilmu-glm-5.1")
    return base, key, model


# ---------------------------------------------------------------------------
# Large-sheet handling — the region schema is already small by construction
# ---------------------------------------------------------------------------
# The region summary describes a table's SHAPE (bbox, header text, key extent,
# value rectangle), not its cells, so a 700-row statement and a 30-row one produce
# summaries of nearly the same size — the row count only changes a `count` int and
# the key's first/last sample addresses. That removes the context bloat P-24 used
# to fight with row-downsampling. This guard only fires on a pathological sheet
# with very many wide regions: it trims the key-label samples and the redundant
# per-column value list, never a structural field.

def _summary_char_cap() -> int:
    return int(os.environ.get("P1_SUMMARY_CHAR_CAP", "50000"))  # ~12k tokens


def _compact_summary(summary: dict) -> dict:
    cap = _summary_char_cap()
    if len(json.dumps(summary)) <= cap:
        return summary
    s = json.loads(json.dumps(summary))  # deep copy
    trimmed = False
    for reg in s.get("regions", []):
        key = reg.get("key")
        if key and len(key.get("labels") or {}) > 2:
            labels = key["labels"]
            first, last = min(labels, key=_addr_key), max(labels, key=_addr_key)
            key["labels"] = {a: labels[a] for a in (first, last)}
            trimmed = True
        vals = reg.get("values")
        if vals and "col_letters" in vals:  # `cols` [lo,hi] already conveys the span
            vals.pop("col_letters")
            trimmed = True
    if trimmed:
        s["_note"] = (s.get("_note", "") +
                      " (LARGE SHEET: key labels trimmed to first+last — the key column "
                      "still spans its full extent; enumerate rows via extent, not labels.)")
    return s


# ---------------------------------------------------------------------------
# Public entry
# ---------------------------------------------------------------------------

def build_schema(summary: dict, *, backend: str = "ai",
                 capture: dict | None = None) -> RelationshipSchema:
    """`capture`, if given, is filled with {"llm_in": {system, user}, "llm_out": raw}
    so the pipeline can persist the exact prompt and response (mirrors p2b)."""
    if backend == "heuristic":
        if capture is not None:
            capture["llm_in"] = "no llm used (heuristic backend)"
            capture["llm_out"] = "no llm used (heuristic backend)"
        return heuristic_schema(summary)
    if backend == "ai":
        return ai_schema(summary, capture=capture)
    if backend == "openai":
        return openai_schema(summary, capture=capture)
    raise ValueError(f"unknown backend: {backend!r}")


# ---------------------------------------------------------------------------
# AI backend
# ---------------------------------------------------------------------------

_SYSTEM = """You map the STRUCTURE of an accounting spreadsheet. You are given a \
values-free SCHEMA summary of one sheet, organised as a list of `regions`. You output \
ONLY coordinates and labels that describe the tables — never a numeric cell value.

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

HOW TO READ THE SUMMARY — each region describes ONE table's shape, not its cells:
- `band` / `rows` — the region's column and row extent (its bounding box).
- `col_types` — the data type of each column (text / number / date / mixed).
- `header_rows` — {row: {col: header TEXT}} — the column-header row(s). This is the
  actual text of each column's header (e.g. {"7": {"B":"Business Date","O":"Net Total",
  "R":"AMEX", ...}}). USE this text to tell the key column from the value columns: the
  independent variable is the column the others are looked up BY (a date, an item, a
  name); the dependent variables are the measured series. A header cell's address is
  its column letter + the header row number (col "O", row 7 -> "O7").
- `key` — the summary's best guess at the key (ind_var) column: {col, kind, extent:
  [first,last], count, labels:{sample}}. `extent` gives the FIRST and LAST key cell of
  the column; `labels` is only a SAMPLE (a long column shows a few, not all). `count`
  is the true number of rows. This is a hint — trust the header text over it if they
  disagree.
- `values` — the numeric body as a RECTANGLE: {cols:[lo,hi], col_letters:[...],
  rows:[lo,hi]}. EVERY column in `col_letters` is a de_var value column — map ALL of
  them, not a subset. No individual numbers are listed; the rectangle stands for the
  whole body.
- `titles` — {addr: text} standalone/merged all-text cells (section headers like
  "INCOME"). A titles cell ABOVE the first data row is this region's title candidate;
  a titles cell BELOW earlier data rows (mid-region) STARTS A NEW TABLE beneath it
  (e.g. a "FEBRUARY INCOME" row splitting a sheet into stacked monthly tables).
- `dimension_labels`, `merged`, `footer` — pattern signals, described in the rules.
- `formulas` — {col: {count, sample: {addr: formula}}} — a SAMPLE (not every row) of
  the formula pattern found in that column, with every literal number replaced by
  '#' (you must never see a value, even one hiding inside a formula — same boundary
  as the rest of this summary). Use it ONLY to recognise that a column is COMPUTED
  (`=SUM(...)` -> a total; `=+colA-colB` -> derived from two other columns) rather
  than raw-entered — a computed column is still real numeric data and belongs in
  `values`/de_vars exactly like a raw-entered one. Do NOT use `formulas` to decide
  which columns belong to which merged group, or to extend a merge span beyond what
  `merged` reports — that is resolved deterministically downstream from the actual
  (unsanitized) formulas; just map the merge's anchor cell as usual and let the
  executor handle it.
- `preamble` (sheet-level) — report metadata above the data (report name, print date,
  filters). NEVER a title, header, or data row; ignore it.

RULES:
- Emit ONE table per region normally. Emit MULTIPLE tables from one region only when a
  `titles` cell sits below that region's earlier data rows (a stacked section starts
  there) — one table per section. Emit SEPARATE regions' tables separately: two regions
  are already split by a blank-column gap (side-by-side independent blocks) and must
  never be merged.
- ind_var is the key axis; de_vars are the value series. One ind_var, N de_vars.
  ind_var is the column holding the row LABELS/dates (the `key` col, unless header text
  says otherwise) — NOT always column A. de_vars are ALL the `values` columns.
- KEYLESS REGION: if a region has NO `key` field, it is a bare numeric matrix with no
  label axis. Set ind_var.header_cells: [] and map EVERY `values` column as a de_var —
  NEVER promote one of the numeric value columns to be the key/ind_var (that would turn
  its numbers into row labels and lose them). The executor keys such rows by position.
- header_cells is always a list: top header layer first, leaf last. One element for a
  flat header; multiple for a stacked header. Use [] when a column has NO header row in
  the region (the executor infers the column from the data rows). Build a header cell
  address as <column letter><header row number> from `header_rows`.
- de_var header_cells must be in a VALUE column, never the ind_var column, and must come
  from a `header_rows` row (above the data). NEVER reuse ind_var or title cells, and
  NEVER use a `footer` row, as a de_var header. If a value column has no header, use
  header_cells: [] with an optional label.
- title: the `titles` cell nearest ABOVE the region's first data row (e.g. "INCOME",
  "RENTAL PROPERTY EXPENSES"). Do NOT pick a `dimension_labels` cell as a title — those
  are one-off metadata labels (e.g. "YEAR" next to a year number), not section headers.
  title is a cell REFERENCE, never text.
- data_rows: list just the FIRST and LAST key cell of each table (from `key.extent`, or
  the region's row span in the key column). The executor mechanically enumerates every
  row between them — do NOT try to list all rows, even for a long sheet.
- MERGED GROUP HEADERS: if a value column's header is the anchor of a `merged` entry
  spanning MULTIPLE columns in one row (a group name over unlabeled sub-columns), map
  exactly ONE de_var to that anchor (header_cells: [the anchor]). Do NOT guess the
  sub-columns and do NOT refuse — the executor expands it into one de_var per spanned
  column automatically. Never lose a whole region's data over one unlabeled group.
- TOTAL/SUBTOTAL rows: a `footer.subtotal_rows` cell in the SAME column as the ind_var
  belongs IN that table's data_rows (its extent already covers it) — do NOT make a
  separate table for it. If a total's label/value sits in a DIFFERENT column from the
  rest, make a separate one-row table keyed by the meaningful label cell.
- `footer.display_only_rows` are all-text duplicate rows (e.g. a "Grand Total" of
  formatted strings). NEVER use any cell from these rows as a data_row, title, or
  de_var header. Ignore them.
- PERIOD-NAMED SUBTOTAL ROWS ARE NOT TITLES: a row labelled with a month/period name
  that sums the dated rows above it closes that block — it is not the title of the block
  below. Do not use it as a title.
- Do NOT emit any numeric value. Even titles are cell references, not text.
- If you cannot confidently map the sheet, set "refused": true and give a
  "refuse_reason". Refusing is correct and preferred over guessing."""


def ai_schema(summary: dict, capture: dict | None = None) -> RelationshipSchema:
    try:
        import anthropic
    except ImportError as e:  # pragma: no cover
        raise RuntimeError(
            "anthropic SDK not installed. `pip install anthropic`, or run with "
            "backend='heuristic' for local testing without the API."
        ) from e

    client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY
    summary = _compact_summary(summary)
    user = "Structural summary (NO numeric values):\n\n" + json.dumps(summary, indent=2)
    if capture is not None:
        capture["llm_in"] = {"system": _SYSTEM, "user": user}
    msg = client.messages.create(
        model=_anthropic_model(),
        # Row enumeration is mechanical in Part 3, so the model emits only a small
        # sample of data_rows — the output stays compact even for huge sheets.
        max_tokens=int(os.environ.get("ANTHROPIC_MAX_TOKENS", "8192")),
        system=_SYSTEM,
        messages=[{"role": "user", "content": user}],
    )
    text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
    if capture is not None:
        capture["llm_out"] = text
    return _parse(summary["sheet"], text)


def openai_schema(summary: dict, capture: dict | None = None) -> RelationshipSchema:
    """Call any OpenAI-compatible Chat Completions endpoint (default: ilmu.ai).
    Stdlib-only, so no extra dependency. Requests JSON output via response_format."""
    base_url, api_key, model = _openai_cfg()
    if not api_key:
        raise RuntimeError(
            "no API key: set OPENAI_API_KEY (or ILMU_API_KEY) in .env or the environment. "
            "Or run with backend='heuristic' for no-key local testing."
        )
    summary = _compact_summary(summary)
    user = ("Structural summary (NO numeric values). Respond with ONLY the JSON "
            "object, no prose:\n\n" + json.dumps(summary, indent=2))
    if capture is not None:
        capture["llm_in"] = {"system": _SYSTEM, "user": user}
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": _SYSTEM},
            {"role": "user", "content": user},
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
    retries = int(os.environ.get("OPENAI_RETRIES", "6"))
    base = float(os.environ.get("OPENAI_BACKOFF_BASE", "2"))
    backoff_cap = float(os.environ.get("OPENAI_BACKOFF_CAP", "60"))
    last_err = None
    for attempt in range(retries + 1):
        retry_after = None
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = json.loads(resp.read().decode())
            text = body["choices"][0]["message"]["content"]
            if capture is not None:
                capture["llm_out"] = text
            return _parse(summary["sheet"], text)
        except (TimeoutError, socket.timeout, urllib.error.URLError) as e:
            last_err = e  # transient (slow model / network) — retry
        except urllib.error.HTTPError as e:
            # 429 (rate limit) and 5xx are worth a retry; 4xx auth/validation are not
            if e.code in (429, 500, 502, 503, 504):
                last_err = e
                ra = e.headers.get("Retry-After") if e.headers else None
                if ra and str(ra).strip().isdigit():
                    retry_after = float(ra)  # honor server's backoff directive
            else:
                raise
        if attempt == retries:
            break
        # Exponential backoff (2s, 4s, 8s, …, capped), or the server's Retry-After
        # if it gave one. This is what a 429 storm needs — a fixed 2s×n ramp gives
        # up far too early when several sheets hit the limit back-to-back.
        delay = retry_after if retry_after is not None else min(base ** (attempt + 1), backoff_cap)
        time.sleep(delay)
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
    """One table per region that has both a key column and a value rectangle: the
    key column is the ind_var, every `values` column a de_var, and the key's extent
    the data_rows (Part 3 fills the rest). Good enough to smoke-test the pipeline
    end to end without the API; the AI backend is the real mapper.
    """
    sheet = summary["sheet"]
    tables = []
    for reg in summary.get("regions", []):
        key = reg.get("key")
        vals = reg.get("values")
        if not key or not vals:
            continue
        header_rows = reg.get("header_rows") or {}
        hdr_row = min((int(r) for r in header_rows), default=None)
        ind_col = key["col"]
        ind_header = f"{ind_col}{hdr_row}" if hdr_row is not None else None
        ind_var = Axis(header_cells=[ind_header] if ind_header else [], label=None)
        de_vars = [
            Axis(header_cells=[f"{c}{hdr_row}"] if hdr_row is not None else [],
                 label=None)
            for c in vals.get("col_letters") or []
        ]
        tables.append(TableSchema(
            title=None, ind_var=ind_var, de_vars=de_vars,
            data_rows=list(key.get("extent") or []),
            confidence=0.4,
            warnings=["heuristic backend: region guess, not AI-mapped"],
        ))
    if not tables:
        return RelationshipSchema(
            sheet=sheet, table_count=0, tables=[], refused=True,
            refuse_reason="heuristic: no region with a clear key + value rectangle",
        )
    return RelationshipSchema(sheet=sheet, table_count=len(tables), tables=tables)
