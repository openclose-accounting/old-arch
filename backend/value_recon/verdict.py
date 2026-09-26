"""Compute a relationship's verdict and the next plan step.

The matcher does not set verdicts. This module derives each verdict from the
latest run, live matches, and unmatched rows.
"""

from __future__ import annotations

_PHASE_OF = {
    "MATCHED": "tied",
    "MATCHED_WITH_EXPLANATIONS": "tied",
    "GENUINE_VARIANCE": "open_exception",
    # PARKED / INVALID_OUTCOME: no change — the plan stays `confirmed` while
    # a match is still pending review, or the run itself was rejected.
}


def verdict(repo, case_id: str, rel_id: str) -> str:
    """In order: the latest run's gate, then any match still awaiting a
    human, then any row not yet accounted for, then whether every live
    match is a plain one-for-one exact tie."""
    rel = repo.get_relationship(case_id, rel_id)
    runs = rel.get("runs") or []
    if runs:
        latest = max(runs, key=lambda r: r["run"])
        gate = latest.get("gate")
        if gate is not None and gate.get("exit") == "forced_invalid_outcome":
            return "INVALID_OUTCOME"

    live = repo.live_matches(case_id, rel_id)
    if any(m.get("review") == "pending" for m in live):
        return "PARKED"

    if repo.unmatched(case_id, rel_id):
        return "GENUINE_VARIANCE"

    for m in live:
        delta = (m.get("arithmetic_done") or {}).get("delta")
        if delta not in (0, 0.0) or len(m.get("members") or []) > 2:
            return "MATCHED_WITH_EXPLANATIONS"

    return "MATCHED"


def phase_for(verdict_value: str) -> str | None:
    """The `recon_plan.phase` a verdict implies, or `None` when the plan
    should be left alone (`PARKED`, `INVALID_OUTCOME`) — the caller writes
    the phase only when this is not `None`."""
    return _PHASE_OF.get(verdict_value)
