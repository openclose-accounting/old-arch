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
        for i, table in enumerate(s.get("tables") or []):
            has_explicit_title = bool(table.get("table_title"))
            title = (table.get("table_title") or table.get("ind_var_label")
                     or f"table_{i + 1}")
            body = _project_table(table, formatted)
            rows = table.get("rows") or []
            # Promote a single-row table with no explicit title: lift its one entry
            # directly to the sheet level instead of nesting under "table_N".
            # This flattens orphan total/summary rows into the sheet's namespace.
            if not has_explicit_title and len(rows) == 1 and body:
                row_key, row_val = next(iter(body.items()))
                sheet_out[_unique(sheet_out, row_key)] = row_val
            else:
                sheet_out[_unique(sheet_out, str(title))] = body
    return out


def _project_table(table: dict, formatted: bool) -> dict:
    rows = table.get("rows") or []
    # Whether a row collapses to a bare scalar is a property of the TABLE
    # (does it declare more than one de_var at all?), not of any individual
    # row. A sparse table (e.g. one column per payment method) has many rows
    # where only one de_var happens to be populated — deciding shape from
    # that row's own populated count means the same column structure renders
    # as a bare number on sparse rows and a dict on fuller ones, an
    # inconsistent shape a downstream consumer can't rely on (P-19). Collect
    # every de_var name that appears on ANY row first, and decide once.
    all_de_names: set[str] = set()
    for row in rows:
        all_de_names.update((row.get("values") or {}).keys())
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
        if not values:
            val = None
        elif single_de_var:
            val = _pick(next(iter(values.values())), formatted)
        else:
            val = {name: _pick(slot, formatted) for name, slot in values.items()}
        body[_unique(body, key)] = val
    return body


def _pick(slot: dict, formatted: bool):
    return slot.get("value_formatted") if formatted else slot.get("value")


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
