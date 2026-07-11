"""③ parse_formulas — formula ref parse -> edges over transaction_ids.

For every cell carrying formula text, extract cell references (including
ranges and refs inside nested parens), resolve each to a transaction_id via
the (file, tab, source_cell) map built from records after the value/
provenance join, and classify the formula as `op: "sum"` (SUM(...) or a
pure `+`-chain) or `op: "other"` (anything else — carried opaque-but-
declared for p4). Refs that resolve to no record (hidden helper cells,
etc.) are kept per edge in `unresolved_refs` rather than dropped.

p1 does not yet emit formula text on any cell (design.md Seam A gap 1,
p2a2-task.md precondition 1) — every row's `values[...].get("formula")` is
therefore `None` today, so this always returns zero edges. The parsing
logic below is written against the field p1 will add, so nothing here
needs to change once that precondition lands.
"""

from __future__ import annotations

import re

from .models import FormulaEdge

_REF_RE = re.compile(r"\$?[A-Za-z]{1,3}\$?\d+(?::\$?[A-Za-z]{1,3}\$?\d+)?")
_SUM_RE = re.compile(r"^=\s*SUM\(", re.IGNORECASE)
_PLUS_CHAIN_RE = re.compile(r"^=\s*\$?[A-Za-z]{1,3}\$?\d+(\s*\+\s*\$?[A-Za-z]{1,3}\$?\d+)*\s*$")


def parse_formulas(records: list, results: dict) -> dict:
    cell_map = {
        (rec.source_file_name, (rec.source_tab or "").strip(), rec.source_cell): rec.transaction_id
        for rec in records if rec.source_cell
    }

    edges: list[FormulaEdge] = []
    cells_with_formulas = 0
    with_unresolved = 0

    for file_name, result in results.items():
        for sheet in result.get("sheets", []) or []:
            stripped_sheet = (sheet.get("sheet") or "").strip()
            for table in sheet.get("tables", []) or []:
                for row in table.get("rows", []) or []:
                    for val in (row.get("values") or {}).values():
                        formula_text = val.get("formula")
                        if not formula_text:
                            continue
                        cells_with_formulas += 1
                        parent_id = cell_map.get((file_name, stripped_sheet, val.get("source_cell")))
                        if parent_id is None:
                            continue  # can't anchor an edge with no parent record

                        children, unresolved = [], []
                        for ref in _REF_RE.findall(formula_text):
                            for cell in _expand_range(ref):
                                tid = cell_map.get((file_name, stripped_sheet, cell))
                                (children if tid else unresolved).append(tid or cell)
                        if unresolved:
                            with_unresolved += 1

                        op = "sum" if (_SUM_RE.match(formula_text) or _PLUS_CHAIN_RE.match(formula_text)) else "other"
                        edges.append(FormulaEdge(parent=parent_id, children=children, op=op,
                                                   formula_text=formula_text, unresolved_refs=unresolved))

    stats = {"cells_with_formulas": cells_with_formulas, "edges": len(edges),
             "with_unresolved_refs": with_unresolved}
    return {"edges": edges, "stats": stats}


def _col_to_num(col: str) -> int:
    n = 0
    for ch in col.upper():
        n = n * 26 + (ord(ch) - ord("A") + 1)
    return n


def _num_to_col(n: int) -> str:
    s = ""
    while n > 0:
        n, rem = divmod(n - 1, 26)
        s = chr(rem + ord("A")) + s
    return s


def _expand_range(ref: str) -> list:
    ref = ref.replace("$", "")
    if ":" not in ref:
        return [ref]
    start, end = ref.split(":")
    sm = re.match(r"([A-Za-z]+)(\d+)", start)
    em = re.match(r"([A-Za-z]+)(\d+)", end)
    if not sm or not em:
        return [ref]
    c1, r1 = _col_to_num(sm.group(1)), int(sm.group(2))
    c2, r2 = _col_to_num(em.group(1)), int(em.group(2))
    cells = []
    for r in range(min(r1, r2), max(r1, r2) + 1):
        for c in range(min(c1, c2), max(c1, c2) + 1):
            cells.append(f"{_num_to_col(c)}{r}")
    return cells
