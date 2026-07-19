"""agent_recon.py — the event-driven decider (design.md §7.1), heuristic
backend. Its two real jobs here: draft the coverage plan from profiles
(deterministic post-check: every profile money-column claimed by >=1 entry),
and evaluate the wake-trigger table. **Hard boundary preserved even in the
heuristic backend**: this module never touches CellStore directly — it only
sees what `get_prepared_data`-equivalent structures (profiles, plan, findings
digests) hand it, exactly as design.md's raw-file ban requires.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from contracts.plan import CoveragePlan, PlanEntry

WAKE_TRIGGERS_IMMEDIATE = (
    "question_for_recon", "hypothesis_proposed", "residual_correlation",
    "human_action", "budget_exhausted", "invalid_outcome", "forced_timeout",
)


def draft_coverage_plan(*, tender_totals: dict[str, float], known_families: dict[str, dict],
                        case_period_total: dict[str, float] | None = None) -> CoveragePlan:
    """Deterministic plan draft (design.md §4 step 4): every tender column
    with real activity gets a plan entry from `known_families` (the tie
    catalogue's prior — which counterpart each tender family expects);
    zero-activity columns fold into one waived entry; the post-check is
    that every tender in `tender_totals` appears in exactly one entry."""
    entries: list[PlanEntry] = []
    claimed: set[str] = set()

    for i, (family_id, spec) in enumerate(known_families.items(), start=1):
        entries.append(PlanEntry(
            id=f"plan-{i:02d}", family=spec["family"], source=spec["source"],
            counterpart=spec.get("counterpart"),
            status="missing_document" if spec.get("counterpart") is None and spec.get("missing_document")
                  else ("waived" if spec.get("waived") else "proposed"),
            note=spec.get("note"), rationale=spec.get("rationale"),
        ))
        claimed.update(spec.get("claims_tenders", []))

    zero_activity = [t for t, total in tender_totals.items()
                     if abs(total) <= 0.01 and t not in claimed]
    claimed.update(zero_activity)
    if zero_activity:
        entries.append(PlanEntry(
            id=f"plan-{len(entries) + 1:02d}", family="zero-activity tender columns",
            source=f"{len(zero_activity)} SS columns ({', '.join(sorted(zero_activity))})",
            counterpart=None, status="waived",
            rationale="waived: zero activity this period",
        ))

    unclaimed = set(tender_totals) - claimed
    if unclaimed:
        # The post-check design.md §4 step 4 requires: a re-prompt in the
        # real (LLM) path; the heuristic backend's equivalent is a loud
        # auto-entry so the human sees it at approval, never a silent drop.
        entries.append(PlanEntry(
            id=f"plan-{len(entries) + 1:02d}", family="unclaimed tender columns",
            source=", ".join(sorted(unclaimed)), counterpart=None, status="waived",
            rationale="expected_counterpart: unknown — auto-entry, needs human review",
        ))

    return CoveragePlan(revision=1, approved_at=None, approved_by=None, entries=entries)


def evaluate_wake_trigger(*, pending_findings: list[dict], pool_empty: bool,
                          batch_done: bool) -> str | None:
    """Wake policy table (design.md §7.1) — no debounced middle class.
    Returns the trigger name, or None if nothing warrants a wake."""
    for f in pending_findings:
        if f.get("type") in ("question_for_recon", "hypothesis_proposed", "residual_correlation",
                             "user_answer"):
            return f["type"] if f["type"] != "user_answer" else "human_action"
        if f.get("type") == "tie_outcome" and f.get("verdict") in (
                "BUDGET_EXHAUSTED", "INVALID_OUTCOME"):
            return "forced_non_success_exit"
    if batch_done:
        return "batch_done"
    if pool_empty:
        return "pool_empty"
    return None
