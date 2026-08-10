"""CellStore — one instance per case (docs/p3-recon/p3-recon-design.md
"Services"). Each selected workbook is opened twice: `data_only=True` for
values, `data_only=False` for formulas, plus `number_format` per cell (the
`A703` "1-Mar-26" display trap needs the raw stored value AND its format
string). Range reads are capped at 500 cells (the raw-access ceiling
agent_recon is denied but suba_tie gets). The ValueIndex is a one-pass,
`round(value, 2)` -> refs reverse-lookup, built once at session start,
content-hash-stamped against the selected files.

No LLM anywhere in this file — CellStore is one of the deterministic trust
boundary's services (p3-recon-spec.md's "Deterministic trust boundary").
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from typing import Optional

import openpyxl
from openpyxl.utils import column_index_from_string, get_column_letter

READ_CELL_CAP = 500


class CellReadCapExceeded(ValueError):
    pass


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def blob_sha256(blob: bytes) -> str:
    """Same digest, computed from bytes already in hand.

    The two must agree: a workbook read off disk and the same workbook read out
    of `case_workbooks` have to produce the same `file_sha256` in a dispatch
    packet, or the freshness comparison that decides whether to re-profile
    starts depending on where the bytes came from.
    """
    return hashlib.sha256(blob).hexdigest()


@dataclass
class _SheetPair:
    values_ws: object
    formulas_ws: object


@dataclass
class CellStore:
    """Opens every selected workbook twice; `files` maps a short name (as it
    appears in dispatch packets, e.g. "chua-a-Sales-Summary-Feb'26.xlsx") to
    either its on-disk path OR the workbook's bytes.

    Bytes are what `case_workbooks` hands back, and accepting them here is what
    lets the recon runtime work from the database with no file on disk. Paths
    still work unchanged — p1 and the p3 service pass them, and a test fixture
    is a file.

    Everything is normalised to bytes at construction, because both loads
    (`data_only` True and False) and the digest all need the same content, and
    re-reading a path three times is strictly more work than holding it once.
    """

    files: dict[str, "Path | bytes"]
    _blobs: dict[str, bytes] = field(default_factory=dict, init=False, repr=False)
    _sha256: dict[str, str] = field(default_factory=dict, init=False)
    _sheets: dict[tuple[str, str], _SheetPair] = field(default_factory=dict, init=False)
    _value_index: Optional[dict] = field(default=None, init=False, repr=False)
    _scoping_decision: Optional[str] = field(default=None, init=False)

    def __post_init__(self) -> None:
        for name, source in self.files.items():
            if isinstance(source, (bytes, bytearray)):
                blob = bytes(source)
            else:
                path = Path(source)
                if not path.exists():
                    raise FileNotFoundError(f"CellStore: {name!r} not found at {path}")
                blob = path.read_bytes()
            self._blobs[name] = blob
            self._sha256[name] = blob_sha256(blob)

    def _open(self, file_name: str, **kwargs):
        """openpyxl on the in-memory copy.

        A FRESH `BytesIO` per call, always: openpyxl consumes the stream, so
        handing the same one to the second load would read an exhausted buffer
        and fail in a way that looks like a corrupt workbook.
        """
        try:
            blob = self._blobs[file_name]
        except KeyError:
            raise KeyError(f"CellStore: no workbook named {file_name!r}") from None
        return openpyxl.load_workbook(BytesIO(blob), **kwargs)

    def sha256(self, file_name: str) -> str:
        return self._sha256[file_name]

    def sheet_names(self, file_name: str) -> list[str]:
        wb = self._open(file_name, data_only=True, read_only=True)
        try:
            return list(wb.sheetnames)
        finally:
            wb.close()

    def _get_pair(self, file_name: str, sheet_name: str) -> _SheetPair:
        key = (file_name, sheet_name)
        if key not in self._sheets:
            wb_v = self._open(file_name, data_only=True)
            wb_f = self._open(file_name, data_only=False)
            self._sheets[key] = _SheetPair(values_ws=wb_v[sheet_name], formulas_ws=wb_f[sheet_name])
        return self._sheets[key]

    # ---- raw cell access (the ceiling: 500 cells/call) ---------------------

    def read_cells(self, file_name: str, sheet_name: str, cell_range: str) -> list[dict]:
        """Reads a rectangular range: `[{addr, value, formula, number_format}]`.
        Enforces the 500-cell cap — the boundary between suba_tie (has this)
        and agent_recon (does not, ever)."""
        pair = self._get_pair(file_name, sheet_name)
        v_cells = pair.values_ws[cell_range]
        f_cells = pair.formulas_ws[cell_range]
        # openpyxl returns a single Cell for a single address, a tuple of
        # tuples of Cells for a range — normalize to a flat list.
        if not isinstance(v_cells, tuple):
            v_cells, f_cells = ((v_cells,),), ((f_cells,),)
        flat_v = [c for row in v_cells for c in row]
        flat_f = [c for row in f_cells for c in row]
        if len(flat_v) > READ_CELL_CAP:
            raise CellReadCapExceeded(f"{cell_range} in {sheet_name!r} is {len(flat_v)} cells "
                                      f"(cap {READ_CELL_CAP})")
        out = []
        for vc, fc in zip(flat_v, flat_f):
            out.append({
                "addr": vc.coordinate,
                "value": vc.value,
                "formula": fc.value if isinstance(fc.value, str) and fc.value.startswith("=") else None,
                "number_format": vc.number_format,
            })
        return out

    def read_cell(self, file_name: str, sheet_name: str, addr: str) -> dict:
        return self.read_cells(file_name, sheet_name, addr)[0]

    def read_column(self, file_name: str, sheet_name: str, column: str,
                     row_start: int, row_end: int) -> list[dict]:
        n = row_end - row_start + 1
        if n > READ_CELL_CAP:
            raise CellReadCapExceeded(f"{column}{row_start}:{column}{row_end} is {n} cells "
                                      f"(cap {READ_CELL_CAP})")
        return self.read_cells(file_name, sheet_name, f"{column}{row_start}:{column}{row_end}")

    def resolve_formula(self, file_name: str, sheet_name: str, addr: str, *, depth: int = 5) -> dict:
        """Follows one cell's formula references up to `depth` hops (design.md
        §7.4's suba_tie tool, depth<=5). Returns a chain of
        {addr, formula, refs: [...]} entries."""
        chain = []
        seen: set[tuple] = set()
        frontier = [(sheet_name, addr)]
        for _ in range(depth):
            if not frontier:
                break
            next_frontier = []
            for s, a in frontier:
                if (s, a) in seen:
                    continue
                seen.add((s, a))
                cell = self.read_cell(file_name, s, a)
                refs = _extract_refs(cell["formula"]) if cell["formula"] else []
                chain.append({"sheet": s, "addr": a, "formula": cell["formula"],
                              "value": cell["value"], "refs": refs})
                next_frontier.extend((s, r) for r in refs)
            frontier = next_frontier
        return {"root": {"sheet": sheet_name, "addr": addr}, "chain": chain}

    # ---- ValueIndex: reverse lookup -----------------------------------------

    def build_value_index(self, *, scope: str = "case_period_plus_subtotals") -> dict:
        """One build-time pass: round(value, 2) -> [(file, tab, addr, row_date)].
        `scope` documents the multi-year-statement scoping decision (sim
        finding 3 / open question 1) rather than silently truncating — a
        literal full pass over multi-year merchant statements materializes
        mostly-irrelevant rows; callers pass the file/sheet/row-range they
        actually want indexed via `index_ranges` in practice. This baseline
        implementation indexes every sheet fully unless the caller narrows it
        with `index_range` per (file, sheet) — see `index_range`."""
        self._scoping_decision = scope
        index: dict[float, list[tuple]] = {}
        for file_name in self.files:
            for sheet_name in self.sheet_names(file_name):
                self._index_sheet(file_name, sheet_name, index)
        self._value_index = index
        return {
            "produced_by": "cellstore",
            "_scoping_decision": scope,
            "entries": sum(len(v) for v in index.values()),
        }

    def index_range(self, file_name: str, sheet_name: str, cell_range: str) -> None:
        """Narrow, explicit index build for one range — the recommended
        entrypoint for multi-year statements (index only the case period +
        subtotal rows, per the scoping decision), instead of the full-sheet
        `build_value_index` pass."""
        if self._value_index is None:
            self._value_index = {}
            self._scoping_decision = "explicit index_range calls only"
        pair = self._get_pair(file_name, sheet_name)
        cells = pair.values_ws[cell_range]
        if not isinstance(cells, tuple):
            cells = ((cells,),)
        for row in cells:
            for c in row:
                self._index_one(file_name, sheet_name, c, self._value_index)

    def _index_sheet(self, file_name: str, sheet_name: str, index: dict) -> None:
        pair = self._get_pair(file_name, sheet_name)
        for row in pair.values_ws.iter_rows():
            for c in row:
                self._index_one(file_name, sheet_name, c, index)

    @staticmethod
    def _index_one(file_name: str, sheet_name: str, cell, index: dict) -> None:
        v = cell.value
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            key = round(float(v), 2)
            index.setdefault(key, []).append((file_name, sheet_name, cell.coordinate))

    def reverse_lookup(self, amount: float, *, tolerance: float = 0.005) -> list[tuple]:
        """O(1) lookup by rounded value (design.md §7.4: suba_tie's
        reverse_lookup tool, budget-capped by the harness, not here)."""
        if self._value_index is None:
            raise RuntimeError("build_value_index() or index_range() must run before reverse_lookup()")
        key = round(amount, 2)
        hits = list(self._value_index.get(key, []))
        if tolerance:
            for delta in (0.01, -0.01):
                alt = round(key + delta, 2)
                if abs(alt - key) <= tolerance and alt != key:
                    hits.extend(self._value_index.get(alt, []))
        return hits


def _extract_refs(formula: str) -> list[str]:
    """Minimal same-sheet cell-ref extractor for resolve_formula's chain
    walk — full range/cross-sheet parsing lives in verifier.py's formula
    pass; this is just enough to hop through SUMMARY-style single-cell
    references (='MBB MERCHANT STATEMENT'!C703 style refs are returned with
    their address only, since resolve_formula walks within the anchor sheet
    the caller already specified)."""
    import re
    refs = []
    for m in re.finditer(r"(?<![A-Za-z0-9_])(\$?[A-Z]{1,3}\$?[0-9]{1,7})(?![A-Za-z0-9_(])", formula):
        addr = m.group(1).replace("$", "")
        try:
            column_index_from_string("".join(ch for ch in addr if ch.isalpha()))
        except ValueError:
            continue
        refs.append(addr)
    return refs


def resolve_range_columns(columns: list[str], row_start: int, row_end: int) -> list[str]:
    """Helper: expand a Selector's rows spec into concrete addresses per
    column, used by verifier.py's side resolver."""
    return [f"{col}{r}" for col in columns for r in range(row_start, row_end + 1)]
