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
    Axis,
    CellStore,
    Record,
    RelationshipSchema,
    TableResult,
    TableSchema,
    ValueSlot,
)
from .addr import _ADDR, split_addr

_HEADER_JOIN = " › "
_TOTAL_RE = re.compile(r"\btotal\b|\bsubtotal\b|\bgrand\s*total\b", re.I)
_SUM_FORMULA = re.compile(r"^\s*=\s*SUM\b", re.I)
_DIFF_FORMULA = re.compile(r"^\s*=\s*[A-Z]+\d+\s*-\s*[A-Z]+\d+\s*$", re.I)


def _formula_name(formula) -> str | None:
    """A total/difference cell can be NAMED from its formula (the AI never sees
    formulas — trust boundary — so this is Part 3's job). =SUM(...) -> 'Total',
    a plain A-B subtraction of two cells -> 'Difference'. Anything else -> None
    (fall back to a row label or the source cell)."""
    if not isinstance(formula, str):
        return None
    if _SUM_FORMULA.match(formula):
        return "Total"
    if _DIFF_FORMULA.match(formula):
        return "Difference"
    return None


class ExtractionError(RuntimeError):
    """Raised when the schema points at something the store can't satisfy."""


def _visible_store(store: CellStore) -> CellStore:
    """A CellStore with every cell in a hidden row/column removed. `hidden_rows`/
    `hidden_cols` (Part 1, see models.py) are Excel's row/column hide — often meaning
    "supporting detail the sheet's author collapsed away, not part of the intended
    visible report" (e.g. a hidden 682-row daily transaction log behind a visible
    monthly-summary view). Filtering ONCE here, before any table-building logic runs,
    means hidden data is invisible to every downstream step (row-block detection,
    de_var mapping, the orphan/coverage safety net) rather than needing separate
    hidden-awareness sprinkled through each of them. A no-op (returns `store` as-is)
    when the sheet has no hidden rows/cols at all."""
    if not store.hidden_rows and not store.hidden_cols:
        return store
    hidden_rows = set(store.hidden_rows)
    hidden_cols = set(store.hidden_cols)

    def _visible(addr: str) -> bool:
        col, row = split_addr(addr)
        return row not in hidden_rows and col not in hidden_cols

    return CellStore(
        sheet=store.sheet,
        cells={a: c for a, c in store.cells.items() if _visible(a)},
        merges={a: span for a, span in store.merges.items() if _visible(a)},
        hidden_rows=store.hidden_rows, hidden_cols=store.hidden_cols,
    )


def execute(schema: RelationshipSchema, store: CellStore) -> list[TableResult]:
    if schema.refused:
        raise ExtractionError(f"Part 2 refused: {schema.refuse_reason}")
    store = _visible_store(store)
    blocks = _row_blocks(store)
    # Stacked period-blocks (a date heading each mini-table) are built directly
    # from the store — the AI maps this layout unreliably (it keys AMEX on the
    # date). Any AI table whose rows are fully inside a period-block is dropped
    # in favor of the deterministic build; the cells they cover are excluded from
    # the coverage net so nothing double-counts.
    pblocks, covered = _period_block_tables(store, blocks)
    covered_rows = {split_addr(a)[1] for a in covered}
    tables = _merge_fragmented_tables(schema.tables, store, blocks)
    if pblocks:
        tables = [t for t in tables
                  if not ({split_addr(a)[1] for a in t.data_rows if _ADDR_OK(a)}
                          and {split_addr(a)[1] for a in t.data_rows if _ADDR_OK(a)} <= covered_rows)]
    # Drop any declared table whose FIRST data row can't be anchored to a real
    # block, even after snapping a hidden/blank start up to _ANCHOR_SNAP_MAX rows
    # toward the data (see _anchorable / _resolve_block_index). A table stranded
    # this way — its declared start sits across a large hidden section from any
    # surviving data, as on MBB where the AI anchored the start on hidden row A3 —
    # can only emit a mis-anchored fragment, so it's removed here rather than left
    # to leak into the output. Any genuinely-visible cell it would have (mis)claimed
    # is still caught by the coverage net (_recover_orphans) below, so nothing is
    # silently lost. (A bad END boundary is milder and stays row-by-row — see
    # _anchorable.)
    tables = [t for t in tables if _anchorable(t, blocks)]
    schema = RelationshipSchema(sheet=schema.sheet, table_count=len(tables), tables=tables)
    # Row numbers each table lays claim to (its data rows + its title row). A
    # table's mechanical row-completion (below) must not swallow a row another
    # table already owns — this is what keeps side-by-side / stacked tables that
    # share a populated row-block from bleeding into each other. (P-16 family)
    claims: list[set[int]] = []
    for t in schema.tables:
        rr = {split_addr(a)[1] for a in t.data_rows if _ADDR_OK(a)}
        ts = {"text_from_cell": t.title} if isinstance(t.title, str) else t.title
        if ts and ts.get("text_from_cell") and _ADDR_OK(ts["text_from_cell"]):
            rr.add(split_addr(ts["text_from_cell"])[1])
        claims.append(rr)
    results = []
    for i, t in enumerate(schema.tables):
        # A period-block table (built above, e.g. MBB's bottom monthly-summary
        # section keyed under a date at A705) already owns its rows. A declared
        # daily-statement table whose extent runs INTO that section — now that the
        # AI anchors on the real visible start and lists the full span — must not
        # let its mechanical row-completion re-claim those rows: they're blank in
        # its own columns, so it would both double-count them and emit a flood of
        # spurious "missing value" warnings. Seed `others` with the period-block
        # rows so completion skips them (declared rows the AI listed explicitly are
        # unaffected — only completion is gated). Empty when no period-block exists.
        others: set[int] = set(covered_rows)
        for j, c in enumerate(claims):
            if j != i:
                others |= c
        results.append(_run_table(t, store, others, blocks))
    results = pblocks + results
    orphan = _recover_orphans(schema, store, results, covered)
    if orphan is not None:
        results.append(orphan)
    return results


def _recover_orphans(schema: RelationshipSchema, store: CellStore,
                     results: list[TableResult],
                     also_covered: set[str] | None = None) -> TableResult | None:
    """Coverage safety-net. After every declared table has run, find populated
    numeric cells that NO table captured — data the schema mis-scoped (e.g. a
    side-by-side table the AI merged into one, or a value under a cell it treated
    as a header). Recover them into one clearly-marked table so nothing is ever
    silently dropped, and warn that the schema needs review. Deterministic,
    value-aware (Rule 4/5); silent when coverage is already complete (a
    well-mapped sheet produces zero orphans). Grouped by row and keyed by any
    text label in that row, so the recovery is structured, not a flat cell dump."""
    captured: set[str] = set()
    for r in results:
        for rr in r.rows:
            src = rr.source.get("ind_var_cell")
            if src:
                captured.add(src)
            for v in rr.values.values():
                captured.add(v.source_cell)
    captured |= (also_covered or set())   # cells a period-block already owns
    struct: set[str] = set()
    for t in schema.tables:
        struct.update(a for a in (t.ind_var.header_cells or []) if _ADDR_OK(a))
        for d in t.de_vars:
            struct.update(a for a in (d.header_cells or []) if _ADDR_OK(a))
        ts = {"text_from_cell": t.title} if isinstance(t.title, str) else t.title
        if ts and ts.get("text_from_cell") and _ADDR_OK(ts["text_from_cell"]):
            struct.add(ts["text_from_cell"])

    orphans = [
        (a, c) for a, c in store.cells.items()
        if c.value is not None and (c.type in ("number", "date") or c.is_text_number)
        and a not in captured and a not in struct
    ]
    if not orphans:
        return None

    by_row: dict[int, list[tuple[str, object]]] = {}
    for a, c in orphans:
        by_row.setdefault(split_addr(a)[1], []).append((a, c))

    rows: list[Record] = []
    for rownum in sorted(by_row):
        cells = sorted(by_row[rownum], key=lambda ac: column_index_from_string(split_addr(ac[0])[0]))
        # a text label anywhere in this row makes the recovered row legible
        label = label_src = None
        for a, c in sorted(store.cells.items(), key=lambda kv: _addr_sort(kv[0])):
            col, rw = split_addr(a)
            if rw == rownum and c.type == "text" and c.value and str(c.value).strip():
                label, label_src = c.value, a
                break
        values: dict[str, ValueSlot] = {}
        for a, c in cells:
            col = split_addr(a)[0]
            val = c.value
            if c.is_text_number and isinstance(val, str):
                parsed = _to_number(val)
                if parsed is not None:
                    val = parsed
            values[f"col_{col}"] = ValueSlot(
                value=val, value_formatted=c.value_formatted, source_cell=a)
        rows.append(Record(
            key=label,
            values=values,
            source={"sheet": store.sheet, "ind_var_cell": label_src or cells[0][0]},
        ))

    shown = ", ".join(a for a, _ in sorted(orphans, key=lambda ac: _addr_sort(ac[0]))[:15])
    warn = (f"COVERAGE: {len(orphans)} populated numeric cell(s) were captured by no "
            f"declared table — recovered here so no data is lost, but the schema "
            f"likely mis-scoped a table (merged side-by-side blocks, or treated a "
            f"data cell as a header). Review. Cells: {shown}"
            f"{'…' if len(orphans) > 15 else ''}")
    return TableResult(
        table_title="(uncaptured cells)", ind_var_label=None, rows=rows,
        source={"sheet": store.sheet, "title_cell": None}, warnings=[warn])


def _ADDR_OK(a) -> bool:
    return isinstance(a, str) and bool(_ADDR.match(a))


def _table_ind_col(t: TableSchema) -> str | None:
    lead = _leaf_col(t.ind_var.header_cells)
    if lead:
        return lead
    for a in t.data_rows:
        if _ADDR_OK(a):
            return split_addr(a)[0]
    return None


def _block_index(rownum: int, blocks: list[list[int]]) -> int | None:
    for i, blk in enumerate(blocks):
        if blk and blk[0] <= rownum <= blk[-1]:
            return i
    return None


# How many rows past a declared data_rows endpoint to scan for a surviving row
# before giving up on the table (see _resolve_block_index / _anchorable).
_ANCHOR_SNAP_MAX = 10


def _resolve_block_index(rownum: int, blocks: list[list[int]], *,
                         forward: bool) -> int | None:
    """The index of the block containing `rownum`. If `rownum` itself sits in no
    block — the AI declared a data_rows endpoint on a row that was hidden or blank,
    so it was filtered out of the store before blocks were built — step up to
    `_ANCHOR_SNAP_MAX` rows toward the data interior looking for the nearest
    surviving populated row and use ITS block: forward (down) for a table's FIRST
    row, backward (up) for its LAST. Returns None if no populated row turns up
    within that window — the endpoint is stranded far from any real data (e.g. the
    AI anchored on a row inside a large hidden section, as on MBB's A3, where the
    next visible row is ~640 rows away), and the caller gives up on the table."""
    step = 1 if forward else -1
    for off in range(0, _ANCHOR_SNAP_MAX + 1):
        bi = _block_index(rownum + off * step, blocks)
        if bi is not None:
            return bi
    return None


def _anchorable(t: TableSchema, blocks: list[list[int]]) -> bool:
    """Whether a declared table's FIRST data row can be pinned to a real block
    (with the bounded snap above). A table with no address-form data_rows to
    anchor is left alone (True). Only the first row gates the drop: a stranded
    START means the whole table is mis-placed (MBB's A3, deep inside a hidden
    section far from the real data), so `execute()` drops it. A stranded LAST row
    is a different, milder case — a hallucinated/mis-typed end boundary on an
    otherwise well-anchored table — and stays handled row-by-row (that row is
    skipped with a warning, the rest still extracts), not by dropping the table."""
    rows = {split_addr(a)[1] for a in t.data_rows if _ADDR_OK(a)}
    if not rows:
        return True
    return _resolve_block_index(min(rows), blocks, forward=True) is not None


def _block_containing_row(rownum: int, blocks: list[list[int]]) -> list[int] | None:
    for blk in blocks:
        if blk and blk[0] <= rownum <= blk[-1]:
            return blk
    return None


def _period_block_tables(store: CellStore, blocks: list[list[int]]):
    """Detect and build 'stacked period-block' tables — the layout where each
    logical mini-table is introduced by a DATE cell heading a group of label:value
    rows beneath it (chua-a SUMMARY: a date, then AMEX/DCARD/… rows, then a SUM
    total). Each such block becomes ONE table titled by its date; the rows are the
    label→value pairs, and total/difference cells are named from their formula
    (=SUM → 'Total', A-B → 'Difference') since the AI can't see formulas.

    Detection is structural and self-limiting: a column is period-blocked only if a
    date anchor is followed by rows that are BLANK in that column but carry values
    in the band (the block's body). A dense date-keyed statement (CBSB/MBB/CR/
    SINOPAY — a date on every row) has no blank-date body rows, so it never
    triggers. Returns (tables, covered_cell_addresses).
    """
    from collections import defaultdict
    anchors: dict[str, list[tuple[int, str]]] = defaultdict(list)
    for addr, cell in store.cells.items():
        if cell.type == "date":
            anchors[split_addr(addr)[0]].append((split_addr(addr)[1], addr))

    tables: list[TableResult] = []
    covered: set[str] = set()
    for col, ars in anchors.items():
        ars.sort()
        band = _col_band(store, col)
        if not band:
            continue
        bandcols = sorted((c for c in band if c != col), key=column_index_from_string)
        arows = [r for r, _ in ars]
        for a, addr in ars:
            blk = _block_containing_row(a, blocks)
            if blk is None:
                continue
            end = blk[-1]
            for r2 in arows:                       # bound by the next anchor in this column
                if a < r2 <= end:
                    end = r2 - 1
            body = [r for r in range(a + 1, end + 1) if blk[0] <= r <= blk[-1]]
            heads = any(f"{col}{r}" not in store.cells
                        and any(_num_present(store, f"{bc}{r}") for bc in bandcols)
                        for r in body)
            if not heads:
                continue
            recs: list[Record] = []
            for r in range(a, end + 1):
                label = label_addr = None
                for bc in bandcols:
                    if _is_text(store, f"{bc}{r}"):
                        label, label_addr = store.get(f"{bc}{r}").value, f"{bc}{r}"
                        break
                for bc in bandcols:
                    va = f"{bc}{r}"
                    cell = store.get(va)
                    if cell is None or cell.value is None:
                        continue
                    if not (cell.type in ("number", "date") or cell.is_text_number):
                        continue
                    val = cell.value
                    if cell.is_text_number and isinstance(val, str):
                        parsed = _to_number(val)
                        val = parsed if parsed is not None else val
                    recs.append(Record(
                        key=_formula_name(cell.formula) or label,
                        values={"value": ValueSlot(val, cell.value_formatted, va)},
                        source={"sheet": store.sheet, "ind_var_cell": label_addr or va}))
                    covered.add(va)
                covered.add(f"{col}{r}")
            anchor_cell = store.get(addr)
            title = anchor_cell.value_formatted or str(anchor_cell.value)
            tables.append(TableResult(
                table_title=str(title), ind_var_label=None, rows=recs,
                source={"sheet": store.sheet, "title_cell": addr},
                warnings=[f"period-block: keyed under the date at {addr}; "
                          f"total/difference columns named from their formula"]))
    return tables, covered


def _span_rows(declared_rows: set[int], blocks: list[list[int]]) -> set[int]:
    """Every populated row from the block containing the FIRST declared data row
    through the block containing the LAST. The AI lists the first and last row of
    a table as its extent; everything between is the table — including rows in
    intervening blocks separated by blank rows (missing dates in a daily
    statement) that no declared row happens to sit in. Bounded to the declared
    span so it can't run past the table into unrelated blocks; `others_claim`
    handles any table that shares this span."""
    if not declared_rows:
        return set()
    lo = _resolve_block_index(min(declared_rows), blocks, forward=True)
    hi = _resolve_block_index(max(declared_rows), blocks, forward=False)
    if lo is None and hi is None:
        return set()
    if lo is None:       # only the last row resolved — span just its block
        lo = hi
    if hi is None:       # only the first row resolved (e.g. hallucinated end) —
        hi = lo          # span just the first row's block, don't over-reach
    if lo > hi:          # snapped anchors can cross on a very short table
        lo, hi = hi, lo
    out: set[int] = set()
    for bi in range(lo, hi + 1):
        out.update(blocks[bi])
    return out


def _merge_fragmented_tables(tables: list[TableSchema], store: CellStore,
                             blocks: list[list[int]]) -> list[TableSchema]:
    """Merge tables the AI split apart that are really one table. Two failure
    modes, both collapsed here:

    1. A single header-topped block fragmented by date range or by which columns
       happen to be populated in different stretches — same key column, same block.
    2. A date/label-keyed matrix where the AI treated VALUE columns as separate
       key columns (MBB: three tables keyed on A, F, L — all the same dates, each
       carrying a different column group), triple-counting every row.

    Both are caught by grouping on (row-block, column-band): tables in the SAME
    contiguous row-block whose key columns fall in the SAME contiguous column
    band (no blank gutter between them) are one table. It is re-keyed on the
    LEFTMOST key column; every other member's key column and de_vars become value
    columns of that one table, and rows are unioned (de-duplicated) so nothing is
    double-counted. Genuinely separate tables are protected: side-by-side blocks
    are separated by a blank column (different band), stacked tables by a blank
    row (different block), and fragments with DISTINCT explicit titles are never
    merged. Deterministic (Rule 4) — the split/no-split call is a structural one
    code should backstop, not leave to a non-deterministic model."""
    def band_sig(t: TableSchema):
        b = _col_band(store, _table_ind_col(t))
        return frozenset(b) if b else None

    groups: dict[tuple, list[int]] = {}
    order: list[tuple] = []
    singletons: list[TableSchema] = []
    for idx, t in enumerate(tables):
        ind_col = _table_ind_col(t)
        rows = [split_addr(a)[1] for a in t.data_rows if _ADDR_OK(a)]
        bi = _block_index(min(rows), blocks) if rows else None
        bs = band_sig(t)
        if ind_col is None or bi is None or bs is None:
            singletons.append(t)
            continue
        key = (bi, bs)
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(idx)

    out: list[TableSchema] = []
    for key in order:
        members = [tables[i] for i in groups[key]]
        by_title: dict[str, list[TableSchema]] = {}
        torder: list[str] = []
        for t in members:
            ts = {"text_from_cell": t.title} if isinstance(t.title, str) else t.title
            tkey = ts["text_from_cell"] if ts and ts.get("text_from_cell") else ""
            if tkey not in by_title:
                by_title[tkey] = []
                torder.append(tkey)
            by_title[tkey].append(t)
        for tkey in torder:
            grp = by_title[tkey]
            if len(grp) == 1:
                out.append(grp[0])
                continue
            # the true key is the leftmost key column among the fragments
            leftmost = min((_table_ind_col(t) for t in grp),
                           key=column_index_from_string)
            ind = next((t.ind_var for t in grp
                        if _table_ind_col(t) == leftmost and t.ind_var.header_cells),
                       Axis(header_cells=[], label=None))
            # value columns = every member's de_vars + every non-leftmost key column
            de_by_col: dict[str, Axis] = {}
            de_order: list[str] = []
            def add(ax: Axis):
                col = _leaf_col(ax.header_cells)
                ck = col or f"__headerless_{len(de_order)}"
                if ck not in de_by_col:
                    de_by_col[ck] = ax
                    de_order.append(ck)
                elif not de_by_col[ck].header_cells and ax.header_cells:
                    de_by_col[ck] = ax
            for t in grp:
                if _table_ind_col(t) != leftmost:
                    add(t.ind_var)      # a misidentified key column is really a value column
                for dv in t.de_vars:
                    add(dv)
            de_by_col.pop(leftmost, None)   # never list the key column as a value
            de_order = [c for c in de_order if c != leftmost]
            # rows re-keyed onto the leftmost column, de-duplicated by row number
            rownums = sorted({split_addr(a)[1] for t in grp for a in t.data_rows
                              if _ADDR_OK(a)})
            rows_u = [f"{leftmost}{r}" for r in rownums]
            warns = [w for t in grp for w in t.warnings]
            warns.append(
                f"merged {len(grp)} schema fragments in the same row-block/column-band "
                f"onto key column '{leftmost}' (AI over-split one table"
                f"{' / treated value columns as keys' if len({_table_ind_col(t) for t in grp}) > 1 else ''})")
            out.append(TableSchema(
                title=next((t.title for t in grp if t.title), None),
                ind_var=ind, de_vars=[de_by_col[c] for c in de_order],
                data_rows=rows_u,
                confidence=min((t.confidence for t in grp if t.confidence is not None),
                               default=None),
                warnings=warns))
    return singletons + out


def _run_table(t: TableSchema, store: CellStore,
               others_claim: set[int] | None = None,
               blocks: list[list[int]] | None = None) -> TableResult:
    warnings = list(t.warnings)
    others_claim = others_claim or set()
    blocks = blocks if blocks is not None else _row_blocks(store)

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
    addr_col = (split_addr(t.data_rows[0])[0]
                if t.data_rows and _ADDR_OK(t.data_rows[0]) else None)
    ind_col = _leaf_col(t.ind_var.header_cells) or addr_col
    # A table the AI declared keyless (ind_var.header_cells == [], per the
    # bare-matrix rule) still has data_rows made of cell ADDRESSES — those
    # addresses land in whatever column comes first, which is often a VALUE
    # column, not a label column (e.g. CR's side block: data_rows=['O262',
    # 'O292'] where O holds amounts, not keys). Trust the address-derived
    # ind_col as a real key only when it actually holds TEXT on the data
    # rows; numeric there means it's a value column mistaken for the key, and
    # the table is genuinely keyless — every column in its band is a de_var,
    # rows are keyed by label-search/source-cell fallback below. (P-29)
    keyless = False
    if not t.ind_var.header_cells and ind_col and t.data_rows:
        data_row_nums = {split_addr(a)[1] for a in t.data_rows if _ADDR_OK(a)}
        if data_row_nums and not any(_is_text(store, f"{ind_col}{r}")
                                      for r in data_row_nums):
            keyless = True
    band = _col_band(store, addr_col if keyless else ind_col)
    if keyless:
        ind_col = None
    # Any column an EXPLICITLY-headered de_var will claim (plain, or via merge-span
    # expansion) is off-limits to headerless positional inference — computed up
    # front, over the WHOLE declared list, so a headerless de_var that happens to
    # be declared BEFORE a later merge-anchor de_var in the list can't win a race
    # for that anchor's own column. Without this, positional inference (which
    # only knows "the next numeric column in the band", nothing about what a
    # later entry in the list will need) can grab a merge's first sub-column for
    # itself, and the merge-span expansion — reached afterward — then collides on
    # that same column and gets deduped away instead (observed on SINOPAY's
    # GrabPay/Alipay+ table: two headerless de_vars, declared before the
    # "Alipay+ - Wallet (EDC)" anchor, claimed columns including the anchor's own
    # column R, so the real "Alipay+ #1" lost the collision to a stray "value_3").
    explicit_cols: set[str] = set()
    for dv in t.de_vars:
        span = _merge_span_cols(store, dv.header_cells)
        if span:
            hr = split_addr(dv.header_cells[-1])[1] if dv.header_cells else None
            explicit_cols.update(_extend_span_by_formula(store, span, hr))
            continue
        leaf = _leaf_col(dv.header_cells)
        if leaf is not None:
            explicit_cols.add(leaf)
    inferred = [c for c in _numeric_cols(store, t.data_rows, exclude=ind_col, band=band)
               if c not in explicit_cols]
    de_names: list[str] = []
    de_cols: list[str] = []
    infer_i = 0
    for i, dv in enumerate(t.de_vars):
        # A header cell that anchors a multi-column merge (e.g. one payment-method
        # name spanning Gross/Fee/Net with no sub-header row naming them) can't be
        # collapsed to a single de_var — each column in the span is a distinct value.
        # Expand positionally rather than ask the AI to guess which column is which
        # (it can't see values, and there's no text to disambiguate them). (P-14)
        span_cols = _merge_span_cols(store, dv.header_cells)
        if span_cols:
            header_row = split_addr(dv.header_cells[-1])[1] if dv.header_cells else None
            span_cols = _extend_span_by_formula(store, span_cols, header_row)
            # Name from the group's own ANCHOR (span_cols[0]), not from whatever
            # cell the AI declared — the AI can name any column of a merged group
            # (P-32: it named K1, the only column with real data, when the group's
            # other columns — including the anchor itself — are blank), and that
            # cell may hold no text (or not even exist as a populated Cell) even
            # though the group's real name lives at the anchor a column or two over.
            anchor_addr = f"{span_cols[0]}{header_row}" if header_row is not None else None
            base_name = (dv.label or (anchor_addr and _assemble_name(store, [anchor_addr]))
                        or _assemble_name(store, dv.header_cells) or f"value_{i+1}")
            for j, col in enumerate(span_cols, start=1):
                de_names.append(f"{base_name} #{j}")
                de_cols.append(col)
            continue
        base_name = dv.label or _assemble_name(store, dv.header_cells) or f"value_{i+1}"
        col = _leaf_col(dv.header_cells)
        if col is None:
            if infer_i < len(inferred):
                col = inferred[infer_i]
                infer_i += 1
            else:
                # No real numeric column left to infer from the declared data
                # rows (this starves fast on a downsampled/period-block table,
                # P-24, whose literal data_rows are just first+last row). A
                # positional guess ("next column after ind_var, in declaration
                # order") is actively wrong once a merge-span header (P-14)
                # has already claimed several columns — it walks past the real
                # group structure and collides with an already-claimed column
                # (observed on MBB: 9 of 12 declared de_vars guessed a column
                # already used by AMEX/DEBIT/CREDIT's span expansion, and the
                # one genuinely orphaned column, K, still had to be recovered
                # by de_var-completion below). Drop the placeholder instead of
                # inventing a column for it — de_var-completion recovers any
                # REAL orphaned column afterward using structural signal
                # (numeric presence in the band), not a blind guess. (P-30)
                warnings.append(
                    f"de_var '{base_name}' has no header and no inferable "
                    f"numeric column remained — dropped (a real orphaned "
                    f"column, if any, is recovered separately by "
                    f"de_var-completion)")
                continue
        de_names.append(base_name)
        de_cols.append(col)

    # de_var completion. The AI reliably picks the key column and header row but
    # sometimes under-counts VALUE columns (mapped 4 of a statement's 7
    # payment-method columns on one run — the other 3 would be silently orphaned).
    # Any column in the table's band that carries a text header on the SAME header
    # row as the mapped de_vars, and a numeric value somewhere in the data block,
    # is a value column of THIS table — add it, so coverage is complete and stable
    # across AI runs (same principle as row-completion; mirrors P-11's "map ALL
    # numeric_columns"). Anchoring to the mapped de_vars' own header row is what
    # keeps it from grabbing a neighbor block's columns — those sit past a blank
    # gutter (outside band) or have no header on this row.
    header_rows = {split_addr(a)[1] for a in (t.ind_var.header_cells or []) if _ADDR_OK(a)}
    for dv in t.de_vars:
        header_rows |= {split_addr(a)[1] for a in (dv.header_cells or []) if _ADDR_OK(a)}
    if header_rows and band:
        declared_rows = {split_addr(a)[1] for a in t.data_rows if _ADDR_OK(a)}
        blk_rows = _span_rows(declared_rows, blocks)
        # A merge's own blank, non-anchor sibling columns (e.g. WeChat's M/N —
        # never populated, so never part of `band`, which only tracks populated
        # cells) still belong to this table once the group's ANCHOR is already
        # known to be inside band. Extend the scan one merge-hop from whatever's
        # already in band — never further — so this can never reach into a
        # different table's own columns the way widening `_col_band` itself did
        # (that was tried and reverted: it let two AI-declared table fragments'
        # bands bleed into each other and scrambled their de_var names).
        scan_cols = set(band)
        for c in list(band):
            for hr in sorted(header_rows):
                span = store.merges.get(f"{c}{hr}")
                if not span or ":" not in span:
                    continue
                start, end = span.split(":")
                scol, srow = split_addr(start)
                ecol, erow = split_addr(end)
                if srow == erow == hr:
                    c1, c2 = column_index_from_string(scol), column_index_from_string(ecol)
                    scan_cols |= {get_column_letter(x) for x in range(c1, c2 + 1)}
        for ci in sorted(column_index_from_string(c) for c in scan_cols):
            c = get_column_letter(ci)
            if c == ind_col or c in de_cols:
                continue
            # A column with a REAL header — its own text, or membership in a
            # merged group whose anchor has text — is a column of this table
            # regardless of whether it happens to carry any data (a payment
            # channel that only started being used in 2025 must still show up as
            # null for every earlier date, never silently vanish because nothing
            # was posted through it yet). Checked BEFORE the has-own-text check so
            # a merge's own anchor cell (which does have direct text) still gets
            # the group's positional "#1" suffix instead of a bare, unsuffixed
            # name that would collide with its sibling columns' "#2"/"#3" naming.
            name, source = None, None
            for hr in sorted(header_rows):
                anchor = _merge_anchor_addr(store, f"{c}{hr}")
                if anchor and _is_text(store, anchor):
                    acol = split_addr(anchor)[0]
                    idx = column_index_from_string(c) - column_index_from_string(acol) + 1
                    name = f"{_assemble_name(store, [anchor])} #{idx}"
                    source = anchor
                    break
                if _is_text(store, f"{c}{hr}"):
                    name, source = _assemble_name(store, [f"{c}{hr}"]), f"{c}{hr}"
                    break
            # No header at all (own text or group membership) — fall back to the
            # original rule: a genuinely headerless column is only a value column
            # of this table if it actually carries data somewhere (P-11); with no
            # header AND no data there is nothing distinguishing it from an
            # unrelated blank column that merely sits inside the band.
            has_data = any(_num_present(store, f"{c}{r}") for r in blk_rows)
            if name is None and not has_data:
                continue
            de_names.append(name or f"col_{c}")
            de_cols.append(c)
            warnings.append(
                f"de_var-completion: added value column {c}"
                f"{f' (header {source})' if source else (' (no header)' if has_data else '')}"
                f" — in the table's band/row-span but not mapped by the schema")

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

    # The de_var construction above walks the AI's DECLARED order (anchor,
    # anchor, anchor, ...), interleaved with span-expansion and
    # de_var-completion appending discovered columns at the END regardless of
    # where they physically sit — so a row's `values` dict can come out
    # scrambled relative to the sheet (e.g. AMEX #1, DEBIT #1, CREDIT #1, AMEX
    # #3, ... with a completion-recovered column landing last even though it
    # sits in the MIDDLE of the sheet). A table's own header/sub-header
    # layout already encodes a left-to-right reading order — the row should
    # honor it instead of the AI's declaration order. Re-sort by column index
    # once, after dedup (so collisions are already resolved) and before
    # disambiguation (name-only, order-independent). (P-30)
    order = sorted(range(len(de_cols)), key=lambda i: column_index_from_string(de_cols[i]))
    de_names = [de_names[i] for i in order]
    de_cols = [de_cols[i] for i in order]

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
    # Mechanical row-completion. The AI declares the table's STRUCTURE (key
    # column, value columns, and — via the data_rows it did list — the data
    # block's extent); the executor then enumerates EVERY row in that block that
    # carries a value in one of the de_var columns, including rows the AI failed
    # to list. This is what makes extraction complete on messy, headerless, or
    # very long sheets where the model reliably identifies the columns but
    # under-lists the rows (it dropped unlabeled line items and whole sub-blocks
    # on chua-a's SUMMARY). It is deterministic and value-aware — squarely Part
    # 3's job (Rule 4/5) — and bounded so it can't over-reach:
    #   • only within the contiguous row-block(s) the declared rows already touch
    #     (never crosses a blank-row separator into the next table),
    #   • never a row another table claims (others_claim),
    #   • never a header/title row of THIS table (P-18 stays warn-only, by design
    #     — a value under a declared header is surfaced as a warning, not folded
    #     in on a guess),
    #   • only rows that actually have a de_var-column value (pure label/header
    #     rows carry none, so they're skipped automatically).
    header_rows = {split_addr(a)[1] for a in header_addrs if _ADDR_OK(a)}
    # `declared_set` (used ONLY to find the row-BLOCK span below) must stay
    # unfiltered: the AI's declared first/last row is what anchors which block(s)
    # `_span_rows` includes, and on MBB/SINOPAY that first row IS this table's own
    # header row (`data_rows: ["A1", "A705"]`). Row 1 sits in its own tiny
    # single-row block, separate from the real data block — dropping it from
    # `declared_set` before the span lookup shrinks `lo` to the LAST row alone,
    # losing the entire main block (a real regression hit while building this
    # fix: MBB's 671-row block vanished, leaving only 68 rows). So: compute the
    # span with row 1 still in the set, then drop the header-row ADDRESS only
    # from `declared` — the list that actually becomes output rows below.
    raw_declared = list(dict.fromkeys(a for a in t.data_rows if _ADDR_OK(a)))
    if len(raw_declared) < sum(1 for a in t.data_rows if _ADDR_OK(a)):
        warnings.append(
            "duplicate data_row address(es) were deduplicated before execution"
        )
    declared_set = {split_addr(a)[1] for a in raw_declared}
    touched = _span_rows(declared_set, blocks)
    # A row that IS this table's own header row cannot simultaneously be a row
    # of data in those same columns — the AI including it in `data_rows` (P-18
    # adjacent) previously produced a spurious record keyed by the header's own
    # text (e.g. `"DATE": {"AMEX (AX) #1": "AMEX (AX)", ...}`, the group labels
    # leaking in as if they were a row of values). Drop it from the OUTPUT list
    # only, after it's already done its job anchoring the span above.
    dropped_header_rows = [a for a in raw_declared if split_addr(a)[1] in header_rows]
    if dropped_header_rows:
        warnings.append(
            f"declared data_row(s) {', '.join(dropped_header_rows)} are this "
            f"table's own header row, not data — dropped (the AI likely "
            f"included the header row as a data_rows boundary by mistake)")
    declared = [a for a in raw_declared if a not in dropped_header_rows]
    recovered: list[str] = []
    for r in sorted(touched - declared_set):
        if r in others_claim or r in header_rows:
            continue
        # a row belongs to the table if it has a value in one of its columns OR a
        # key in the key column (a period-keyed statement has a row for every date,
        # even a zero-activity day with no amounts — it should appear as an empty
        # row keyed by the date, not get flagged as an uncaptured stray).
        if not (any(_present(store, f"{c}{r}") for c in de_cols)
                or (ind_col and _present(store, f"{ind_col}{r}"))):
            continue
        if ind_col:
            recovered.append(f"{ind_col}{r}")
        else:
            # keyless table — there's no key column to anchor on, so use any
            # de_var column with a value on this row as the row's address
            # (the value is discarded as a "key" downstream since `keyless`
            # forces key_value=None; this is provenance only).
            anchor_col = next((c for c in de_cols if _present(store, f"{c}{r}")),
                               None)
            if anchor_col:
                recovered.append(f"{anchor_col}{r}")
    if recovered:
        warnings.append(
            f"row-completion: recovered {len(recovered)} data row(s) not listed "
            f"by the schema but carrying values in the table's own columns "
            f"({', '.join(recovered[:8])}{'…' if len(recovered) > 8 else ''})"
        )
    eff_rows = [(a, True) for a in declared] + [(a, False) for a in recovered]
    eff_rows.sort(key=lambda ab: _addr_sort(ab[0]))

    fill_rates = _fill_rates(store, de_cols, [a for a, _ in eff_rows])

    # 3. rows
    rows: list[Record] = []
    for key_addr, is_declared in eff_rows:
        key_col, key_row = split_addr(key_addr)
        key_cell = store.get(key_addr)
        if key_cell is None and is_declared:
            # The AI declared a data row that doesn't exist (a hallucinated /
            # mis-columned address). Losing the entire sheet over one bad address
            # is too brittle — skip it loudly and keep the rest. Not silent, and
            # not a wrong value: the trust boundary is preserved. Any real value
            # the AI mis-pointed at is still caught by the coverage net below.
            warnings.append(
                f"declared data_row {key_addr} not in sheet — skipped "
                f"(likely a hallucinated or mis-columned address)")
            continue
        # A recovered row (or a declared total row) may have a blank/whitespace key
        # cell with the real label in another column (e.g. A14=" " but B14="TOTAL
        # RENTAL PROPERTY EXPENSES"), or no label at all (an unlabeled line item in
        # a hand-built block). Look for a label elsewhere in the row; if none, keep
        # the row anyway keyed by None — a real value must never be dropped for lack
        # of a label (Part 4 falls back to the source cell address). key_src is the
        # address recorded as the row's provenance.
        # A keyless table's key_addr is itself a value cell (see `keyless`
        # above) — its own value is a data point, not a label, so it must
        # never be read as the key. Go straight to the label-search fallback.
        key_value = None if keyless else (
            key_cell.value if key_cell is not None else None)
        key_src = key_addr
        if key_value is None or (isinstance(key_value, str) and not key_value.strip()):
            for other_addr, other_cell in sorted(store.cells.items(),
                                                 key=lambda kv: _addr_sort(kv[0])):
                ocol, orow = split_addr(other_addr)
                if orow == key_row and other_addr != key_addr and other_cell.type == "text" \
                        and other_cell.value and str(other_cell.value).strip():
                    key_value = other_cell.value
                    if is_declared:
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
        if key_value is None and values:
            # unlabeled recovered row — point provenance at the first real value
            # cell so Part 4's "(source_cell)" fallback references a populated
            # cell rather than the empty key column.
            key_src = next(iter(values.values())).source_cell
        rows.append(Record(
            key=key_value,
            values=values,
            source={"sheet": store.sheet, "ind_var_cell": key_src},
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
        de_var_order=de_names,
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


def _numeric_cols(store: CellStore, data_rows: list[str], exclude: str | None,
                  band: set[str] | None = None) -> list[str]:
    """Columns (left-to-right) that hold a number on any of the data rows — used to
    locate headerless value columns, skipping blank gutters.

    `band`, when given, restricts inference to the contiguous run of populated
    columns around the ind_var (see `_col_band`). Without it, a headerless de_var
    on a table that shares row NUMBERS with an unrelated table elsewhere on the
    sheet would pull in that other table's value columns purely by row overlap —
    e.g. a Feb block in columns A–C reaching across a blank gutter to grab a
    side-by-side block's column J. Bounding by the blank-column gap is
    topological, not a count tuned to one file. (P-16)"""
    rows = {split_addr(a)[1] for a in data_rows if _ADDR_OK(a)}
    cols: set[str] = set()
    for a, cell in store.cells.items():
        c, r = split_addr(a)
        if r in rows and c != exclude and (band is None or c in band) and (
                cell.type in ("number", "date") or cell.is_text_number):
            cols.add(c)
    return sorted(cols, key=column_index_from_string)


def _blank_columns(store: CellStore) -> set[str]:
    """Column letters with NO populated cell anywhere, within the sheet's
    populated column span — the gutters that separate side-by-side tables."""
    idxs = {column_index_from_string(split_addr(a)[0]) for a in store.cells}
    if not idxs:
        return set()
    return {get_column_letter(i) for i in range(min(idxs), max(idxs) + 1)
            if i not in idxs}


def _col_band(store: CellStore, ind_col: str | None) -> set[str] | None:
    """The run of populated columns around `ind_col`, bridging a SINGLE blank
    gutter column but stopping at a run of ≥2 consecutive blanks.

    The distinction is structural, not a count tuned to a file: a one-column
    blank gap is the near-universal cosmetic-gutter idiom (labels in B, blank C,
    values in D — the headerless-inference path is documented to skip exactly
    this), while two or more empty columns in a row is a deliberate region break
    separating independent blocks. Bridging everything reintroduces P-16 (a Feb
    block in A–C reaching across a wide gutter to a side-by-side block's column
    J); bridging nothing breaks the cosmetic-gutter idiom. Residual fragility
    (documented, not yet observed on a real file): two independent tables
    separated by exactly ONE blank column would still merge — the row-level
    `others_claim` and header-row exclusion in `_run_table` are the second line
    of defense there."""
    if not ind_col:
        return None
    idxs = {column_index_from_string(split_addr(a)[0]) for a in store.cells}
    if not idxs:
        return None
    ci = column_index_from_string(ind_col)
    lo = hi = ci
    while (lo - 1 in idxs) or (lo - 2 in idxs):   # bridge a single-column gutter
        lo -= 1 if lo - 1 in idxs else 2
    while (hi + 1 in idxs) or (hi + 2 in idxs):
        hi += 1 if hi + 1 in idxs else 2
    return {get_column_letter(c) for c in range(lo, hi + 1) if c in idxs}


def _row_blocks(store: CellStore) -> list[list[int]]:
    """Contiguous runs of populated row numbers (a fully-blank row splits two
    blocks). Used to bound mechanical row-completion to the data block a table
    actually sits in, so it never crosses a blank-row separator into the next.

    A gap made ENTIRELY of hidden rows (Part 1's `hidden_rows`, see models.py — by
    the time this runs, `execute()` has already removed those rows' cells from the
    store) bridges the two sides into ONE block instead of splitting: a hidden gap
    isn't a real separator between two different tables, it's cosmetic (the sheet's
    author collapsed it out of view), so treating it as a split would wrongly cut a
    table's real continuation off from its own declared header/data_rows once the
    hidden section in between is gone. A genuine blank-row gap — one no hidden row
    explains — still splits, exactly as before."""
    rows = sorted({split_addr(a)[1] for a in store.cells})
    hidden = set(store.hidden_rows)
    blocks: list[list[int]] = []
    for r in rows:
        if blocks:
            gap = range(blocks[-1][-1] + 1, r)
            if r - blocks[-1][-1] == 1 or (len(gap) > 0 and all(g in hidden for g in gap)):
                blocks[-1].append(r)
                continue
        blocks.append([r])
    return blocks


def _present(store: CellStore, addr: str) -> bool:
    cell = store.get(addr)
    return cell is not None and cell.value is not None


def _num_present(store: CellStore, addr: str) -> bool:
    cell = store.get(addr)
    return (cell is not None and cell.value is not None
            and (cell.type in ("number", "date") or cell.is_text_number))


def _is_text(store: CellStore, addr: str) -> bool:
    cell = store.get(addr)
    return (cell is not None and cell.type == "text"
            and bool(cell.value) and bool(str(cell.value).strip()))


def _addr_sort(addr: str) -> tuple[int, int]:
    col, row = split_addr(addr)
    return (row, column_index_from_string(col))


def _leaf_col(header_cells: list[str]) -> str | None:
    if not header_cells:
        return None
    return split_addr(header_cells[-1])[0]


def _merge_anchor_addr(store: CellStore, addr: str) -> str | None:
    """The address of the merge's own top-left anchor if `addr` sits inside a
    horizontal, multi-column merge; else None. Looks up `store.merges` (every
    member address, ADR 1.4/P-32), so this works for ANY column of the group —
    including one, like `addr` itself, that holds no text of its own."""
    span = store.merges.get(addr)
    if not span or ":" not in span:
        return None
    start, end = span.split(":")
    scol, srow = split_addr(start)
    ecol, erow = split_addr(end)
    if srow != erow or scol == ecol:
        return None
    return start


def _merge_span_cols(store: CellStore, header_cells: list[str]) -> list[str] | None:
    """If the leaf header cell falls anywhere inside a merge spanning multiple
    COLUMNS in the same row (e.g. "C1:E1"), return every column letter in that
    span. None for no merge, a single-column merge, or a multi-row merge — this
    only expands the horizontal group-header pattern. (P-14)

    Looks up `store.merges` (every address in the range, per ADR 1.4/P-32) rather
    than a populated Cell's own `merged_span` — a de_var can name ANY column of a
    merged group, not just its top-left anchor (e.g. the AI names "DEBIT CARD"'s
    only column with real data, K1, when the group's other columns are blank and
    K1 itself has no value/text of its own). Using the address-level map means
    this resolves correctly regardless of which column the AI happened to name."""
    if not header_cells:
        return None
    span = store.merges.get(header_cells[-1])
    if not span or ":" not in span:
        return None
    start, end = span.split(":")
    scol, srow = split_addr(start)
    ecol, erow = split_addr(end)
    if srow != erow:
        return None
    c1, c2 = column_index_from_string(scol), column_index_from_string(ecol)
    if c1 == c2:
        return None
    return [get_column_letter(c) for c in range(c1, c2 + 1)]


_GROUP_DIFF_RE = re.compile(r"^\s*=\s*\+?\s*([A-Za-z]+)(\d+)\s*-\s*([A-Za-z]+)(\d+)\s*$")


def _extend_span_by_formula(store: CellStore, span_cols: list[str],
                            header_row: int | None) -> list[str]:
    """A merge-span header (P-14) only covers the columns the sheet's author visually
    merged (e.g. "DEBIT CARD (DR)" merged across one Gross/Fee pair, F1:J1) but a
    same-row 'Net = Gross - Fee' column can sit just past the merge with no header of
    its own (MBB column K: `=+I12-J12`, the same shape as H `=+F12-G12` already inside
    the span — a second Gross/Fee/Net triplet the merge cell itself doesn't cover).
    The AI never sees formulas (trust boundary, ADR 1.1/1.2) so it cannot know K
    belongs to the group — but Part 3 already has the cell store, so it extends the
    span whenever the next unclaimed column's formula subtracts two columns already
    inside the span, on the SAME row as the cell itself. Stops the moment a candidate
    column either has no such formula or carries its own header text (a real,
    separately-labeled group must never be absorbed).

    Scans the candidate column's OWN populated rows from the store directly, not the
    AI-declared `data_rows` — those are only a first/last sample (or, as observed on
    MBB, can be off entirely: the AI declared A1/A705 as the table's extent, where A1
    is the header row and A705 is past the sheet's real data). A column's formula
    shape is a fact about the column itself, independent of which rows the AI thought
    the table spanned."""
    cols = list(span_cols)
    while True:
        next_col = get_column_letter(column_index_from_string(cols[-1]) + 1)
        if header_row is not None and _is_text(store, f"{next_col}{header_row}"):
            break  # a labeled column is its own group — never absorb it
        rows = sorted(split_addr(a)[1] for a in store.cells if split_addr(a)[0] == next_col)
        if not any(_derives_from_cols(store, next_col, r, cols) for r in rows):
            break
        cols.append(next_col)
    return cols


def _derives_from_cols(store: CellStore, col: str, row: int, claimed: list[str]) -> bool:
    cell = store.get(f"{col}{row}")
    if cell is None or not cell.formula:
        return False
    m = _GROUP_DIFF_RE.match(cell.formula)
    if not m:
        return False
    c1, r1, c2, r2 = m.groups()
    return (int(r1) == row and int(r2) == row
            and c1.upper() in claimed and c2.upper() in claimed)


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
