"""Shared data models — the p4-internal contract (p4-spec.md's shapes, sharpened
by p4-design.md where the spec left a gap). Fact/Edge/TieInstance/TieResult/
Exception/Cluster/OutcomeEntry are the artifacts §1-§7 pass between each other.

One deliberate extension beyond the spec's JSON examples: a tie side (lhs/rhs)
carries `measures: list[str]` instead of a single `measure` string, so one
instance can express both a single-measure tie (cash_custody: one-item list)
and a multi-measure sum (completeness: clearing.* summed together) with one
shape. `period_shift_days` lets a side's dim-period be shifted before
alignment — how balance_roll's `next(cash_on_hand.balance_bf)` is executed
without a special-cased alignment path.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Fact:
    """One row of fact_table.json — a p3 record's value/measure/dims/provenance,
    plus the tags §1 derives and §2 writes back (p4-spec.md §1)."""

    transaction_id: str
    source_file_name: str
    source_tab: str
    source_infile_path: str
    measure: Optional[str]
    dims: dict
    pattern_id: Optional[str]
    value: Optional[float]
    usable: bool
    unusable_reason: Optional[str]
    in_period: bool
    node_role: Optional[str] = None  # None | "leaf" | "aggregate" — written back by §2

    def as_dict(self) -> dict:
        return {
            "transaction_id": self.transaction_id,
            "source_file_name": self.source_file_name,
            "source_tab": self.source_tab,
            "source_infile_path": self.source_infile_path,
            "measure": self.measure,
            "dims": self.dims,
            "pattern_id": self.pattern_id,
            "value": self.value,
            "usable": self.usable,
            "unusable_reason": self.unusable_reason,
            "in_period": self.in_period,
            "node_role": self.node_role,
        }


@dataclass
class Edge:
    """One derivation edge inside one source file's graph (p4-spec.md §2)."""

    parent: str  # transaction_id
    children: list[str]  # transaction_ids
    op: str  # "sum" | "balance_roll"
    origin: str  # "formula" | "verified_inference"
    verified: bool
    residual: float

    def as_dict(self) -> dict:
        return {
            "parent": self.parent, "children": self.children, "op": self.op,
            "origin": self.origin, "verified": self.verified, "residual": self.residual,
        }


@dataclass
class TieSide:
    source_file_name: str
    measures: list[str]
    agg: Optional[str] = None  # None | "sum_over_period"
    period_shift_days: int = 0

    def as_dict(self) -> dict:
        return {
            "source_file_name": self.source_file_name, "measures": self.measures,
            "agg": self.agg, "period_shift_days": self.period_shift_days,
        }


@dataclass
class TieInstance:
    tie_id: str
    tie_type: str
    lhs: TieSide
    rhs: TieSide
    align_on: list[str]
    tolerance_policy: str
    rationale: str = ""

    def as_dict(self) -> dict:
        return {
            "tie_id": self.tie_id, "tie_type": self.tie_type,
            "lhs": self.lhs.as_dict(), "rhs": self.rhs.as_dict(),
            "align_on": self.align_on,
            "tolerance": {"policy": self.tolerance_policy},
            "rationale": self.rationale,
        }


@dataclass
class TieInstanceResult:
    """One aligned dim instance's outcome inside a TieResult (p4-spec.md §4)."""

    dims: dict
    lhs_value: Optional[float]
    rhs_value: Optional[float]
    diff: Optional[float]
    status: str  # "match" | "within_tolerance" | "mismatch" | "one_sided"
    explained_by: Optional[str]
    lhs_ids: list[str]
    rhs_ids: list[str]
    lag_offset: int = 0

    def as_dict(self) -> dict:
        return {
            "dims": self.dims, "lhs_value": self.lhs_value, "rhs_value": self.rhs_value,
            "diff": self.diff, "status": self.status, "explained_by": self.explained_by,
            "lhs_ids": self.lhs_ids, "rhs_ids": self.rhs_ids, "lag_offset": self.lag_offset,
        }


@dataclass
class TieResult:
    tie_id: str
    tie_type: str
    status: str  # "confirmed" | "rejected" | "insufficient"
    checked: int
    matched: int
    within_tolerance: int
    mismatched: int
    one_sided: int
    score: float
    instances: list[TieInstanceResult] = field(default_factory=list)
    retry: Optional[str] = None

    def as_dict(self) -> dict:
        return {
            "tie_id": self.tie_id, "tie_type": self.tie_type, "status": self.status,
            "checked": self.checked, "matched": self.matched,
            "within_tolerance": self.within_tolerance, "mismatched": self.mismatched,
            "one_sided": self.one_sided, "score": self.score,
            "instances": [i.as_dict() for i in self.instances],
            "retry": self.retry,
        }


@dataclass
class DetectorHit:
    detector: str
    confidence: str  # "high" | "medium" | "low"
    evidence: str

    def as_dict(self) -> dict:
        return {"detector": self.detector, "confidence": self.confidence, "evidence": self.evidence}


@dataclass
class Exception_:
    """§5's isolated leaf-level discrepancy (named with a trailing underscore —
    `exception` shadows the builtin)."""

    exception_id: str
    tie_id: str
    dims: dict
    diff: Optional[float]  # None for a one_sided exception — no counterpart at all, no diff to compute
    isolated_to: dict  # {"lhs_ids": [...], "rhs_ids": [...]}
    detector_hits: list[DetectorHit]
    status: str  # "auto_explained" | "needs_interpretation"
    cluster_id: Optional[str]

    def as_dict(self) -> dict:
        return {
            "exception_id": self.exception_id, "tie_id": self.tie_id, "dims": self.dims,
            "diff": self.diff, "isolated_to": self.isolated_to,
            "detector_hits": [h.as_dict() for h in self.detector_hits],
            "status": self.status, "cluster_id": self.cluster_id,
        }


@dataclass
class Cluster:
    cluster_id: str
    exception_ids: list[str]
    shared_signature: str

    def as_dict(self) -> dict:
        return {
            "cluster_id": self.cluster_id, "exception_ids": self.exception_ids,
            "shared_signature": self.shared_signature,
        }


@dataclass
class SubRDispatchPacket:
    """One per §5 cluster. sub_agent_id = R-n, ascending per case, never
    reused (p4-spec.md §6 step 1)."""

    sub_agent_id: str
    case: dict  # verbatim pass-through fields from case.json
    outlets: list[str]
    cluster: dict  # {"cluster_id": ..., "exceptions": [full exception dicts]}
    tie_context: dict  # confirmed/rejected tie summaries for the ties this cluster's exceptions touch
    coverage_context: dict  # {"unmatched_measures": [...]}


@dataclass
class OutcomeEntry:
    """The uniform Sub-R value object — one per exception_id (p4-spec.md §6)."""

    resolution: Optional[str]  # "explained" | None
    flag_type: Optional[str]  # None | "conflict" | "requires_more_information" | "other"
    flag_description: Optional[str]
    client_question: Optional[str]
    evidence: list[str]

    def as_dict(self) -> dict:
        return {
            "resolution": self.resolution, "flag_type": self.flag_type,
            "flag_description": self.flag_description,
            "client_question": self.client_question, "evidence": self.evidence,
        }
