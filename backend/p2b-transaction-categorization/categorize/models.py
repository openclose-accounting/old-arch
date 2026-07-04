"""Shared data models — the p2b-internal contract (spec/design docs' shapes).

DispatchPacket / AgentSession / Outcome / TranscriptTurn / CompletionReport are
the artifacts the Orchestrator, Sub-A Harness, Sub-Agent A, and Operator pass
between each other (see docs/p2b-transaction-categorization/p2b-spec.md).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class DispatchPacket:
    """One per sheet (source_tab). Hands the whole shape + registry, every time."""

    sub_agent_id: str
    client_background: dict
    input_range: dict  # {"shape": dict, "sheet": str}
    orchestrator_instructions: list[str] = field(default_factory=list)
    client_notes: list[dict] = field(default_factory=list)
    user_notes: list[str] = field(default_factory=list)


@dataclass
class AgentSession:
    """Assemble's output — a ready-to-run Sub-A session."""

    sub_agent_id: str
    assemble_mode: str  # "small_shape_single_pass" | "large_shape_skim_then_page"
    assembled_context: dict
    caps: dict  # {"max_turns": int, "max_steps": int}
    scope_ledger: dict  # transaction_id -> "pending" | "resolved"


@dataclass
class Outcome:
    """The uniform Sub-A value object — always these three fields."""

    position: Optional[str]
    flag_type: Optional[str]  # None | "conflict" | "requires_more_information" | "other"
    flag_description: Optional[str]

    def as_dict(self) -> dict:
        return {
            "position": self.position,
            "flag_type": self.flag_type,
            "flag_description": self.flag_description,
        }


@dataclass
class TranscriptTurn:
    """One append-only entry in 3_transcript.json."""

    turn: int
    input_ids: list[str]
    reprompt_reason: Optional[str]
    output: dict  # source_infile_path -> Outcome-shaped dict
    memory_after: Optional[str]


@dataclass
class CompletionReport:
    """4_report.json — derived mechanically from scope coverage, not self-report."""

    agent_id: str
    status: str  # "complete" | "force_flagged"
    assigned: int
    turns: int
    flagged: list[dict]  # [{"id": ..., "flag_type": ...}]
    positions_used: list[str]
    unresolved: list[str]
