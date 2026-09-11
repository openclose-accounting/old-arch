"""conftest.py — shares `backend/store/tests/conftest.py`'s `dsn`/`pool`
fixtures (the throwaway Postgres container) with this directory, so
`test_phase0.py`'s `pg`-parametrised cases can use them without a second
container-management implementation."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

from store.tests.conftest import dsn, pool  # noqa: F401,E402
