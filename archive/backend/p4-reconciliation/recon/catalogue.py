"""Tie Catalogue — the closed, versioned library of standard accounting
relationships (p4-spec.md §3, p4-design.md's catalogue.py entry). Loaded by
version the same way p3's registry.py loads a measure registry: checked-in
config, never generated, never agent-writable — a relationship gap surfaces
as unmatched_measures, not a new catalogue entry (p4-task.md's scope fence).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

_DEFAULT_ROOT = Path(__file__).resolve().parents[4] / "input" / "tie_catalogue"


class CatalogueError(Exception):
    """Unknown catalogue version or a malformed catalogue file — loud, at case start."""


@dataclass
class TolerancePolicy:
    name: str
    kind: str
    params: dict = field(default_factory=dict)


@dataclass
class TieType:
    tie_type: str
    description: str
    default_align_on: list[str]
    default_tolerance: str
    lhs_measure_prefixes: list[str] = field(default_factory=list)
    rhs_measure_prefixes: list[str] = field(default_factory=list)
    rhs_measures: list[str] | None = None
    lhs_agg: str | None = None
    rhs_period_shift_days: int = 0


@dataclass
class Catalogue:
    catalogue_version: str
    tie_types: list[TieType]
    tolerance_policies: dict[str, TolerancePolicy]

    def tolerance(self, name: str) -> TolerancePolicy:
        if name not in self.tolerance_policies:
            raise CatalogueError(f"unknown tolerance policy {name!r}")
        return self.tolerance_policies[name]

    def as_prompt_text(self) -> str:
        lines = []
        for t in self.tie_types:
            lines.append(
                f"- {t.tie_type}: {t.description} "
                f"(default_align_on={t.default_align_on}, default_tolerance={t.default_tolerance})"
            )
        return "\n".join(lines)


def load_catalogue(version: str, *, root: str | Path = _DEFAULT_ROOT) -> Catalogue:
    path = Path(root) / f"{version}.json"
    if not path.exists():
        raise CatalogueError(f"unknown tie catalogue version {version!r}: no file at {path}")
    data = json.loads(path.read_text())

    if data.get("catalogue_version") != version:
        raise CatalogueError(
            f"catalogue file {path} declares catalogue_version="
            f"{data.get('catalogue_version')!r}, expected {version!r}"
        )

    policies = {}
    for name, p in data.get("tolerance_policies", {}).items():
        kind = p.get("kind")
        if not kind:
            raise CatalogueError(f"{path}: tolerance policy {name!r} missing 'kind'")
        params = {k: v for k, v in p.items() if k != "kind"}
        policies[name] = TolerancePolicy(name=name, kind=kind, params=params)

    tie_types = []
    for t in data.get("tie_types", []):
        tolerance_name = t.get("default_tolerance")
        if tolerance_name not in policies:
            raise CatalogueError(
                f"{path}: tie_type {t.get('tie_type')!r} references unknown "
                f"tolerance policy {tolerance_name!r}"
            )
        tie_types.append(TieType(
            tie_type=t["tie_type"],
            description=t.get("description", ""),
            default_align_on=list(t.get("default_align_on", [])),
            default_tolerance=tolerance_name,
            lhs_measure_prefixes=list(t.get("lhs_measure_prefixes", [])),
            rhs_measure_prefixes=list(t.get("rhs_measure_prefixes", [])),
            rhs_measures=list(t["rhs_measures"]) if "rhs_measures" in t else None,
            lhs_agg=t.get("lhs_agg"),
            rhs_period_shift_days=int(t.get("rhs_period_shift_days", 0)),
        ))

    return Catalogue(
        catalogue_version=data["catalogue_version"],
        tie_types=tie_types,
        tolerance_policies=policies,
    )
