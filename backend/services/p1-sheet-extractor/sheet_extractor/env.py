"""Tiny .env loader — stdlib only, no python-dotenv dependency.

Reads KEY=VALUE lines from the repo-root .env and populates os.environ
(without overwriting variables already set in the real environment). Call load_env()
once at startup, before anything reads the keys. Shared repo-root file (not
per-module) — every other subproject's loader reads the same location.
"""

from __future__ import annotations

import os
from pathlib import Path

# sheet_extractor/env.py -> sheet_extractor -> p1-sheet-extractor -> backend -> tax root
_ROOT = Path(__file__).resolve().parents[4]
_DEFAULT = _ROOT / ".env"


def load_env(path: str | Path = _DEFAULT) -> None:
    p = Path(path)
    if not p.exists():
        return
    for raw in p.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        # real environment wins over .env
        os.environ.setdefault(key, val)
