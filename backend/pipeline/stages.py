"""Pure P1/P2A2 stage calls shared by the database pipeline.

Persistence and job ownership belong to ``db_runner``. This module only adapts
the service stages and returns their in-memory results.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Callable

_BACKEND = Path(__file__).resolve().parents[1]
for _stage in ("p1-sheet-extractor", "p2a2-case-prep"):
    _path = str(_BACKEND / "services" / _stage)
    if _path not in sys.path:
        sys.path.insert(0, _path)


def run_p1(
    path: str | Path,
    *,
    backend: str = "openai",
    sheets: list[str] | None = None,
    formatted: bool = False,
    echo_log: bool = True,
    cancel_check: Callable[[], bool] | None = None,
) -> dict:
    """Extract one workbook without persisting anything."""
    from sheet_extractor import pipeline

    return pipeline.run(
        str(path),
        backend=backend,
        sheets=sheets,
        formatted=formatted,
        echo_log=echo_log,
        cancel_check=cancel_check,
    )


def p1_pair(record: dict) -> tuple[dict, dict]:
    """Return the cleaned and executed P1 phases consumed by P2A2."""
    from sheet_extractor import pipeline

    phases = pipeline.phases(record)
    return phases["4_clean"], phases["3_result"]


def run_p2a2(case: dict, p1_outputs: dict) -> tuple[Any, dict]:
    """Run deterministic case preparation against in-memory P1 output."""
    from case_prep import pipeline

    return pipeline.run(case, p1_outputs)
