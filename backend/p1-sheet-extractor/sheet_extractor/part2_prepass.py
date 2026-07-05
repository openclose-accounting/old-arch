"""Part 2a — Structural pre-pass.

Pure code. Reduces the (value-bearing) CellStore to a values-free *shape summary*
that the AI reasons over. The AI must never see numeric values — see design §2.1 and
ADR 1.2. The TEXT of header/label cells IS surfaced (it is structural metadata, not
data — see P-26); numbers never are.

The summary is organised as a list of **regions** (2026-07-05 rewrite). A region is a
contiguous column-band of the sheet (side-by-side blocks separated by a ≥2-column gap
become separate regions — P-16's topology). Each region is described as a SCHEMA, not
a cell dump:

  - `col_types`  — data type per column (text / number / date / mixed / blank)
  - `header_rows`— the mostly-text row(s) at the top, as {row: {col: header text}}
  - `titles`     — lone/merged all-text cells (section headers), INCLUDING interior
                   ones that start a new stacked table below them (e.g. a
                   "FEBRUARY INCOME" row mid-sheet) — the multi-table signal
  - `key`        — the best-guess key column: its kind (text/date), row extent, and a
                   SAMPLE of its labels (first + last + a few middles for long runs),
                   never every row
  - `values`     — the numeric body as a RECTANGLE ({cols:[lo,hi], rows:[lo,hi]}),
                   never enumerated cell by cell
  - `merged`, `dimension_labels`, `footer` — the deterministic pattern signals
                   (P-01/P-06/P-12/P-14), scoped to the region

This keeps the summary a fixed, small size regardless of row count (a 700-row
statement and a 30-row one describe the same schema), which is what solves the
context bloat that P-24 previously band-aided with downsampling.
"""

from __future__ import annotations

import re
from collections import defaultdict

from openpyxl.utils import column_index_from_string, get_column_letter

from .models import CellStore

_ADDR = re.compile(r"^([A-Z]+)(\d+)$")

# How many labels of a key column to show before switching to a sampled view. A
# handful of category names (mike-a's expense lines) are worth listing in full; a
# 700-row date column is not — the AI only needs to know it's date-keyed and how
# far it runs (Part 3 enumerates every row mechanically — P-20). Topology-based:
# the cap is about "is this a short human-authored list or a long machine feed",
# not tuned to any one file's exact row count.
_LABEL_SAMPLE_CAP = 12


def split_addr(addr: str) -> tuple[str, int]:
    m = _ADDR.match(addr)
    if not m:
        raise ValueError(f"bad address: {addr}")
    return m.group(1), int(m.group(2))


def _col_of(addr: str) -> str:
    return split_addr(addr)[0]


def _row_of(addr: str) -> int:
    return split_addr(addr)[1]


def _addr_key(addr: str):
    col, row = split_addr(addr)
    return (row, column_index_from_string(col))


# ---------------------------------------------------------------------------
# Public entry
# ---------------------------------------------------------------------------

def build_summary(store: CellStore) -> dict:
    """Values-free, region-organised structural summary of one sheet."""
    cells = store.cells
    if not cells:
        return {"sheet": store.sheet, "dims": {"populated_cells": 0},
                "regions": [], "preamble": {}}

    by_col: dict[str, list] = defaultdict(list)
    by_row: dict[int, list] = defaultdict(list)
    period_cells: set[str] = set()
    merged_anchors: list[dict] = []
    for addr, cell in cells.items():
        col, row = split_addr(addr)
        by_col[col].append(cell)
        by_row[row].append(cell)
        if cell.type == "date" or _looks_like_period(cell.number_format):
            period_cells.add(addr)
        if cell.merged_span:
            merged_anchors.append({"anchor": addr, "span": cell.merged_span})

    dimension_labels = _dimension_labels(by_row)
    trailing = _trailing_anchor_cells(cells, period_cells)
    display_footer_rows, footer_from_row = _display_footer_rows(cells, period_cells)

    col_idxs = sorted({column_index_from_string(c) for c in by_col})
    bands = _column_bands(col_idxs)  # list[list[int]] — contiguous-ish column groups

    # Rows that belong to no region's data (report preamble at the sheet top —
    # P-08): sparse leading text rows above the first region's first data row.
    all_region_cells: set[str] = set()
    regions = []
    for i, band in enumerate(bands, 1):
        band_cols = {get_column_letter(c) for c in band if get_column_letter(c) in by_col}
        region = _build_region(
            f"R{i}", store, band_cols, by_row, period_cells, merged_anchors,
            dimension_labels, trailing, display_footer_rows,
        )
        regions.append(region)
        all_region_cells.update(region.pop("_cells"))

    preamble = _preamble(cells, regions, all_region_cells)

    return {
        "sheet": store.sheet,
        "dims": {
            "rows": [min(by_row), max(by_row)],
            "cols": [get_column_letter(col_idxs[0]), get_column_letter(col_idxs[-1])],
            "populated_cells": len(cells),
            "region_count": len(regions),
        },
        "regions": regions,
        "preamble": preamble,
        "_note": (
            "SCHEMA summary — each region describes a table's SHAPE, not every cell. "
            "key.labels and values are SAMPLED/rectangular: the numeric body spans the "
            "whole values rectangle even though no individual number is listed, and a "
            "key column runs its full row extent even though only sample labels are "
            "shown. Emit data_rows as the FIRST and LAST key cell of each table (Part 3 "
            "fills in every row between them). A 'titles' cell that sits BELOW earlier "
            "data rows starts a NEW table beneath it."
        ),
    }


# ---------------------------------------------------------------------------
# Region construction
# ---------------------------------------------------------------------------

def _column_bands(col_idxs: list[int]) -> list[list[int]]:
    """Split populated column indices into bands, bridging a SINGLE blank gutter
    column but splitting on a run of ≥2 blanks — same topology as Part 3's
    `_col_band`, so side-by-side tables (P-16) become separate regions while the
    cosmetic label|gap|value gutter stays in one region."""
    if not col_idxs:
        return []
    bands = [[col_idxs[0]]]
    for c in col_idxs[1:]:
        if c - bands[-1][-1] <= 2:      # gap of 0 or 1 blank column -> bridge
            bands[-1].append(c)
        else:                            # ≥2 blank columns -> new band
            bands.append([c])
    return bands


def _cell_is_num(store: CellStore, addr: str) -> bool:
    c = store.get(addr)
    return c is not None and c.value is not None and (
        c.type in ("number", "date") or c.is_text_number)


def _classify_row(store: CellStore, row: int, band_cols: set[str]) -> tuple[int, int, list[str]]:
    """Return (text_count, num_count, populated_cols) for a row within a band."""
    text_n = num_n = 0
    populated = []
    for col in band_cols:
        cell = store.get(f"{col}{row}")
        if cell is None or cell.value is None or (
                cell.type == "text" and not str(cell.value).strip()):
            continue
        populated.append(col)
        if cell.type in ("number", "date") or cell.is_text_number:
            num_n += 1
        elif cell.type == "text":
            text_n += 1
    return text_n, num_n, sorted(populated, key=column_index_from_string)


def _build_region(rid, store, band_cols, by_row, period_cells, merged_anchors,
                  dimension_labels, trailing, display_footer_rows) -> dict:
    cells = store.cells
    region_cells = {a for a in cells if _col_of(a) in band_cols}
    rows = sorted({_row_of(a) for a in region_cells})
    lo_row, hi_row = rows[0], rows[-1]

    col_types = {c: _profile(store, c, band_cols, rows) for c in
                 sorted(band_cols, key=column_index_from_string)}

    # Classify every row in the region's row-span.
    row_class: dict[int, tuple[int, int, list[str]]] = {
        r: _classify_row(store, r, band_cols) for r in rows}

    # header_rows: leading rows (before the first data row) that are all-text and
    # span ≥2 columns — real column headers. titles: all-text rows spanning a
    # single column (or a merge), whether leading OR interior (an interior one is
    # the "new table below" boundary — the key multi-table signal P-27/P-22 need).
    first_data = next((r for r in rows if row_class[r][1] > 0), None)
    header_rows: dict[int, dict[str, str]] = {}
    titles: dict[str, str] = {}
    for r in rows:
        text_n, num_n, populated = row_class[r]
        if num_n > 0 or not populated:
            continue
        # all-text row
        is_leading = first_data is None or r < first_data
        if len(populated) >= 2 and is_leading:
            header_rows[r] = {c: str(store.get(f"{c}{r}").value) for c in populated}
        else:
            for c in populated:
                titles[f"{c}{r}"] = str(store.get(f"{c}{r}").value)

    header_row_nums = sorted(header_rows)

    # key column: leftmost column that carries a label/date on the data rows and is
    # not a value column. Prefer a date column (period-keyed), else the leftmost
    # predominantly-text column. The AI still decides ind_var — this is a hint.
    key = _key_column(store, band_cols, rows, header_row_nums, period_cells, col_types)

    # value rectangle: every column (other than the key) carrying a number on any
    # data row × the data-row extent. Computed from numeric PRESENCE, not the column
    # profile — a value column with a text header ("Net Total" over 63932.15)
    # profiles as "mixed", so profile-only filtering would miss it (P-11). Never
    # enumerated cell by cell — the rectangle stands for the whole body.
    key_col = key["col"] if key else None
    num_cols = sorted(
        {c for r in rows if row_class[r][1] > 0 for c in band_cols
         if c != key_col and _cell_is_num(store, f"{c}{r}")},
        key=column_index_from_string)
    data_rows = [r for r in rows if row_class[r][1] > 0]
    values = None
    if num_cols and data_rows:
        values = {
            "cols": [num_cols[0], num_cols[-1]],
            "col_letters": num_cols,
            "rows": [min(data_rows), max(data_rows)],
        }

    region: dict = {
        "id": rid,
        "band": [min(col_types), max(col_types, key=column_index_from_string)]
        if len(band_cols) > 1 else list(band_cols),
        "rows": [lo_row, hi_row],
        "col_types": col_types,
        "header_rows": {str(r): header_rows[r] for r in header_row_nums} or None,
        "titles": titles or None,
        "key": key,
        "values": values,
    }
    # Region-scoped pattern signals — only include when non-empty.
    m = [ma for ma in merged_anchors if _col_of(ma["anchor"]) in band_cols]
    if m:
        region["merged"] = m
    dl = [a for a in dimension_labels if _col_of(a) in band_cols]
    if dl:
        region["dimension_labels"] = dl
    tr = {a: str(store.get(a).value) for a in trailing if _col_of(a) in band_cols}
    df = [r for r in display_footer_rows]
    footer = {}
    if tr:
        footer["subtotal_rows"] = tr
    if df:
        footer["display_only_rows"] = df
    if footer:
        region["footer"] = footer
    formulas = _formula_signal(store, band_cols, rows)
    if formulas:
        region["formulas"] = formulas

    region["_cells"] = region_cells  # popped by caller; used for preamble diff
    return {k: v for k, v in region.items() if v is not None}


def _key_column(store, band_cols, rows, header_row_nums, period_cells, col_types):
    """Best-guess key (independent-variable) column and a sampled view of its
    labels. The key column is the leftmost text/date column whose populated rows
    line up with the region's DATA rows (rows carrying a number) — that row-wise
    alignment is what separates a real row-label axis from a sparse metadata
    column that merely sits to the left (e.g. chua-b's column A holds the report
    title/filters, but the dates that key every data row live in column B). A
    date-kind column wins over a plain-text one. Returns None for a bare numeric
    matrix with no label axis (the AI/executor infer the column)."""
    ordered = sorted(band_cols, key=column_index_from_string)

    def cells_in(col):
        return [f"{col}{r}" for r in rows
                if store.get(f"{col}{r}") is not None
                and store.get(f"{col}{r}").value is not None
                and str(store.get(f"{col}{r}").value).strip()]

    data_rows = {r for r in rows
                 if any((store.get(f"{c}{r}") is not None
                         and (store.get(f"{c}{r}").type in ("number", "date")
                              or store.get(f"{c}{r}").is_text_number))
                        for c in band_cols)}
    need = max(1, len(data_rows) // 2)

    def aligned(addrs):
        return sum(1 for a in addrs if _row_of(a) in data_rows)

    # A value column is not a key — skip columns the profile calls numeric.
    label_cols = [c for c in ordered if col_types.get(c) in ("text", "mixed", "date")]

    # Prefer a date-keyed column (dates on ≥ half the data rows).
    for col in label_cols:
        addrs = cells_in(col)
        if aligned(addrs) >= need and sum(a in period_cells for a in addrs) >= need:
            return _key_view(store, col, "date", addrs, period_cells)
    # Else the leftmost text/mixed column aligned with the data rows.
    for col in label_cols:
        addrs = cells_in(col)
        if aligned(addrs) >= need:
            kind = "date" if addrs and sum(a in period_cells for a in addrs) else "text"
            return _key_view(store, col, kind, addrs, period_cells)
    return None


def _key_view(store, col, kind, addrs, period_cells) -> dict:
    addrs = sorted(addrs, key=_addr_key)
    view = {
        "col": col,
        "kind": kind,
        "extent": [addrs[0], addrs[-1]],
        "count": len(addrs),
        "labels": {a: str(store.get(a).value) for a in _sample(addrs)},
    }
    return view


def _sample(addrs: list[str]) -> list[str]:
    """First + last + a few evenly-spaced middles, capped at _LABEL_SAMPLE_CAP."""
    if len(addrs) <= _LABEL_SAMPLE_CAP:
        return addrs
    n = _LABEL_SAMPLE_CAP
    step = max(1, len(addrs) // (n - 1))
    picked = addrs[::step][: n - 1] + [addrs[-1]]
    return sorted(set(picked), key=_addr_key)


# How many examples of the SAME (sanitized) formula shape to show per column before
# truncating repeats — a formula copied down a column keeps the identical shifted
# shape on every row (e.g. every row's Net cell is `=+<Gross col><r>-<Fee col><r>`),
# so enumerating all of them is redundant. A column with more than one distinct shape
# (rare — a hand-edited template) gets this many examples of EACH distinct shape.
_FORMULA_SAMPLE_CAP = 3

# Matches EITHER a full cell reference (letters immediately followed by digits, e.g.
# "F12", "AB100") OR a standalone digit run. Alternation order matters: trying the
# cell-reference shape first consumes "F12" as one token so the scan never restarts
# mid-run at just the "12" (a lookbehind-only regex was tried and rejected — it let
# `\d+` begin matching at the LAST digit of a reference when the run's first digit
# failed the lookbehind, mangling "C10" into "C1#").
_TOKEN_RE = re.compile(r"[A-Za-z]+\d+|\d+(?:\.\d+)?")


def _sanitize_formula(formula: str) -> str:
    """Strip literal numeric constants from a formula's text, replacing each with
    '#'. A formula like `=SUM(C2:C13)` or `=+F12-G12` is pure cell-reference
    structure and passes through unchanged — that's coordinates, exactly what the AI
    is trusted to reason about (ADR 1.1/1.2). But a formula CAN embed a literal
    value (`=ROUND(F12*0.005,2)` — a 0.5% fee rate), and that value must never reach
    the AI either, even hiding inside formula syntax. Sanitizing here, once, means
    every caller of this module gets the same guarantee rather than relying on each
    consumer to remember to strip it."""
    return _TOKEN_RE.sub(lambda m: m.group(0) if m.group(0)[0].isalpha() else "#", formula)


def _formula_shape(formula: str, row: int) -> str:
    """The RELATIVE shape of a formula for dedup purposes: a cell reference whose
    row number equals the formula's own row is normalized to `<col>{r}` — row 12's
    `=+F12-G12` and row 40's `=+F40-G40` both become `=+F{r}-G{r}`, the same shape
    just shifted down the column, which is what 'the same formula copied down' means.
    A reference to a DIFFERENT row (a fixed range like a `=SUM(C6:C702)` total) is
    left as its literal address — that's a genuinely distinct structural fact, not a
    copy-down repeat, so it must not collapse into the same shape as one."""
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


def _formula_signal(store: CellStore, band_cols: set[str], rows: list[int]) -> dict | None:
    """Region-scoped SAMPLE of each column's formula (sanitized — see
    _sanitize_formula), never a value. Lets the AI recognise a column as COMPUTED
    (`=SUM(...)` -> a total; `=+colA-colB` -> derived from two other columns) rather
    than raw-entered, without ever seeing what the computation produced. This is
    read-only context for Part 2 — the merge-group question it might suggest (does a
    derived column extend an existing group?) is resolved deterministically in Part 3
    instead (P-31), which already has the full, unsanitized formula and doesn't need
    to guess from a sample."""
    out: dict[str, dict] = {}
    for col in sorted(band_cols, key=column_index_from_string):
        seen_shapes: dict[str, int] = {}
        sample: dict[str, str] = {}
        total = 0
        for r in rows:
            cell = store.get(f"{col}{r}")
            if cell is None or not cell.formula:
                continue
            total += 1
            shape = _formula_shape(cell.formula, r)
            if seen_shapes.get(shape, 0) >= _FORMULA_SAMPLE_CAP:
                continue
            seen_shapes[shape] = seen_shapes.get(shape, 0) + 1
            sample[f"{col}{r}"] = _sanitize_formula(cell.formula)
        if sample:
            out[col] = {"count": total, "sample": sample}
    return out or None


def _preamble(cells, regions, region_cell_addrs) -> dict:
    """Sheet-top metadata rows above/outside every region's data (report name,
    print date, filters — P-08). Any populated TEXT cell not already surfaced as a
    header/title/label inside a region, above the first region's first data row."""
    shown: set[str] = set()
    for r in regions:
        for rownum, hdr in (r.get("header_rows") or {}).items():
            shown.update(f"{c}{rownum}" for c in hdr)
        shown.update((r.get("titles") or {}).keys())
        key = r.get("key")
        if key:
            shown.update((key.get("labels") or {}).keys())
    out = {}
    for addr, cell in cells.items():
        if (cell.type == "text" and cell.value is not None
                and str(cell.value).strip() and addr not in shown):
            out[addr] = str(cell.value)
    return dict(sorted(out.items(), key=lambda kv: _addr_key(kv[0])))


# ---------------------------------------------------------------------------
# Preserved deterministic pattern signals (P-01/P-06/P-12) — unchanged logic
# ---------------------------------------------------------------------------

def _dimension_labels(by_row: dict[int, list]) -> list[str]:
    """Text cells that sit adjacent to a number but whose (text_col, number_col)
    pairing does NOT repeat within their contiguous row-block — a one-off metadata
    pair like "YEAR "|2024, never a repeating label:value table row. (P-01, P-12)"""
    blocks: list[list[int]] = []
    for r in sorted(by_row):
        if blocks and r - blocks[-1][-1] == 1:
            blocks[-1].append(r)
        else:
            blocks.append([r])
    block_of = {r: i for i, blk in enumerate(blocks) for r in blk}

    pair_count: dict[tuple[int, str, str], int] = defaultdict(int)
    for row_num, row_cells in by_row.items():
        text_in = [c for c in row_cells if c.type == "text"]
        num_in = [c for c in row_cells if c.type in ("number", "date")]
        seen = set()
        for tc in text_in:
            ti = column_index_from_string(split_addr(tc.address)[0])
            for nc in num_in:
                ni = column_index_from_string(split_addr(nc.address)[0])
                if abs(ti - ni) == 1:
                    seen.add((split_addr(tc.address)[0], split_addr(nc.address)[0]))
        for pair in seen:
            pair_count[(block_of[row_num], *pair)] += 1

    out: list[str] = []
    for row_num, row_cells in by_row.items():
        text_in = [c for c in row_cells if c.type == "text"]
        num_in = [c for c in row_cells if c.type in ("number", "date")]
        if not text_in or not num_in:
            continue
        block = block_of[row_num]
        for tc in text_in:
            ti = column_index_from_string(split_addr(tc.address)[0])
            pairs = []
            for nc in num_in:
                ni = column_index_from_string(split_addr(nc.address)[0])
                if abs(ti - ni) == 1:
                    pairs.append((split_addr(tc.address)[0], split_addr(nc.address)[0]))
            if pairs and all(pair_count[(block, *p)] <= 1 for p in pairs):
                out.append(tc.address)
    return sorted(set(out), key=_addr_key)


def _trailing_anchor_cells(cells, period_cells) -> list[str]:
    """Text cells in a date-keyed column that appear AFTER the last date row in that
    column AND whose row has ≥1 real number (a Subtotal that closes the block —
    belongs IN the parent table, P-03). All-text footer rows are excluded (P-06)."""
    last_period_row_by_col: dict[str, int] = {}
    for addr in period_cells:
        col, row = split_addr(addr)
        last_period_row_by_col[col] = max(last_period_row_by_col.get(col, 0), row)
    rows_with_numbers = {split_addr(a)[1] for a, c in cells.items()
                         if c.type in ("number", "date")}
    out = []
    for addr, cell in cells.items():
        if cell.type != "text":
            continue
        col, row = split_addr(addr)
        if col in last_period_row_by_col and row > last_period_row_by_col[col] \
                and row in rows_with_numbers:
            out.append(addr)
    return sorted(set(out), key=_addr_key)


def _display_footer_rows(cells, period_cells):
    """Row numbers after the last date row in any date-keyed column that contain NO
    real number — all-text display duplicates (a Grand Total row of formatted
    strings). Must never be used as data/title/header. (P-06)"""
    last_period_row_by_col: dict[str, int] = {}
    for addr in period_cells:
        col, row = split_addr(addr)
        last_period_row_by_col[col] = max(last_period_row_by_col.get(col, 0), row)
    last_period_row = max(last_period_row_by_col.values()) if last_period_row_by_col else 0
    rows_present = {split_addr(a)[1] for a in cells}
    rows_with_numbers = {split_addr(a)[1] for a, c in cells.items()
                         if c.type in ("number", "date")}
    footer = sorted(r for r in rows_present
                    if r > last_period_row and r not in rows_with_numbers)
    return footer, set(footer)


# ---------------------------------------------------------------------------
# Column profiling + format classification (unchanged)
# ---------------------------------------------------------------------------

def _profile(store: CellStore, col: str, band_cols: set[str], rows: list[int]) -> str:
    """Data type of a column within a region. is_text_number cells count as numeric
    (a Subtotal's "1,143" is data, not a label — P-05)."""
    types: set[str] = set()
    for r in rows:
        c = store.get(f"{col}{r}")
        if c is None or c.type == "empty" or c.value is None:
            continue
        if c.type == "text" and c.is_text_number:
            types.add("number")
        elif c.type == "text" and not str(c.value).strip():
            continue
        else:
            types.add(c.type)
    if not types:
        return "blank"
    if types == {"text"}:
        return "text"
    if types <= {"number", "date", "bool"}:
        return "number" if types == {"number"} or types == {"number", "bool"} else (
            "date" if types == {"date"} else "number")
    return "mixed"


_CURRENCY_SYMBOLS = ("$", "rm", "€", "£", "¥", "₹", "₩", "₱",
                     "usd", "myr", "sgd", "aud", "gbp", "eur", "jpy", "cny", "inr")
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
