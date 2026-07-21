"""agent_recon.py — the event-driven decider (design.md §7.1), heuristic
backend. Its two real jobs here: draft the coverage plan from profiles
(deterministic post-check: every profile money-column claimed by >=1 entry),
and evaluate the wake-trigger table. **Hard boundary preserved even in the
heuristic backend**: this module never touches CellStore directly — it only
sees what `get_prepared_data`-equivalent structures (profiles, plan, findings
digests) hand it, exactly as design.md's raw-file ban requires.
"""

from __future__ import annotations

import json as _json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import llm_client  # noqa: E402
from contracts.plan import CoveragePlan, PlanEntry  # noqa: E402

WAKE_TRIGGERS_IMMEDIATE = (
    "question_for_recon", "hypothesis_proposed", "residual_correlation",
    "human_action", "budget_exhausted", "invalid_outcome", "forced_timeout",
)

_WAKE_SYSTEM = (
    "You are agent_recon, the decider in a tax reconciliation system. You "
    "are given a batch of coverage-plan entries that are ready to dispatch "
    "for verification, plus recent findings and any active hypotheses. "
    "For EACH entry, write one short guidance sentence for the worker that "
    "will actually verify it — point out anything from the findings/"
    "hypotheses that's relevant (e.g. \"check hyp-card-swap-netting before "
    "concluding a genuine variance\"), or just \"straightforward day-level "
    "match expected\" if there's nothing special.\n\n"
    "Reply with ONLY a JSON object mapping tie_id to guidance string, "
    "nothing else — no markdown fences, no commentary."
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


def wake(*, batch: list[dict], findings_tail: list[dict], active_hypotheses: list[dict],
        case_id: str) -> dict[str, str]:
    """One real LLM decision (design.md's "agent_recon — the event-driven
    decider": input = findings-log tail + session digest; output = actions).
    Given a batch of ready-to-dispatch plan entries plus recent findings and
    committed hypotheses, authors per-tie guidance for the worker that will
    actually verify each one. Falls back to generic guidance on any
    call/parse failure — a wake that can't produce useful guidance should
    degrade, never block dispatch."""
    fallback = {b["tie_id"]: "Verify per plan entry; no special guidance available."
               for b in batch}
    user = _json.dumps({"batch": batch, "recent_findings": findings_tail[-20:],
                        "active_hypotheses": active_hypotheses}, default=str)
    try:
        text = llm_client.complete(_WAKE_SYSTEM, user, case_id=case_id, actor="agent_recon",
                                   max_tokens=600)
    except RuntimeError:
        return fallback
    try:
        parsed = _json.loads(text)
    except _json.JSONDecodeError:
        return fallback
    if not isinstance(parsed, dict):
        return fallback
    return {**fallback, **{k: v for k, v in parsed.items() if isinstance(v, str)}}
