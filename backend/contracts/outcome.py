"""Outcome — one round entry in `work/tie/<tie_id>.json`'s `3_outcome`
list (p3-recon-spec.md §4.2; the frozen v1 session-0 fixture still uses
the older `work/tie/<tie_id>/a<attempt>/3_outcome.json` per-attempt-folder
layout verbatim). The closed verdict set + the verdict-conditional fields
the gate enforces before an outcome is accepted (design.md §7.4's schema
check)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

VERDICTS = (
    "MATCHED",
    "MATCHED_WITH_EXPLANATIONS",
    "GENUINE_VARIANCE",
    "TAXONOMY_GAP",
    "LABEL_MISMATCH_RESOLVED",
    "STRUCTURAL_MISPARSE_RESOLVED",
    "BUDGET_EXHAUSTED",
    "PARKED",
    "INVALID_OUTCOME",
)

# Fields required beyond the base, per verdict (spec §4.2 table).
VERDICT_REQUIRED_FIELDS: dict[str, tuple[str, ...]] = {
    "MATCHED": ("match", "lhs_sum", "rhs_sum"),
    "MATCHED_WITH_EXPLANATIONS": ("match", "explained"),
    "LABEL_MISMATCH_RESOLVED": ("match", "narrative"),
    "STRUCTURAL_MISPARSE_RESOLVED": ("match", "narrative"),
    "GENUINE_VARIANCE": ("residuals",),
    "TAXONOMY_GAP": ("scoped_question",),
    "BUDGET_EXHAUSTED": ("partial_call_log",),
    "PARKED": ("question", "state_digest"),
    "INVALID_OUTCOME": ("gate_errors",),
}


@dataclass
class DayGridRow:
    day: str
    lhs: Optional[float]
    rhs: Optional[float]


@dataclass
class Outcome:
    proposal_id: str
    attempt: int
    verdict: str
    family: str = ""
    match: Optional[str] = None
    lhs_sum: Optional[float] = None
    rhs_sum: Optional[float] = None
    residuals: list[dict] = field(default_factory=list)
    explained: list[dict] = field(default_factory=list)
    narrative: str = ""
    cell_refs: dict = field(default_factory=dict)
    day_grid: list[DayGridRow] = field(default_factory=list)
    scoped_question: Optional[str] = None
    partial_call_log: Optional[dict] = None
    question: Optional[str] = None
    state_digest: Optional[str] = None
    gate_errors: Optional[list[str]] = None
    recommendation: Optional[str] = None
    produced_by: str = "suba_tie"
    # R-46: case-knowledge notes the worker wants promoted to
    # case_state_working_notes. recon_adapter.promote_notes() is the filter
    # (scope == "case" only); this field is just the carrier.
    recon_working_notes: list[dict] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.verdict not in VERDICTS:
            raise ValueError(f"unknown verdict {self.verdict!r} (expected one of {VERDICTS})")

    def as_dict(self) -> dict:
        d = {
            "proposal_id": self.proposal_id, "attempt": self.attempt, "verdict": self.verdict,
            "produced_by": self.produced_by,
        }
        if self.family:
            d["family"] = self.family
        for key in ("match", "lhs_sum", "rhs_sum", "narrative", "scoped_question",
                    "partial_call_log", "question", "state_digest", "gate_errors",
                    "recommendation"):
            val = getattr(self, key)
            if val not in (None, ""):
                d[key] = val
        if self.residuals:
            d["residuals"] = self.residuals
        if self.explained:
            d["explained"] = self.explained
        if self.cell_refs:
            d["cell_refs"] = self.cell_refs
        if self.day_grid:
            d["day_grid"] = [{"day": r.day, "lhs": r.lhs, "rhs": r.rhs} for r in self.day_grid]
        if self.recon_working_notes:
            d["recon_working_notes"] = self.recon_working_notes
        return d


def gate_schema_check(outcome: Outcome) -> list[str]:
    """The gate's part 1 (design.md §7.4 EXIT 1/2): verdict-conditional
    required fields present. Returns a list of errors (empty = pass)."""
    errors = []
    for field_name in VERDICT_REQUIRED_FIELDS.get(outcome.verdict, ()):
        if getattr(outcome, field_name, None) in (None, [], ""):
            errors.append(f"verdict {outcome.verdict!r} requires {field_name!r}")
    return errors
