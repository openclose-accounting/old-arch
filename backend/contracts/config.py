"""config.py — the versioned measure registry and tie catalogue, and the one loader.

These two files ARE the shipped configuration: `case_metadata` snapshots five columns
straight out of them (`registry_version`, `measures`, `catalogue_version`,
`tolerance_policies`, `tie_types`), and p3 reconciles against the same measures. They live
here, beside the dataclasses that describe the rest of the contract, because
`backend/contracts/` is what the running services already import.

They used to live under `tests/fixtures/input/`, which is why `POST /cases` was a 501: a
service cannot read a test fixture directory as its source of truth for what ships to a
tenant. Moving them was the fix, and this module is the single reader — `seed_dev`,
`store/project.py` and the case-creation route all come through here rather than each
joining its own path onto a repo root it computed differently.

The version IS the filename. That keeps "which registry produced this case" answerable
from the `registry_version` column alone, with no lookup table: `acct-1.0` is
`registry/acct-1.0.json`, permanently. Superseding a version means adding a file, never
editing one — every case that snapshotted the old one keeps describing what it actually
ran against.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
REGISTRY_DIR = HERE / "registry"
CATALOGUE_DIR = HERE / "tie_catalogue"

# Every field `case_metadata` snapshots, split by which file owns it. Named here so the
# creation path cannot quietly drift from `seed_dev.build_case_metadata`.
REGISTRY_FIELDS = ("registry_version", "measures")
CATALOGUE_FIELDS = ("catalogue_version", "tolerance_policies", "tie_types")


class ConfigError(Exception):
    """An unknown version, or a file that does not carry what its name promises."""


def _read(path: Path, *, what: str, version: str) -> dict:
    if not path.exists():
        available = sorted(p.stem for p in path.parent.glob("*.json"))
        raise ConfigError(
            f"unknown {what} version {version!r}: no {path.name} in {path.parent}. "
            f"available: {available or 'none'}"
        )
    return json.loads(path.read_text())


@lru_cache(maxsize=None)
def load_registry(version: str) -> dict:
    """`registry/<version>.json`, checked against its own `registry_version`.

    Cached: these are immutable-by-convention files read on every case creation, and a
    version that changed under a running process would mean two cases claiming the same
    `registry_version` with different measures.
    """
    reg = _read(REGISTRY_DIR / f"{version}.json", what="registry", version=version)
    # The filename and the field must agree. If they can disagree then `registry_version`
    # on a case row stops identifying a file, which is the whole point of the convention.
    if reg.get("registry_version") != version:
        raise ConfigError(
            f"registry {version!r} declares registry_version="
            f"{reg.get('registry_version')!r} — filename and field must match"
        )
    missing = [f for f in REGISTRY_FIELDS if f not in reg]
    if missing:
        raise ConfigError(f"registry {version!r} is missing {missing}")
    return reg


@lru_cache(maxsize=None)
def load_catalogue(version: str | None = None) -> dict:
    """`tie_catalogue/<version>.json`; the highest version present when unpinned.

    Unpinned by default because no case has ever carried a per-case catalogue version —
    `resolve_tie_catalogue` takes the highest file for the same reason. The version that
    was actually used still lands in `case_metadata.catalogue_version`, so a case stays
    reproducible even though it did not pin one on the way in.
    """
    if version is None:
        candidates = sorted(CATALOGUE_DIR.glob("*.json"))
        if not candidates:
            raise ConfigError(f"no tie catalogue in {CATALOGUE_DIR}")
        version = candidates[-1].stem

    cat = _read(CATALOGUE_DIR / f"{version}.json", what="tie catalogue", version=version)
    if cat.get("catalogue_version") != version:
        raise ConfigError(
            f"tie catalogue {version!r} declares catalogue_version="
            f"{cat.get('catalogue_version')!r} — filename and field must match"
        )
    missing = [f for f in CATALOGUE_FIELDS if f not in cat]
    if missing:
        raise ConfigError(f"tie catalogue {version!r} is missing {missing}")
    return cat


def registry_version_for_mode(mode: str) -> str:
    """The registry a new `accounting` / `tax` case gets when the caller names no version.

    Highest version carrying that `mode`, so adding `acct-1.1.json` is all it takes to
    move new cases onto it — and existing rows, which snapshotted `acct-1.0`, do not move.
    `mode` is read from inside each file rather than parsed out of its name: the name is
    the version, and inferring semantics from it is how `acct` and `accounting` drift.
    """
    matches = sorted(
        p.stem for p in REGISTRY_DIR.glob("*.json")
        if json.loads(p.read_text()).get("mode") == mode
    )
    if not matches:
        raise ConfigError(f"no registry for mode {mode!r} in {REGISTRY_DIR}")
    return matches[-1]


def case_metadata_config(*, mode: str, registry_version: str | None = None,
                         catalogue_version: str | None = None) -> dict:
    """The five `case_metadata` columns that come from config, assembled once.

    Every writer of a case row wants exactly this dict, which is why it is here and not
    inlined at each call site — `seed_dev.build_case_metadata` and `POST /cases` producing
    the same five fields by two code paths is how the shapes drift.
    """
    registry = load_registry(registry_version or registry_version_for_mode(mode))
    catalogue = load_catalogue(catalogue_version)
    return {
        "registry_version": registry["registry_version"],
        "measures": registry["measures"],
        "catalogue_version": catalogue["catalogue_version"],
        "tolerance_policies": catalogue["tolerance_policies"],
        "tie_types": catalogue["tie_types"],
    }
