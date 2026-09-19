"""test_tools_pipeline.py — p1/p2a2 as callable tools.

p1 makes an LLM call per sheet, so the tests that would run it are covered by
its own suite; here the p1 path is exercised only for its guardrails and its
schema. `prepare_case` is deterministic and IS run for real, against the p1
output already on disk for chua-a-2026-02.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "harness"))

from orch.tools_pipeline import (  # noqa: E402
    PIPELINE_TOOL_NAMES,
    PipelineError,
    PipelineTools,
    dispatch,
    is_pipeline_tool,
    pipeline_tool_schemas,
)
from pipeline import Workspace  # noqa: E402

CASE_DIR = ROOT / "tests" / "fixtures" / "cases" / "chua-a-2026-02"


@pytest.fixture()
def case() -> dict:
    return json.loads((CASE_DIR / "case.json").read_text())


@pytest.fixture()
def workspace(tmp_path) -> Workspace:
    """A scratch copy of the case's p1 output — the real tree is never touched."""
    dest = tmp_path / "chua-a-2026-02" / "p1"
    shutil.copytree(CASE_DIR / "p1", dest)
    return Workspace(cases_root=tmp_path)


@pytest.fixture()
def tools(case, workspace) -> PipelineTools:
    return PipelineTools(case, workspace=workspace)


# ------------------------------------------------------------- the contract --

def test_tools_are_not_in_the_orchestrator_default_set():
    """Running an expensive, externally-side-effecting stage must be an
    explicit wiring decision, not a consequence of an import."""
    from orch.loop import all_tool_schemas

    default = {s["function"]["name"] for s in all_tool_schemas()}
    for name in PIPELINE_TOOL_NAMES:
        assert name not in default, f"{name} leaked into the orchestrator tool set"


def test_schemas_are_wellformed():
    schemas = pipeline_tool_schemas()
    assert {s["function"]["name"] for s in schemas} == set(PIPELINE_TOOL_NAMES)
    for s in schemas:
        fn = s["function"]
        assert s["type"] == "function"
        assert fn["description"].strip()
        assert fn["parameters"]["type"] == "object"
        for req in fn["parameters"]["required"]:
            assert req in fn["parameters"]["properties"], f"{fn['name']}: {req} not declared"


def test_expense_is_stated_in_the_description():
    """A model choosing between tools can only weigh cost it is told about."""
    d = next(s["function"]["description"] for s in pipeline_tool_schemas()
             if s["function"]["name"] == "extract_workbook")
    assert "LLM call per sheet" in d


def test_is_pipeline_tool():
    assert is_pipeline_tool("prepare_case")
    assert not is_pipeline_tool("get_case_overview")


# ---------------------------------------------------------------- behaviour --

def test_ingest_status_sees_existing_p1_output(tools: PipelineTools):
    st = tools.ingest_status()
    assert st["p1_missing"] == []
    assert len(st["p1_done"]) == 4
    assert st["ready_for_prepare_case"] is True
    assert st["p2a2_ran"] is False


def test_prepare_case_runs_for_real(tools: PipelineTools):
    out = tools.prepare_case()
    assert out["transactions"] == 4993
    assert len(out["files"]) == 4
    assert tools.ingest_status()["p2a2_ran"] is True


def test_prepare_case_refuses_when_p1_is_missing(case, tmp_path):
    """A case prepped from a partial extraction is worse than one that
    visibly did not prep."""
    tools = PipelineTools(case, workspace=Workspace(cases_root=tmp_path))
    with pytest.raises(PipelineError, match="run p1 first"):
        tools.prepare_case()


def test_extract_workbook_rejects_a_file_outside_the_manifest(tools: PipelineTools):
    """Guarded before any LLM call is made."""
    with pytest.raises(PipelineError, match="not in this case's manifest"):
        tools.extract_workbook(file="some-other-book.xlsx")


def test_dispatch_routes_by_tool_name(tools: PipelineTools):
    assert dispatch(tools, "ingest_status", {})["case_id"] == "chua-a-2026-02"
    with pytest.raises(PipelineError, match="unknown pipeline tool"):
        dispatch(tools, "extract_wokbook", {})


def test_workspace_root_is_injected_not_a_module_constant():
    src = (ROOT / "backend" / "harness" / "orch" / "tools_pipeline.py").read_text()
    for line in src.splitlines():
        if line.startswith(("CASES_ROOT", "ROOT =", "OUTPUT")):
            pytest.fail(f"module-level path constant: {line}")
