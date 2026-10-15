"""config.py — the versioned measure registry, and the one loader.

The registry IS the shipped configuration: `case_metadata` snapshots two columns
straight out of it (`registry_version`, `measures`), and p3 reconciles against the same
measures. It lives here, beside the dataclasses that describe the rest of the contract,
because `backend/contracts/` is what the running services already import.

It used to live under `tests/fixtures/input/`, which is why `POST /cases` was a 501: a
service cannot read a test fixture directory as its source of truth for what ships to a
tenant. Moving it was the fix, and this module is the single reader — `seed_dev` and
the case-creation route both come through here rather than each joining its own path
onto a repo root it computed differently.

A catalogue of fixed tie types once sat beside the registry. The current code does not
read it; reconciliation settings are supplied by each relationship.

The version IS the filename. That keeps "which registry produced this case" answerable
from the `registry_version` column alone, with no lookup table: `acct-1.0` is
`registry/acct-1.0.json`, permanently. Superseding a version means adding a file, never
editing one — every case that snapshotted the old one keeps describing what it actually
ran against.
"""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
REGISTRY_DIR = HERE / "registry"

# Every field `case_metadata` snapshots from config. Named here so the creation path
# cannot quietly drift from `seed_dev.build_case_metadata`.
REGISTRY_FIELDS = ("registry_version", "measures")

# Non-secret runtime defaults. Keep deployment secrets in environment variables,
# but keep provider choice and safety limits in code so every caller uses one
# predictable OpenAI path instead of inventing its own endpoint/model settings.
OPENAI_BASE_URL = "https://api.openai.com/v1"
OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "gpt-6-luna")
OPENAI_TIMEOUT_SECONDS = 300.0
OPENAI_RETRIES = 6
OPENAI_BACKOFF_BASE_SECONDS = 2.0
OPENAI_BACKOFF_CAP_SECONDS = 60.0
REDUCTO_TIMEOUT_SECONDS = 180.0
P1_SNAPSHOT_CHAR_CAP = 20_000
P1_SNAPSHOT_MERGE_CAP = 40

# PDF extraction is selected in one place. Deterministic extraction is the
# safe local/test default; production can opt into Reducto explicitly by
# setting REDUCTO_API_KEY or OPEN_CLOSE_PDF_EXTRACTION_ENGINE=reducto.
PDF_EXTRACTION_ENGINE = "deterministic"


def pdf_extraction_engine() -> str:
    """Return the explicit PDF provider without silently hiding failures."""
    configured = os.environ.get("OPEN_CLOSE_PDF_EXTRACTION_ENGINE", "").strip().lower()
    if configured:
        if configured not in {"deterministic", "reducto", "vlm", "fireworks", "auto"}:
            raise ConfigError(f"unsupported PDF extraction engine: {configured!r}")
        return configured
    return "reducto" if os.environ.get("REDUCTO_API_KEY") else PDF_EXTRACTION_ENGINE


def read_env_file(path: str | Path) -> dict[str, str]:
    """Read simple KEY=VALUE configuration without adding a dotenv dependency."""
    env_path = Path(path)
    if not env_path.exists():
        return {}
    values: dict[str, str] = {}
    for raw in env_path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def load_repo_env(path: str | Path) -> None:
    """Load a repository environment file without overriding real env values."""
    for key, value in read_env_file(path).items():
        os.environ.setdefault(key, value)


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


def case_metadata_config(*, mode: str, registry_version: str | None = None) -> dict:
    """The `case_metadata` columns that come from config, assembled once.

    Every writer of a case row wants exactly this dict, which is why it is here and not
    inlined at each call site — `seed_dev.build_case_metadata` and `POST /cases` producing
    the same fields by two code paths is how the shapes drift.
    """
    registry = load_registry(registry_version or registry_version_for_mode(mode))
    return {
        "registry_version": registry["registry_version"],
        "measures": registry["measures"],
        # `catalogue_version` / `tolerance_policies` / `tie_types` are `not
        # null` on `case_metadata` for the tie-catalogue concept this
        # module's own docstring says is retired ("A tie_catalogue/ ... is
        # gone" — snapshotted into case_metadata and read by nothing). The
        # schema was never updated to drop the columns when the concept
        # was, so every case still has to satisfy NOT NULL for fields
        # nothing reads. These are honest "there is no such thing" values,
        # not invented data, until a migration drops the columns outright.
        "catalogue_version": "none",
        "tolerance_policies": {},
        "tie_types": [],
    }
