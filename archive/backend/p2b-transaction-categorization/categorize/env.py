"""Tiny .env loader — stdlib only, no python-dotenv dependency.

Reads KEY=VALUE lines from the repo-root .env and populates os.environ (without
overwriting variables already set in the real environment). Call load_env()
once at startup, before anything reads the keys. Shared repo-root file (not
per-module like p1's), since p1 and p2b's AI backends read the same key names.
"""

from __future__ import annotations

import os
from pathlib import Path

# categorize/env.py -> categorize -> p2b-transaction-categorization -> backend -> tax root
_ROOT = Path(__file__).resolve().parents[3]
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
