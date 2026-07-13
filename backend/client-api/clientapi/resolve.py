"""Artifact path resolution + freshness token.

This is the only module that knows where pipeline files live on disk. Every
fallback chain lives here (client-design.md's ownership seam: joins.py and
api.py get paths only from this module, never hand-coded).
"""
from __future__ import annotations

import json
from pathlib import Path

# name -> fallback chain, tried in order, first existing path wins.
_FALLBACKS: dict[str, tuple[str, ...]] = {
    "case": ("p2a2/0_case.json",),
    "folded_shape": ("p2a2/5_folded_shape.json", "p2a2/4_folded_shape.json"),
    "pattern_decisions": ("p3/4_pattern_decisions.json",),
    "repair_hints": ("p3/2_repair_hints.json",),
    "repair_suggestions": ("p3/5_repair_suggestions.json",),
    "case_all_transactions": (
        "p4/7_case_all_transactions.json",
        "p3/6_case_all_transactions.json",
        "p3/4_case_all_transactions.json",
    ),
    "fact_table": ("p4/1_fact_table.json",),
}

# Artifacts read by Join 1 (patterns) + Join 2 (record map) — the freshness
# token covers these. Extend when Join 3/4 land in later phases.
_JOIN_1_2_ARTIFACTS = (
    "folded_shape",
    "pattern_decisions",
    "repair_hints",
    "repair_suggestions",
    "case_all_transactions",
    "fact_table",
)


def find_cases_root(start: Path | None = None) -> Path:
    """Walk up from `start` (default: this file's location) until a `cases/`
    directory is found; return the repo root that contains it."""
    here = (start or Path(__file__)).resolve()
    for candidate in (here, *here.parents):
        if (candidate / "cases").is_dir():
            return candidate
    raise FileNotFoundError(f"no cases/ directory found above {here}")


def list_cases(root: Path | None = None) -> list[str]:
    root = root or find_cases_root()
    cases_dir = root / "cases"
    return sorted(p.name for p in cases_dir.iterdir() if p.is_dir())


def resolve_artifact(case_dir: Path, name: str) -> Path | None:
    """First existing path in `name`'s fallback chain, or None if none exist
    (e.g. `fact_table` is None whenever p4 hasn't run — that's not an error,
    callers decide what to do with an absent artifact)."""
    if name not in _FALLBACKS:
        raise KeyError(f"unknown artifact name: {name!r}")
    for rel in _FALLBACKS[name]:
        path = case_dir / rel
        if path.exists():
            return path
    return None


def resolve_graphs(case_dir: Path) -> list[Path]:
    """Every per-file derivation graph under p4/ (Join 3 input, later phase)."""
    p4 = case_dir / "p4"
    if not p4.is_dir():
        return []
    return sorted(p4.glob("2_derivation_graph_*.json"))


def resolve_registry(case_dir: Path, root: Path | None = None) -> Path:
    """case.json's registry_version -> input/registry/<version>.json.

    `root` defaults to the real repo root (resolved from this module's own
    location, not from `case_dir`) since `input/registry/` always lives
    there even when `case_dir` is a detached copy (e.g. a test fixture)."""
    root = root or find_cases_root()
    case_path = resolve_artifact(case_dir, "case")
    if case_path is None:
        raise FileNotFoundError(f"no case.json under {case_dir}")
    case = json.loads(case_path.read_text())
    version = case["registry_version"]
    registry_path = root / "input" / "registry" / f"{version}.json"
    if not registry_path.exists():
        raise FileNotFoundError(f"registry {version!r} not found at {registry_path}")
    return registry_path


def freshness_token(case_dir: Path) -> tuple:
    """mtimes of every artifact Join 1 + Join 2 resolved to something,
    sorted by artifact name for determinism. A changed token means a
    source file changed; callers (joins.py) drop their memo on this key."""
    stamps = []
    for name in sorted(_JOIN_1_2_ARTIFACTS):
        path = resolve_artifact(case_dir, name)
        if path is not None:
            stamps.append((name, path.stat().st_mtime_ns))
    return tuple(stamps)
