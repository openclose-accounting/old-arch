"""Hypothesis records + hints — `snapshot/hypotheses.json` +
`log/hypotheses_history.jsonl` (p3-recon-spec.md §4.6). `hints[]` is the sim
finding-1 addition: design.md §5 never named a home for hints even though
notes2 defines them as core session state — they live here, top-level,
alongside hypotheses, because both are "executable memory" (code runs
test_spec / enforces suppression, never re-read by a human to take effect).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

HYPOTHESIS_STATUSES = ("pending", "active", "demoted")
HINT_KINDS = ("suppressive", "additive", "parametric")


@dataclass
class SupportSample:
    at: str
    support: str
    days: object = None  # list[str] | str ("partial, mid-run")


@dataclass
class Hypothesis:
    id: str
    statement: str
    test_spec: str  # must be runnable by code — the harness executes it
    status: str = "pending"
    proposed_by: Optional[str] = None
    proposed_at: Optional[str] = None
    committed_at: Optional[str] = None
    support_history: list[SupportSample] = field(default_factory=list)
    applied_to: list[str] = field(default_factory=list)
    contradictions: list[str] = field(default_factory=list)
    scope: Optional[str] = None

    def __post_init__(self) -> None:
        if self.status not in HYPOTHESIS_STATUSES:
            raise ValueError(f"unknown hypothesis status {self.status!r}")

    def support_count(self) -> int:
        """Parses the latest 'k/n' support sample's k, for the >=2 commit
        rule (design.md 'Memory subsystem')."""
        if not self.support_history:
            return 0
        latest = self.support_history[-1].support
        try:
            return int(str(latest).split("/")[0])
        except (ValueError, IndexError):
            return 0

    def as_dict(self) -> dict:
        return {
            "id": self.id, "status": self.status, "proposed_by": self.proposed_by,
            "proposed_at": self.proposed_at, "committed_at": self.committed_at,
            "statement": self.statement, "test_spec": self.test_spec,
            "support_history": [
                {"at": s.at, "support": s.support, "days": s.days} for s in self.support_history
            ],
            "applied_to": self.applied_to, "contradictions": self.contradictions,
            "scope": self.scope,
        }


@dataclass
class Hint:
    id: str
    kind: str
    text: str
    scope: dict = field(default_factory=dict)
    provenance: str = "human_direct"
    author: str = "human"
    created_at: Optional[str] = None
    shadow_mode: bool = False
    reinforces_plan_entry: Optional[str] = None
    revalidation_period: Optional[str] = None
    consequence_played_back: bool = False
    playback_confirmed_at: Optional[str] = None

    def __post_init__(self) -> None:
        if self.kind not in HINT_KINDS:
            raise ValueError(f"unknown hint kind {self.kind!r} (expected {HINT_KINDS})")

    def as_dict(self) -> dict:
        return {
            "id": self.id, "kind": self.kind, "provenance": self.provenance,
            "author": self.author, "created_at": self.created_at, "scope": self.scope,
            "text": self.text, "shadow_mode": self.shadow_mode,
            "reinforces_plan_entry": self.reinforces_plan_entry,
            "revalidation_period": self.revalidation_period,
            "consequence_played_back": self.consequence_played_back,
            "playback_confirmed_at": self.playback_confirmed_at,
        }


def commit_if_supported(hyp: Hypothesis, *, min_support: int = 2) -> bool:
    """pending -> active at support >= 2 (design.md 'Memory subsystem').
    Code validates and commits; the LLM only proposes. Returns whether a
    transition happened."""
    if hyp.status == "pending" and hyp.support_count() >= min_support:
        hyp.status = "active"
        return True
    return False


def demote(hyp: Hypothesis, *, reason: str) -> None:
    """Demotion on contradiction. Requeuing prior auto-resolutions that
    depended on this hypothesis is the orchestrator's job (it owns
    `applied_to`), not this pure state transition's."""
    hyp.status = "demoted"
    hyp.contradictions.append(reason)
