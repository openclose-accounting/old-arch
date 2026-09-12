"""recon_compiler.py — a symbolic recon becomes executable coordinates.

THE GAP THIS CLOSES. `notes/add-orch/reAct.md` § 2.2 states the problem exactly:
"a plan naming `clearing.card.visa` in two files still has to compile down to
`Selector(["AL","Z"], rows 9-36)` before anything can execute it. No model
invents coordinates." Until now nothing did that compilation, so the only
executable descriptions of a recon were hand-authored — first `TIE_CATALOG`,
then the per-case spec pack. A case nobody had hand-mapped could not be
reconciled at all.

WHY THIS IS CODE AND NOT A MODEL CALL. Two independent reasons, and either
alone would be sufficient:

  - `R-42`: agent-recon cannot read a raw cell, by construction. It plans over
    MEASURES — a symbolic vocabulary — and never sees a coordinate. The
    quarantine is on the model, not on the compiler: this module runs
    server-side with no model in the loop, so it may open the workbook.
  - Coordinates are derivable, so deriving them is strictly better than asking.
    p2a2 already records `source_cell` on every transaction it extracts. A
    measure's cells ARE its coordinates; grouping them is arithmetic, and a
    model asked to guess the same thing would sometimes be wrong with no way
    for anything downstream to notice.

WHAT IT PRODUCES. The `spec` shapes that `recon_data.spec` already carries and
`contracts/recon_spec.py` already reads — nothing new downstream. A compiled
side is the same object the fixture pack hand-writes:

    {"file": "SS", "sheet": "Sheet1", "columns": ["AL"],
     "rows": {"start": 9, "end": 38}, "date_column": "B"}

`file` is the ROLE mnemonic this case's documents matched, not a `file_id` — that is what
the pack carries and what `store/project.py`'s `_sides` family expects when it
derives `side_a`/`side_b` for the row.

FAILURE IS A REASON, NEVER A GUESS. Every path that cannot resolve raises
`CompileError` with a sentence naming what was missing. The caller hands that
back to the model as a tool result so it can revise (the redirect-don't-abort
posture of `R-40`/`R-44`). A half-built spec — coordinates without a verified
date column, say — would execute and produce a number, which is the one outcome
an audit product must never ship.
"""

from __future__ import annotations

import datetime as _dt
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _p in (ROOT / "backend", ROOT / "backend" / "services" / "p3-reconciliation",
           ROOT / "backend" / "harness" / "agents"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from cellstore import CellStore  # noqa: E402

from pipeline.db_runner import fetch_workbook, list_workbooks  # noqa: E402
from pipeline.measures import ROLLUP_FLAGS  # noqa: E402

# A1-style address. Anchored, because a `source_cell` that is not a plain
# address (a merged range, a sentinel) must fall out of the grouping rather
# than contribute a plausible-looking row number to somebody's row range.
_CELL = re.compile(r"^([A-Za-z]{1,3})([0-9]{1,7})$")

# How far right to look for a date column. Bounded so a sheet with a runaway
# used-range cannot turn one compile into thousands of cell reads; 64 columns
# is past the rightmost data column of every workbook in this corpus.
_MAX_DATE_SCAN = 64

# The date column has to agree with the transactions on enough rows that
# agreement is not coincidence. Three is the floor; the check below also
# requires agreement on EVERY row it can compare, so this is about sample
# size, not about tolerating disagreement.
_MIN_DATE_MATCHES = 3


class CompileError(ValueError):
    """A recon that cannot be made executable, with the reason in the message.

    Raised rather than returned so no caller can accidentally write a spec it
    did not get. `propose_recon` catches it and hands the text to the model.
    """


# ------------------------------------------------------------------ inputs --

def _cell(addr) -> tuple[str, int] | None:
    """`"AL12"` -> `("AL", 12)`; anything else -> None."""
    if not addr:
        return None
    m = _CELL.match(str(addr).strip())
    if not m:
        return None
    return m.group(1).upper(), int(m.group(2))


def role_filenames(store, case_id: str) -> dict[str, str]:
    """`{role: source_file_name}` for this case's uploads.

    Roles come from `recon_runtime.match_file_roles` — the same keyword matcher
    `run_p3_for_case` and `_cellstore` use, so a case's four documents resolve
    the same way everywhere. The value is the FILENAME rather than the file_id
    because that is what `case_all_transactions.source_file_name` carries, and
    joining the two is the whole point of this map.
    """
    from recon_runtime import match_file_roles  # noqa: PLC0415 — heavy import chain

    names = {
        file_id: fetch_workbook(store, case_id=case_id, file_id=file_id)[0]
        for file_id in list_workbooks(store, case_id=case_id)
    }
    return {role: names[file_id] for role, file_id in match_file_roles(names).items()}


def open_cellstore(store, case_id: str, roles: dict[str, str]) -> CellStore:
    """A CellStore keyed by ROLE, holding only the roles that matched.

    Deliberately not `recon_runtime._cellstore`: that one insists on all four
    roles and pre-indexes four ranges hard-coded to the demo case, both of
    which are exactly the assumptions this module exists to stop making. A case
    with three of the four documents can still have those three compiled.
    """
    blobs: dict[str, bytes] = {}
    by_name = {
        fetch_workbook(store, case_id=case_id, file_id=fid)[0]: fid
        for fid in list_workbooks(store, case_id=case_id)
    }
    for role, filename in roles.items():
        file_id = by_name.get(filename)
        if file_id is not None:
            blobs[role] = fetch_workbook(store, case_id=case_id, file_id=file_id)[1]
    return CellStore(blobs)


def case_transactions(store, case_id: str) -> list[dict]:
    from store.port import NotFound  # noqa: PLC0415

    try:
        return store.read("case_all_transactions", case_id=case_id).get("records") or []
    except NotFound:
        return []


# ------------------------------------------------------------ the geometry --

def measure_cells(transactions: list[dict], *, filename: str, measure: str,
                  sheet: str | None = None) -> dict:
    """Where one measure physically sits in one file.

    Returns `{sheet, columns, rows: {start, end}, row_dates, n}`. `row_dates`
    maps each row to the `dims.period` the transaction on it carries — not part
    of the spec, but what `resolve_date_column` checks a candidate column
    against.

    Rows with a null `source_cell` are SKIPPED, not counted as a gap: 42% of a
    real case has one (a subtotal or derived row maps to no single cell). What
    is left is the cells the measure was actually read from.

    ROLL-UPS ARE EXCLUDED, and this is load-bearing rather than tidy. On
    `case-003`, `SS!T37` is a `subtotal` and `T38` a `grand_total`, both
    labelled `clearing.cash` like the 28 day rows above them. Taking min..max
    over everything produced rows 9-38, so the side would have summed the month
    AND the month's own total — roughly double, silently, in an audit product.
    Excluding them gives rows 9-36, which is what the hand-authored pack says.
    `build_measure_inventory` applies the same `ROLLUP_FLAGS` filter for the
    same reason; the two now agree.
    """
    hits = [r for r in transactions
            if r.get("measure") == measure and r.get("source_file_name") == filename
            and r.get("flag_type") not in ROLLUP_FLAGS]
    if not hits:
        raise CompileError(
            f"no transactions carry measure {measure!r} in {filename!r} — either the "
            f"measure is not reported by that file or measures have not been assigned")

    by_sheet: dict[str, list[dict]] = {}
    for r in hits:
        parsed = _cell(r.get("source_cell"))
        if parsed is None:
            continue
        by_sheet.setdefault(r.get("source_tab") or "", []).append(
            {"col": parsed[0], "row": parsed[1], "period": (r.get("dims") or {}).get("period")})

    if not by_sheet:
        raise CompileError(
            f"measure {measure!r} in {filename!r} has {len(hits)} transaction(s) but none "
            f"carries a parseable `source_cell`, so it has no coordinates to compile")

    if sheet is not None:
        if sheet not in by_sheet:
            raise CompileError(
                f"measure {measure!r} in {filename!r} is not on sheet {sheet!r}; it is on "
                f"{sorted(by_sheet)}")
        chosen = sheet
    elif len(by_sheet) > 1:
        # Ambiguity is reported, never resolved by picking the bigger pile. The
        # model knows which sheet it means and can say so; code guessing here
        # would point a tie at the wrong tab and nothing downstream would catch it.
        raise CompileError(
            f"measure {measure!r} appears on {len(by_sheet)} sheets of {filename!r} "
            f"({sorted(by_sheet)}) — name the sheet explicitly")
    else:
        chosen = next(iter(by_sheet))

    cells = by_sheet[chosen]
    # The range is the DATED block. A trailing row carrying the measure but no
    # period is a total the extractor did not flag as one — including it would
    # extend the range past the last real day, and the value it holds is the
    # sum of the rows above it. Interior rows are untouched: this clamps the
    # ends, it does not filter the middle.
    dated = [c["row"] for c in cells if c["period"]]
    rows = sorted(set(dated) or {c["row"] for c in cells})
    return {
        "sheet": chosen,
        "columns": sorted({c["col"] for c in cells}),
        "rows": {"start": rows[0], "end": rows[-1]},
        "row_dates": {c["row"]: c["period"] for c in cells if c["period"]},
        "n": len(cells),
    }


# ----------------------------------------------------------- the date column --

# Textual date layouts seen in these workbooks, and the ones adjacent to them.
# Trying several is NOT a locale guess: a candidate layout has to agree with the
# transactions on every row it can be compared against (see `resolve_date_column`),
# so the data decides which one is right and a wrong one is rejected rather than
# silently preferred. Guessing day-first because the client is Malaysian would be
# the unverifiable version of this.
_DATE_FORMATS = (
    "%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y", "%m-%d-%Y",
    "%Y/%m/%d", "%d/%m/%y", "%m/%d/%y", "%d.%m.%Y", "%m.%d.%Y",
)


def _iso_date(value) -> _dt.date | None:
    """`dims.period` -> a date. Always ISO, so no format search is needed."""
    if isinstance(value, _dt.datetime):
        return value.date()
    if isinstance(value, _dt.date):
        return value
    if isinstance(value, str):
        try:
            return _dt.date.fromisoformat(value.strip()[:10])
        except ValueError:
            return None
    return None


def _as_date(value, fmt: str | None) -> _dt.date | None:
    """One cell value -> a date under ONE layout.

    `fmt=None` is the native case: openpyxl hands back a real `datetime` when
    the cell is date-typed (SS and CIH here). A workbook that stores its dates
    as TEXT (SPA does, as `2/2/2026`) yields a string, and those are parsed by
    the caller's format search instead.
    """
    if isinstance(value, _dt.datetime):
        return value.date()
    if isinstance(value, _dt.date):
        return value
    if fmt is None or not isinstance(value, str):
        return None
    try:
        return _dt.datetime.strptime(value.strip(), fmt).date()
    except ValueError:
        return None


def _column_letters(limit: int = _MAX_DATE_SCAN):
    from openpyxl.utils import get_column_letter  # noqa: PLC0415

    return [get_column_letter(i) for i in range(1, limit + 1)]


def resolve_date_column(cellstore: CellStore, role: str, sheet: str, *,
                        rows: dict, row_dates: dict) -> str:
    """Which column of this sheet holds the dates — established, not guessed.

    `source_cell` cannot answer this: a date is a DIMENSION, not a measure, so
    no transaction is extracted from the date cell and it never appears in
    `source_cell`. What the transactions DO give is the answer key —
    `row -> dims.period` — so the column can be found by checking candidates
    against it rather than by pattern-matching a header.

    A candidate wins only by agreeing on **every** row that can be compared,
    over at least `_MIN_DATE_MATCHES` rows. Partial agreement is rejected: a
    column that is right about half the month is not a date column, it is a
    coincidence, and a day-grain tie aligned on it would silently compare the
    wrong days.
    """
    if len(row_dates) < _MIN_DATE_MATCHES:
        raise CompileError(
            f"only {len(row_dates)} row(s) of {role}!{sheet} carry a period, which is too "
            f"few to identify the date column (need {_MIN_DATE_MATCHES})")

    start, end = rows["start"], rows["end"]
    expected = {row: _iso_date(period) for row, period in row_dates.items()}
    expected = {row: d for row, d in expected.items() if d is not None and start <= row <= end}
    if len(expected) < _MIN_DATE_MATCHES:
        raise CompileError(
            f"{role}!{sheet} rows {start}-{end}: too few parseable periods to identify the "
            f"date column")

    for column in _column_letters():
        try:
            cells = cellstore.read_column(role, sheet, column, start, end)
        except Exception:
            # A column past the sheet's extent, or a sheet openpyxl will not
            # hand over — not a compile failure, just not this column.
            continue
        rows_values = []
        for cell in cells:
            parsed = _cell(cell.get("addr"))
            if parsed is not None:
                rows_values.append((parsed[1], cell.get("value")))
        # The layout is searched PER COLUMN, and a layout only wins by agreeing
        # everywhere it can be checked. Over a month of dates a wrong layout
        # disagrees as soon as a day exceeds 12, so this resolves the
        # day-first/month-first ambiguity from the data instead of assuming it.
        for fmt in (None, *_DATE_FORMATS):
            seen = {}
            for row, value in rows_values:
                as_date = _as_date(value, fmt)
                if as_date is not None:
                    seen[row] = as_date
            comparable = {row: d for row, d in expected.items() if row in seen}
            if len(comparable) >= _MIN_DATE_MATCHES and all(
                    seen[row] == d for row, d in comparable.items()):
                return column

    raise CompileError(
        f"no column of {role}!{sheet} rows {start}-{end} matches the dates the "
        f"transactions record, so the side has no verifiable date column")


# ------------------------------------------------------------------ a side --

def _side_geometry(store, case_id: str, *, role: str, measures, sheet, transactions,
                   roles) -> dict:
    """The merged geometry of one side, which may span several measures.

    A composite side is several measures summed — "card-credit" is visa PLUS
    mastercard — so the side's columns are the union of theirs. They must all
    sit on the same sheet: two measures on different tabs are not one side of
    one comparison, and silently taking the first would build a tie that reads
    half its own definition.
    """
    filename = roles.get(role)
    if filename is None:
        raise CompileError(
            f"this case has no document matching role {role!r} — matched roles are "
            f"{sorted(roles) or 'none'}")
    if not measures:
        raise CompileError(f"side {role!r} names no measure, so there is nothing to locate")

    parts = [measure_cells(transactions, filename=filename, measure=m, sheet=sheet)
             for m in measures]
    sheets = {p["sheet"] for p in parts}
    if len(sheets) > 1:
        raise CompileError(
            f"side {role!r} spans sheets {sorted(sheets)} — one side of a comparison has to "
            f"sit on one sheet; split it into separate recons or name the sheet")

    row_dates: dict[int, str] = {}
    for part in parts:
        row_dates.update(part["row_dates"])
    return {
        "sheet": next(iter(sheets)),
        "columns": sorted({c for p in parts for c in p["columns"]}),
        "rows": {"start": min(p["rows"]["start"] for p in parts),
                 "end": max(p["rows"]["end"] for p in parts)},
        "row_dates": row_dates,
    }


def compile_side(store, case_id: str, *, role: str, measures=None, measure: str | None = None,
                 sheet: str | None = None, transactions=None, roles=None,
                 cellstore=None, need_date_column: bool = True, flat: bool = False) -> dict:
    """One side of a recon, as the spec carries it.

    `{file, sheet, columns, rows: {start, end}, date_column}`, plus `combine`
    when the side sums more than one column — which is what makes a composite
    side composite (`ai_composite_paired`'s `lhs` in the fixture pack is
    exactly `columns: [AL, Z]` with `combine: [AL, Z]`).

    `flat=True` returns `per_tender`'s shape instead — `row_start`/`row_end`
    inline and no `columns`, because there the per-column pairing lives in the
    tender map rather than on the side.

    `role` is the mnemonic the spec carries, not a file_id. Which mnemonics exist
    is per case, from `role_filenames`; nothing here assumes a fixed set.
    """
    transactions = case_transactions(store, case_id) if transactions is None else transactions
    roles = role_filenames(store, case_id) if roles is None else roles
    measures = list(measures) if measures else ([measure] if measure else [])

    geometry = _side_geometry(store, case_id, role=role, measures=measures, sheet=sheet,
                              transactions=transactions, roles=roles)

    date_column = None
    if need_date_column:
        cs = open_cellstore(store, case_id, roles) if cellstore is None else cellstore
        date_column = resolve_date_column(
            cs, role, geometry["sheet"], rows=geometry["rows"],
            row_dates=geometry["row_dates"])

    if flat:
        return {"file": role, "sheet": geometry["sheet"],
                "row_start": geometry["rows"]["start"], "row_end": geometry["rows"]["end"],
                "date_column": date_column}

    side = {"file": role, "sheet": geometry["sheet"], "columns": geometry["columns"],
            "rows": geometry["rows"], "date_column": date_column}
    if len(geometry["columns"]) > 1:
        # Several columns on one side means they are summed before comparison.
        # Saying so explicitly is what `_side_from_spec` reads to build the
        # `Transform`; without it the executor would compare against only one.
        side["combine"] = list(geometry["columns"])
    return side


# --------------------------------------------------------------- the recon --

_TIE_KINDS = ("ai_simple", "ai_composite_paired")
_UNCOMPILABLE = {
    "lag": ("a lag rule is a HYPOTHESIS about settlement timing — which day offsets to "
            "test — and offsets are not recoverable from where the cells sit. Nothing "
            "derives them yet."),
    "internal_consistency": ("this needs to know which range a total claims to summarise, "
                             "which lives in the sheet's formulas — and "
                             "`p2a2_5_formula_edges` is empty for these workbooks, so "
                             "there is no graph to read it from."),
}


def compile_recon(store, case_id: str, *, kind: str, about: str = "",
                  lhs: dict | None = None, rhs: dict | None = None,
                  relationship_type: str = "", grain: str = "day",
                  tolerance_policy: str = "exact", align_on=("period",),
                  composite_day_match_min=None, tenders=None, members=None,
                  min_families: int | None = None, transactions=None, roles=None,
                  cellstore=None) -> dict:
    """A symbolic recon -> the executable `spec` a `recon_data` row carries.

    `lhs`/`rhs` are symbolic: `{"role": "SS", "measures": [...], "sheet": ...}`.
    No caller passes a column or a row — that is the point of the module.

    Kinds are not allowlisted here; `_UNCOMPILABLE` names the two that cannot
    be derived YET and says why, so the model gets a reason it can act on
    rather than an unexplained refusal. As the compiler grows, entries leave
    that table and nothing else changes.
    """
    if kind in _UNCOMPILABLE:
        raise CompileError(f"{kind!r} cannot be compiled from the case's data: "
                           f"{_UNCOMPILABLE[kind]}")

    transactions = case_transactions(store, case_id) if transactions is None else transactions
    roles = role_filenames(store, case_id) if roles is None else roles

    if kind == "cross_recon":
        # Compares OTHER RECONS' residuals, never cells — so there is nothing
        # to locate and no workbook to open.
        if not members:
            raise CompileError("a cross_recon needs `members`: the recons whose residuals "
                               "it nets against each other")
        return {"kind": kind, "family": about, "sheets": [],
                "members": list(members),
                "min_families": min_families or len(set(members))}

    if cellstore is None:
        cellstore = open_cellstore(store, case_id, roles)
    common = {"transactions": transactions, "roles": roles, "cellstore": cellstore}

    if kind == "per_tender":
        if not tenders:
            raise CompileError(
                "a per_tender recon needs `tenders`: the measures to compare column by "
                "column, one pairing per tender")
        lhs_side = compile_side(store, case_id, role=lhs["role"], measures=tenders,
                                sheet=lhs.get("sheet"), flat=True, **common)
        rhs_side = compile_side(store, case_id, role=rhs["role"], measures=tenders,
                                sheet=rhs.get("sheet"), flat=True, **common)
        pairing = {}
        for measure in tenders:
            left = compile_side(store, case_id, role=lhs["role"], measures=[measure],
                                sheet=lhs.get("sheet"), need_date_column=False, **common)
            right = compile_side(store, case_id, role=rhs["role"], measures=[measure],
                                 sheet=rhs.get("sheet"), need_date_column=False, **common)
            if len(left["columns"]) != 1 or len(right["columns"]) != 1:
                raise CompileError(
                    f"tender {measure!r} is not one column per side "
                    f"({left['columns']} vs {right['columns']}) — a per-tender pairing "
                    f"compares one column with one column, never a sum")
            # Keyed by the measure's leaf, which is the tender's name: the
            # eight pairings ARE eight tenders and the map reads as such.
            pairing[measure.rsplit(".", 1)[-1].upper()] = [left["columns"][0],
                                                           right["columns"][0]]
        return {"kind": kind, "family": about,
                "sheets": [f"{lhs_side['file']}!{lhs_side['sheet']}",
                           f"{rhs_side['file']}!{rhs_side['sheet']}"],
                "per_tender": {"lhs": lhs_side, "rhs": rhs_side, "tenders": pairing}}

    if kind not in _TIE_KINDS:
        raise CompileError(f"unknown recon kind {kind!r}")

    if not lhs or not rhs:
        raise CompileError(f"a {kind} recon needs both `lhs` and `rhs`")
    lhs_side = compile_side(store, case_id, role=lhs["role"],
                            measures=lhs.get("measures") or [lhs.get("measure")],
                            sheet=lhs.get("sheet"), **common)
    rhs_side = compile_side(store, case_id, role=rhs["role"],
                            measures=rhs.get("measures") or [rhs.get("measure")],
                            sheet=rhs.get("sheet"), **common)
    return {
        "kind": kind, "family": about,
        "sheets": [f"{lhs_side['file']}!{lhs_side['sheet']}",
                   f"{rhs_side['file']}!{rhs_side['sheet']}"],
        "tie": {
            "relationship_type": relationship_type or about,
            "tolerance_policy": tolerance_policy,
            "align_on": list(align_on),
            "grain": grain,
            "composite_day_match_min": composite_day_match_min,
            "lhs": lhs_side, "rhs": rhs_side,
        },
    }
