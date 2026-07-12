"""Measure Registry — closed vocabulary Sub-C assigns from, versioned static
JSON, selected per case by (mode, registry_version). Ported from p2b's
position_registry (backend/archive/p2b-transaction-categorization/categorize/registry.py),
re-keyed to (mode, version) resolution and the new kind/normal_side fields
(p3-spec.md §1).

Never generated, never agent-writable — a gap is a flag; a human versions the
registry (p3-task.md §1, non-goal "No registry growth by agents").
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

_DEFAULT_ROOT = Path(__file__).resolve().parents[3] / "input" / "registry"

_VALID_KINDS = {"monetary", "count"}


class RegistryError(Exception):
    """Unknown (mode, version) or a malformed registry file — loud, at case start."""


@dataclass
class Measure:
    path: str
    kind: str
    normal_side: str | None
    description: str


@dataclass
class Registry:
    registry_version: str
    mode: str
    measures: list[Measure]

    def paths(self) -> set[str]:
        return {m.path for m in self.measures}

    def is_leaf(self, path: str) -> bool:
        return path in self.paths()

    def kind_of(self, path: str) -> str | None:
        for m in self.measures:
            if m.path == path:
                return m.kind
        return None

    def as_prompt_text(self) -> str:
        return "\n".join(
            f"- {m.path} ({m.kind}): {m.description}" for m in self.measures
        )


def load_registry(mode: str, version: str, *, root: str | Path = _DEFAULT_ROOT) -> Registry:
    path = Path(root) / f"{version}.json"
    if not path.exists():
        raise RegistryError(
            f"unknown registry (mode={mode!r}, registry_version={version!r}): "
            f"no file at {path}"
        )
    data = json.loads(path.read_text())

    if data.get("mode") != mode or data.get("registry_version") != version:
        raise RegistryError(
            f"registry file {path} declares (mode={data.get('mode')!r}, "
            f"registry_version={data.get('registry_version')!r}), "
            f"expected (mode={mode!r}, registry_version={version!r})"
        )

    measures = []
    for m in data.get("measures", []):
        kind = m.get("kind")
        if kind not in _VALID_KINDS:
            raise RegistryError(
                f"{path}: measure {m.get('path')!r} has invalid kind {kind!r} "
                f"(expected one of {sorted(_VALID_KINDS)})"
            )
        measures.append(Measure(
            path=m["path"], kind=kind,
            normal_side=m.get("normal_side"), description=m.get("description", ""),
        ))

    return Registry(registry_version=data["registry_version"], mode=data["mode"], measures=measures)
