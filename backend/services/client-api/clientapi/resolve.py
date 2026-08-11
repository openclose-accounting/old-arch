"""Artifact path resolution + freshness token.

This is the only module that knows where pipeline files live on disk. Every
fallback chain lives here (client-design.md's ownership seam: joins.py and
api.py get paths only from this module, never hand-coded).
"""
from __future__ import annotations

import json
import os
from pathlib import Path

# name -> fallback chain, tried in order, first existing path wins.
#
# The OLD (pre-flip) p3-categorization / p4-reconciliation output used to
# live at cases/<id>/p3/ and cases/<id>/p4/ directly. Since cases/<id>/p3/
# is now the NEW p3-recon session tree (session-<N>/ dirs), old output gets
# archived to cases/<id>/archive/p3/ + archive/p4/ as part of adopting a
# case into the new layout — but that's a per-case migration, not atomic
# across every case directory, so both locations are tried: archive/ first
# (the migrated shape), falling back to the old flat path (a case that
# hasn't been touched yet, e.g. mike-a-2024).
_FALLBACKS: dict[str, tuple[str, ...]] = {
    "case": ("p2a2/0_case.json",),
    "folded_shape": ("p2a2/5_folded_shape.json", "p2a2/4_folded_shape.json"),
    "pattern_decisions": ("archive/p3/4_pattern_decisions.json", "p3/4_pattern_decisions.json"),
    "repair_hints": ("archive/p3/2_repair_hints.json", "p3/2_repair_hints.json"),
    "repair_suggestions": ("archive/p3/5_repair_suggestions.json", "p3/5_repair_suggestions.json"),
    "case_all_transactions": (
        "archive/p4/7_case_all_transactions.json",
        "archive/p3/6_case_all_transactions.json",
        "archive/p3/4_case_all_transactions.json",
        "p4/7_case_all_transactions.json",
        "p3/6_case_all_transactions.json",
        "p3/4_case_all_transactions.json",
    ),
    "fact_table": ("archive/p4/1_fact_table.json", "p4/1_fact_table.json"),
    "tie_plan": ("archive/p4/3_tie_plan.json", "p4/3_tie_plan.json"),
    "tie_results": ("archive/p4/4_tie_results.json", "p4/4_tie_results.json"),
    "exceptions": ("archive/p4/5_exceptions.json", "p4/5_exceptions.json"),
    "outcome_maps": ("archive/p4/6_outcome_maps.json", "p4/6_outcome_maps.json"),
    "recon_report": ("archive/p4/7_recon_report.json", "p4/7_recon_report.json"),
    "p2a2_identity": ("p2a2/1_records.json",),
    "p2a2_dims": ("p2a2/2_records_dims.json",),
    "p2a2_value": ("p2a2/3_records_values.json",),
}

# Artifacts read by Join 1 (patterns) + Join 2 (record map).
_JOIN_1_2_ARTIFACTS = (
    "folded_shape",
    "pattern_decisions",
    "repair_hints",
    "repair_suggestions",
    "case_all_transactions",
    "fact_table",
)

# Artifacts read by Join 3 (ties/exceptions) — absent entirely until p4 has
# run, same "absent is a state, not an error" rule fact_table already uses.
_JOIN_3_ARTIFACTS = (
    "tie_plan",
    "tie_results",
    "exceptions",
    "outcome_maps",
    "recon_report",
)

# Artifacts Join 4 (the journey's reverse indexes) reads beyond 1-3's own —
# p2a2's per-record files, used only for the journey's identity/dims/value
# stage cards (join2 already has final-state dims/value; these are the
# earlier-stage snapshots the journey shows to prove *when* they landed).
_JOIN_4_ARTIFACTS = (
    "p2a2_identity",
    "p2a2_dims",
    "p2a2_value",
)

_FRESHNESS_ARTIFACTS = _JOIN_1_2_ARTIFACTS + _JOIN_3_ARTIFACTS + _JOIN_4_ARTIFACTS


CASES_ROOT_ENV = "TAX_CASES_ROOT"

# Where the versioned config (registry/, tie_catalogue/) lives, relative to
# the repo root. One constant so the walk-up and the joins cannot disagree.
#
# `backend/contracts/`, not `tests/fixtures/input/`, as of 2026-08-11: these two files are
# shipped configuration — `case_metadata` snapshots five columns out of them on every case
# — and a service cannot take a test-fixture directory as its source of truth. That was the
# blocker behind `POST /cases`'s 501. `contracts.config` is the loader; this module still
# resolves PATHS for the disk-era callers below.
CONFIG_REL = Path("backend") / "contracts"


def find_cases_root(start: Path | None = None) -> Path:
    """Return the directory that CONTAINS a `cases/` directory.

    `TAX_CASES_ROOT` overrides the walk-up. The override exists because the
    walk-up hardcodes a repo shape: it can only ever find the one `cases/` that
    happens to sit above this file, so a caller with the tree somewhere else —
    the test suite, which reads `tests/fixtures/cases/` — had no way to say so
    without a monkeypatch. Same rule as `Workspace`'s root and `PgStore`'s pool:
    the root is injected, never assumed.

    Set it to the PARENT of `cases/`, not to `cases/` itself, matching what the
    walk-up returns and what every caller then joins `"cases"` onto.
    """
    override = os.environ.get(CASES_ROOT_ENV)
    if override:
        root = Path(override).resolve()
        if not (root / "cases").is_dir():
            raise FileNotFoundError(
                f"{CASES_ROOT_ENV}={override} has no cases/ directory "
                f"(it should be the PARENT of cases/, not cases/ itself)"
            )
        return root
    here = (start or Path(__file__)).resolve()
    for candidate in (here, *here.parents):
        if (candidate / "cases").is_dir():
            return candidate
    raise FileNotFoundError(f"no cases/ directory found above {here}")


def find_repo_root(start: Path | None = None) -> Path:
    """Return the directory that contains the versioned config
    (`backend/contracts/registry/`, `backend/contracts/tie_catalogue/`).

    Separate from `find_cases_root()` because the two are no longer the same
    directory. Case data can be a detached copy, and the config lives under
    `backend/contracts/` — resolving config off the *cases* root worked only
    while both happened to sit side by side at the repo root.

    Returns the REPO root; callers join `CONFIG_REL` onto it.
    """
    here = (start or Path(__file__)).resolve()
    for candidate in (here, *here.parents):
        if (candidate / CONFIG_REL).is_dir():
            return candidate
    raise FileNotFoundError(f"no {CONFIG_REL}/ directory found above {here}")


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


def _p4_dir(case_dir: Path) -> Path | None:
    """archive/p4/ (migrated case) or p4/ (not yet migrated), whichever
    exists — see _FALLBACKS' comment on the archive/ migration."""
    for candidate in (case_dir / "archive" / "p4", case_dir / "p4"):
        if candidate.is_dir():
            return candidate
    return None


def resolve_graphs(case_dir: Path) -> list[Path]:
    """Every per-file derivation graph under p4/ (Join 3 input, later phase)."""
    p4 = _p4_dir(case_dir)
    if p4 is None:
        return []
    return sorted(p4.glob("2_derivation_graph_*.json"))


def resolve_p1_result(case_dir: Path, source_file_name: str) -> Path | None:
    """`p1/r_<file-stem>/3_result.json` — p1 predates transaction_ids, so the
    journey looks this up by provenance (source_file_name), not by id, then
    matches source_tab + source_cell within it (audit-ui-shared.md's source
    table)."""
    stem = source_file_name.rsplit(".", 1)[0]
    path = case_dir / "p1" / f"r_{stem}" / "3_result.json"
    return path if path.exists() else None


def resolve_planner_run(case_dir: Path) -> Path | None:
    """The tie planner's single dispatch/transcript dir, `p4/3_run/` — one
    per case, distinct from Sub-R's per-exception-cluster `6_runs/R-n/`."""
    p4 = _p4_dir(case_dir)
    if p4 is None:
        return None
    run_dir = p4 / "3_run"
    return run_dir if run_dir.is_dir() else None


def resolve_run_session(case_dir: Path, r_id: str) -> Path | None:
    """One Sub-R session dir, `p4/6_runs/<r_id>/`."""
    p4 = _p4_dir(case_dir)
    if p4 is None:
        return None
    run_dir = p4 / "6_runs" / r_id
    return run_dir if run_dir.is_dir() else None


def resolve_run_sessions(case_dir: Path) -> list[Path]:
    """Every Sub-R session dir under `p4/6_runs/` — includes stale ones from
    prior reruns; callers decide which are current (design §Freshness's
    stale-session guard: current state comes from `6_outcome_maps.json` +
    `5_exceptions.json`, never by enumerating this directory as ground
    truth)."""
    p4 = _p4_dir(case_dir)
    if p4 is None:
        return []
    runs_dir = p4 / "6_runs"
    if not runs_dir.is_dir():
        return []
    return sorted(p for p in runs_dir.iterdir() if p.is_dir())


def resolve_registry(case_dir: Path, root: Path | None = None) -> Path:
    """case.json's registry_version -> backend/contracts/registry/<version>.json.

    `root` defaults to the real repo root (resolved from this module's own
    location, not from `case_dir`) since the registry always lives
    there even when `case_dir` is a detached copy (e.g. a test fixture)."""
    root = root or find_repo_root()
    case_path = resolve_artifact(case_dir, "case")
    if case_path is None:
        raise FileNotFoundError(f"no case.json under {case_dir}")
    case = json.loads(case_path.read_text())
    version = case["registry_version"]
    registry_path = root / CONFIG_REL / "registry" / f"{version}.json"
    if not registry_path.exists():
        raise FileNotFoundError(f"registry {version!r} not found at {registry_path}")
    return registry_path


def resolve_tie_catalogue(root: Path | None = None) -> Path:
    """`backend/contracts/tie_catalogue/<version>.json` — unlike the measure registry,
    case.json carries no per-case tie_catalogue_version field (there's only
    ever been one catalogue version so far), so this takes the
    highest-numbered file present rather than a case-pinned version."""
    root = root or find_repo_root()
    catalogue_dir = root / CONFIG_REL / "tie_catalogue"
    candidates = sorted(catalogue_dir.glob("*.json"))
    if not candidates:
        raise FileNotFoundError(f"no tie catalogue found under {catalogue_dir}")
    return candidates[-1]


def freshness_token(case_dir: Path) -> tuple:
    """mtimes of every artifact Join 1 + Join 2 + Join 3 resolved to
    something, plus every per-file derivation graph, sorted for determinism.
    A changed token means a source file changed; callers (joins.py/recon.py)
    drop their memo on this key. Deliberately excludes `6_runs/` (design
    §Freshness: current state comes from `6_outcome_maps.json` +
    `5_exceptions.json` only; run dirs are archive, resolved on demand)."""
    stamps = []
    for name in sorted(_FRESHNESS_ARTIFACTS):
        path = resolve_artifact(case_dir, name)
        if path is not None:
            stamps.append((name, path.stat().st_mtime_ns))
    for graph_path in resolve_graphs(case_dir):
        stamps.append((graph_path.name, graph_path.stat().st_mtime_ns))
    return tuple(stamps)
