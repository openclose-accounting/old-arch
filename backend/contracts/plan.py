"""Coverage-plan entries stored in `case-memory/coverage_plan.json`.

`status=waived` currently covers two different outcomes: the user says no
amount is owed for the period, or the user says nothing is owed. Until these
have separate statuses, `rationale` should say which outcome applies.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

PLAN_STATUSES = ("proposed", "confirmed", "tied", "tied_with_open_exception", "waived",
                  "missing_document", "open_exception")


@dataclass
class PlanEntry:
    id: str
    family: str
    source: str
    counterpart: Optional[str]
    status: str = "proposed"
    note: Optional[str] = None
    rationale: Optional[str] = None
    hint_id: Optional[str] = None
    tie_id: Optional[str] = None
    exception: Optional[dict] = None

    def __post_init__(self) -> None:
        if self.status not in PLAN_STATUSES:
            raise ValueError(f"unknown plan status {self.status!r} (expected {PLAN_STATUSES})")

    def is_terminal(self) -> bool:
        return self.status not in ("proposed", "confirmed")

    def as_dict(self) -> dict:
        d = {"id": self.id, "family": self.family, "source": self.source,
             "counterpart": self.counterpart, "status": self.status}
        for k in ("note", "rationale", "hint_id", "tie_id", "exception"):
            v = getattr(self, k)
            if v is not None:
                d[k] = v
        return d


@dataclass
class CoveragePlan:
    """One `CoveragePlan` per case (planned redesign, 2026-07-22), mutated in
    place for the case's whole lifetime — no document-level `drafts[]`/
    `approved` split. `plan.json` is just `{entries: [...]}`; confirmation
    lives per entry (`PlanEntry.status == "confirmed"`), not on the document.
    """
    entries: list[PlanEntry] = field(default_factory=list)

    def all_terminal(self) -> bool:
        return all(e.is_terminal() for e in self.entries)

    def get(self, entry_id: str) -> Optional[PlanEntry]:
        return next((e for e in self.entries if e.id == entry_id), None)

    def as_dict(self) -> dict:
        return {"entries": [e.as_dict() for e in self.entries]}

    @classmethod
    def from_dict(cls, d: dict) -> "CoveragePlan":
        return cls(entries=[PlanEntry(**e) for e in d.get("entries", [])])
