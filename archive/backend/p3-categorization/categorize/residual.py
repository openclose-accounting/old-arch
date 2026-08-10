"""Residual Repair — the post-categorization second chance for patterns still
flagged after §4 (p3-spec.md §5, new code, no p2b ancestor). Pure code; runs
only after §4 has written measures, because the search is at MEASURE level
(sums of measure x dims groups) — a search that doesn't exist before
categorization. Output is always `status: "proposed"` — this pass never
writes a measure; §6's human accepts or rejects.
"""

from __future__ import annotations

from typing import Optional

from .models import Suggestion

_EXACT_TOL = 0.01
_CASH_ROUNDING_TOL = 0.05
_DEFAULT_MIN_INSTANCES = 2


def _matches(value: float, target: float) -> Optional[str]:
    if abs(value - target) <= _EXACT_TOL:
        return "exact"
    if abs(value - target) <= _CASH_ROUNDING_TOL:
        return "cash_rounding"
    return None


def _numval(v) -> Optional[float]:
    if isinstance(v, (int, float)):
        return float(v)
    return None


def build_suggestions(case_all_transactions: dict, pattern_decisions: dict, folded_shape: dict,
                       *, min_instances: int = _DEFAULT_MIN_INSTANCES) -> dict:
    records_by_id = {r["transaction_id"]: r for r in case_all_transactions["records"]}
    patterns_by_id = {p["pattern_id"]: p for p in folded_shape["patterns"]}

    # measure x (period, outlet) -> list of individual categorized values
    groups: dict[tuple[str, Optional[str], Optional[str]], list[float]] = {}
    for r in case_all_transactions["records"]:
        measure = r.get("measure")
        if not measure or r.get("flag_type") is not None:
            continue
        v = _numval(r.get("value"))
        if v is None:
            continue
        key = (measure, r["dims"].get("period"), r["dims"].get("outlet"))
        groups.setdefault(key, []).append(v)

    flagged = [d for d in pattern_decisions["decisions"] if d["outcome"].get("flag_type") is not None]

    suggestions = []
    unrepaired = []
    for decision in flagged:
        pattern = patterns_by_id.get(decision["pattern_id"])
        if pattern is None:
            unrepaired.append({"pattern_id": decision["pattern_id"], "reason": "pattern not found in folded_shape"})
            continue

        best = _find_identity(pattern, records_by_id, groups, min_instances)
        if best is None:
            unrepaired.append({"pattern_id": decision["pattern_id"], "reason": "no consistent numeric identity found"})
            continue

        suggestions.append(Suggestion(
            pattern_id=decision["pattern_id"],
            template=decision["template"],
            suggested_measure=best["measure"],
            confidence=best["confidence"],
            evidence=best["evidence"],
            status="proposed",
        ).as_dict())

    return {"suggestions": suggestions, "unrepaired": unrepaired}


def _find_identity(pattern: dict, records_by_id: dict, groups: dict, min_instances: int) -> Optional[dict]:
    members = [(mid, records_by_id[mid]) for mid in pattern["member_ids"] if mid in records_by_id]

    best_measure = None
    best_evidence: list[dict] = []
    best_tols: list[str] = []

    candidate_measures = {key[0] for key in groups}
    for measure in candidate_measures:
        evidence = []
        tols = []
        contradiction = False
        for mid, record in members:
            v = _numval(record.get("value"))
            if v is None:
                continue
            key = (measure, record["dims"].get("period"), record["dims"].get("outlet"))
            group_values = groups.get(key, [])

            found = None
            matched_against = None
            for gv in group_values:
                tol = _matches(v, gv)
                if tol:
                    found, matched_against = tol, gv
                    break
            if found is None and group_values:
                group_sum = sum(group_values)
                tol = _matches(v, group_sum)
                if tol:
                    found, matched_against = tol, group_sum

            if found:
                tols.append(found)
                evidence.append({
                    "member_path": record.get("source_infile_path"),
                    "value": v,
                    "matched": f"sum({measure}, period={record['dims'].get('period')}) = {matched_against}",
                    "diff": round(v - matched_against, 2),
                })
            else:
                contradiction = True

        if contradiction or not evidence:
            continue
        if len(evidence) > len(best_evidence):
            best_measure, best_evidence, best_tols = measure, evidence, tols

    if best_measure is None:
        return None

    confidence = "high" if len(best_evidence) >= min_instances and all(t == "exact" for t in best_tols) else "medium"
    return {"measure": best_measure, "confidence": confidence, "evidence": best_evidence}
