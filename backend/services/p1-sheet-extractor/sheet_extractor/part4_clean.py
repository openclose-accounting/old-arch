"""Part 4 — Clean projection.

Pure code, no AI. Projects the rich Part 3 records into the simple consumable shape:

    { "INCOME": { "SOCIAL SECURITY": 36400.40, "TOTAL": 93093.62 }, ... }

This is a LOSSY presentation view — provenance, formatting, and warnings stay in the
Part 3 artifact (3_result.json). Part 4 is deterministic and re-runnable from that
artifact with no model call. See design §Part 4 and ADR 12.1.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

_MIDNIGHT_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})[T ]00:00:00$")


def project_sheets(per_sheet: list[dict], *, formatted: bool = False) -> dict:
    """Project every ok sheet's tables into a nested { sheet: { title: { ind_var: value } } } map.

    - Keyed first by sheet/tab name, then by table title
    - single de var  -> bare value
    - multiple de vars -> nested dict keyed by de var name
    - title falls back to ind var label, then table_N
    - colliding titles / keys are suffixed so nothing is dropped
    """
    out: dict = {}
    for s in per_sheet:
        if s.get("status") != "ok":
            continue
        sheet_name = (s.get("sheet") or "unknown_sheet").strip() or "unknown_sheet"
        sheet_out: dict = out.setdefault(sheet_name, {})
        tables = s.get("tables") or []
        # A sheet with exactly ONE untitled data table (e.g. CBSB — a single
        # date-keyed matrix the AI didn't title) shouldn't nest its rows under a
        # meaningless "DATE"/"table_1" wrapper — the sheet name already identifies
        # it. Lift the rows straight to the sheet level so it reads
        # { "CBSB - CIH": { "2024-04-01": {...}, ... } }. A titled table, or more
        # than one data table (e.g. SUMMARY's per-date blocks), keeps its key.
        data_tables = [t for t in tables
                       if t.get("table_title") != _UNCAPTURED]
        promote_sheet = (len(data_tables) == 1
                         and not data_tables[0].get("table_title"))
        for i, table in enumerate(tables):
            is_unc = table.get("table_title") == _UNCAPTURED
            has_explicit_title = bool(table.get("table_title"))
            # the uncaptured grab-bag has wildly different columns per row — don't
            # pad every row with the union (that spams col_A..col_J nulls); keep
            # each orphan row to its own populated cells.
            body = _project_table(table, formatted, fill=not is_unc)
            rows = table.get("rows") or []
            if promote_sheet and not is_unc:
                for k, v in body.items():
                    sheet_out[_unique(sheet_out, k)] = v
            elif not has_explicit_title and len(rows) == 1 and body:
                # single orphan/summary row → lift its one entry to sheet level
                row_key, row_val = next(iter(body.items()))
                sheet_out[_unique(sheet_out, row_key)] = row_val
            else:
                title = (table.get("table_title") or table.get("ind_var_label")
                         or f"table_{i + 1}")
                sheet_out[_unique(sheet_out, str(title))] = body
    return out


_UNCAPTURED = "(uncaptured cells)"


def _project_table(table: dict, formatted: bool, fill: bool = True) -> dict:
    rows = table.get("rows") or []
    # Whether a row collapses to a bare scalar is a property of the TABLE
    # (does it declare more than one de_var at all?), not of any individual
    # row. A sparse table (e.g. one column per payment method) has many rows
    # where only one de_var happens to be populated — deciding shape from
    # that row's own populated count means the same column structure renders
    # as a bare number on sparse rows and a dict on fuller ones, an
    # inconsistent shape a downstream consumer can't rely on (P-19). Collect
    # every de_var name that appears on ANY row first, and decide once.
    #
    # Part 3 already knows the table's true left-to-right column order (it
    # resolves de_vars against real header/merge-span/completion structure)
    # and reports it as `de_var_order` — use that directly. A sparse row's
    # `values` dict omits whichever de_vars were blank that day, so it's only
    # a SUBSEQUENCE of the true order; reconstructing the order by scanning
    # rows (the old approach) breaks as soon as the first row encountered has
    # gaps — a name first seen on a later, fuller row gets appended at the
    # end instead of slotted where it belongs, scrambling the sheet's real
    # header order (P-30). Fall back to row-scanning only for table shapes
    # that don't set an order (uncaptured cells, period-block tables) — they
    # don't hit this branch in practice (single de_var, or genuinely
    # unstructured columns per row).
    # Trust `de_var_order` as-is, even for a name that never appears in ANY row's
    # `values` (a payment channel that has literally never been used yet, e.g.
    # WeChat before a merchant's first transaction through it) — Part 3 already
    # confirmed that column is a real, headed part of this table; a column with a
    # real header must never be silently dropped just because it happens to be
    # null everywhere so far (the "always extract every header" rule — it should
    # show as null on every row, not vanish as if the column never existed).
    order_hint = table.get("de_var_order") or []
    all_de_names: list[str] = list(order_hint)
    seen = set(all_de_names)
    for row in rows:
        for name in (row.get("values") or {}):
            if name not in seen:
                seen.add(name)
                all_de_names.append(name)
    single_de_var = len(all_de_names) <= 1

    body: dict = {}
    for i, row in enumerate(rows):
        raw_key = row.get("key")
        key = str(raw_key).strip() if raw_key is not None else ""
        # Strip spurious midnight time component from date-keyed rows
        # e.g. "2026-02-01 00:00:00" → "2026-02-01" (P-07)
        m = _MIDNIGHT_RE.match(key)
        if m:
            key = m.group(1)
        if not key:
            # Whitespace-only or None key: use the source cell address as fallback
            src = (row.get("source") or {}).get("ind_var_cell") or f"row_{i + 1}"
            key = f"({src})"
        values = row.get("values") or {}
        if single_de_var:
            val = _pick(next(iter(values.values())), formatted) if values else None
        elif fill:
            # Every row shows EVERY de_var the table has (a payment method blank on
            # a given day appears as null, not omitted) — a uniform, complete shape
            # so a consumer sees the full key:value set per row instead of "VOUCHER
            # missing on most rows". (extends P-19)
            val = {}
            for name in all_de_names:
                v = _pick(values[name], formatted) if name in values else None
                _set_nested(val, name, v)
        else:
            val = {}
            for name, slot in values.items():
                _set_nested(val, name, _pick(slot, formatted))
        body[_unique(body, key)] = val
    return body


def _pick(slot: dict, formatted: bool):
    return slot.get("value_formatted") if formatted else slot.get("value")


def _set_nested(container: dict, name: str, value) -> None:
    """A de_var name of "DEBIT > GENERAL" (part2_snapshot.py's `_flatten_de_vars`
    encodes a header GROUP path this way, since Part 3's Record/TableResult have no
    nesting concept of their own) rebuilds as a nested dict here for display — the
    only place any consumer of `de_var_order`/`Record.values` sees the grouping
    again. A name with no " > " (an ungrouped series, or a table with only one
    header layer) is unaffected: it's a single dict.setitem, same as before this
    existed."""
    parts = name.split(" > ") if " > " in name else [name]
    node = container
    for part in parts[:-1]:
        nxt = node.get(part)
        if not isinstance(nxt, dict):
            nxt = {}
            node[part] = nxt
        node = nxt
    node[parts[-1]] = value


def _unique(d: dict, key: str) -> str:
    if key not in d:
        return key
    n = 2
    while f"{key} ({n})" in d:
        n += 1
    return f"{key} ({n})"


# --- re-run from a saved Part 3 artifact (no model call) -------------------

def reproject_file(result_path: str | Path, *, formatted: bool = False) -> dict:
    """Load a saved 3_result.json and project it — lets you iterate the clean shape
    without re-running the AI."""
    data = json.loads(Path(result_path).read_text())
    return project_sheets(data.get("sheets") or [], formatted=formatted)
