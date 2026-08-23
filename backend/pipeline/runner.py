"""runner.py — p1 and p2a2 as functions, with the workspace injected.

Two rules here, both carried over from `store/json_store.py`:

1. **The root is a constructor argument.** `Workspace` holds it; there is no
   module-level `CASES_ROOT` in this file. The four stage modules each still
   define one as a *default*, which is why a harness could never point them
   somewhere else without patching a module global.
2. **Compute and persist are separate calls.** `run_p1`/`run_p2a2` return
   results; `Workspace.save_*` writes them. A caller that wants neither disk
   nor a `Workspace` passes `workspace=None` and gets everything in memory.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

_BACKEND = Path(__file__).resolve().parents[1]
for _stage in ("p1-sheet-extractor", "p2a2-case-prep"):
    _p = str(_BACKEND / "services" / _stage)
    if _p not in sys.path:
        sys.path.insert(0, _p)


@dataclass
class Workspace:
    """Where pN intermediates live. Injected, never assumed.

    These files are inspection artifacts, not the system of record — the
    canonical artifacts are whatever `store/project.py` projects into a
    `Store`. Keeping them is what makes a failed stage debuggable.
    """

    cases_root: Path

    def __post_init__(self) -> None:
        self.cases_root = Path(self.cases_root)

    def case_dir(self, case_id: str) -> Path:
        return self.cases_root / case_id

    def p1_dir(self, case_id: str, dir_name: str) -> Path:
        return self.case_dir(case_id) / "p1" / dir_name

    # -- p1 ------------------------------------------------------------------

    def save_p1(self, case_id: str, record: dict) -> Path:
        from sheet_extractor import pipeline as p1

        out = self.p1_dir(case_id, record["dir_name"])
        p1.persist(record, out)
        return out

    def load_p1_outputs(self, case_id: str, files: list[str]) -> dict[str, tuple[dict, dict]]:
        """`{filename: (4_clean, 3_result)}` — what p2a2 consumes.

        Only used for a p2a2 run whose p1 did NOT happen in this process. When
        both stages run together the pair is passed straight through and this
        never touches the disk.
        """
        out: dict[str, tuple[dict, dict]] = {}
        for name in files:
            d = self.p1_dir(case_id, f"r_{Path(name).stem}")
            clean, result = d / "4_clean.json", d / "3_result.json"
            if not clean.exists() or not result.exists():
                raise FileNotFoundError(
                    f"no p1 output for {name!r} — run p1 first "
                    f"(expected {d}/4_clean.json + 3_result.json)"
                )
            out[name] = (json.loads(clean.read_text()), json.loads(result.read_text()))
        return out

    # -- p2a2 ----------------------------------------------------------------

    def save_p2a2(self, case: dict, p1_outputs: dict) -> Path:
        from case_prep import pipeline as p2a2

        return p2a2.run_and_persist(case, p1_outputs, cases_root=self.cases_root)


@dataclass
class PipelineResult:
    """Everything the run produced, in memory. `out_dirs` is where any of it
    was also written — empty when the run was memory-only."""

    stages: list[str] = field(default_factory=list)
    p1: dict[str, dict] = field(default_factory=dict)      # filename -> p1 record
    p1_outputs: dict[str, tuple] = field(default_factory=dict)  # filename -> (clean, result)
    case_prep: Any = None
    case_prep_stages: dict | None = None
    out_dirs: dict[str, Path] = field(default_factory=dict)


# --------------------------------------------------------------- the stages --

def run_p1(path: str | Path, *, backend: str = "ai", sheets: list[str] | None = None,
           formatted: bool = False, echo_log: bool = True,
           cancel_check: Callable[[], bool] | None = None) -> dict:
    """Extract one workbook. Pure — writes nothing.

    Returns p1's record, including `_phases`; pair it with `Workspace.save_p1`
    to persist, or `p1_pair()` to get exactly what p2a2 wants.

    `cancel_check` passes straight through to `sheet_extractor.pipeline.run` —
    see its docstring for what "cancelled" means here (`ExtractionCancelled`,
    raised between sheets, nothing partial written).
    """
    from sheet_extractor import pipeline as p1

    return p1.run(str(path), backend=backend, sheets=sheets, formatted=formatted,
                  echo_log=echo_log, cancel_check=cancel_check)


def p1_pair(record: dict) -> tuple[dict, dict]:
    """`(4_clean, 3_result)` from a p1 record — p2a2's input contract, without
    the round-trip through `cases/<id>/p1/r_<stem>/`."""
    from sheet_extractor import pipeline as p1

    ph = p1.phases(record)
    return ph["4_clean"], ph["3_result"]


def run_p2a2(case: dict, p1_outputs: dict) -> tuple[Any, dict]:
    """Case prep. Already pure upstream — re-exported so callers import one
    module rather than reaching into `backend/services/p2a2-case-prep/`."""
    from case_prep import pipeline as p2a2

    return p2a2.run(case, p1_outputs)


# -------------------------------------------------------------- the pipeline --

def run_pipeline(stages: list[str], *, case: dict | None = None,
                 files: list[str | Path] | None = None,
                 workspace: Workspace | None = None,
                 backend: str = "ai", sheets: list[str] | None = None,
                 formatted: bool = False, echo_log: bool = True,
                 persist: bool = True) -> PipelineResult:
    """Run p1 and/or p2a2, handing results between them in memory.

    `case` is the parsed case manifest (`case.json`). `files` are the workbooks
    for p1; when omitted they come from `case["files"]`.

    A stage that is *not* run has its input loaded from `workspace` — which
    preserves `run.py`'s "a stage you don't run is read back from its own last
    output" behaviour, without making that the only way stages can connect.
    """
    unknown = set(stages) - {"p1", "p2a2"}
    if unknown:
        raise ValueError(
            f"unknown stage(s): {', '.join(sorted(unknown))} — this runner covers "
            f"p1 and p2a2. p2a and p4 are superseded; see run.py's legacy path."
        )
    if persist and workspace is None:
        raise ValueError("persist=True needs a workspace; pass persist=False for memory-only")

    res = PipelineResult(stages=list(stages))
    case_id = case["case_id"] if case else None

    if "p1" in stages:
        targets = files if files is not None else [e["file"] for e in (case or {}).get("files", [])]
        if not targets:
            raise ValueError("p1 needs at least one file (pass files=, or a case with files[])")
        for f in targets:
            record = run_p1(f, backend=backend, sheets=sheets, formatted=formatted,
                            echo_log=echo_log)
            res.p1[record["file"]] = record
            res.p1_outputs[record["file"]] = p1_pair(record)
            if persist:
                res.out_dirs[f"p1:{record['file']}"] = workspace.save_p1(case_id, record)

    if "p2a2" in stages:
        if case is None:
            raise ValueError("p2a2 is case-keyed — pass the parsed case manifest")
        wanted = [e["file"] for e in case["files"]]
        missing = [f for f in wanted if f not in res.p1_outputs]
        if missing:
            # p1 did not run here for these — fall back to its last output.
            if workspace is None:
                raise ValueError(f"no p1 output in memory for {missing} and no workspace to load from")
            res.p1_outputs.update(workspace.load_p1_outputs(case_id, missing))
        ordered = {f: res.p1_outputs[f] for f in wanted}

        res.case_prep, res.case_prep_stages = run_p2a2(case, ordered)
        if persist:
            res.out_dirs["p2a2"] = workspace.save_p2a2(case, ordered)

    return res
