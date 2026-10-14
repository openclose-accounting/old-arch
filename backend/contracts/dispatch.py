"""Typed reconciliation packet passed from the assembler to a sub-agent.

Most objectives use either a two-sided tie or single-file targets; cross-tie
work uses neither and carries its members in context.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Anchor:
    """Identify one source workbook and its selected sheet/date axis."""

    file_sha256: str
    sheet_name: str
    file_name: str = ""  # resolved by the Assembler from the case map; needed to hit CellStore
    header_lineage: list[str] = field(default_factory=list)
    date_axis: Optional[dict] = None  # {"column": "B", "value_kind": "date"}


@dataclass
class Selector:
    """Select columns and resolved row/date bounds from an anchored source."""

    columns: list[str]
    rows: dict = field(default_factory=dict)  # {"date_range": ["2026-02-01","2026-02-28"]}
    # The Assembler resolves `rows.date_range` to concrete spreadsheet rows
    # using the file's profile (data_row_start/data_row_end, Phase 2) at
    # packet-assembly time — the worker never has to re-derive structure.
    row_start: Optional[int] = None
    row_end: Optional[int] = None
    date_column: str = ""


@dataclass
class Transform:
    """Describe the aggregation and column combination applied to one side."""

    agg: str = "none"  # "none" | "sum" | ...
    combine: Optional[list[str]] = None  # composite side, e.g. ["AL","Z"] for VISA+MASTER


@dataclass
class SideSpec:
    """Bind one source anchor to its selection and transform."""

    anchor: Anchor
    selector: Selector
    transform: Transform = field(default_factory=Transform)


@dataclass
class Window:
    """How far apart in time the two sides may be and still be the same money.

    A settlement lag is not a variance: a card sale on the 2nd that reaches the
    acquirer on the 8th is one transaction recorded twice, six days apart. Without
    this the day-by-day loop reports it as two failures — a positive residual on
    the sale date and a negative one on the settlement date.

    **Asymmetric on purpose.** `before` and `after` are separate because
    settlement lands LATER, never earlier. A symmetric window would happily
    explain a residual that arrived before the sale it belongs to, which is not a
    lag — it is an error worth seeing.
    """
    before: int = 0
    after: int = 0
    unit: str = "day"
    # Why this window is what it is. `assumed` = the author guessed from the
    # measure definition; `stated` = the user said so; `learned` = it came from an
    # append-note written by an earlier run. A count of "26/27 at +6 days" is only
    # interpretable if you know whether 6 was a guess or a fact.
    basis: str = "assumed"

    def offsets(self) -> list[int]:
        """Candidate shifts, nearest first, never including 0 (the base pass
        already tried that)."""
        raw = [o for o in range(-self.before, self.after + 1) if o != 0]
        return sorted(raw, key=lambda o: (abs(o), -o))


@dataclass
class Tie:
    """Describe two-sided reconciliation inputs and their comparison policy."""

    relationship_type: str
    lhs: SideSpec
    rhs: SideSpec
    align_on: list[str] = field(default_factory=lambda: ["period"])
    grain: str = "day"
    tolerance_policy: str = "exact"
    composite_day_match_min: Optional[float] = None  # 0.9 for composite sides (V1)
    # None = compare strictly day-to-day, which is the behaviour every existing
    # dispatch gets. Set it and `verify_tie` runs a second pass that pairs a
    # residual against the same amount arriving inside the window.
    window: Optional[Window] = None


@dataclass
class TargetSpec:
    """The `task.targets` alternative to `task.tie` for internal_consistency
    dispatches (sim finding 4) — a list of {cell, expected_source} checks
    within one file, no counterpart side."""
    cell: str
    expected_source: str
    sheet_name: Optional[str] = None


@dataclass
class Budgets:
    """Per-dispatch limits for turns, tool calls, and reverse lookups."""

    turns: int = 12
    tool_calls: int = 10
    reverse_lookups: int = 3


@dataclass
class DispatchPacket:
    """Assembler output consumed as the sub-agent's first prompt."""

    tie_id: str
    attempt: int
    objective: str  # "verify_and_diagnose" | "cross_tie_resolve" | "internal_consistency"
    sheets: list[str]
    guidance: str = ""
    answers: list[dict] = field(default_factory=list)
    tie: Optional[Tie] = None
    targets: Optional[list[TargetSpec]] = None
    context: dict = field(default_factory=dict)
    budgets: Budgets = field(default_factory=Budgets)
    produced_by: str = "assembler"
    actor: str = "suba_tie"

    def __post_init__(self) -> None:
        has_tie, has_targets = self.tie is not None, self.targets is not None

        # `cross_tie_resolve` is the one objective with no single lhs/rhs pair
        # to describe (suba_tie_ai.py's own docstring: "pattern-mining across
        # the whole pool, not a single dispatch's verdict") — it takes
        # NEITHER `tie` nor `targets`. `assemble_cross_tie_packet` puts the
        # member recon_ids in `context` instead, where they are auditable
        # without being executable.
        if self.objective == "cross_tie_resolve":
            if has_tie or has_targets:
                raise ValueError(
                    f"tie-{self.tie_id} a{self.attempt}: objective 'cross_tie_resolve' takes "
                    f"neither `tie` nor `targets` — put member recon_ids in `context` instead"
                )
            return

        if has_tie == has_targets:
            raise ValueError(
                f"tie-{self.tie_id} a{self.attempt}: exactly one of tie/targets "
                f"must be set (objective={self.objective!r})"
            )
        if has_tie and self.objective != "verify_and_diagnose":
            raise ValueError(f"objective {self.objective!r} requires `targets`, not `tie`")
        if has_targets and self.objective != "internal_consistency":
            raise ValueError(f"objective {self.objective!r} requires `tie`, not `targets`")
