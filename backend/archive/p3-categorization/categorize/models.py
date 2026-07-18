"""Shared data models — the p3-internal contract (p3-spec.md's shapes).

DispatchPacket / Outcome / Decision / Suggestion are the artifacts the
Orchestrator, Sub-C Harness, Sub-C agent, Operator, and residual-repair pass
above between each other. Registry/Measure live in registry.py (loaded
config, not a per-run artifact).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class DispatchPacket:
    """One per case.files[] entry. sub_agent_id = C-n, ascending per case,
    never reused. No values, no member_ids, no other files' patterns."""

    sub_agent_id: str
    case: dict  # verbatim pass-through fields from case.json
    source_file_name: str
    patterns: list[dict]  # this file's patterns (pattern_id/template/dims_coverage/samples/leaf_count)
    repair_hints: list[dict]  # this file's §2 hints, verbatim
    registry_text: str
    client_notes: list[dict] = field(default_factory=list)
    user_notes: list[str] = field(default_factory=list)


@dataclass
class Outcome:
    """The uniform Sub-C value object — always these three fields, one per pattern_id."""

    measure: Optional[str]
    flag_type: Optional[str]  # None | "conflict" | "requires_more_information" | "other"
    flag_description: Optional[str]

    def as_dict(self) -> dict:
        return {
            "measure": self.measure,
            "flag_type": self.flag_type,
            "flag_description": self.flag_description,
        }


@dataclass
class Decision:
    """One row of pattern_decisions.json — the human-review artifact, pattern grain."""

    pattern_id: str
    source_file_name: str
    template: str
    leaf_count: int
    outcome: dict
    decided_by: str
    hinted: bool
    samples: list[str]

    def as_dict(self) -> dict:
        return {
            "pattern_id": self.pattern_id,
            "source_file_name": self.source_file_name,
            "template": self.template,
            "leaf_count": self.leaf_count,
            "outcome": self.outcome,
            "decided_by": self.decided_by,
            "hinted": self.hinted,
            "samples": self.samples,
        }


@dataclass
class Suggestion:
    """One row of repair_suggestions.json — §5's proposed-only output."""

    pattern_id: str
    template: str
    suggested_measure: str
    confidence: str  # "high" | "medium"
    evidence: list[dict]
    status: str = "proposed"  # "proposed" | "accepted" | "rejected"

    def as_dict(self) -> dict:
        return {
            "pattern_id": self.pattern_id,
            "template": self.template,
            "suggested_measure": self.suggested_measure,
            "confidence": self.confidence,
            "evidence": self.evidence,
            "status": self.status,
        }
