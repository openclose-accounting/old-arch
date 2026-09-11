import os
import shutil
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
FIXTURES = REPO_ROOT / "tests" / "fixtures"
CASES_ROOT = FIXTURES / "cases"

# `resolve.find_cases_root()` otherwise walks up from clientapi/ hunting for a
# `cases/` directory, which only ever finds one at the repo root. The case tree
# now lives under tests/fixtures/, so point the resolver at it explicitly rather
# than relying on where the tree happens to sit. Set at import time: the app
# module reads it lazily, and every test in this package needs it.
os.environ.setdefault("TAX_CASES_ROOT", str(FIXTURES))


@pytest.fixture(autouse=True)
def _internal_caller():
    """Every test here is a call from the Next server, so the shared-secret
    check is satisfied by default. `test_internal_caller_*` in
    `test_routers.py` removes this to exercise the real check."""
    from clientapi import deps
    from clientapi.api import app

    app.dependency_overrides[deps.require_internal_caller] = lambda: None
    yield
    app.dependency_overrides.pop(deps.require_internal_caller, None)


@pytest.fixture
def chua_dir():
    return CASES_ROOT / "chua-a-2026-02"


@pytest.fixture
def mike_dir():
    return CASES_ROOT / "mike-a-2024"


@pytest.fixture
def no_p4_dir(tmp_path):
    """Synthesizes a 'p4 hasn't run yet' case: copies mike-a-2024's
    case.json/p1/p2a2/p3 into a tmp dir and omits p4/ entirely. Nothing
    committed to cases/ for this — the scenario only needs to exist for
    the duration of a test."""
    src = CASES_ROOT / "mike-a-2024"
    dest = tmp_path / "mike-a-2024-no-p4"
    dest.mkdir()
    shutil.copy2(src / "case.json", dest / "case.json")
    for phase in ("p1", "p2a2", "p3"):
        shutil.copytree(src / phase, dest / phase)
    return dest
