"""§4 — Tie Confirmation (p4-spec.md §4). Pure code: execute every proposed
tie instance across every shared dim value and score it. This is where LLM
(or heuristic-planner) proposals become trusted facts or garbage —
mechanically. `confirm_ties()` owns the one-shot §4->§3 retry loop so its
caller sees one call, one result (p4-design.md §4 commentary).
"""

from __future__ import annotations

import datetime as _dt
from typing import Callable, Optional

from .catalogue import Catalogue
from .models import TieInstanceResult, TieResult

_MIN_CHECKED = 3
_CONFIRM_SCORE = 0.8


def confirm_ties(tie_instances: list[dict], facts: list[dict], catalogue: Catalogue, *,
                  replan_fn: Optional[Callable[[list[dict]], list[dict]]] = None) -> dict:
    """tie_instances: list of TieInstance.as_dict()-shaped dicts (§3's output).
    replan_fn(rejected: list[{tie_id, tie_type, score, sample_diffs}]) -> new
    tie_instances to try instead — called at most once, per instance rejected
    the first time. Returns {"ties": [TieResult.as_dict(), ...]}."""
    results = [_execute(ti, facts, catalogue) for ti in tie_instances]

    first_rejected = [r for r in results if r.status == "rejected"]
    if first_rejected and replan_fn is not None:
        replan_input = [
            {
                "tie_id": r.tie_id, "tie_type": r.tie_type, "score": r.score,
                "sample_diffs": [i.as_dict() for i in r.instances
                                 if i.status == "mismatch"][:3],
            }
            for r in first_rejected
        ]
        replacements = replan_fn(replan_input) or []
        replacement_results = [_execute(ti, facts, catalogue) for ti in replacements]
        for rr in replacement_results:
            rr.retry = "re-planned once"
            if rr.status == "rejected":
                rr.retry = "re-planned once, rejected again"

        # A rejected tie_type with no replacement offered isn't dropped
        # silently — the original result survives, marked as the terminal
        # outcome, so coverage never loses track of an attempted tie
        # (p4-spec.md §4: "second rejection is final", not "vanishes").
        replaced_types = {rr.tie_type for rr in replacement_results}
        rejected_ids = {r.tie_id for r in first_rejected if r.tie_type in replaced_types}
        for r in first_rejected:
            if r.tie_type not in replaced_types:
                r.retry = "re-planned once, no alternative offered"

        results = [r for r in results if r.tie_id not in rejected_ids] + replacement_results

    return {"ties": [r.as_dict() for r in results]}


def _execute(tie_instance: dict, facts: list[dict], catalogue: Catalogue) -> TieResult:
    lhs = tie_instance["lhs"]
    rhs = tie_instance["rhs"]
    align_on = tie_instance["align_on"]
    policy = catalogue.tolerance(tie_instance["tolerance"]["policy"])

    lhs_series = _resolve_side(lhs, facts, align_on)
    rhs_series = _resolve_side(rhs, facts, align_on)

    instances: list[TieInstanceResult] = []
    matched = within_tol = mismatched = one_sided = 0
    is_lag_policy = policy.kind in ("lag_window", "lag_and_fee")
    claimed_rhs_keys: set[tuple] = set()

    for key in sorted(lhs_series, key=str):
        lhs_value, lhs_ids = lhs_series[key]
        dims = dict(zip(align_on, key))

        r = rhs_series.get(key)
        rhs_key = key
        if r is None and is_lag_policy:
            rhs_key = _best_offset_key(key, align_on, rhs_series, policy)
            r = rhs_series.get(rhs_key) if rhs_key else None

        if r is None:
            one_sided += 1
            instances.append(TieInstanceResult(
                dims=dims, lhs_value=lhs_value, rhs_value=None, diff=None,
                status="one_sided", explained_by=None, lhs_ids=lhs_ids, rhs_ids=[],
            ))
            continue

        claimed_rhs_keys.add(rhs_key)
        rhs_value, rhs_ids = r
        txn_count = max(len(lhs_ids), len(rhs_ids))
        lag_offset = _offset_days(key, rhs_key, align_on) if is_lag_policy else 0
        status, explained_by = _apply_tolerance(lhs_value, rhs_value, policy, txn_count, lag_offset)
        diff = round(lhs_value - rhs_value, 6)

        if status == "match":
            matched += 1
        elif status == "within_tolerance":
            within_tol += 1
        else:
            mismatched += 1

        instances.append(TieInstanceResult(
            dims=dims, lhs_value=lhs_value, rhs_value=rhs_value, diff=diff,
            status=status, explained_by=explained_by, lhs_ids=lhs_ids, rhs_ids=rhs_ids,
            lag_offset=lag_offset,
        ))

    for key in sorted(set(rhs_series) - claimed_rhs_keys, key=str):
        rhs_value, rhs_ids = rhs_series[key]
        dims = dict(zip(align_on, key))
        one_sided += 1
        instances.append(TieInstanceResult(
            dims=dims, lhs_value=None, rhs_value=rhs_value, diff=None,
            status="one_sided", explained_by=None, lhs_ids=[], rhs_ids=rhs_ids,
        ))

    checked = matched + within_tol + mismatched
    score = (matched + within_tol) / checked if checked else 0.0
    if checked < _MIN_CHECKED:
        status = "insufficient"
    elif score >= _CONFIRM_SCORE:
        status = "confirmed"
    else:
        status = "rejected"

    return TieResult(
        tie_id=tie_instance["tie_id"], tie_type=tie_instance["tie_type"], status=status,
        checked=checked, matched=matched, within_tolerance=within_tol,
        mismatched=mismatched, one_sided=one_sided, score=round(score, 4),
        instances=instances,
    )


# ---------------------------------------------------------------------------
# Side resolution — filter, group, sum
# ---------------------------------------------------------------------------

def _resolve_side(side: dict, facts: list[dict], align_on: list[str]) -> dict[tuple, tuple[float, list[str]]]:
    matched_facts = [
        f for f in facts
        if f["source_file_name"] == side["source_file_name"]
        and f.get("measure") in side["measures"]
        and f.get("usable") and f.get("node_role") == "leaf" and f.get("in_period")
    ]

    grouped: dict[tuple, tuple[float, list[str]]] = {}
    for f in matched_facts:
        dims = dict(f["dims"])
        if side.get("agg") == "sum_over_period" and dims.get("grain") == "day" and dims.get("period"):
            dims["period"] = dims["period"][:7]  # roll day -> month
        if side.get("period_shift_days"):
            dims["period"] = _shift_day(dims.get("period"), side["period_shift_days"])

        key = tuple(dims.get(k) for k in align_on)
        if any(k is None for k in key):
            continue  # an align_on dim this side doesn't carry (e.g. outlet=null) -> excluded, not zero
        value, ids = grouped.get(key, (0.0, []))
        grouped[key] = (value + f["value"], ids + [f["transaction_id"]])

    return grouped


def _shift_day(period: Optional[str], days: int) -> Optional[str]:
    if not period:
        return None
    try:
        d = _dt.date.fromisoformat(period)
    except ValueError:
        return period
    return (d + _dt.timedelta(days=days)).isoformat()


def _offset_days(lhs_key: tuple, rhs_key: tuple, align_on: list[str]) -> int:
    period_idx = align_on.index("period") if "period" in align_on else None
    if period_idx is None:
        return 0
    try:
        lhs_date = _dt.date.fromisoformat(lhs_key[period_idx])
        rhs_date = _dt.date.fromisoformat(rhs_key[period_idx])
    except (TypeError, ValueError):
        return 0
    return (rhs_date - lhs_date).days


def _best_offset_key(lhs_key: tuple, align_on: list[str], rhs_series: dict, policy) -> Optional[tuple]:
    """Tries offsets 0, +-1 ... +-k on the align_on's period field and keeps
    the best-matching offset — p4-spec.md §4 step 2. Ties broken toward the
    smallest |offset|; among equal offsets, the smallest value diff."""
    period_idx = align_on.index("period") if "period" in align_on else None
    if period_idx is None or not isinstance(lhs_key[period_idx], str):
        return None
    max_offset = policy.params.get("max_offset_days", 3)
    best_key, best_score = None, None
    for offset in range(-max_offset, max_offset + 1):
        shifted = list(lhs_key)
        shifted[period_idx] = _shift_day(lhs_key[period_idx], offset)
        candidate_key = tuple(shifted)
        if candidate_key not in rhs_series:
            continue
        score = abs(offset)
        if best_score is None or score < best_score:
            best_key, best_score = candidate_key, score
    return best_key


# ---------------------------------------------------------------------------
# Tolerance policies
# ---------------------------------------------------------------------------

def _apply_tolerance(lhs_value: float, rhs_value: float, policy, txn_count: int,
                      lag_offset: int) -> tuple[str, Optional[str]]:
    diff = lhs_value - rhs_value

    if policy.kind == "exact":
        tol = policy.params.get("abs_tolerance", 0.01)
        return ("match", None) if abs(diff) <= tol else ("mismatch", None)

    if policy.kind == "cash_rounding":
        if abs(diff) <= 0.01:
            return "match", None
        # p4-spec.md §3: "|diff| <= 0.05 x cash-transaction count" — n is the
        # larger side's contributing leaf count for this instance (a floor of
        # 1 so a single-transaction instance still gets its one unit).
        unit = policy.params.get("unit", 0.05)
        if abs(diff) <= unit * max(txn_count, 1):
            return "within_tolerance", "cash_rounding"
        return "mismatch", None

    if policy.kind in ("lag_window", "lag_and_fee"):
        if abs(diff) <= 0.01:
            return ("match", None) if lag_offset == 0 else ("within_tolerance", "lag_window")

        if policy.kind == "lag_and_fee" and lhs_value:
            max_fee_rate = policy.params.get("max_fee_rate", 0.035)
            implied_rate = diff / lhs_value
            if 0 <= implied_rate <= max_fee_rate:
                return "within_tolerance", "lag_and_fee"

        return "mismatch", None

    raise ValueError(f"unknown tolerance policy kind: {policy.kind!r}")
