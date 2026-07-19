"""Shared schemas + validation for p3-recon (docs/p3-recon/p3-recon-spec.md §4).

Every part of the system — services, agents, platform-api — imports these
instead of hand-rolling dicts, so a schema change happens in one place. Plain
dataclasses (matching the p1/p2a2 convention), not pydantic: p3-recon has no
network-boundary validation need beyond what `contracts.validate` provides,
and the orchestrator is the only writer, so type discipline at the Python
level is enough.
"""

from __future__ import annotations

from .dispatch import Anchor, Budgets, DispatchPacket, Selector, SideSpec, Tie, Transform
from .event import Event, OrderingViolation, check_ordering
from .findings import STATUS_TRANSITIONS, FindingEntry
from .hypothesis import Hint, Hypothesis, SupportSample
from .outcome import VERDICTS, VERDICT_REQUIRED_FIELDS, DayGridRow, Outcome
from .plan import CoveragePlan, PlanEntry, PLAN_STATUSES
from .session import PendingQuestion, PlanStatus, SessionSnapshot

__all__ = [
    "Anchor", "Budgets", "DispatchPacket", "Selector", "SideSpec", "Tie", "Transform",
    "Event", "OrderingViolation", "check_ordering",
    "STATUS_TRANSITIONS", "FindingEntry",
    "Hint", "Hypothesis", "SupportSample",
    "VERDICTS", "VERDICT_REQUIRED_FIELDS", "DayGridRow", "Outcome",
    "CoveragePlan", "PlanEntry", "PLAN_STATUSES",
    "PendingQuestion", "PlanStatus", "SessionSnapshot",
]
