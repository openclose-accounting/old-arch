"""suba_crosstie.py — the mandatory cross-tie stage (design.md §7.4's
"Why per-tie workers at all" — the cross-tie pattern lives in the residuals,
tiny and cheap to join after the parallel stage). Gets every family's
residuals + the full case map; the closed tool list is the same raw-access
boundary as suba_tie (case-wide reach, nothing beyond) plus `net_residuals`,
which suba_tie itself never gets (cross-tie is exactly the thing a single
tie worker must not attempt on its own).

This was built early (backend/harness/agents/suba_tie.py's `diagnose_cross_tie`,
exercised for real in Phase 3's orchestrator run) because the acceptance
fixture's Feb-5/11 escalation needed it to actually run. This module is the
Phase 5 cleanup: cross-tie gets its own named actor, matching design.md's
explicit suba_tie vs. suba_crosstie separation, rather than living as "just
another function" inside suba_tie.py.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from contracts.outcome import Outcome

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "services" / "p3-reconciliation"))
from residuals import Correlation, FamilyResidual, net_residuals  # noqa: E402

from suba_tie import diagnose_cross_tie as _diagnose  # noqa: E402


def escalation_candidates(all_family_residuals: list[FamilyResidual], *,
                         min_families: int = 3) -> list[Correlation]:
    """The deterministic gate before a crosstie dispatch even happens:
    `net_residuals` (code, never an LLM) decides which day-pairs are
    genuine cross-family candidates. `min_families` defaults to 3 — the
    two-family case (card-credit + card-debit alone) is the swap-netting
    hypothesis's job, not an escalation; three or more independently-sourced
    families landing on the same day with a non-zero net is what actually
    warrants a client question."""
    correlations = net_residuals(all_family_residuals)
    return [c for c in correlations if not c.nets_to_zero and len(c.families) >= min_families]


def run(*, tie_id: str, candidates: list[Correlation], cellstore) -> Outcome:
    """The cross-tie dispatch itself: every candidate day-pair's combined
    residual, swept via case-wide `reverse_lookup`. Delegates to
    `suba_tie.diagnose_cross_tie` for the actual mechanism (identical logic;
    this module exists for the actor-naming separation, not a rewrite)."""
    residual_days = [{"day": c.days[0], "diff": sum(c.totals)} for c in candidates]
    return _diagnose(tie_id=tie_id, residual_days=residual_days, cellstore=cellstore)
