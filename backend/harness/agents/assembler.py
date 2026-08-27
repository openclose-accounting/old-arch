"""assembler.py — packet construction (design.md "The Assembler"). From
agent_recon's view, `subA_tie` is a normal tool call; this is the ~200 lines
that turn its args into the sub-agent's first prompt/packet. Context is
attached at LAUNCH time (not decision time) — the queue is decided at one
wake, slots free over minutes, and packets must fold in hypotheses committed
after the wake ended.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from contracts.dispatch import Budgets, DispatchPacket, TargetSpec, Tie


def assemble_tie_packet(*, tie_id: str, attempt: int, tie: Tie, sheets: list[str],
                        guidance: str, case_map: dict, active_hypotheses: list[dict],
                        hints_in_scope: list[dict], answers: Optional[list] = None,
                        prior_attempt: Optional[dict] = None,
                        findings: Optional[dict] = None,
                        budgets: Optional[Budgets] = None) -> DispatchPacket:
    """Assembles a `verify_and_diagnose` / `cross_tie_resolve` packet. Context
    (hypotheses, hints, case_map, findings, prior_attempt) is attached HERE, at
    launch time — this is what lets a re-dispatch fold in a hypothesis that
    committed after the original wake queued it.

    `findings` is what the old `agent_recon.wake` step handed the batch: the
    sibling recons' verdicts and signed residuals, plus the case knowledge
    standing behind them. Assembled by code in `recon_adapter._wake_context`
    rather than authored by a model, so a dispatch cannot go out blind because
    nobody thought to read the log first.
    """
    context = {
        "case_map": case_map,
        "hypotheses": active_hypotheses,
        "hints_in_scope": hints_in_scope,
    }
    if findings:
        context["findings"] = findings
    if prior_attempt:
        context["prior_attempt"] = prior_attempt
    return DispatchPacket(
        tie_id=tie_id, attempt=attempt, objective="cross_tie_resolve" if "cross" in tie_id else
        "verify_and_diagnose",
        sheets=sheets, guidance=guidance, answers=answers or [],
        tie=tie, context=context, budgets=budgets or Budgets(),
    )


def assemble_cross_tie_packet(*, tie_id: str, attempt: int, sheets: list[str], guidance: str,
                              case_map: dict, recon_ids: list[str],
                              answers: Optional[list] = None,
                              active_hypotheses: Optional[list[dict]] = None,
                              findings: Optional[dict] = None,
                              budgets: Optional[Budgets] = None) -> DispatchPacket:
    """The `cross_tie_resolve` packet shape — `targets` substitutes for `tie`
    in `internal_consistency`; here NEITHER substitutes, because there is no
    single lhs/rhs pair to name. `recon_ids` (the family members under
    correlation) goes into `context` instead: visible for audit, not wired to
    anything `DispatchPacket.__post_init__` would try to execute against.
    """
    context = {"case_map": case_map, "recon_ids": recon_ids,
               "hypotheses": active_hypotheses or []}
    if findings:
        context["findings"] = findings
    return DispatchPacket(
        tie_id=tie_id, attempt=attempt, objective="cross_tie_resolve",
        sheets=sheets, guidance=guidance, answers=answers or [],
        context=context, budgets=budgets or Budgets(),
    )


def assemble_internal_consistency_packet(*, tie_id: str, attempt: int, sheets: list[str],
                                          targets: list[TargetSpec], guidance: str, case_map: dict,
                                          answers: Optional[list] = None,
                                          active_hypotheses: Optional[list[dict]] = None,
                                          findings: Optional[dict] = None,
                                          budgets: Optional[Budgets] = None) -> DispatchPacket:
    """The sim finding-4 packet shape: a single-file consistency check has
    no lhs/rhs, so `targets` substitutes for `tie`. `answers` mirrors
    `assemble_tie_packet`'s param — a re-dispatch after a PARK carries the
    human's answer inside the packet, same as a two-sided tie would."""
    context = {"case_map": case_map, "hypotheses": active_hypotheses or []}
    if findings:
        context["findings"] = findings
    return DispatchPacket(
        tie_id=tie_id, attempt=attempt, objective="internal_consistency",
        sheets=sheets, guidance=guidance, targets=targets, answers=answers or [],
        context=context, budgets=budgets or Budgets(),
    )
