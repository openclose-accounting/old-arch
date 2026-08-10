"""pipeline — the pN stages as callable functions.

`run.py` at the repo root used to BE the pipeline: it knew every stage's input
paths, read the previous stage's output off disk, and called `run_and_persist`.
That made the stage boundary a filesystem path, which is why nothing but the
CLI could drive it — a harness holding a workbook in memory had no entry point.

This package is that entry point. `runner.run_pipeline()` passes each stage's
result to the next **in memory**, and persists to a `Workspace` only because
the intermediates are worth inspecting, not because the next stage needs them.

Scope is p1 and p2a2 — the two current stages. `p2a` (shape/board) and `p4`
(reconciliation, old numbering) are superseded and stay on the legacy path in
`run.py`; `backend/services/p3-reconciliation/` is a library the agent harness
imports, not a stage.

There are two backends for the same stage functions:

- `runner.py`   — against a `Workspace` (a directory). What the CLI uses.
- `db_runner.py` — against a `Store`. Workbook in from `case_workbooks`,
  artifacts out to Bucket 7. No `cases/<id>/` directory at any point, which is
  what lets a worker on another machine run a case.
"""

from .db_runner import (
    PipelineIOError,
    fetch_workbook,
    list_workbooks,
    put_workbook,
    run_case,
    run_p1_for_file,
    run_p2a2_for_case,
)
from .runner import PipelineResult, Workspace, p1_pair, run_p1, run_p2a2, run_pipeline

__all__ = [
    # stage functions
    "run_p1", "run_p2a2", "p1_pair",
    # directory-backed
    "Workspace", "PipelineResult", "run_pipeline",
    # database-backed
    "put_workbook", "fetch_workbook", "list_workbooks",
    "run_p1_for_file", "run_p2a2_for_case", "run_case", "PipelineIOError",
]
