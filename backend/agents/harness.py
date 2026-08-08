"""harness.py — the 6-exit mediated loop (design.md §7.4). Only Exit 1 is
success; the model (or, here, the heuristic backend) can't end a run on its
own terms except by parking — its "final answer" is a request the gate may
refuse. The gate is not an iterative refinement partner: a schema-invalid
outcome forces INVALID_OUTCOME rather than another attempt.

`ai | openai | heuristic` backends (ties.py/old-harness.py's own pattern):
the heuristic backend is what this build uses throughout — LLM-free by
design, so the whole runtime is testable without a network call or API key.
A worker is any callable `worker_fn(packet, cellstore, hyp_results) -> Outcome`
that may raise `ParkRequested` or `BudgetExhausted`.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from contracts.dispatch import DispatchPacket
from contracts.outcome import Outcome, gate_schema_check


class ParkRequested(Exception):
    def __init__(self, question: str, state_digest: str):
        self.question = question
        self.state_digest = state_digest
        super().__init__(question)


class BudgetExhausted(Exception):
    def __init__(self, partial_call_log: dict, recommendation: str = ""):
        self.partial_call_log = partial_call_log
        self.recommendation = recommendation
        super().__init__("budget exhausted")


@dataclass
class HarnessResult:
    outcome: Outcome
    transcript: list[dict] = field(default_factory=list)
    exit_code: int = 0
    exit_name: str = ""


_EXIT_NAMES = {
    1: "accepted", 2: "forced_invalid_outcome", 3: "parked",
    4: "forced_budget_exhausted", 5: "turn_cap_budget_exhausted",
    6: "wall_clock_timeout",
}


class _NotApplicable:
    """Explicit 'this kind has no re-execution check', for the deterministic
    dispatch paths. A sentinel rather than None so that *forgetting* to decide
    is a TypeError while *deciding not to check* stays expressible."""

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return "NOT_APPLICABLE"


NOT_APPLICABLE = _NotApplicable()


def run_subA(packet: DispatchPacket, *, worker_fn, cellstore, active_hypotheses: list[dict],
             reexecute_fn) -> HarnessResult:
    """`worker_fn` is the backend's decision function; it receives
    (packet, cellstore, hyp_test_results) and returns an Outcome, or raises
    ParkRequested / BudgetExhausted. `reexecute_fn(outcome) -> list[str]` is
    the gate's re-execution check (verifier.reexecute), run only on numeric
    verdicts — the third schema/evidence/re-execution part of EXIT 1/2.

    R-56: `reexecute_fn` is REQUIRED — the `None` default is deleted. It had
    been defaulted, every call site took the default, and the check had
    therefore never executed once. Pass the real check on the LLM paths, or
    `NOT_APPLICABLE` on the deterministic kinds; forgetting is now a TypeError
    rather than a silently skipped gate.
    """
    transcript = [{"turn": 0, "note": "deterministic hypothesis prework",
                  "active_hypotheses": [h.get("id") for h in active_hypotheses]}]

    try:
        outcome = worker_fn(packet, cellstore, active_hypotheses)
    except ParkRequested as e:
        outcome = Outcome(proposal_id=packet.tie_id, attempt=packet.attempt, verdict="PARKED",
                          question=e.question, state_digest=e.state_digest)
        transcript.append({"turn": 1, "exit": "ask_recon_agent", "question": e.question})
        return HarnessResult(outcome=outcome, transcript=transcript, exit_code=3,
                             exit_name=_EXIT_NAMES[3])
    except BudgetExhausted as e:
        outcome = Outcome(proposal_id=packet.tie_id, attempt=packet.attempt, verdict="BUDGET_EXHAUSTED",
                          partial_call_log=e.partial_call_log, recommendation=e.recommendation)
        transcript.append({"turn": 1, "exit": "budget_exhausted", "partial_call_log": e.partial_call_log})
        return HarnessResult(outcome=outcome, transcript=transcript, exit_code=4,
                             exit_name=_EXIT_NAMES[4])

    transcript.append({"turn": 1, "proposed_outcome": outcome.as_dict()})

    errors = gate_schema_check(outcome)
    if not errors and not isinstance(reexecute_fn, _NotApplicable) and outcome.verdict in (
            "MATCHED", "MATCHED_WITH_EXPLANATIONS", "LABEL_MISMATCH_RESOLVED",
            "STRUCTURAL_MISPARSE_RESOLVED"):
        errors = reexecute_fn(outcome)

    if errors:
        invalid = Outcome(proposal_id=packet.tie_id, attempt=packet.attempt, verdict="INVALID_OUTCOME",
                          gate_errors=errors)
        transcript.append({"turn": 2, "exit": "gate_rejected", "errors": errors})
        return HarnessResult(outcome=invalid, transcript=transcript, exit_code=2,
                             exit_name=_EXIT_NAMES[2])

    transcript.append({"turn": 2, "exit": "gate_accepted"})
    return HarnessResult(outcome=outcome, transcript=transcript, exit_code=1, exit_name=_EXIT_NAMES[1])
