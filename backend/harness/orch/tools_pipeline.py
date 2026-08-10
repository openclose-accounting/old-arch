"""tools_pipeline.py — p1 and p2a2 as tools the harness can call.

`tools_read.py` reads artifacts and `tools_action.py` mutates orchestrator
state. This is the third kind: **it runs a pipeline stage**. Before this, the
only way to run p1 or p2a2 was the root `run.py` CLI, which reached each
stage's output off a well-known path — so nothing but a human at a terminal
could drive ingest.

Three properties that are not conveniences:

1. **The workspace is a constructor argument.** Same rule as `JsonStore`'s
   root and `PgStore`'s pool. There is no `CASES_ROOT` in this file.
2. **These write as `system`, never as an agent.** p1/p2a2 output is B1/B2 —
   `layout.py` allows only `system` there, and the canonical artifacts come
   from `store/project.py` afterwards, not from the stage directly. An agent
   *triggering* ingest is not an agent *authoring* case data.
3. **Its own registry.** These tools are NOT in the orchestrator's default set
   — `all_tool_schemas()` in `loop.py` is unchanged. Exposing an expensive,
   externally-side-effecting stage to a model is a decision that should be one
   explicit line at the wiring site, not a consequence of importing a module.

Cost, stated plainly: `extract_workbook` makes **one LLM call per sheet**
(`sheet_extractor/part2_snapshot.py`) and there is no no-API-key path. It is
minutes and real money per workbook, not a lookup.
"""

from __future__ import annotations

import sys
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[2]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from pipeline import Workspace, run_pipeline  # noqa: E402

_REGISTRY: dict[str, dict] = {}


def tool(name: str, description: str, params: dict | None = None,
         required: list[str] | None = None):
    """Bind a function to its OpenAI schema at the point of definition.

    Deliberately a copy of `tools_read.tool` rather than an import: sharing the
    decorator would share the *registry*, and these tools would silently join
    the orchestrator's tool set the moment anything imported this module.
    """
    def _wrap(fn):
        _REGISTRY[name] = {
            "fn_name": fn.__name__,
            "schema": {
                "type": "function",
                "function": {
                    "name": name,
                    "description": description,
                    "parameters": {"type": "object", "properties": params or {},
                                   "required": required or []},
                },
            },
        }
        return fn
    return _wrap


class PipelineError(Exception):
    """A stage could not run. Surfaced as a tool result, never as a plausible
    empty success — a case prepped from a failed extraction is worse than one
    that visibly did not prep."""


class PipelineTools:
    """Run ingest stages for one case.

    `case` is the parsed manifest (`case.json`); `workspace` is where the pN
    intermediates land. `store` is optional and unused today — it is the hook
    for projecting straight into a `Store` once `project.py`'s field mapping
    is reconciled (see the report on projection-vs-table divergence).
    """

    def __init__(self, case: dict, *, workspace: Workspace, store=None,
                 backend: str = "ai", echo_log: bool = False):
        self.case = case
        self.case_id = case["case_id"]
        self.workspace = workspace
        self.store = store
        self.backend = backend
        self.echo_log = echo_log
        self._last: dict = {}

    # ------------------------------------------------------------------ p1 --

    @tool("extract_workbook",
          "Run p1 (sheet extraction) on ONE workbook belonging to this case. "
          "EXPENSIVE: one LLM call per sheet, minutes per file. Returns a "
          "per-sheet summary — call get_case_overview afterwards for the "
          "projected result, not this. Run prepare_case once every workbook "
          "in the manifest has been extracted.",
          {"file": {"type": "string",
                    "description": "filename as it appears in the case manifest, "
                                   "e.g. chua-a-Sales-Summary-Feb'26.xlsx"},
           "sheets": {"type": "array", "items": {"type": "string"},
                      "description": "optional: extract only these sheets"}},
          ["file"])
    def extract_workbook(self, file: str, sheets: list[str] | None = None) -> dict:
        known = [e["file"] for e in self.case["files"]]
        if file not in known:
            raise PipelineError(
                f"{file!r} is not in this case's manifest — known: {', '.join(known)}"
            )
        res = run_pipeline(["p1"], case=self.case, files=[file], workspace=self.workspace,
                           backend=self.backend, sheets=sheets, echo_log=self.echo_log)
        record = res.p1[file] if file in res.p1 else next(iter(res.p1.values()))
        self._last.setdefault("p1", {})[file] = res.p1_outputs.get(record["file"])
        return {
            "file": record["file"],
            "backend": record["backend"],
            "sheets": [{"sheet": s["sheet"], "status": s.get("status"),
                        "tables": len(s.get("tables") or [])}
                       for s in record["sheets"]],
            "saved": str(res.out_dirs.get(f"p1:{record['file']}", "")),
        }

    # ---------------------------------------------------------------- p2a2 --

    @tool("prepare_case",
          "Run p2a2 (case prep) for this case: assemble every extracted "
          "workbook into records, dims, values and formula edges. Requires p1 "
          "output for EVERY file in the manifest — extract_workbook first. "
          "Deterministic, no LLM. Returns counts, not the records themselves.")
    def prepare_case(self) -> dict:
        try:
            res = run_pipeline(["p2a2"], case=self.case, workspace=self.workspace,
                               backend=self.backend, echo_log=self.echo_log)
        except FileNotFoundError as e:
            raise PipelineError(str(e)) from None
        cp = res.case_prep
        return {
            "case_id": self.case_id,
            "transactions": len(cp.case_all_transactions.get("records", [])),
            "formula_edges": len(cp.formula_edges.get("edges", [])),
            "files": sorted(res.p1_outputs),
            "saved": str(res.out_dirs.get("p2a2", "")),
        }

    # --------------------------------------------------------------- status --

    @tool("ingest_status",
          "Which workbooks in this case already have p1 output, and whether "
          "p2a2 has run. Cheap — reads the workspace, runs nothing.")
    def ingest_status(self) -> dict:
        wanted = [e["file"] for e in self.case["files"]]
        done, missing = [], []
        for f in wanted:
            d = self.workspace.p1_dir(self.case_id, f"r_{Path(f).stem}")
            (done if (d / "4_clean.json").exists() else missing).append(f)
        p2a2_dir = self.workspace.case_dir(self.case_id) / "p2a2"
        return {
            "case_id": self.case_id,
            "p1_done": done,
            "p1_missing": missing,
            "p2a2_ran": (p2a2_dir / "5_case_all_transactions.json").exists(),
            "ready_for_prepare_case": not missing,
        }


PIPELINE_TOOL_NAMES: tuple[str, ...] = tuple(_REGISTRY)


def pipeline_tool_schemas() -> list[dict]:
    """Opt-in. `loop.all_tool_schemas()` does NOT include these — add them at
    the wiring site if an agent should be able to trigger ingest."""
    return [e["schema"] for e in _REGISTRY.values()]


def is_pipeline_tool(name: str) -> bool:
    return name in _REGISTRY


def dispatch(tools: PipelineTools, name: str, args: dict):
    """Name -> bound method, for a caller routing a model's tool_call."""
    entry = _REGISTRY.get(name)
    if entry is None:
        raise PipelineError(f"unknown pipeline tool {name!r} — "
                            f"known: {', '.join(PIPELINE_TOOL_NAMES)}")
    return getattr(tools, entry["fn_name"])(**args)
