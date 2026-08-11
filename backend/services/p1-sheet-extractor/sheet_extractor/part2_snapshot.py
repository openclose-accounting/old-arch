"""Part 2 — Single-call full-sheet snapshot schema.

See `docs.md` (this directory) for the design note and working log of how this
came to be, and `docs/p1-sheet-extractor/p1-adr.md` (the entry documenting this
shift, plus ADR 1.1/1.2/1.3 historical context) for why an earlier version of
this pipeline never showed the AI a real cell value, and why that approach was
superseded.

ONE LLM call per sheet:

  - **Input:** every populated cell's value (no values-free summary — showing the
    AI real values is the whole point of this design), plus every merge (capped)
    and every formula (deduped by shape) from Part 1's fidelity read. If the value
    dump would exceed
    `P1_SNAPSHOT_CHAR_CAP` characters it falls back to a capped, reading-order sample
    instead of the full dump — a pure size safety valve, not a design choice; see
    docs.md for the 65KB/429 incident that makes this necessary on large sheets.
  - **System prompt:** find every table in the sheet and sort each one into its
    structure — coordinates and labels only, never a value.
  - **Output:** the SAME `ind_var`/`data_rows`/etc. Part 3 already consumes, but
    `de_vars` is a NESTED dict mirroring the sheet's own header hierarchy (a merged
    group header's sub-columns nest inside it) instead of a flat list — see
    `_flatten_de_vars` below for how that gets turned back into the flat
    `list[Axis]` `RelationshipSchema`/Part 3 expect. `table_name` is the sheet's own
    preamble key:value pairs (e.g. `{"REPORT": "...", "MONTH": "..."}`) when present,
    else a short descriptive string — either way it's informational only; Part 3
    doesn't read it, but it stays visible in the raw `5_llm_out.json`.

`capture`, if given to `snapshot_schema`, collects the one call:
    {"llm_in": {"system", "user"}, "llm_out": "<raw json>"} — the shape
`pipeline.py`'s phase-5 persistence expects, so it needs no per-backend branch.
"""

from __future__ import annotations

import json
import os
import re

from openpyxl.utils import column_index_from_string, get_column_letter

from .addr import split_addr
from .models import Axis, CellStore, RelationshipSchema, TableSchema

# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

# Read at call-time (not import-time) so a .env loaded at startup is picked up.
def _anthropic_model() -> str:
    return os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-6")


def _openai_cfg() -> tuple[str, str | None, str]:
    base = os.environ.get("OPENAI_BASE_URL", "https://api.ilmu.ai/v1")
    key = os.environ.get("OPENAI_API_KEY") or os.environ.get("ILMU_API_KEY")
    model = os.environ.get("OPENAI_MODEL", "ilmu-glm-5.1")
    return base, key, model


def _axis(d) -> Axis:
    """Build an Axis, coercing null/missing/malformed fields to safe defaults.
    The model sometimes emits header_cells: null (would otherwise crash
    iteration), or a bare cell-address string instead of the
    {"header_cells": [...]} object shape, e.g. "de_vars": ["B1", "C1"] rather
    than [{"header_cells": ["B1"]}, ...]. The intent is unambiguous (a single
    header cell), so treat a bare string as shorthand rather than raising."""
    if isinstance(d, str):
        return Axis(header_cells=[d], label=None)
    d = d or {}
    return Axis(header_cells=d.get("header_cells") or [], label=d.get("label"))


# Matches EITHER a full cell reference (letters immediately followed by digits,
# e.g. "F12", "AB100") OR a standalone digit run. Alternation order matters:
# trying the cell-reference shape first consumes "F12" as one token so the scan
# never restarts mid-run at just the "12".
_TOKEN_RE = re.compile(r"[A-Za-z]+\d+|\d+(?:\.\d+)?")


def _formula_shape(formula: str, row: int) -> str:
    """The RELATIVE shape of a formula for dedup purposes: a cell reference whose
    row number equals the formula's own row is normalized to `<col>{r}` — row 12's
    `=+F12-G12` and row 40's `=+F40-G40` both become `=+F{r}-G{r}`, the same shape
    just shifted down the column, which is what 'the same formula copied down'
    means. A reference to a DIFFERENT row (a fixed range like `=SUM(C6:C702)`) is
    left as its literal address — that's a genuinely distinct structural fact,
    not a copy-down repeat, so it must not collapse into the same shape as one."""
    def repl(m):
        tok = m.group(0)
        if not tok[0].isalpha():
            return "#"
        i = len(tok)
        while tok[i - 1].isdigit():
            i -= 1
        col, r = tok[:i], tok[i:]
        return f"{col}{{r}}" if int(r) == row else tok
    return _TOKEN_RE.sub(repl, formula)


def _rows_present(store: CellStore) -> list[int]:
    return sorted({split_addr(a)[1] for a in store.cells})


def _cols_present(store: CellStore) -> list[str]:
    idxs = sorted({column_index_from_string(split_addr(a)[0]) for a in store.cells})
    return [get_column_letter(i) for i in idxs]


def _addr_sort_key(item):
    addr = item[0] if isinstance(item, tuple) else item
    col, row = split_addr(addr)
    return (row, column_index_from_string(col))


def _dumps(obj) -> str:
    return json.dumps(obj, indent=2, default=str)  # snapshot may hold real datetimes


# ---------------------------------------------------------------------------
# Model calls
# ---------------------------------------------------------------------------


def _call_anthropic(system: str, user: str) -> str:
    try:
        import anthropic
    except ImportError as e:  # pragma: no cover
        raise RuntimeError("anthropic SDK not installed. `pip install anthropic`.") from e

    client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY
    msg = client.messages.create(
        model=_anthropic_model(),
        max_tokens=int(os.environ.get("ANTHROPIC_MAX_TOKENS", "8192")),
        system=system,
        messages=[{"role": "user", "content": user}],
    )
    return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")


def _call_openai(system: str, user: str) -> str:
    import socket
    import time
    import urllib.error
    import urllib.request

    call_delay = float(os.environ.get("OPENAI_CALL_DELAY", "0"))
    if call_delay:
        time.sleep(call_delay)

    base_url, api_key, model = _openai_cfg()
    if not api_key:
        raise RuntimeError(
            "no API key: set OPENAI_API_KEY (or ILMU_API_KEY) in .env or the environment.")
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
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
            return body["choices"][0]["message"]["content"]
        # HTTPError BEFORE URLError — it is a subclass, so the broad clause first
        # caught every 4xx as retryable. A 401 then burned six backoffs and was
        # reported as a timeout, which is the opposite of what happened.
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504):
                last_err = e
                ra = e.headers.get("Retry-After") if e.headers else None
                if ra and str(ra).strip().isdigit():
                    retry_after = float(ra)
            else:
                # Read the body: OpenAI puts the actual reason there, and without it
                # the caller sees a bare "HTTP Error 400: Bad Request".
                detail = ""
                try:
                    detail = e.read().decode()[:500]
                except Exception:  # noqa: BLE001
                    pass
                raise RuntimeError(f"openai backend {e.code}: {detail or e.reason}") from e
        except (TimeoutError, socket.timeout, urllib.error.URLError) as e:
            last_err = e
        if attempt == retries:
            break
        delay = retry_after if retry_after is not None else min(base ** (attempt + 1), backoff_cap)
        time.sleep(delay)
    raise RuntimeError(
        f"openai backend failed after {retries + 1} attempt(s) "
        f"(timeout={timeout}s): {last_err}"
    )


# ---------------------------------------------------------------------------
# Input — full sheet, size-capped only as a safety valve
# ---------------------------------------------------------------------------

_FORMULA_SAMPLE_CAP = 3
_MERGE_SAMPLE_CAP = int(os.environ.get("P1_SNAPSHOT_MERGE_CAP", "40"))


def _dedup_formulas(store: CellStore) -> tuple[dict[str, str], bool]:
    """Every formula cell, deduped by shape so a formula copied down a column
    collapses to a few examples (`_FORMULA_SAMPLE_CAP` per column). Unlike a
    values-free summary's formula signal, the sample kept here is the REAL,
    unsanitized formula text — this pipeline already shows real cell values
    elsewhere, so sanitizing formulas alone would be inconsistent. Returns
    (sampled formulas, whether anything was dropped)."""
    seen: dict[tuple[str, str], int] = {}
    out: dict[str, str] = {}
    total = 0
    for addr, cell in sorted(store.cells.items(), key=_addr_sort_key):
        if not cell.formula:
            continue
        total += 1
        col, row = split_addr(addr)
        key = (col, _formula_shape(cell.formula, row))
        if seen.get(key, 0) >= _FORMULA_SAMPLE_CAP:
            continue
        seen[key] = seen.get(key, 0) + 1
        out[addr] = cell.formula
    return out, len(out) < total


def _compress_ranges(nums) -> list[str]:
    """[3,4,5,7,674] -> ["3-5", "7", "674"] — a compact, legible way to hand the
    model a long list of hidden row numbers without dumping every one."""
    out: list[str] = []
    start = prev = None
    for n in sorted(set(nums)):
        if start is None:
            start = prev = n
        elif n == prev + 1:
            prev = n
        else:
            out.append(f"{start}-{prev}" if start != prev else f"{start}")
            start = prev = n
    if start is not None:
        out.append(f"{start}-{prev}" if start != prev else f"{start}")
    return out


def _visible_store(store: CellStore) -> CellStore:
    """A copy of `store` with every cell in a hidden row/column removed — the same
    view Part 3's `_visible_store` builds before execution (see part3_execute.py),
    reproduced here so the model's snapshot MATCHES what actually reaches the output.
    Hidden rows/cols are collapsed detail the author took out of view; Part 3 already
    excludes them unconditionally, so showing their values to the model is pure
    downside: it bloats the prompt (and on MBB/CBSB the hidden bulk pushed the real
    VISIBLE data past the char cap, so the model never saw it), and — worse — lets
    the model anchor a table's data_rows on a row that will never appear in the
    result (observed: the AI anchored MBB's start on hidden A3, ~640 rows above the
    real data). `hidden_rows`/`hidden_cols` are carried over unchanged so the caller
    can still report which rows were removed."""
    hr, hc = set(store.hidden_rows), set(store.hidden_cols)
    if not hr and not hc:
        return store

    def _vis(addr: str) -> bool:
        col, row = split_addr(addr)
        return row not in hr and col not in hc

    return CellStore(
        sheet=store.sheet,
        cells={a: c for a, c in store.cells.items() if _vis(a)},
        merges={a: r for a, r in store.merges.items() if _vis(a)},
        hidden_rows=store.hidden_rows, hidden_cols=store.hidden_cols,
    )


def build_snapshot(store: CellStore, *, char_cap: int | None = None) -> dict:
    """The sheet's VISIBLE cell values (address=value, no other per-cell metadata),
    plus every merge (capped) and every formula (deduped by shape) — this is the
    ENTIRE input for the one LLM call. Cells in hidden rows/columns are removed
    first (see `_visible_store`) so the model sees exactly what Part 3 will output
    and can't anchor a table on a row that gets dropped. Only truncated if the
    (visible) value dump would exceed `char_cap`, in which case it falls back to a
    capped, reading-order sample from the top-left rather than sending the full dump
    (see docs.md for why: an earlier version of this experiment sent a 65KB prompt
    on one sheet and the sheets right after it hit HTTP 429)."""
    char_cap = char_cap if char_cap is not None else int(
        os.environ.get("P1_SNAPSHOT_CHAR_CAP", "20000"))

    hidden_rows = _compress_ranges(store.hidden_rows)
    hidden_cols = sorted(store.hidden_cols)
    store = _visible_store(store)

    rows = _rows_present(store)
    cols = _cols_present(store)
    if not rows or not cols:
        return {"sheet": store.sheet, "dims": {"rows": [], "cols": []}, "cells": {},
                "truncated": False, "last_shown_row": None,
                "hidden_rows": hidden_rows, "hidden_cols": hidden_cols,
                "merges": [], "formulas": {}}

    all_cells = {addr: cell.value for addr, cell in sorted(store.cells.items(), key=_addr_sort_key)
                if cell.value is not None}
    cells, size, truncated = {}, 0, False
    last_shown_row = rows[-1]  # if nothing is truncated, the shown extent IS the true extent
    for addr, value in all_cells.items():
        size += len(f"{addr}={value}\n")
        if size > char_cap:
            truncated = True
            break
        cells[addr] = value
        last_shown_row = split_addr(addr)[1]

    all_merges = sorted(set(store.merges.values()))
    merges = all_merges[:_MERGE_SAMPLE_CAP]
    merges_truncated = len(all_merges) > _MERGE_SAMPLE_CAP
    formulas, formulas_truncated = _dedup_formulas(store)

    notes = []
    if hidden_rows or hidden_cols:
        bits = []
        if hidden_rows:
            bits.append(f"row(s) {', '.join(hidden_rows)}")
        if hidden_cols:
            bits.append(f"col(s) {', '.join(hidden_cols)}")
        notes.append(
            f"Hidden {' and '.join(bits)} were collapsed detail (the author hid them) "
            "and have been REMOVED — their cells are not in `cells` and will NOT be in "
            "the output. A jump in row numbers where those rows used to be (e.g. a "
            "header row followed by the first VISIBLE data row much further down) is "
            "expected and is NOT a blank-gap table boundary: the header above still "
            "names the visible data below it. Anchor every table's data_rows on the "
            "VISIBLE rows that remain, never on a removed row.")
    if truncated:
        notes.append(
            f"Cell VALUES are size-capped: showing {len(cells)} of {len(all_cells)} "
            "populated cells, in reading order from the top-left, because the full "
            f"dump exceeded the size cap. The values shown STOP at row {last_shown_row} "
            f"(see `last_shown_row`), but the sheet truly extends to row {rows[-1]} "
            f"(see `dims`): rows {last_shown_row + 1}-{rows[-1]}, cols {cols[0]}-"
            f"{cols[-1]} still exist and follow the same structure even though their "
            f"values are not shown here — a table may CONTINUE past row {last_shown_row}, "
            "or a further table may start below it.")
    if formulas_truncated:
        notes.append(
            f"`formulas` is DEDUPED: a formula copied down a column collapses to at "
            f"most {_FORMULA_SAMPLE_CAP} example(s) per column, not every row — treat a "
            "shown formula as representative of its whole column.")
    if merges_truncated:
        notes.append(f"`merges` is capped at {_MERGE_SAMPLE_CAP} of {len(all_merges)} "
                     "total ranges.")

    return {
        "sheet": store.sheet,
        "dims": {"rows": [rows[0], rows[-1]], "cols": [cols[0], cols[-1]]},
        "cells": cells,
        "truncated": truncated,
        "last_shown_row": last_shown_row,
        "hidden_rows": hidden_rows,
        "hidden_cols": hidden_cols,
        "merges": merges,
        "formulas": formulas,
        "_note": " ".join(notes) if notes else "Whole sheet shown; nothing truncated.",
    }


# ---------------------------------------------------------------------------
# System prompt — find tables + sort each into structure, in one shot
# ---------------------------------------------------------------------------

_SYSTEM = """You are shown a spreadsheet's cell values (as raw cell=value pairs, e.g. \
"A1=Report", "B3=1234"), plus every merge range and every formula in the sheet.

WHAT IS A TABLE? One coherent block of related data: a header area (the cell(s) naming
what each row/column means) followed immediately by the data it describes. A sheet can
contain MORE THAN ONE table — e.g. two stacked report sections, or two blocks sitting
side by side across a blank gutter column. A gap (a blank row/column, or a
section-title row) ends a table ONLY when what's on the other side is STRUCTURALLY
DIFFERENT — different columns, different meaning. If the SAME header structure
continues unchanged after the gap (e.g. one sub-block per month inside an otherwise
continuous log, each separated by a blank row), that's still ONE table, not several —
see the second worked example below. Your job: find every table in the sheet, then
describe each one's structure.

If the input reports `hidden_rows`/`hidden_cols`, those were collapsed detail the author
hid; their cells have been REMOVED from what you see and will not be in the output. A
gap in the row numbering where they used to be is NOT a table boundary — the header
above still names the visible rows below it. Anchor each table's `data_rows` on the
VISIBLE rows that remain (its first and last VISIBLE row), never on a removed row.

Never emit a numeric value anywhere in your output, even though you were shown real
ones — every field below is a cell reference or a short label, never the literal cell
content.

Return strict JSON, nothing else, one entry in "tables" per table you found:
{
  "sheet": "<the sheet's name>",
  "table_count": <how many tables you found>,
  "tables": [
    {
      "table_name": {"<preamble label>": "<its text>", ...} | "<short name>",
      "title": {"text_from_cell": "A4"} | null,
      "ind_var": {"header_cells": [...], "label": "..." | null},
      "de_vars": { "<series or group name>": {"header_cells": [...]} | { <nested> } },
      "data_rows": ["<first ind_var cell>", "<last ind_var cell>"],
      "confidence": 0.0-1.0,
      "warnings": ["<anything you're unsure about, in plain English>"]
    }
  ],
  "refused": false,
  "refuse_reason": null
}

WORKED EXAMPLE. Given a sheet shaped like this (cell=value pairs, abbreviated):
  A2=REPORT   C2=:   D2=CASH IN HAND
  A3=MONTH    C3=:   D3=FEBRAUARY'26
  D5=DEBIT (merged D5:F5)          H5=CREDIT (merged H5:J5)
  A5=DATE (merged A5:A6)   C6=BAL B/F   D6=GENERAL   E6=CASHIER (RM)   F6=Total(RM)
                           H6=BANK IN (P)   I6=PETTY CASH   J6=Total (RM)   L6=BAL C/F
  A8=2026-02-01 ...   E8=280.20 ...   (data rows continue)   A35=2026-02-28 ...
the correct output for this table is:
{
  "sheet": "CASH COLLECTION",
  "table_count": 1,
  "tables": [
    {
      "table_name": {"REPORT": "CASH IN HAND", "MONTH": "FEBRAUARY'26"},
      "title": null,
      "ind_var": {"header_cells": ["A5"], "label": "DATE"},
      "de_vars": {
        "BAL B/F": {"header_cells": ["C6"]},
        "DEBIT": {
          "GENERAL": {"header_cells": ["D5", "D6"]},
          "CASHIER (RM)": {"header_cells": ["D5", "E6"]},
          "Total(RM)": {"header_cells": ["D5", "F6"]}
        },
        "CREDIT": {
          "BANK IN (P)": {"header_cells": ["H5", "H6"]},
          "PETTY CASH": {"header_cells": ["H5", "I6"]},
          "Total (RM)": {"header_cells": ["H5", "J6"]}
        },
        "BAL C/F": {"header_cells": ["L6"]}
      },
      "data_rows": ["A8", "A35"],
      "confidence": 0.98,
      "warnings": []
    }
  ],
  "refused": false,
  "refuse_reason": null
}

Notice how DEBIT and CREDIT are parent keys holding their own sub-columns NESTED
inside them — that nesting IS how you show a header1 > header2 relationship (a merged
group header with individually-labeled sub-columns beneath it). A series with no group
above it (BAL B/F, BAL C/F) sits directly at the top level of "de_vars" instead of
inside a group. Nest as many levels deep as the sheet actually has (header1 > header2 >
header3 > ...) — most tables need only 1 level (no nesting at all). Also notice
"table_name" reused the sheet's OWN preamble text (REPORT/MONTH cells) verbatim,
including its typo ("FEBRAUARY'26") — never correct or paraphrase real cell text.

SECOND WORKED EXAMPLE — a gap INSIDE one table, not between two tables. Given a sheet
shaped like this:
  A1=DATE   B1=AMOUNT
  A2=2026-01-01   B2=100
  A3=2026-01-02   B3=200
  A4=JAN'26       B4=300
  (row 5 is blank)
  A6=2026-02-01   B6=150
  A7=2026-02-02   B7=250
  A8=FEB'26       B8=400
this is still ONE table, not two — column B means the same thing before and after
the blank row (row 5), so the gap does NOT end the table. The correct output:
  "data_rows": ["A2", "A8"]
NOT ["A2", "A4"] (stopping at the first gap you see) and NOT two separate entries in
"tables". A blank row that separates same-shaped sub-blocks (e.g. one per month)
inside what's otherwise one continuing table is the EXECUTOR's problem to walk
through mechanically — your job is only to report the table's TRUE first and last
row, even when there's a gap like this somewhere in between.

ind_var vs. de_vars: ind_var is the axis that IDENTIFIES a record (what row/column is
this?); de_vars are the axes that MEASURE it (what number(s) go with that record?).
Figure out from the actual data which axis (rows going down, or columns going across)
plays which role in THIS sheet — it varies sheet to sheet.

Every LEAF of "de_vars" (the innermost value, wherever the nesting stops) must have a
"header_cells" list: the FULL header path for that column, top layer first, leaf last
(e.g. ["D5", "D6"] for GENERAL under DEBIT above). Only use a single-cell header_cells
(just a merged group's own anchor, with no nested sub-columns) when the row below that
merged group is genuinely blank there — the executor expands that specific case into
one de_var per spanned column on its own.

"table_name" is normally the sheet's own preamble metadata as key:value pairs (as in
the worked example) when the sheet has that kind of report-header text above its
table(s); fall back to a short descriptive string (e.g. "Table 1") when it doesn't.

DATA_ROWS: report only the FIRST and LAST ind_var cell of each table's data. A
downstream step mechanically fills in every row between them, so listing them yourself
would be redundant. CRITICAL when "truncated" is true: the cell values you were shown
STOP at the row given in "last_shown_row" — that is only where the DISPLAY was cut off
for size, NOT where the data ends. The sheet's real last row is in `dims`. Do NOT end a
table at "last_shown_row" merely because that's the last row you can see values for. If
a table is still going at "last_shown_row" (its column structure has not changed and no
blank/section break appears at the cutoff), extend its LAST data_row to the sheet's true
last row from `dims`, since those unshown rows follow the same structure. Only end a
table before `dims`' last row when you can point to an actual structural break in the
values you WERE shown.

"refused"/"refuse_reason" are sheet-level, not per-table: if you can't confidently work
out the sheet's tables AT ALL, set "refused": true with a "refuse_reason" explaining
why, rather than guessing, and this applies to the whole response. If you're only
unsure about ONE table (but can still map the rest), leave "refused": false and put
your doubt in that table's own "warnings" list instead."""


def _flatten_de_vars(node, path: tuple[str, ...] = ()) -> list[Axis]:
    """`de_vars` comes back as a dict nested by header GROUP name (mirroring the
    sheet's own header hierarchy — see the worked example in `_SYSTEM`), not the flat
    `list[Axis]` `RelationshipSchema`/Part 3 expect. Recurse until a leaf (a dict with
    its own "header_cells") is found; the FULL group path, joined with " > "
    (e.g. "DEBIT > GENERAL"), becomes the Axis label — not just the leaf's own key —
    so the grouping survives into Part 3's Record/TableResult (both flat dicts with no
    nesting concept of their own) and all the way to Part 4's clean projection, whose
    `_project_table` splits on " > " to rebuild the nesting for display. A top-level
    leaf with no group (e.g. "BAL B/F") keeps its bare name, no separator. Walks
    arbitrarily many nesting levels (header1 > header2 > header3 > ...), not just 2."""
    axes: list[Axis] = []
    if not isinstance(node, dict):
        return axes
    for name, sub in node.items():
        if isinstance(sub, dict) and "header_cells" in sub:
            full_path = path + (name,)
            axes.append(Axis(header_cells=sub.get("header_cells") or [],
                             label=sub.get("label") or " > ".join(full_path)))
        elif isinstance(sub, dict):
            axes.extend(_flatten_de_vars(sub, path + (name,)))
    return axes


def _parse_response(sheet: str, text: str) -> RelationshipSchema:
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
            de_vars=_flatten_de_vars(t.get("de_vars")),
            data_rows=t.get("data_rows") or [],
            confidence=t.get("confidence"),
            warnings=t.get("warnings") or [],
        )
        for t in (data.get("tables") or [])
    ]
    return RelationshipSchema(
        sheet=sheet, table_count=data.get("table_count", len(tables)), tables=tables,
    )


def snapshot_schema(store: CellStore, *, backend: str = "ai",
                    capture: dict | None = None) -> RelationshipSchema:
    """One LLM call: full-sheet snapshot in, RelationshipSchema out."""
    snapshot = build_snapshot(store)
    user = "Sheet snapshot (real values, size-capped only if large; merges/formulas deduped):\n\n" + _dumps(snapshot)

    # "ai" is the DEFAULT backend (`db_runner.run_p1_for_file`), and it now means
    # OpenAI. This repo's .env carries OPENAI_API_KEY / OPENAI_BASE_URL / OPENAI_MODEL
    # and no Anthropic credentials — the orchestrator has always used them, and p1
    # pointing the other way meant every sheet failed with "Could not resolve
    # authentication method" while the rest of the system ran fine.
    #
    # `anthropic` is still dispatchable by name so the old path is not deleted out from
    # under anyone, but nothing selects it by default.
    if backend in ("ai", "openai"):
        reply = _call_openai(_SYSTEM, user)
    elif backend == "anthropic":
        reply = _call_anthropic(_SYSTEM, user)
    else:
        raise ValueError(f"unknown snapshot backend: {backend!r}")

    if capture is not None:
        capture["llm_in"] = {"system": _SYSTEM, "user": user}
        capture["llm_out"] = reply
    return _parse_response(store.sheet, reply)
