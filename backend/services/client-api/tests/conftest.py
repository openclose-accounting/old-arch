import shutil
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
CASES_ROOT = REPO_ROOT / "cases"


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
