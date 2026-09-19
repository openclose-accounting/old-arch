"""rows.py — a table p1 found, turned into transaction rows (D1).

`case_all_transactions` used to hold one record per CELL (`value`,
`source_cell`, `dims`, `measure`) — one number with no date or name beside it,
which is unusable for matching two sides against each other (`recon-crux.md`
Phase 1–3 all need amount, date and name off the SAME row). This module builds
the replacement: one record per SOURCE ROW of a table p1 mapped, every column
of it in one `columns` dict.

Built from p1's **schema**, not its **results** (D1): `p1_3_result`'s
`Record`s are keyed by label and some table shapes hold one value per record
rather than one row (`models.py`'s `TableResult` docstring — "period-block
single-value tables" have no fixed column order at all), so they cannot stand
in for "one data row" uniformly across every table shape. `p1_2_schema` +
`p1_1_fidelity` — the table's own MAP of itself, and the verbatim cells —
can.

**`data_rows` is a boundary, not a manifest.** `TableSchema.data_rows` reads
as "ind-var (key) cell addresses" and a first glance suggests every entry
names one data row, but Part 2's own prompt anchors it as exactly TWO cells —
first and last (`part2_snapshot.py`: `"data_rows": ["<first ind_var cell>",
"<last ind_var cell>"]`) — and Part 3's executor treats it exactly that way,
resolving the real row set from the SPAN between them (`part3_execute.py`
`_resolve_block_index`/`_anchorable`). Taking `data_rows` literally as an
address list would keep two rows out of a table's twenty-eight and drop the
rest — the opposite of what `build_rows` exists to do. So here too: the
addresses in `data_rows` give `min(row)`..`max(row)` on the ind_var's column,
and every row in that span is a candidate — which is also what makes "skip
hidden rows and rows where every column is empty" load-bearing rather than a
no-op: it is what turns a raw span back into real data rows.

No subtotal/grand-total detection here, unlike the old p2a2 fold (`measures.py`
`flag_type`) — deliberately: a "Subtotal" line is still one real row of the
sheet p1 found, and `build_rows` stays a mechanical, literal projection of the
source. Excluding a total row from a MATCH is a `recon-crux.md` Phase-1..3
concern (its amount will not find a same-side partner), not a row-building
one.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import re
from decimal import Decimal, InvalidOperation

_ADDR_RE = re.compile(r"^([A-Za-z]+)(\d+)$")


class RowBuildError(Exception):
    """Two tables on one sheet claimed the same source row, or two distinct
    rows hashed to the same `transaction_id` — either stops the build rather
    than silently merging or colliding (`notes/todo.md` T3)."""


def _split_address(addr: str) -> tuple[str, int]:
    m = _ADDR_RE.match(addr or "")
    if not m:
        raise RowBuildError(f"not a cell address: {addr!r}")
    return m.group(1).upper(), int(m.group(2))


def _header_text(cell: dict | None) -> str | None:
    if not cell:
        return None
    value = cell.get("value")
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _table_columns(table: dict, cells: dict) -> list[tuple[str, str]]:
    """`[(column_name, column_letter), ...]` for the ind_var then every
    de_var, in order. `column_name` follows the todo's rule: the header
    cell's own text; blank -> the column letter; a name repeated across
    axes -> `"<text> (<letter>)"`."""
    raw: list[tuple[str, str | None]] = []
    axes = [table.get("ind_var")] + list(table.get("de_vars") or [])
    for axis in axes:
        header_cells = (axis or {}).get("header_cells") or []
        if not header_cells:
            continue
        leaf = header_cells[-1]   # "top layer first, leaf last" (models.py)
        col, _ = _split_address(leaf)
        raw.append((col, _header_text(cells.get(leaf))))

    counts: dict[str, int] = {}
    for _, text in raw:
        if text:
            counts[text] = counts.get(text, 0) + 1

    out = []
    for col, text in raw:
        if not text:
            name = col
        elif counts[text] > 1:
            name = f"{text} ({col})"
        else:
            name = text
        out.append((name, col))
    return out


def _parse_number(value) -> float | int | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    s = str(value).strip().replace(",", "")
    if not s:
        return None
    try:
        f = float(s)
    except ValueError:
        return None
    return int(f) if f.is_integer() else f


# A date cell's `value` is a live `datetime`/`date` object only in-memory.
# Once a phase payload has round-tripped through a `Store` (both adapters
# serialise with `default=str`, never the ISO-aware encoder `pipeline.py`'s
# own CLI persister uses), it comes back as `str(datetime(...))` —
# "2026-02-01 00:00:00", not "2026-02-01T00:00:00". Match the date at the
# front of either shape rather than assuming one.
_DATE_HEAD = re.compile(r"^(\d{4}-\d{2}-\d{2})")


def _to_iso_date(value) -> str | None:
    if isinstance(value, (_dt.datetime, _dt.date)):
        return value.isoformat()[:10]
    if value is None:
        return None
    m = _DATE_HEAD.match(str(value).strip())
    return m.group(1) if m else str(value).strip() or None


def _cell_value(cell: dict | None):
    if cell is None:
        return None
    ctype = cell.get("type")
    if ctype == "empty":
        return None
    value = cell.get("value")
    if ctype == "number":
        return _parse_number(value)
    if cell.get("is_text_number"):
        return _parse_number(value)
    if ctype == "date":
        return _to_iso_date(value)
    if value is None:
        return None
    return str(value)   # text otherwise (includes `bool`-typed cells)


def _canonical_value(value):
    """Return the exact-value projection without changing legacy `columns`."""
    if isinstance(value, float):
        return Decimal(str(value))
    return value


def _canonical_cell_value(cell: dict | None, legacy_value):
    """Project a cell into the exact canonical boundary.

    The legacy ``columns`` projection intentionally retains its historical
    Python number types because the reconciliation/UI path still consumes it.
    Canonical values must not inherit a binary float that was produced while
    parsing a source string such as ``"0.10"``.  Prefer the original cell
    text for numeric and text-number cells, and only normalize native workbook
    floats through ``str`` when the source reader has already supplied a
    float.  That latter case is still exact for the reader's representation
    and is marked by the adapter when it crosses into a money field.
    """
    if not cell:
        return _canonical_value(legacy_value)
    ctype = cell.get("type")
    raw = cell.get("value")
    if ctype == "number" or cell.get("is_text_number"):
        if isinstance(raw, bool) or raw is None:
            return _canonical_value(legacy_value)
        if isinstance(raw, Decimal):
            return raw
        if isinstance(raw, int):
            return raw
        try:
            return Decimal(str(raw).strip().replace(",", ""))
        except (InvalidOperation, ValueError):
            return _canonical_value(legacy_value)
    return _canonical_value(legacy_value)


def _transaction_id(case_id: str, file_id: str, sheet: str, row: int) -> str:
    digest = hashlib.sha256(f"{case_id}|{file_id}|{sheet}|{row}".encode()).hexdigest()
    return digest[:8]


def build_rows(case_id: str, file_id: str, fidelity: dict, schema: dict) -> list[dict]:
    """One record per data row of every table p1 mapped in this workbook.

    `fidelity` / `schema` are the `payload` of that file's `p1_1_fidelity` /
    `p1_2_schema` rows (i.e. `phases["1_fidelity"]` / `phases["2_schema"]`
    from `sheet_extractor.pipeline`, or the same shape read back from the
    store).
    """
    fidelity_sheets = fidelity.get("sheets") or {}
    seen_rows: dict[tuple[str, int], None] = {}
    seen_ids: dict[str, tuple[str, int]] = {}
    out: list[dict] = []

    for sheet_entry in schema.get("sheets") or []:
        sheet = sheet_entry.get("sheet")
        rel_schema = sheet_entry.get("schema")
        if not rel_schema or not sheet:
            continue
        store = fidelity_sheets.get(sheet)
        if not store:
            continue
        cells = store.get("cells") or {}
        hidden_rows = set(store.get("hidden_rows") or [])

        for table in rel_schema.get("tables") or []:
            columns = _table_columns(table, cells)
            if not columns:
                continue
            rownums = set()
            for addr in table.get("data_rows") or []:
                try:
                    _, r = _split_address(addr)
                except RowBuildError:
                    continue
                rownums.add(r)
            if not rownums:
                continue

            for row in range(min(rownums), max(rownums) + 1):
                if row in hidden_rows:
                    continue
                values: dict[str, object] = {}
                canonical_values: dict[str, object] = {}
                addrs: dict[str, str] = {}
                any_populated = False
                for name, col in columns:
                    cell = cells.get(f"{col}{row}")
                    v = _cell_value(cell)
                    if v is not None:
                        any_populated = True
                    values[name] = v
                    canonical_values[name] = _canonical_cell_value(cell, v)
                    addrs[name] = f"{col}{row}"
                if not any_populated:
                    continue

                key = (sheet, row)
                if key in seen_rows:
                    raise RowBuildError(
                        f"two tables on {file_id}/{sheet} both claim source row {row} "
                        f"— the unique key (file_id, sheet, source_row) does not allow "
                        f"merging them"
                    )
                seen_rows[key] = None

                tid = _transaction_id(case_id, file_id, sheet, row)
                if tid in seen_ids and seen_ids[tid] != key:
                    raise RowBuildError(
                        f"transaction_id collision: {tid} for both {seen_ids[tid]} "
                        f"and {key} on {file_id}"
                    )
                seen_ids[tid] = key

                out.append({
                    "transaction_id": tid,
                    "file_id": file_id,
                    "sheet": sheet,
                    "source_row": row,
                    "columns": values,
                    "canonical_columns": canonical_values,
                    # One cell address per `columns` key, same column letters
                    # `_table_columns` already resolved for this table — what
                    # `transactions-list.tsx`'s Auto-Navigate cross-highlight
                    # sends `file-demo-grid.tsx` to find the matching cell.
                    "cell_addrs": addrs,
                    "note": None,
                    "edit_log": [],
                })

    return out
