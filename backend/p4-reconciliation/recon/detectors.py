"""§5 detector battery — deterministic accountant-heuristics that explain the
most common causes of a residual without any LLM (p4-spec.md §5). Each
detector returns a hit/miss with a confidence; exactly one high-confidence
hit auto-explains the exception, everything else goes to Sub-R.
"""

from __future__ import annotations

import itertools
from typing import Optional

from .models import DetectorHit

_EXACT = 0.01


def run_detectors(diff: Optional[float], lhs_ids: list[str], rhs_ids: list[str],
                   facts_by_id: dict[str, dict], candidate_facts: list[dict]) -> list[DetectorHit]:
    """diff = lhs_total - rhs_total, or None for a one_sided exception (no
    counterpart on the other side at all — diff is undefined, only
    subset_sum/single_amount over the lone side's own value are meaningful)."""
    hits: list[DetectorHit] = []
    txn_count = max(len(lhs_ids), len(rhs_ids), 1)

    if diff is None:
        return hits  # one_sided with no numeric diff: nothing to detect against yet

    hit = _rounding(diff, txn_count)
    if hit:
        hits.append(hit)
    hit = _single_amount(diff, candidate_facts)
    if hit:
        hits.append(hit)
    hit = _duplicate_sign(diff, candidate_facts)
    if hit:
        hits.append(hit)
    hit = _transposition(diff)
    if hit:
        hits.append(hit)
    hit = _subset_sum(diff, candidate_facts)
    if hit:
        hits.append(hit)
    hit = _fee_fit(diff, lhs_ids, rhs_ids, facts_by_id)
    if hit:
        hits.append(hit)

    return hits


def _rounding(diff: float, txn_count: int, unit: float = 0.05) -> Optional[DetectorHit]:
    bound = unit * txn_count
    if _EXACT < abs(diff) <= bound:
        return DetectorHit("rounding", "high", f"diff {abs(diff):.2f} <= {unit}x{txn_count} cash-rounding bound")
    return None


def _single_amount(diff: float, candidates: list[dict]) -> Optional[DetectorHit]:
    for f in candidates:
        v = f.get("value")
        if v is not None and abs(abs(diff) - abs(v)) <= _EXACT:
            return DetectorHit(
                "single_amount", "high",
                f"diff {diff:.2f} = {f['source_file_name']}::{f.get('source_infile_path')} "
                f"({f['dims'].get('period')})",
            )
    return None


def _duplicate_sign(diff: float, candidates: list[dict]) -> Optional[DetectorHit]:
    for f in candidates:
        v = f.get("value")
        if v is not None and abs(abs(diff) - 2 * abs(v)) <= _EXACT and v != 0:
            return DetectorHit(
                "duplicate_sign", "medium",
                f"diff {diff:.2f} = 2x {f['source_file_name']}::{f.get('source_infile_path')} "
                f"({f['dims'].get('period')}) -- possible sign error / double post",
            )
    return None


def _transposition(diff: float) -> Optional[DetectorHit]:
    magnitude = abs(diff)
    if magnitude < 9:
        return None
    remainder = magnitude % 9
    if remainder <= _EXACT or remainder >= 9 - _EXACT:
        return DetectorHit("transposition", "low", f"diff {diff:.2f} divisible by 9 -- possible digit swap")
    return None


def _subset_sum(diff: float, candidates: list[dict], max_subset: int = 3) -> Optional[DetectorHit]:
    values = [(f, f.get("value")) for f in candidates if f.get("value") is not None]
    for size in range(1, max_subset + 1):
        for combo in itertools.combinations(values, size):
            total = sum(v for _, v in combo)
            if abs(abs(diff) - abs(total)) <= _EXACT:
                names = ", ".join(f"{f['source_file_name']}::{f.get('source_infile_path')}" for f, _ in combo)
                return DetectorHit("subset_sum", "medium", f"diff {diff:.2f} = sum of {size} fact(s): {names}")
    return None


def _fee_fit(diff: float, lhs_ids: list[str], rhs_ids: list[str], facts_by_id: dict[str, dict],
             max_fee_rate: float = 0.035) -> Optional[DetectorHit]:
    if not lhs_ids or not rhs_ids:
        return None
    lhs_total = sum(facts_by_id[i]["value"] for i in lhs_ids if i in facts_by_id and facts_by_id[i].get("value") is not None)
    if not lhs_total:
        return None
    rate = diff / lhs_total
    if 0 < rate <= max_fee_rate:
        return DetectorHit("fee_fit", "medium", f"implied fee rate {rate:.4f} within 0-{max_fee_rate} "
                            f"-- single-instance only, stability across instances not checked here")
    return None
