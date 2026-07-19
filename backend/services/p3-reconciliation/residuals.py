"""residuals.py — `net_residuals` + correlation thresholds (design.md §8).
Deterministic, LLM-free: relying on a model to notice a pattern spread
across wakes works in a demo and silently fails in production, so this is
code. Incremental re-emission (sim finding 6) links to the prior
`findings_log` seq rather than duplicating a row when a new family's
residuals push an already-correlated day-pair from 2-family to 3-family.

Sign convention (p3-recon-spec.md §2.2): positive diff = statement/
counterpart excess over POS, stamped per-file, throughout.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class FamilyResidual:
    family: str
    day: str
    diff: float


@dataclass
class Correlation:
    days: list[str]
    families: list[str]
    totals: list[float]
    nets_to_zero: bool
    upgraded_from_seq: int | None = None
    note: str = ""


def net_residuals(residuals: list[FamilyResidual], *, min_families: int = 2,
                   zero_epsilon: float = 0.01) -> list[Correlation]:
    """Groups residuals by day, correlates across families. A day carrying
    unexplained amounts in >=min_families families is a candidate escalation
    unless the amounts net to (near) zero (e.g. the card-swap-netting days,
    which resolve as a hypothesis, not an escalation)."""
    by_day: dict[str, list[FamilyResidual]] = {}
    for r in residuals:
        by_day.setdefault(r.day, []).append(r)

    out = []
    for day, items in sorted(by_day.items()):
        families = sorted({i.family for i in items})
        if len(families) < min_families:
            continue
        total = round(sum(i.diff for i in items), 2)
        out.append(Correlation(
            days=[day], families=families,
            totals=[round(i.diff, 2) for i in items],
            nets_to_zero=abs(total) <= zero_epsilon,
        ))
    return out


def merge_day_pair(existing: list[Correlation], new: Correlation, *,
                    existing_seq_by_days: dict[tuple, int]) -> tuple[Correlation, int | None]:
    """Sim finding 6: a second net_residuals pass on a day (or day-set)
    already carrying a correlation must emit an explicitly-linked UPGRADE,
    never an independent duplicate row. `existing_seq_by_days` maps a
    days-tuple to its prior findings_log seq (the orchestrator's job to
    maintain); this function decides whether `new` upgrades a prior entry
    and returns (correlation-with-upgrade-link, prior_seq or None)."""
    key = tuple(sorted(new.days))
    prior_seq = existing_seq_by_days.get(key)
    if prior_seq is not None:
        new.upgraded_from_seq = prior_seq
        new.note = (f"Upgraded from seq{prior_seq} now that "
                    f"{'/'.join(new.families)} has reported.")
    return new, prior_seq
