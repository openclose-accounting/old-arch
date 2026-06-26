"""Part 4 — Clean projection.

Pure code, no AI. Projects the rich Part 3 records into the simple consumable shape:

    { "INCOME": { "SOCIAL SECURITY": 36400.40, "TOTAL": 93093.62 }, ... }

This is a LOSSY presentation view — provenance, formatting, and warnings stay in the
Part 3 artifact (3_result.json). Part 4 is deterministic and re-runnable from that
artifact with no model call. See design §Part 4 and ADR 12.1.
"""

from __future__ import annotations

import json
from pathlib import Path


def project_sheets(per_sheet: list[dict], *, formatted: bool = False) -> dict:
    """Project every ok sheet's tables into a flat { title: { ind_var: value } } map.

    - single de var  -> bare value
    - multiple de vars -> nested dict keyed by de var name
    - title falls back to ind var label, then sheet name, then table_N
    - colliding titles / keys are suffixed so nothing is dropped
    """
    out: dict = {}
    for s in per_sheet:
        if s.get("status") != "ok":
            continue
        for i, table in enumerate(s.get("tables") or []):
            title = (table.get("table_title") or table.get("ind_var_label")
                     or s.get("sheet") or f"table_{i + 1}")
            out[_unique(out, str(title))] = _project_table(table, formatted)
    return out


def _project_table(table: dict, formatted: bool) -> dict:
    body: dict = {}
    for row in table.get("rows") or []:
        key = str(row.get("key"))
        values = row.get("values") or {}
        if len(values) == 1:
            val = _pick(next(iter(values.values())), formatted)
        elif not values:
            val = None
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
