"""Shared schemas and validation for reconciliation workflows.

Every part of the system — services, agents, client-api — imports these
instead of hand-rolling dicts, so a schema change happens in one place. Plain
dataclasses, not pydantic: the reconciliation workflow has no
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
