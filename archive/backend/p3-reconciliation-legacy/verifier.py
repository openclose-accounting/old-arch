"""verifier.py — kept from old p4 `ties.py`: the per-key instance loop,
`_apply_tolerance`, `_best_offset_key`, `_MIN_CHECKED`/composite threshold
(V1). New: the anchor/selector/transform side-spec resolver replaces the old
measure-keyed `_resolve_side` — it reads real cells via CellStore instead of
filtering a categorized fact table, because p3-recon reconciles *before*
categorization exists (docs/p3-recon/p3-recon-design.md "Seam A").

Transient normalization only: dates are parsed here, per-call, for
alignment — never written back or normalized upstream (design.md's
"data is never normalized upstream" rule). Every resolved address is kept
so callers can build `cell_refs` and the day-grid for free.
"""

from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass, field
from typing import Optional

from contracts.dispatch import Tie, Window

_MIN_CHECKED = 3
_DEFAULT_CONFIRM_SCORE = 0.8

_VERBOSE_RE = re.compile(r"^\w{3}\s+(\w{3})\s+(\d{1,2})\s+(\d{4})")
_MONTH = {m: i for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], start=1)}


def normalize_date(value, *, day_first: bool = True) -> Optional[str]:
    """Transient date normalization for alignment only (verifier-local,
    never persisted upstream). Handles the three real forms in this case:
    a native datetime (SS/MBB), the tz-suffixed verbose string (CIH:
    'Sun Feb 01 2026 08:00:00 GMT+0800 (Malaysia Time)'), and d/m/Y text
    (SPA: '1/2/2026', day>12 disambiguates per the profiler's parse rule)."""
    if isinstance(value, _dt.datetime):
        return value.date().isoformat()
    if isinstance(value, _dt.date):
        return value.isoformat()
    if not isinstance(value, str):
        return None
    s = value.strip()
    m = _VERBOSE_RE.match(s)
    if m:
        mon, day, year = m.group(1), int(m.group(2)), int(m.group(3))
        if mon in _MONTH:
            return _dt.date(year, _MONTH[mon], day).isoformat()
    if re.match(r"^\d{1,2}/\d{1,2}/\d{4}$", s):
        a, b, year = (int(x) for x in s.split("/"))
        day, month = (a, b) if day_first else (b, a)
        try:
            return _dt.date(year, month, day).isoformat()
        except ValueError:
            return None
    try:
        return _dt.date.fromisoformat(s[:10]).isoformat()
    except ValueError:
        return None


@dataclass
class SideSeries:
    """Resolved side: date -> (value, [cell addrs])."""
    by_date: dict = field(default_factory=dict)
    cell_refs: list = field(default_factory=list)


def resolve_side(cellstore, side, row_start: int, row_end: int, *, file_name: str,
                  sheet_name: str, date_column: str) -> SideSeries:
    """The new side-spec resolver (replaces ties.py's measure-keyed
    `_resolve_side`). `side` is a contracts.dispatch.SideSpec: reads
    `side.selector.columns` (>1 with `side.transform.combine` = a composite
    side, e.g. VISA+MASTER) over [row_start, row_end], keyed by the date
    read from `date_column` at the same row."""
    date_cells = cellstore.read_column(file_name, sheet_name, date_column, row_start, row_end)
    columns = side.transform.combine or side.selector.columns
    col_data = {col: cellstore.read_column(file_name, sheet_name, col, row_start, row_end)
                for col in columns}

    series = SideSeries()
    for i, date_cell in enumerate(date_cells):
        date_key = normalize_date(date_cell["value"])
        if date_key is None:
            continue
        row_total = 0.0
        row_refs = []
        for col in columns:
            cell = col_data[col][i]
            v = cell["value"]
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                row_total += float(v)
                row_refs.append(cell["addr"])
        prev_val, prev_refs = series.by_date.get(date_key, (0.0, []))
        series.by_date[date_key] = (prev_val + row_total, prev_refs + row_refs)
        series.cell_refs.extend(row_refs)
    return series


@dataclass
class TieInstanceResult:
    day: str
    lhs_value: Optional[float]
    rhs_value: Optional[float]
    diff: Optional[float]
    status: str  # "match" | "within_tolerance" | "mismatch" | "one_sided"
    lhs_refs: list = field(default_factory=list)
    rhs_refs: list = field(default_factory=list)
    explained_by: Optional[str] = None


@dataclass
class VerifyResult:
    tie_id: str
    checked: int
    matched: int
    within_tolerance: int
    mismatched: int
    one_sided: int
    score: float
    composite_pass: bool
    instances: list[TieInstanceResult] = field(default_factory=list)
    lhs_sum: float = 0.0
    rhs_sum: float = 0.0
    # How many of `within_tolerance` got there by shifting inside the window
    # rather than by a rounding rule. Reported separately because "reconciled"
    # and "reconciled six days later" are different facts about the books, and
    # collapsing them is how a settlement cycle disappears into a tolerance.
    lag_paired: int = 0

    def match_str(self) -> str:
        """Exact same-key matches only — UNCHANGED, deliberately.

        A lag-paired day lands in `within_tolerance`, exactly as a cash-rounding
        day already does, so this counter keeps meaning one thing. Callers that
        want "how many days reconciled at all" want `reconciled_str`; this stays
        the strict number so nothing that reads it today shifts underneath.
        """
        return f"{self.matched}/{self.checked}"

    def reconciled_str(self) -> str:
        """Days that agreed, by any accepted route. This is the number an
        accountant means by "26 of 28" — an amount explained by a known
        settlement lag did reconcile, it simply did not do so on the same day."""
        return f"{self.matched + self.within_tolerance}/{self.checked}"

    def day_grid(self) -> list[dict]:
        return [{"day": i.day, "lhs": i.lhs_value, "rhs": i.rhs_value} for i in self.instances]

    def cell_refs(self) -> dict:
        lhs, rhs = [], []
        for i in self.instances:
            lhs.extend(i.lhs_refs)
            rhs.extend(i.rhs_refs)
        return {"lhs": lhs, "rhs": rhs}


def verify_tie(tie: Tie, lhs: SideSeries, rhs: SideSeries, *, tie_id: str = "") -> VerifyResult:
    """The instance loop, ported from ties.py `_execute` — per-day
    comparison + tolerance application + composite threshold (V1: a
    composite side like VISA+MASTER must clear `composite_day_match_min`,
    not the plain 0.8 default, before a diagnosis-skip pass is allowed)."""
    all_days = sorted(set(lhs.by_date) | set(rhs.by_date))
    instances: list[TieInstanceResult] = []
    matched = within_tol = mismatched = one_sided = 0
    lhs_sum = rhs_sum = 0.0

    for day in all_days:
        l = lhs.by_date.get(day)
        r = rhs.by_date.get(day)
        if l is None or r is None:
            one_sided += 1
            lv, lref = l if l else (None, [])
            rv, rref = r if r else (None, [])
            instances.append(TieInstanceResult(day=day, lhs_value=lv, rhs_value=rv, diff=None,
                                               status="one_sided", lhs_refs=lref, rhs_refs=rref))
            continue
        lv, lref = l
        rv, rref = r
        lhs_sum += lv
        rhs_sum += rv
        diff = round(lv - rv, 6)
        status, explained = _apply_tolerance(lv, rv, tie.tolerance_policy)
        if status == "match":
            matched += 1
        elif status == "within_tolerance":
            within_tol += 1
        else:
            mismatched += 1
        instances.append(TieInstanceResult(day=day, lhs_value=lv, rhs_value=rv, diff=diff,
                                           status=status, lhs_refs=lref, rhs_refs=rref,
                                           explained_by=explained))

    # -- the window pass. Only runs when the check declared one, so a tie with
    #    `window=None` takes exactly the path it took before this existed.
    #    Counting is redone from the instances rather than adjusted in place:
    #    a pairing changes two rows at once (one becomes a match, one is folded
    #    away), and incrementing counters through that is how they drift.
    if tie.window is not None and _pair_within_window(instances, tie):
        instances[:] = [i for i in instances if i.status != "paired_into"]
        matched = sum(1 for i in instances if i.status == "match")
        within_tol = sum(1 for i in instances if i.status == "within_tolerance")
        mismatched = sum(1 for i in instances if i.status == "mismatch")
        one_sided = sum(1 for i in instances if i.status == "one_sided")
        lhs_sum = round(sum(i.lhs_value for i in instances
                            if i.lhs_value is not None and i.rhs_value is not None), 10)
        rhs_sum = round(sum(i.rhs_value for i in instances
                            if i.lhs_value is not None and i.rhs_value is not None), 10)

    checked = matched + within_tol + mismatched
    score = (matched + within_tol) / checked if checked else 0.0
    # A composite side (lhs.transform.combine set, e.g. VISA+MASTER) must
    # clear composite_day_match_min (0.9, V1) rather than the plain 0.8
    # default — a monthly-only agreement must not pass a composite tie.
    threshold = tie.composite_day_match_min if tie.composite_day_match_min is not None else _DEFAULT_CONFIRM_SCORE
    composite_pass = checked >= _MIN_CHECKED and score >= threshold

    return VerifyResult(
        tie_id=tie_id, checked=checked, matched=matched, within_tolerance=within_tol,
        mismatched=mismatched, one_sided=one_sided, score=round(score, 4),
        composite_pass=composite_pass, instances=instances,
        lhs_sum=round(lhs_sum, 2), rhs_sum=round(rhs_sum, 2),
        lag_paired=sum(1 for i in instances
                       if (i.explained_by or "").startswith("lag ")),
    )


# ---------------------------------------------------------------------------
# Tolerance policies — ported near-verbatim from ties.py `_apply_tolerance`.
# Typed verdicts (explained_rounding / fee_explained / lag_explained /
# genuine_variance, V6) extend this as Phase 3 diagnosis needs them; the
# base "exact" policy is what TIE-1/2/3 need and is implemented fully here.
# ---------------------------------------------------------------------------

def _apply_tolerance(lhs_value: float, rhs_value: float, policy_name: str) -> tuple[str, Optional[str]]:
    diff = lhs_value - rhs_value
    if policy_name == "exact":
        return ("match", None) if abs(diff) <= 0.01 else ("mismatch", None)
    if policy_name == "cash_rounding":
        if abs(diff) <= 0.01:
            return "match", None
        if abs(diff) <= 0.05:
            return "within_tolerance", "cash_rounding"
        return "mismatch", None
    raise ValueError(f"unknown tolerance policy {policy_name!r} "
                     f"(Phase 3 will add lag_window/lag_and_fee typed verdicts)")


def best_offset_key(day: str, candidates: dict, *, window: Window,
                    target_value: Optional[float] = None,
                    tolerance_policy: str = "exact") -> Optional[tuple[int, str]]:
    """The nearest day inside `window` whose value could be the same money.

    Reshaped from ties.py's `_best_offset_key`, which had no caller and matched
    on **presence** alone — any populated day inside +-k won. That is too weak to
    settle a lag: it would pair a 1,240 residual with whatever happened to sit
    three days later. A settlement lag means *the same amount* turning up later,
    so the amount is the test and the offset is only the tie-breaker.

    `candidates` is `{day -> value}` of the days still unconsumed on the other
    side; returns `(offset, day)` or None. Nearest offset wins, and a later day
    beats an earlier one at equal distance — see `Window.offsets`.
    """
    base = _dt.date.fromisoformat(day)
    for offset in window.offsets():
        candidate = (base + _dt.timedelta(days=offset)).isoformat()
        if candidate not in candidates:
            continue
        if target_value is None:
            return offset, candidate
        status, _ = _apply_tolerance(target_value, candidates[candidate], tolerance_policy)
        if status in ("match", "within_tolerance"):
            return offset, candidate
    return None


def _pair_within_window(instances: list, tie: Tie) -> int:
    """Second pass: a residual explained by the same amount arriving inside the
    window. Mutates `instances`; returns how many pairs it made.

    Runs only when `tie.window` is set, so every existing dispatch is untouched.

    One-to-one by construction: a candidate day is removed from `available` the
    moment it is consumed, so two lhs days cannot both claim the same settlement.
    Without that a repeated amount would be explained twice and the count would
    overstate what actually reconciled.

    A consumed day is marked `paired_into` rather than deleted here — the caller
    drops it once, after this returns, so the day grid shows one row per pairing
    instead of a phantom one-sided day beside it.
    """
    window = tie.window
    by_day = {i.day: i for i in instances}
    available = {i.day: i.rhs_value for i in instances
                 if i.rhs_value is not None and i.status in ("mismatch", "one_sided")}
    paired = 0

    for inst in instances:
        if inst.status not in ("mismatch", "one_sided") or inst.lhs_value is None:
            continue
        available.pop(inst.day, None)   # a day never settles against itself
        hit = best_offset_key(inst.day, available, window=window,
                              target_value=inst.lhs_value,
                              tolerance_policy=tie.tolerance_policy)
        if hit is None:
            continue
        offset, cand_day = hit
        partner = by_day[cand_day]
        del available[cand_day]

        inst.rhs_value = partner.rhs_value
        inst.rhs_refs = list(partner.rhs_refs)
        inst.diff = round(inst.lhs_value - inst.rhs_value, 6)
        inst.status = "within_tolerance"
        # Same shape `_apply_tolerance` uses for cash_rounding, so nothing
        # downstream needs a new vocabulary to read a lag.
        inst.explained_by = f"lag {offset:+d}{window.unit[0]}"
        partner.status = "paired_into"
        paired += 1

    return paired


def reexecute(tie: Tie, lhs: SideSeries, rhs: SideSeries, claimed: VerifyResult) -> list[str]:
    """The gate's re-execution check (design.md §7.4 EXIT 1/2, part 3): the
    verifier hosts this — re-run verify_tie fresh and diff against the
    claimed numbers. Returns a list of discrepancies (empty = pass)."""
    fresh = verify_tie(tie, lhs, rhs, tie_id=claimed.tie_id)
    errors = []
    if fresh.match_str() != claimed.match_str():
        errors.append(f"re-execution match mismatch: claimed {claimed.match_str()}, "
                     f"got {fresh.match_str()}")
    if abs(fresh.lhs_sum - claimed.lhs_sum) > 0.01:
        errors.append(f"re-execution lhs_sum mismatch: claimed {claimed.lhs_sum}, got {fresh.lhs_sum}")
    if abs(fresh.rhs_sum - claimed.rhs_sum) > 0.01:
        errors.append(f"re-execution rhs_sum mismatch: claimed {claimed.rhs_sum}, got {fresh.rhs_sum}")
    return errors
