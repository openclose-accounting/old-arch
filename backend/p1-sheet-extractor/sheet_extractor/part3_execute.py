"""Part 3 — Execution (schema -> records).

Pure code. A deterministic interpreter of the Part 2 RelationshipSchema against the
Part 1 CellStore. It copies values verbatim, derives value cells, assembles de var
names from header stacks, fails loud on bad coordinates, and runs an arithmetic
verifier on total rows. See design §Part 3 and ADR 4.3/4.4.
"""

from __future__ import annotations

import re

from openpyxl.utils import column_index_from_string, get_column_letter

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

    # 1. title. Normalized once: the model has been seen to flatten
    # {"text_from_cell": "A32"} to the bare string "A32" — same
    # shape-collapsing as the ind_var/de_vars case in _axis() (P-15).
    title_spec = {"text_from_cell": t.title} if isinstance(t.title, str) else t.title
    title = None
    if title_spec and "text_from_cell" in title_spec:
        title = _read_verbatim(store, title_spec["text_from_cell"], "title")

    # 2. de var names + columns. A de var's column is its header's column when it has
    # a header; when header_cells is empty (headerless value column) we infer the
    # column by scanning the data rows for the actual numeric columns — this skips
    # blank gutter columns the model can't see (e.g. labels in B, blank C, values in D).
    ind_col = _leaf_col(t.ind_var.header_cells) or (
        split_addr(t.data_rows[0])[0] if t.data_rows else None)
    inferred = _numeric_cols(store, t.data_rows, exclude=ind_col)
    de_names: list[str] = []
    de_cols: list[str] = []
    infer_i = 0
    for i, dv in enumerate(t.de_vars):
        base_name = dv.label or _assemble_name(store, dv.header_cells) or f"value_{i+1}"
        # A header cell that anchors a multi-column merge (e.g. one payment-method
        # name spanning Gross/Fee/Net with no sub-header row naming them) can't be
        # collapsed to a single de_var — each column in the span is a distinct value.
        # Expand positionally rather than ask the AI to guess which column is which
        # (it can't see values, and there's no text to disambiguate them). (P-14)
        span_cols = _merge_span_cols(store, dv.header_cells)
        if span_cols:
            for j, col in enumerate(span_cols, start=1):
                de_names.append(f"{base_name} #{j}")
                de_cols.append(col)
            continue
        col = _leaf_col(dv.header_cells)
        if col is None:
            col = inferred[infer_i] if infer_i < len(inferred) else _infer_de_col(t, i)
            infer_i += 1
        de_names.append(base_name)
        de_cols.append(col)

    # The AI can declare more de_vars than there are real inferrable value
    # columns (e.g. two headerless "Amount" de_vars over a table with only
    # one actual value column) — the headerless-inference fallback then
    # re-derives a column already claimed by an earlier de_var, and both end
    # up reading the SAME cell under two different labels. That's not a
    # second value, it's the same one presented twice — collapse it rather
    # than let it look like distinct data (P-17). This must run BEFORE
    # `_disambiguate`, which only catches same-NAME collisions and would
    # otherwise rename this into "Amount #1"/"Amount #2" as if they were two
    # real sub-values.
    seen_cols: dict[str, int] = {}
    deduped_names: list[str] = []
    deduped_cols: list[str] = []
    for name, col in zip(de_names, de_cols):
        if col in seen_cols:
            first_name = deduped_names[seen_cols[col]]
            warnings.append(
                f"COLUMN COLLISION: de_var '{name}' resolved to the same column "
                f"({col}) as '{first_name}' — likely a duplicate/hallucinated "
                f"de_var, not a second value. Dropped '{name}'; confirm with a human."
            )
            continue
        seen_cols[col] = len(deduped_names)
        deduped_names.append(name)
        deduped_cols.append(col)
    de_names, de_cols = deduped_names, deduped_cols

    # blank lower header layers can make two de vars assemble to the same name
    # (e.g. unlabelled gross/fee/net sub-columns under one merged group header).
    # Disambiguate positionally BUT flag loudly — a silent collision could mislabel
    # a fee as net revenue. See test-hypo (MBB/SINOPAY) + design A6.
    de_names = _disambiguate(de_names, warnings)

    ind_label = t.ind_var.label or _assemble_name(store, t.ind_var.header_cells)

    # A header cell (ind_var, a de_var, or the title) that ALSO has a real
    # value in one of this table's own de_var columns is very likely a
    # genuine data row the AI mistook for a header/title label — a true
    # header row doesn't carry a data-shaped value. Its address is never in
    # data_rows, so that value is silently discarded with no other signal.
    # Warn rather than guess whether to fold it in (Rule 8 — code shouldn't
    # invent structure the AI didn't declare); a human decides. (P-18)
    header_addrs = set(t.ind_var.header_cells or [])
    for dv in t.de_vars:
        header_addrs.update(dv.header_cells or [])
    if title_spec and title_spec.get("text_from_cell"):
        header_addrs.add(title_spec["text_from_cell"])
    for addr in header_addrs:
        if addr in t.data_rows:
            continue  # legitimately reused, not a silent drop
        h_row = split_addr(addr)[1]
        for col in de_cols:
            candidate = f"{col}{h_row}"
            if candidate in header_addrs:
                continue  # another header/title cell's own label, not a hidden value
            vcell = store.get(candidate)
            if vcell is not None and vcell.value is not None:
                warnings.append(
                    f"header/title cell {addr} has a value at {candidate}="
                    f"{vcell.value!r} in a de_var column — likely a real data "
                    f"row mistaken for a header/title, not in data_rows, value "
                    f"silently dropped. Confirm with a human."
                )
                break

    # A de var that's blank on MOST rows (e.g. one payment channel in a sparse
    # allocation matrix) is sparse by construction — its absence on any given
    # row is the norm, not an anomaly. Only a de var that's usually populated
    # being blank here is worth a warning. Fill rate is computed once per
    # table, across every data_row, and used to gate the per-row check below.
    # Majority-based (not a count tuned to one file), per Rule 3. (P-13)
    fill_rates = _fill_rates(store, de_cols, t.data_rows)

    # 3. rows
    rows: list[Record] = []
    for key_addr in t.data_rows:
        key_col, key_row = split_addr(key_addr)
        key_cell = store.get(key_addr)
        if key_cell is None:
            raise ExtractionError(f"data_row {key_addr} not in sheet {store.sheet}")
        # If the key cell is blank/whitespace, look for a better label in the same row.
        # This handles total rows where the label is in a different column from the
        # primary ind_var (e.g. A14=" " but B14="TOTAL RENTAL PROPERTY EXPENSES").
        key_val_raw = key_cell.value
        if key_val_raw is None or (isinstance(key_val_raw, str) and not key_val_raw.strip()):
            for other_addr, other_cell in store.cells.items():
                ocol, orow = split_addr(other_addr)
                if orow == key_row and other_addr != key_addr and other_cell.type == "text" \
                        and other_cell.value and str(other_cell.value).strip():
                    key_cell = other_cell
                    warnings.append(
                        f"{key_addr} key was blank; using {other_addr} as label instead"
                    )
                    break
        values: dict[str, ValueSlot] = {}
        present = [store.get(f"{col}{key_row}") for col in de_cols]
        # empty-cell nuance: a row where EVERY de var is blank is a zero-activity /
        # separator row, not an error. Warn only when some cells are filled and
        # others are unexpectedly missing. See test-hypo refinement.
        any_present = any(c is not None and c.value is not None for c in present)
        for idx, (name, col, vcell) in enumerate(zip(de_names, de_cols, present)):
            vaddr = f"{col}{key_row}"
            if vcell is None or vcell.value is None:
                if any_present and fill_rates[idx] >= 0.5:
                    warnings.append(f"missing value cell {vaddr} for key {key_addr}")
                continue
            # Numbers stored as text (e.g. "1,143", "62,087.00") are promoted to
            # their numeric value so downstream consumers get a float, not a string.
            # is_text_number is set by Part 1 for cells that look numeric. (P-05)
            cell_value = vcell.value
            if vcell.is_text_number and isinstance(cell_value, str):
                parsed = _to_number(cell_value)
                if parsed is not None:
                    cell_value = parsed
            values[name] = ValueSlot(
                value=cell_value,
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
                "title_cell": (title_spec or {}).get("text_from_cell")},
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
    for addr in (header_cells or []):
        cell = store.get(addr)
        if cell is not None and cell.value is not None:
            parts.append(str(cell.value))
    return _HEADER_JOIN.join(parts) if parts else None


def _disambiguate(names: list[str], warnings: list[str]) -> list[str]:
    """Make de var names unique by appending #1/#2… to collisions, flagging each."""
    seen: dict[str, int] = {}
    out: list[str] = []
    counts = {n: names.count(n) for n in names}
    for n in names:
        if counts[n] > 1:
            seen[n] = seen.get(n, 0) + 1
            out.append(f"{n} #{seen[n]}")
        else:
            out.append(n)
    for n, c in counts.items():
        if c > 1:
            warnings.append(
                f"NAME COLLISION: {c} de vars named '{n}' (blank header layer?); "
                f"auto-suffixed #1..#{c} — confirm labels with a human"
            )
    return out


def _fill_rates(store: CellStore, de_cols: list[str], data_rows: list[str]) -> list[float]:
    """Per de_var (by index, aligned with de_cols), the fraction of data_rows
    where that column has a non-null cell. A rate below 0.5 means the column
    is sparse by construction across the whole table, not just on this one
    row. (P-13)"""
    if not data_rows:
        return [0.0] * len(de_cols)
    rates = []
    for col in de_cols:
        filled = 0
        for key_addr in data_rows:
            _, row = split_addr(key_addr)
            cell = store.get(f"{col}{row}")
            if cell is not None and cell.value is not None:
                filled += 1
        rates.append(filled / len(data_rows))
    return rates


def _numeric_cols(store: CellStore, data_rows: list[str], exclude: str | None) -> list[str]:
    """Columns (left-to-right) that hold a number on any of the data rows — used to
    locate headerless value columns, skipping blank gutters."""
    rows = {split_addr(a)[1] for a in data_rows}
    cols: set[str] = set()
    for a, cell in store.cells.items():
        c, r = split_addr(a)
        if r in rows and c != exclude and (
                cell.type in ("number", "date") or cell.is_text_number):
            cols.add(c)
    return sorted(cols, key=column_index_from_string)


def _leaf_col(header_cells: list[str]) -> str | None:
    if not header_cells:
        return None
    return split_addr(header_cells[-1])[0]


def _merge_span_cols(store: CellStore, header_cells: list[str]) -> list[str] | None:
    """If the leaf header cell anchors a merge spanning multiple COLUMNS in the
    same row (e.g. "C1:E1"), return every column letter in that span. None for
    no merge, a single-column merge, or a multi-row merge — this only expands
    the horizontal group-header pattern. (P-14)"""
    if not header_cells:
        return None
    cell = store.get(header_cells[-1])
    if cell is None or not cell.merged_span or ":" not in cell.merged_span:
        return None
    start, end = cell.merged_span.split(":")
    scol, srow = split_addr(start)
    ecol, erow = split_addr(end)
    if srow != erow:
        return None
    c1, c2 = column_index_from_string(scol), column_index_from_string(ecol)
    if c1 == c2:
        return None
    return [get_column_letter(c) for c in range(c1, c2 + 1)]


def _infer_de_col(t: TableSchema, i: int) -> str:
    """Fallback when a de var has no header cell: assume value columns sit
    immediately to the right of the ind var column, in order."""
    ind_col = _leaf_col(t.ind_var.header_cells)
    if ind_col is None and t.data_rows:
        ind_col = split_addr(t.data_rows[0])[0]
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
    if not total_rows:
        # _TOTAL_RE only knows English total/subtotal wording — a client
        # file labeling its total row in another language would otherwise
        # get zero verification, silently. Fall back to a structural check:
        # a total row IS, by definition, a row whose own values equal the
        # sum of every other row's — that property holds regardless of what
        # language (or whether any) its label is written in. Require at
        # least 2 corroborating de_vars so one coincidental match on a
        # single-column table doesn't misfire.
        total_rows = [r for r in rows if _sums_other_rows(r, rows, de_names)]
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


def _sums_other_rows(candidate: Record, rows: list[Record], de_names: list[str]) -> bool:
    """True if candidate's own value equals the sum of every OTHER row's value,
    for at least 2 de_vars, with none of its checked de_vars disagreeing. Used
    only as a language-independent fallback when no row's label matched
    _TOTAL_RE — see _verify_totals."""
    others = [r for r in rows if r is not candidate]
    if not others:
        return False
    matches = 0
    for name in de_names:
        if name not in candidate.values:
            continue
        claimed = _to_number(candidate.values[name].value)
        if claimed is None:
            continue
        summed = sum((_to_number(r.values[name].value) or 0.0) for r in others if name in r.values)
        if abs(summed - claimed) <= 0.01:
            matches += 1
        else:
            return False  # a checked de_var that DISAGREES rules candidate out entirely
    return matches >= 2
