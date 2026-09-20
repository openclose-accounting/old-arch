"""Part 1 — Fidelity read.

Pure code. The only component that touches the real .xlsx. It copies, never
interprets. Dual-pass openpyxl: pass 1 (data_only=False) for formula text, pass 2
(data_only=True) for cached values.

See docs/design-sheet-extraction.md §Part 1.
"""

from __future__ import annotations

import datetime as _dt
import re as _re
import shutil as _shutil
import subprocess as _subprocess
import tempfile as _tempfile
from pathlib import Path as _Path

import openpyxl
from openpyxl.utils import column_index_from_string, get_column_letter

from .addr import split_addr
from .models import Cell, CellStore

_SUM_RE = _re.compile(r'^=SUM\(([A-Z]+)(\d+):([A-Z]+)(\d+)\)$', _re.I)
_ADDR_TOKEN_RE = _re.compile(r'\b([A-Z]{1,3})(\d+)\b')

# macOS cask install doesn't put `soffice` on PATH by default; Linux packages
# (apt/yum) do. Checked in this order after PATH itself comes up empty.
_SOFFICE_FALLBACKS = ("/Applications/LibreOffice.app/Contents/MacOS/soffice",)


def _cell_type(value) -> str:
    if value is None:
        return "empty"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, (_dt.datetime, _dt.date)):
        return "date"
    return "text"


def _merged_anchor_map(ws) -> dict[str, str]:
    """Map each merge's top-left anchor address -> the full range string. Used to
    set `Cell.merged_span` — only the anchor cell carries a value in Excel's model,
    so this is what a populated-cells-only Cell needs."""
    out: dict[str, str] = {}
    for rng in ws.merged_cells.ranges:
        anchor = f"{get_column_letter(rng.min_col)}{rng.min_row}"
        out[anchor] = str(rng)
    return out


def _merged_member_map(ws) -> dict[str, str]:
    """Map EVERY cell address inside a merged range -> that range's string, not
    just the top-left anchor. Excel blanks every cell in a merge but the anchor, so
    a non-anchor member (e.g. K1 in a "DEBIT CARD" merge I1:K1) never qualifies as
    a populated `Cell` and would otherwise be invisible everywhere downstream — but
    its MEMBERSHIP in the group is a real structural fact from the file, independent
    of whether it (or its siblings) happen to carry data. See ADR 1.4 / P-32."""
    out: dict[str, str] = {}
    for rng in ws.merged_cells.ranges:
        span = str(rng)
        for r in range(rng.min_row, rng.max_row + 1):
            for c in range(rng.min_col, rng.max_col + 1):
                out[f"{get_column_letter(c)}{r}"] = span
    return out


def read_sheet(path: str, sheet: str) -> CellStore:
    """Read one sheet into a CellStore. Values copied verbatim with provenance."""
    wb_vals = openpyxl.load_workbook(path, data_only=True)
    wb_fmla = openpyxl.load_workbook(path, data_only=False)
    try:
        ws_vals = wb_vals[sheet]
        ws_fmla = wb_fmla[sheet]

        merges = _merged_anchor_map(ws_vals)
        hidden_rows = sorted(r for r, dim in ws_vals.row_dimensions.items() if dim.hidden)
        hidden_cols = sorted((c for c, dim in ws_vals.column_dimensions.items() if dim.hidden),
                            key=column_index_from_string)
        store = CellStore(sheet=sheet, merges=_merged_member_map(ws_vals),
                          hidden_rows=hidden_rows, hidden_cols=hidden_cols)

        for row in ws_vals.iter_rows():
            for c in row:
                value = c.value
                fmla_cell = ws_fmla.cell(c.row, c.column)
                formula = fmla_cell.value if isinstance(fmla_cell.value, str) and \
                    str(fmla_cell.value).startswith("=") else None
                if value is None and formula is None:
                    continue
                addr = f"{get_column_letter(c.column)}{c.row}"
                ctype = _cell_type(value)
                store.cells[addr] = Cell(
                    address=addr,
                    value=value,
                    type=ctype,
                    number_format=c.number_format or "General",
                    value_formatted=_format_value(value, c.number_format),
                    formula=formula,
                    merged_span=merges.get(addr),
                    is_text_number=(ctype == "text" and _text_number(value) is not None),
                )
        _eval_sum_formulas(store)
        _eval_via_recalc(store, path)
        return store
    finally:
        # openpyxl keeps the source ZIP open until Workbook.close(). On Windows,
        # leaving either read handle alive prevents the database pipeline from
        # deleting its temporary workbook after extraction.
        wb_vals.close()
        wb_fmla.close()


def _eval_sum_formulas(store: CellStore) -> None:
    """Post-pass: compute =SUM(A1:B5) formulas whose cached value is null.
    Covers the common case where an xlsx was saved without evaluating formulas.
    Only evaluates simple single-range SUM — other formulas are left as-is.
    """
    for cell in store.cells.values():
        if cell.value is not None or not cell.formula:
            continue
        m = _SUM_RE.match(cell.formula)
        if not m:
            continue
        col1_s, row1, col2_s, row2 = m.group(1), int(m.group(2)), m.group(3), int(m.group(4))
        c1 = column_index_from_string(col1_s)
        c2 = column_index_from_string(col2_s)
        total = 0.0
        for r in range(min(row1, row2), max(row1, row2) + 1):
            for c in range(min(c1, c2), max(c1, c2) + 1):
                peer = store.cells.get(f"{get_column_letter(c)}{r}")
                if peer and isinstance(peer.value, (int, float)) and not isinstance(peer.value, bool):
                    total += peer.value
        # Snap to 2-decimal precision when floating-point accumulation is the
        # only source of error (difference < 1 μ-unit). Falls back to 10 places.
        rounded2 = round(total, 2)
        cell.value = rounded2 if abs(rounded2 - total) < 1e-9 else round(total, 10)
        cell.type = "number"
        cell.value_formatted = _format_value(cell.value, cell.number_format)


def _find_soffice() -> str | None:
    found = _shutil.which("soffice") or _shutil.which("libreoffice")
    if found:
        return found
    return next((c for c in _SOFFICE_FALLBACKS if _Path(c).exists()), None)


def _recalc_workbook(path: str):
    """Best-effort: recalculate `path` through a real spreadsheet engine
    (LibreOffice headless) and return the result as an openpyxl Workbook read
    data_only=True. Returns None if LibreOffice isn't installed, times out, or
    fails for any reason — never raises. Used only as a VALUES source (see
    `_apply_recalced_values`): the original file Part 1 reads from is never
    touched or replaced, so a LibreOffice round-trip quirk in formatting/merges/
    fonts can never leak into fidelity elsewhere. See ADR Topic 14.2."""
    soffice = _find_soffice()
    if soffice is None:
        return None
    with _tempfile.TemporaryDirectory(prefix="p1_recalc_out_") as out_dir, \
         _tempfile.TemporaryDirectory(prefix="p1_recalc_profile_") as profile_dir:
        try:
            _subprocess.run(
                [soffice, "--headless", "--convert-to", "xlsx", "--outdir", out_dir,
                 path, f"-env:UserInstallation=file://{profile_dir}"],
                timeout=60, capture_output=True, check=True,
            )
            return openpyxl.load_workbook(
                _Path(out_dir) / f"{_Path(path).stem}.xlsx", data_only=True)
        except Exception:
            return None


def _carries_forward_unresolved_seed(cell: Cell, store: CellStore) -> bool:
    """True if `cell`'s formula is a running-balance carry-forward (references its
    OWN column, one row up — e.g. `L8 = "=L7+F8-J8"`) whose seed is unresolved: the
    referenced cell is either entirely absent from the store or still null itself.

    Only this narrow same-column/previous-row shape is checked — a SUBTOTAL range
    or cross-column diff referencing a blank cell is left alone and trusted, since
    a genuinely empty DATA column (e.g. an unused "GENERAL" debit column) legitimately
    sums to 0 and isn't a fabricated number. A running balance is different: LibreOffice
    (like Excel) silently treats a blank opening-balance seed as 0 and computes a
    confident-looking chain from it, which is exactly the wrong-value-over-null risk
    ADR Topic 14 rejects. Cells are patched in row order (`iter_rows()` insertion
    order), so if row N's seed is unresolved and left null, row N+1's same check
    against row N also comes back unresolved — the gap propagates down the whole
    column for free, no dependency graph needed."""
    own_col, own_row = split_addr(cell.address)
    for m in _ADDR_TOKEN_RE.finditer(cell.formula):
        col, row = m.group(1), int(m.group(2))
        if col == own_col and row == own_row - 1:
            seed = store.cells.get(f"{col}{row}")
            return seed is None or seed.value is None
    return False


def _apply_recalced_values(store: CellStore, ws) -> None:
    """Patch every still-null formula cell in `store` (SUBTOTAL, direct cell refs,
    running-balance chains — anything `_eval_sum_formulas` doesn't cover) from `ws`,
    a worksheet already read data_only=True from a recalculated copy of the file.
    Only `value`/`type`/`value_formatted` are borrowed; `number_format`, `formula`,
    `merged_span` and everything else stay sourced from the original untouched
    file. Split out from `_eval_via_recalc` so this patching logic is testable
    without shelling out to LibreOffice."""
    for cell in store.cells.values():
        if cell.value is not None or not cell.formula:
            continue
        if _carries_forward_unresolved_seed(cell, store):
            continue
        recalced = ws[cell.address].value
        if recalced is None:
            continue
        cell.value = recalced
        cell.type = _cell_type(recalced)
        cell.value_formatted = _format_value(recalced, cell.number_format)


def _eval_via_recalc(store: CellStore, path: str) -> None:
    """Post-pass: fill any formula cell still null after `_eval_sum_formulas` by
    borrowing the cached value a LibreOffice recalculation produces for it. A
    no-op (no LibreOffice invocation at all) when nothing is left to fill, or
    when LibreOffice isn't available."""
    if not any(c.value is None and c.formula for c in store.cells.values()):
        return
    wb = _recalc_workbook(path)
    if wb is None or store.sheet not in wb.sheetnames:
        return
    try:
        _apply_recalced_values(store, wb[store.sheet])
    finally:
        wb.close()


def read_workbook(path: str) -> dict[str, CellStore]:
    """Read every sheet in the workbook into its own CellStore."""
    workbook = openpyxl.load_workbook(path, read_only=True)
    try:
        names = workbook.sheetnames
    finally:
        workbook.close()
    return {name: read_sheet(path, name) for name in names}


def _text_number(value) -> float | None:
    """If a string is a numeric-looking value (commas, currency prefix, parens for
    negatives), return its float; else None. Used to flag numbers-stored-as-text."""
    if not isinstance(value, str):
        return None
    s = value.strip()
    if not s:
        return None
    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()")
    for sym in ("$", "€", "£", "RM", "rm", "%"):
        s = s.replace(sym, "")
    s = s.replace(",", "").strip()
    try:
        n = float(s)
    except ValueError:
        return None
    return -n if neg else n


def _format_value(value, number_format: str | None) -> str | None:
    """Best-effort human-rendered form — mirrors what a human sees in the cell. The
    raw value + number_format are always preserved separately, so this never loses
    information. Conservative: unknown formats fall back to str(value).
    """
    if value is None:
        return None
    fmt = (number_format or "").lower()

    if isinstance(value, (_dt.datetime, _dt.date)):
        if "mmm" in fmt and "yy" in fmt:
            return value.strftime("%b-%y")
        if "mmm" in fmt:
            return value.strftime("%b")
        return value.strftime("%Y-%m-%d")

    if isinstance(value, bool):
        return str(value)

    if isinstance(value, (int, float)):
        return _format_number(float(value), fmt)

    return str(value)


def _decimals(fmt: str) -> int:
    if "." in fmt:
        frac = fmt.split(".", 1)[1]
        return sum(ch in "0#" for ch in frac.split("_")[0].split("-")[0])
    return 0


def _format_number(n: float, fmt: str) -> str:
    """Render a number per the broad class of its Excel format string."""
    if "%" in fmt:
        d = _decimals(fmt) or 1
        return f"{n * 100:.{d}f}%"

    d = _decimals(fmt)
    grouped = ("#,##0" in fmt) or ("," in fmt)
    neg = n < 0
    body = f"{abs(n):,.{d}f}" if grouped else f"{abs(n):.{d}f}"

    prefix = ""
    if "$" in fmt:
        prefix = "$"
    elif "rm" in fmt:
        prefix = "RM"
    elif "€" in fmt:
        prefix = "€"
    elif "£" in fmt:
        prefix = "£"

    rendered = f"{prefix}{body}"
    if not neg:
        return rendered
    # accounting formats wrap negatives in parentheses; otherwise a leading minus
    return f"({rendered})" if "(" in fmt or "_-" in fmt else f"-{rendered}"
