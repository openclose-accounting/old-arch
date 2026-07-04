"""Position Registry — Schedule E + Schedule C lines, versioned static JSON.

Every Sub-A sees the entire registry, every dispatch — no per-dispatch
narrowing (p2b-spec.md §Position Registry). If nothing fits, Sub-A flags
flag_type: "other" rather than inventing a leaf.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

_DEFAULT = Path(__file__).resolve().parent.parent / "data" / "position_registry.json"


@dataclass
class PositionEntry:
    path: str
    form_line: str
    description: str


@dataclass
class Registry:
    version: int
    positions: list[PositionEntry]

    def paths(self) -> set[str]:
        return {p.path for p in self.positions}

    def is_leaf(self, path: str) -> bool:
        return path in self.paths()

    def as_prompt_text(self) -> str:
        return "\n".join(
            f"- {p.path} ({p.form_line}): {p.description}" for p in self.positions
        )


def load_registry(path: str | Path = _DEFAULT) -> Registry:
    data = json.loads(Path(path).read_text())
    positions = [PositionEntry(**p) for p in data["positions"]]
    return Registry(version=data["version"], positions=positions)
