"""Part 3 — Execution (schema -> records).

Pure code. A deterministic interpreter of the Part 2 RelationshipSchema against the
Part 1 CellStore. It copies values verbatim, derives value cells, assembles de var
names from header stacks, fails loud on bad coordinates, and runs an arithmetic
verifier on total rows. See design §Part 3 and ADR 4.3/4.4.
"""

from __future__ import annotations

import re

from openpyxl.utils import get_column_letter

from .models import (
    CellStore,
    Record,
    RelationshipSchema,
    TableResult,
    TableSchema,
    ValueSlot,
)
from .part2_prepass import split_addr

_HEADER_JOIN = " › "
_TOTAL_RE = re.compile(r"\btotal\b|\bsubtotal\b|\bgrand\s*total\b", re.I)


class ExtractionError(RuntimeError):
    """Raised when the schema points at something the store can't satisfy."""


def execute(schema: RelationshipSchema, store: CellStore) -> list[TableResult]:
    if schema.refused:
        raise ExtractionError(f"Part 2 refused: {schema.refuse_reason}")
    return [_run_table(t, store) for t in schema.tables]


def _run_table(t: TableSchema, store: CellStore) -> TableResult:
    warnings = list(t.warnings)

    # 1. title
    title = None
    if t.title and "text_from_cell" in t.title:
        title = _read_verbatim(store, t.title["text_from_cell"], "title")

    # 2. de var names (assembled from header stacks; AI supplied no name)
    de_names: list[str] = []
    de_cols: list[str] = []
    for i, dv in enumerate(t.de_vars):
        name = dv.label or _assemble_name(store, dv.header_cells) or f"value_{i+1}"
        de_names.append(name)
        de_cols.append(_leaf_col(dv.header_cells) or _infer_de_col(t, i))

    ind_label = t.ind_var.label or _assemble_name(store, t.ind_var.header_cells)

    # 3. rows
    rows: list[Record] = []
    for key_addr in t.data_rows:
        key_col, key_row = split_addr(key_addr)
        key_cell = store.get(key_addr)
        if key_cell is None:
            raise ExtractionError(f"data_row {key_addr} not in sheet {store.sheet}")
        values: dict[str, ValueSlot] = {}
        for name, col in zip(de_names, de_cols):
            vaddr = f"{col}{key_row}"
            vcell = store.get(vaddr)
            if vcell is None:
                # empty value cell: tolerated only as a genuinely blank slot
                warnings.append(f"empty value cell {vaddr} for key {key_addr}")
                continue
            values[name] = ValueSlot(
                value=vcell.value,
                value_formatted=vcell.value_formatted,
                source_cell=vaddr,
            )
        rows.append(Record(
            key=key_cell.value,
            values=values,
            source={"sheet": store.sheet, "ind_var_cell": key_addr},
        ))

    # 4. arithmetic verifier (flag, never alter)
    warnings += _verify_totals(rows, de_names)

    return TableResult(
        table_title=title,
        ind_var_label=ind_label,
        rows=rows,
        source={"sheet": store.sheet,
                "title_cell": (t.title or {}).get("text_from_cell")},
        warnings=warnings,
    )


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _read_verbatim(store: CellStore, addr: str, what: str):
    cell = store.get(addr)
    if cell is None:
        raise ExtractionError(f"{what} cell {addr} not in sheet {store.sheet}")
    return cell.value


def _assemble_name(store: CellStore, header_cells: list[str]) -> str | None:
    """Join a header stack top->leaf into a composite de var name, copying values."""
    parts = []
    for addr in header_cells:
        cell = store.get(addr)
        if cell is not None and cell.value is not None:
            parts.append(str(cell.value))
    return _HEADER_JOIN.join(parts) if parts else None


def _leaf_col(header_cells: list[str]) -> str | None:
    if not header_cells:
        return None
    return split_addr(header_cells[-1])[0]


def _infer_de_col(t: TableSchema, i: int) -> str:
    """Fallback when a de var has no header cell: assume value columns sit
    immediately to the right of the ind var column, in order."""
    ind_col = _leaf_col(t.ind_var.header_cells)
    if ind_col is None and t.data_rows:
        ind_col = split_addr(t.data_rows[0])[0]
    from openpyxl.utils import column_index_from_string
    base = column_index_from_string(ind_col) if ind_col else 1
    return get_column_letter(base + 1 + i)


def _to_number(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        s = v.replace(",", "").strip()
        try:
            return float(s)
        except ValueError:
            return None
    return None


def _verify_totals(rows: list[Record], de_names: list[str]) -> list[str]:
    """For each total row, sum the non-total rows per de var and compare with
    tolerance. Numbers-stored-as-text are parsed for the check. Flag mismatches.
    """
    warnings: list[str] = []
    total_rows = [r for r in rows if isinstance(r.key, str) and _TOTAL_RE.search(r.key)]
    body = [r for r in rows if r not in total_rows]
    if not total_rows or not body:
        return warnings
    for tr in total_rows:
        for name in de_names:
            if name not in tr.values:
                continue
            claimed = _to_number(tr.values[name].value)
            if claimed is None:
                warnings.append(f"total '{tr.key}' / {name}: not numeric, skipped")
                continue
            summed = sum(
                (_to_number(r.values[name].value) or 0.0)
                for r in body if name in r.values
            )
            if abs(summed - claimed) > 0.01:
                warnings.append(
                    f"VERIFY FAIL: '{tr.key}' / {name} = {claimed} but rows sum to "
                    f"{round(summed, 2)} (diff {round(claimed - summed, 2)})"
                )
    return warnings
