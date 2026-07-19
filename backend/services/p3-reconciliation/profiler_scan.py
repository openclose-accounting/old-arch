"""profiler_scan.py — the deterministic profile builder (design.md §4 step 3):
header rows, date axes, `stored_as` vs `presents_as`, parse rules with
day>12 disambiguation, `parse_confidence`, junk/total rows, anomaly notes.
LLM-free — the agent-side annotation pass (semantic labels only, never
overriding a deterministic field) is a separate, later layer (Phase 3).

Data is never normalized upstream: this module only *observes and reports*
what's on the sheet; verifier.py does the transient per-call normalization
for alignment.
"""

from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass, field
from typing import Optional

_ERROR_VALUES = {"#REF!", "#DIV/0!", "#VALUE!", "#N/A", "#NAME?", "#NULL!", "#NUM!"}
_VERBOSE_RE = re.compile(r"^\w{3}\s+\w{3}\s+\d{1,2}\s+\d{4}\s+\d{2}:\d{2}:\d{2}\s+GMT")
_DMY_RE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")
_JUNK_KEYWORDS = ("printed on", "filters:", "business dates", "subtotal", "grand total", "total")


@dataclass
class AnomalyNote:
    cell: str
    defect_class: str
    detail_text: str
    severity: str  # "blocking" | "warning" | "cosmetic"

    def as_dict(self) -> dict:
        return {"cell": self.cell, "defect_class": self.defect_class,
                "detail_text": self.detail_text, "severity": self.severity}


@dataclass
class DateAxisProfile:
    column: str
    stored_as: str
    presents_as: str
    parse_rule: str
    parse_confidence: str  # "unambiguous" | "ambiguous" | "not_applicable"

    def as_dict(self) -> dict:
        return {"column": self.column, "stored_as": self.stored_as,
                "presents_as": self.presents_as, "parse_rule": self.parse_rule,
                "parse_confidence": self.parse_confidence}


@dataclass
class SheetProfile:
    file_name: str
    sheet_name: str
    header_row: Optional[int]
    data_row_start: Optional[int]
    data_row_end: Optional[int]
    date_axis: Optional[DateAxisProfile] = None
    junk_rows: list[int] = field(default_factory=list)
    anomaly_notes: list[AnomalyNote] = field(default_factory=list)
    semantics: dict = field(default_factory=dict)  # filled by the LLM annotation pass, empty here

    def as_dict(self) -> dict:
        return {
            "produced_by": "profiler_scan",
            "file_name": self.file_name, "sheet_name": self.sheet_name,
            "header_row": self.header_row, "data_row_start": self.data_row_start,
            "data_row_end": self.data_row_end,
            "date_axis": self.date_axis.as_dict() if self.date_axis else None,
            "junk_rows": self.junk_rows,
            "anomaly_notes": [n.as_dict() for n in self.anomaly_notes],
            "semantics": self.semantics,
        }


# ---------------------------------------------------------------------------
# Header-row detection
# ---------------------------------------------------------------------------

def _looks_like_data(value) -> bool:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return True
    if isinstance(value, _dt.datetime) or isinstance(value, _dt.date):
        return True
    if isinstance(value, str):
        v = value.strip()
        return bool(_VERBOSE_RE.match(v) or _DMY_RE.match(v) or re.match(r"^-?\d+(\.\d+)?$", v))
    return False


def detect_header_row(cellstore, file_name: str, sheet_name: str, *, scan_rows: int = 20,
                       last_col: str = "T", min_data_rows_after: int = 3,
                       override: Optional[int] = None) -> int:
    """Scans rows 1..scan_rows for the last "label row" immediately followed
    by rows that look like data. Real multi-banner files (SPA's printed-on/
    filter lines, blank rows) are skipped because they have <2 labels or no
    data-like rows following. `override` bypasses detection entirely — a
    real per-file config knob, not a hack: some sheets (two-tier headers)
    need a human/registry call on which row is "the" header."""
    if override is not None:
        return override
    for r in range(1, scan_rows + 1):
        row = cellstore.read_cells(file_name, sheet_name, f"A{r}:{last_col}{r}")
        labels = [c for c in row if isinstance(c["value"], str) and c["value"].strip()]
        if len(labels) < 2:
            continue
        hits = 0
        for dr in range(r + 1, r + 1 + min_data_rows_after):
            drow = cellstore.read_cells(file_name, sheet_name, f"A{dr}:{last_col}{dr}")
            if any(_looks_like_data(c["value"]) for c in drow):
                hits += 1
        if hits >= min_data_rows_after - 1:
            return r
    raise ValueError(f"{file_name}!{sheet_name}: no header row found in rows 1..{scan_rows} "
                     f"— pass override= explicitly")


def detect_data_row_start(cellstore, file_name: str, sheet_name: str, header_row: int, *,
                           last_col: str = "T", scan_ahead: int = 5,
                           override: Optional[int] = None) -> int:
    """The first row after `header_row` that actually looks like data —
    NOT simply header_row+1, because a two-tier header (SPA: group labels
    row 8, sub-labels 'Trans. Count'/'Local Tender' row 9, real data row 10)
    would otherwise misreport row 9 as data."""
    if override is not None:
        return override
    for r in range(header_row + 1, header_row + 1 + scan_ahead):
        row = cellstore.read_cells(file_name, sheet_name, f"A{r}:{last_col}{r}")
        if any(_looks_like_data(c["value"]) for c in row):
            return r
    raise ValueError(f"{file_name}!{sheet_name}: no data row found within {scan_ahead} rows "
                     f"of header {header_row} — pass override= explicitly")


def scan_sheet(cellstore, file_name: str, sheet_name: str, *, last_col: str,
               header_override: Optional[int] = None, data_row_override: Optional[int] = None,
               data_row_end: Optional[int] = None, date_column: Optional[str] = None) -> SheetProfile:
    """Orchestrates header/data-row detection + date-axis profiling into one
    SheetProfile. Anomaly detection (broken formulas, text-stored numbers,
    cross-period formulas, junk rows) is deliberately NOT run here — those
    need per-anomaly ranges/columns a caller supplies (see
    tests/test_pipeline.py's `test_profile_*` for the real per-file wiring)
    since a single generic "scan everything" pass would be far noisier than
    the deterministic, targeted checks a real profiler_scan build would run
    per registered anomaly class."""
    header_row = detect_header_row(cellstore, file_name, sheet_name, last_col=last_col,
                                   override=header_override)
    data_start = detect_data_row_start(cellstore, file_name, sheet_name, header_row,
                                       last_col=last_col, override=data_row_override)
    date_axis = None
    if date_column and data_row_end:
        date_axis = profile_date_axis(cellstore, file_name, sheet_name, date_column,
                                      data_start, data_row_end)
    junk_rows = detect_junk_rows(cellstore, file_name, sheet_name, "A", 1, header_row)
    return SheetProfile(file_name=file_name, sheet_name=sheet_name, header_row=header_row,
                        data_row_start=data_start, data_row_end=data_row_end,
                        date_axis=date_axis, junk_rows=junk_rows)


# ---------------------------------------------------------------------------
# Date axis profiling — stored_as vs presents_as, parse_confidence
# ---------------------------------------------------------------------------

def _classify_date_cell(cell: dict) -> str:
    v = cell["value"]
    if isinstance(v, (_dt.datetime, _dt.date)):
        return "datetime"
    if isinstance(v, str):
        s = v.strip()
        if _VERBOSE_RE.match(s):
            return "text_verbose_tz"
        if _DMY_RE.match(s):
            return "text_d_m_y"
        try:
            _dt.date.fromisoformat(s[:10])
            return "text_iso"
        except ValueError:
            pass
    return "non_date"


def profile_date_axis(cellstore, file_name: str, sheet_name: str, column: str,
                       row_start: int, row_end: int) -> DateAxisProfile:
    """Samples the column across the data rows; day>12 disambiguation (spec
    §4 step 3) makes a d/m/Y column's parse_confidence "unambiguous" the
    moment any sample's first number exceeds 12 (impossible as a month)."""
    cells = cellstore.read_column(file_name, sheet_name, column, row_start, row_end)
    kinds = [_classify_date_cell(c) for c in cells]
    majority = max(set(kinds), key=kinds.count) if kinds else "non_date"

    if majority == "datetime":
        return DateAxisProfile(column=column, stored_as="datetime", presents_as="native date",
                               parse_rule="native", parse_confidence="not_applicable")

    if majority == "text_verbose_tz":
        sample = next(c["value"] for c, k in zip(cells, kinds) if k == "text_verbose_tz")
        # Every row's weekday name cross-validates against the actual calendar
        # date embedded in the same string — that's what makes it unambiguous
        # even though it's stored as text, not a self-describing format alone.
        confidence = "unambiguous"
        for c, k in zip(cells, kinds):
            if k != "text_verbose_tz":
                continue
            m = _VERBOSE_RE.match(c["value"].strip())
            wd, mon, day, year = c["value"].split()[:4]
            try:
                actual = _dt.date(int(year), _month_num(mon), int(day))
                if actual.strftime("%a") != wd:
                    confidence = "ambiguous"
                    break
            except ValueError:
                confidence = "ambiguous"
                break
        return DateAxisProfile(column=column, stored_as="text_verbose_tz",
                               presents_as=f"e.g. {sample!r}",
                               parse_rule="verbose_weekday_month_day_year_tz",
                               parse_confidence=confidence)

    if majority == "text_d_m_y":
        sample = next(c["value"] for c, k in zip(cells, kinds) if k == "text_d_m_y")
        day_over_12 = False
        for c, k in zip(cells, kinds):
            if k != "text_d_m_y":
                continue
            first = int(_DMY_RE.match(c["value"].strip()).group(1))
            if first > 12:
                day_over_12 = True
                break
        confidence = "unambiguous" if day_over_12 else "ambiguous"
        return DateAxisProfile(column=column, stored_as="text_d_m_y", presents_as=f"e.g. {sample!r}",
                               parse_rule="d/m/Y (day>12 disambiguates ordering)"
                                          if day_over_12 else "d/m/Y (assumed — no day>12 anchor found)",
                               parse_confidence=confidence)

    return DateAxisProfile(column=column, stored_as=majority, presents_as="n/a",
                           parse_rule="unresolved", parse_confidence="ambiguous")


def _month_num(name: str) -> int:
    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    return months.index(name) + 1


# ---------------------------------------------------------------------------
# Anomaly detection
# ---------------------------------------------------------------------------

def detect_broken_formulas(cellstore, file_name: str, sheet_name: str, cell_range: str) -> list[AnomalyNote]:
    notes = []
    for cell in cellstore.read_cells(file_name, sheet_name, cell_range):
        if isinstance(cell["formula"], str) and cell["formula"].strip().upper().lstrip("=") in \
                {e.lstrip("=") for e in _ERROR_VALUES}:
            notes.append(AnomalyNote(
                cell=cell["addr"], defect_class="broken_formula",
                detail_text=f"{cell['addr']} = {cell['formula']!r} — a dangling cell reference.",
                severity="warning"))
    return notes


def detect_text_stored_numbers(cellstore, file_name: str, sheet_name: str, column: str,
                                row_start: int, row_end: int) -> list[AnomalyNote]:
    """A column that's numeric for the bulk of rows but holds the *same*
    figure as a formatted string in a trailing total-style row (Sales
    Summary row 38: '691', '8,637.45' as text, re-exporting row 37's
    numeric subtotal)."""
    cells = cellstore.read_column(file_name, sheet_name, column, row_start, row_end)
    numeric = [c for c in cells if isinstance(c["value"], (int, float)) and not isinstance(c["value"], bool)]
    text_numeric = [c for c in cells if isinstance(c["value"], str) and
                    re.match(r"^-?[\d,]+(\.\d+)?$", c["value"].strip())]
    notes = []
    if numeric and text_numeric and len(text_numeric) < len(numeric):
        for c in text_numeric:
            notes.append(AnomalyNote(
                cell=c["addr"], defect_class="text_stored_number",
                detail_text=f"{c['addr']} holds {c['value']!r} as text in an otherwise-numeric column.",
                severity="cosmetic"))
    return notes


def detect_cross_period_formula(cellstore, file_name: str, sheet_name: str, addr: str,
                                 period_label_by_row: dict[int, str], *,
                                 shared_anchor_rows: Optional[dict[int, list[str]]] = None) -> list[AnomalyNote]:
    """Flags a same-column arithmetic formula (e.g. '=D5-D21') whose two
    referenced rows resolve to different period-block labels via
    `period_label_by_row` (from `build_period_label_by_row`). This alone
    doesn't mean the comparison is wrong -- Dec vs Jan is a legitimate
    month-over-month check. The stronger signal `shared_anchor_rows`
    optionally supplies (row -> other cell addrs also referencing that row)
    is what distinguishes a rolling MoM formula from a likely bug: CCR's
    SUMMARY tab has row 5 (the Dec-2025 subtotal) as the LHS of both E13 and
    E22 -- a fixed anchor reused across what should be independent
    period-over-period comparisons. That reuse, not simple non-adjacency, is
    what the profiler can determine from structure alone; deciding it's
    actually a copy-paste bug still needs a human (the Q&A lifecycle)."""
    cell = cellstore.read_cell(file_name, sheet_name, addr)
    formula = cell["formula"]
    if not formula:
        return []
    refs = re.findall(r"([A-Z]{1,3})(\d{1,7})", formula)
    rows = [int(r) for _, r in refs]
    if len(rows) != 2:
        return []
    labels = [period_label_by_row.get(r) for r in rows]
    if None in labels or labels[0] == labels[1]:
        return []
    anchor_note = ""
    if shared_anchor_rows and len(shared_anchor_rows.get(rows[0], [])) > 1:
        others = [a for a in shared_anchor_rows[rows[0]] if a != addr]
        anchor_note = (f" Row {rows[0]} ({labels[0]}) is also referenced by {', '.join(others)} -- "
                       f"a fixed anchor reused across formulas that otherwise look like rolling "
                       f"period-over-period comparisons.")
    notes = [AnomalyNote(
        cell=addr, defect_class="suspect_cross_period_formula",
        detail_text=(f"{addr} = {formula!r} compares the {labels[1]} block total against "
                     f"{labels[0]}.{anchor_note} Flagged for investigation; intent cannot be "
                     f"determined from structure alone."),
        severity="warning")]
    return notes


def find_shared_anchor_rows(cellstore, file_name: str, sheet_name: str, cell_range: str) -> dict[int, list[str]]:
    """Scans a range of formulas and returns row -> [addrs] for every row
    referenced by more than one formula in the range -- the signal
    `detect_cross_period_formula` uses to flag fixed-anchor reuse."""
    refs_by_row: dict[int, list[str]] = {}
    for cell in cellstore.read_cells(file_name, sheet_name, cell_range):
        if not cell["formula"]:
            continue
        for _, r in re.findall(r"([A-Z]{1,3})(\d{1,7})", cell["formula"]):
            refs_by_row.setdefault(int(r), []).append(cell["addr"])
    return {r: addrs for r, addrs in refs_by_row.items() if len(addrs) > 1}


def build_period_label_by_row(cellstore, file_name: str, sheet_name: str, date_column: str,
                               row_start: int, row_end: int) -> dict[int, str]:
    """Scans `date_column` for block-start dates (a date cell followed by
    several blank-date rows belonging to the same block) and assigns every
    row in a block the nearest preceding date's label — the map
    `detect_cross_period_formula` needs to tell "adjacent block" from
    "cross-period" for a same-column formula. Reports the label **as
    stored** (no correction) — a stored 2025-02-01 stays "2025-02" even
    where structural position says it should be 2026-02 (that mismatch is
    itself the finding, surfaced separately, not silently fixed here)."""
    cells = cellstore.read_column(file_name, sheet_name, date_column, row_start, row_end)
    labels: dict[int, str] = {}
    current = None
    for i, cell in enumerate(cells):
        row = row_start + i
        if isinstance(cell["value"], (_dt.datetime, _dt.date)):
            current = cell["value"].strftime("%Y-%m")
        if current:
            labels[row] = current
    return labels


def detect_junk_rows(cellstore, file_name: str, sheet_name: str, column: str,
                      row_start: int, row_end: int) -> list[int]:
    rows = []
    for i, cell in enumerate(cellstore.read_column(file_name, sheet_name, column, row_start, row_end)):
        v = cell["value"]
        if isinstance(v, str) and any(k in v.lower() for k in _JUNK_KEYWORDS):
            rows.append(row_start + i)
    return rows


def detect_non_monotonic_block_dates(cellstore, file_name: str, sheet_name: str, date_column: str,
                                      row_start: int, row_end: int) -> list[AnomalyNote]:
    """A block-start date column (CCR's SUMMARY tab: one date per month
    block) should read as a monotonically-increasing sequence of consecutive
    months. A block whose stored date breaks that sequence — CCR's row 17
    stores 2025-02-01 right after a 2026-01-01 block, when every other
    structural cue (position, sibling block shape) says it should be
    2026-02 — is a year-typo, cosmetic (the content is provably correct
    once the sequence is known; only the label is wrong)."""
    cells = cellstore.read_column(file_name, sheet_name, date_column, row_start, row_end)
    dated = [(row_start + i, c["value"]) for i, c in enumerate(cells)
             if isinstance(c["value"], (_dt.datetime, _dt.date))]
    notes = []
    for i in range(1, len(dated)):
        prev_row, prev_date = dated[i - 1]
        row, date = dated[i]
        prev_month = prev_date.year * 12 + prev_date.month
        this_month = date.year * 12 + date.month
        if this_month != prev_month + 1:
            expected_year, expected_month = divmod(prev_month, 12)
            expected_month += 1
            if expected_month == 13:
                expected_month, expected_year = 1, expected_year + 1
            notes.append(AnomalyNote(
                cell=f"{date_column}{row}", defect_class="block_date_year_typo",
                detail_text=(f"{date_column}{row} stores {date.strftime('%Y-%m-%d')} "
                             f"(displays as {date.strftime('%b-%y')}) immediately after the "
                             f"{prev_date.strftime('%Y-%m')} block — the sequence implies "
                             f"{expected_year}-{expected_month:02d}. Content is provably correct "
                             f"once the sequence is known; only the year label is wrong."),
                severity="cosmetic"))
    return notes


def detect_blank_sibling_label(cellstore, file_name: str, sheet_name: str, label_column: str,
                                value_column: str, row_start: int, row_end: int) -> list[AnomalyNote]:
    """Within a block of rows that carry both a label (column B: AMEX/DCARD/
    CCARD/TNG) and a value, a row with a value but no label — CCR's B19 —
    is a blank-label defect: content exists (a real settlement figure) but
    its row header was never filled in."""
    labels = cellstore.read_column(file_name, sheet_name, label_column, row_start, row_end)
    values = cellstore.read_column(file_name, sheet_name, value_column, row_start, row_end)
    notes = []
    for lcell, vcell in zip(labels, values):
        has_value = isinstance(vcell["value"], (int, float)) and not isinstance(vcell["value"], bool)
        has_label = isinstance(lcell["value"], str) and lcell["value"].strip()
        if has_value and not has_label:
            notes.append(AnomalyNote(
                cell=lcell["addr"], defect_class="blank_row_label",
                detail_text=(f"{lcell['addr']} is blank but its row carries a value "
                             f"({vcell['addr']}={vcell['value']!r}) — sibling rows in the same "
                             f"block have labels (AMEX/DCARD/TNG); this one was never filled in."),
                severity="cosmetic"))
    return notes
