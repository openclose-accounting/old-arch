"""④ Read tools — the tests `notes/agent-task.md` ④ specifies, against the real
projected case.

Run: `python3 -m pytest backend/harness/orch/tests/test_tools_read.py -q`
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "harness"))

from orch import state as S  # noqa: E402
from orch.tools_read import (  # noqa: E402
    READ_TOOL_NAMES, ReadTools, is_read_tool, read_tool_schemas,
)
from orch.tests.case_seed import seed_case  # noqa: E402
from store.json_store import JsonStore  # noqa: E402
from store.refs import REF_TYPES, RESOLVERS, Reference, resolve  # noqa: E402

CASE = "chua-a-2026-02"


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    root = tmp_path_factory.mktemp("sandbox")
    store = JsonStore(root)
    seed_case(store, CASE)
    rep = None
    st = S.OrchState(case_id=CASE, session="session-1", answers_turn="turn-001")
    st.objectives = [S.Objective("obj-01", "reconcile the card family")]
    st.orch_plan = [S.Gap("gap-01", "obj-01", "card family")]
    st.tasks = [S.Task("task-001", "gap-01", 1)]
    tools = ReadTools(store, CASE, session="session-1", thread="turn-001", state=st)
    return store, tools, st, rep


@pytest.fixture()
def pristine(tmp_path):
    """`env` is module-scoped and other tests append attempts to it, which
    moves what "latest" means. A directory row folds the LATEST attempt, so
    this one reads the case exactly as projected."""
    store = JsonStore(tmp_path)
    seed_case(store, CASE)
    return ReadTools(store, CASE, session="session-1", thread="turn-001")


def test_every_ref_type_has_a_resolver():
    """①'s closure test, re-asserted here where the resolvers are defined. A
    Reference the orch is handed with no tool to follow it is a dead pointer."""
    missing = [rt for rt in REF_TYPES if rt not in RESOLVERS]
    assert not missing, f"no resolver for: {missing}"


def test_case_overview_counts_the_live_case(env):
    """The counts, against a case written in the LIVE shapes (`case_seed.py`).

    This replaces `test_case_overview_matches_projection`, which asserted the
    overview equalled what the legacy `store/project.py` wrote — 7
    `recon_data_definition` rows, an `ov["recons"]` key. Both went with the
    value-recon rewrite. The two append-note counts are the ones worth pinning:
    they read `pointed_at` / `note_type` until 2026-09-18, which no live note
    has, so on a real case they were always 0 and a flagged file never showed.
    """
    _, tools, _, _ = env
    ov = tools.case_overview()
    assert ov["relationships"] == {"total": 1, "by_phase": {"confirmed": 1}}
    assert ov["files"]["total"] == 3
    assert ov["files"]["with_append_note"] == 1, "the E22 note is on file-004"
    assert ov["append_notes"]["corrections"] == 1, "the E22 note is a correction"
    assert ov["transactions"]["rows"] == 4
    assert ov["questions"]["answered"] == 1


def test_case_overview_is_counts_only(env):
    """Every value is an integer or a dict of integers — a row leaking in here
    is what made case_navigation.md too heavy."""
    _, tools, _, _ = env
    ov = tools.case_overview()
    for key, val in ov.items():
        if key == "case_id":
            continue
        assert isinstance(val, (int, dict)), key
        if isinstance(val, dict):
            for k2, v2 in val.items():
                assert isinstance(v2, (int, dict)), f"{key}.{k2}"


def test_case_overview_has_no_section_argument():
    """A section argument would make the model name what it wants before it
    knows what is there — the thing it called an orientation tool to find out."""
    schema = next(s for s in read_tool_schemas()
                  if s["function"]["name"] == "case_overview")
    assert schema["function"]["parameters"]["properties"] == {}


def test_open_questions_unfiltered_by_entity(env):
    """A profiler question and an orchestrator question both appear. Filtering
    by entity would strand the profiler's forever."""
    store, tools, _, _ = env
    store.write("questions", {"id": "q-99", "text": "profiler asks", "status": "open"},
                case_id=CASE, by_entity="profiler", id="q-99")
    ids = {q["id"] for q in tools.get_open_questions()}
    assert {"q-02", "q-99"} <= ids
    assert "q-01" not in ids, "answered questions are not open"
    by_entity = {q["id"]: q["by_entity"] for q in tools.get_open_questions()}
    assert by_entity["q-99"] == "profiler"
    assert by_entity["q-02"] == "orchestrator"


def test_no_raw_cell_tool():
    """Bucket 1 is unreachable by the orch — the capability boundary that
    justifies the second agent layer existing at all."""
    for schema in read_tool_schemas():
        name = schema["function"]["name"]
        assert "cellstore" not in name
        assert not name.startswith("read_cell")
        assert name not in ("get_cell", "read_range", "get_sheet_values")


def test_cell_ref_resolves_to_a_descriptor_not_a_value(env):
    """`cell` must be followable — the closure test demands it — but it must
    not carry a value, or the quarantine is gone."""
    store, _, st, _ = env
    ctx = {"case_id": CASE, "session": "session-1", "thread": "turn-001", "state": st}
    out = resolve(Reference("cell", "file-004!SUMMARY!E22"), store=store, ctx=ctx)
    assert out["value"] is None
    assert out["file_id"] == "file-004" and out["cell"] == "E22"
    assert out["append_notes"], "the E22 append-note should be reachable from the cell ref"


def test_descriptions_carry_no_live_data():
    """A count in a description invalidates the whole cached prefix on every
    case edit (M-12)."""
    import re
    for schema in read_tool_schemas():
        desc = schema["function"]["description"]
        assert not re.search(r"\b\d{2,}\b", desc), f"{schema['function']['name']}: {desc}"


def test_tool_array_is_static_and_deduped():
    names = [s["function"]["name"] for s in read_tool_schemas()]
    assert len(names) == len(set(names)) == len(READ_TOOL_NAMES) == 22
    assert read_tool_schemas() == read_tool_schemas()


def test_catalogue_matches_tools_md():
    """Exactly the value-recon names (T13), no more and no fewer —
    `query_recons`/`get_recon`/`get_transaction_group`/`query_transaction_groups`
    read tables T1/T2 removed; `query_relationships`/`get_relationship`/
    `query_matches` replace them onto `file_relationship`/`recon_data`."""
    assert set(READ_TOOL_NAMES) == {
        "case_overview",
        "query_relationships", "get_relationship", "query_matches",
        "query_transactions", "get_transaction",
        "query_files", "get_file_profile", "get_append_notes",
        "get_case_metadata", "get_client_metadata",
        "get_recon_plan", "get_working_notes",
        "get_open_questions", "get_question",
        "get_chat_compaction", "get_findings_log",
        "get_defects", "get_prior_session_reports",
        "get_orch_plan", "get_orch_working_notes", "get_round_history",
    }


def test_results_carry_created_at_and_by_entity(env):
    """So anything the orch asserts traces to a record it actually read."""
    _, tools, _, _ = env
    for rec in (tools.get_file_profile("file-001"),
                tools.get_question("q-02"),
                tools.get_relationship("relationship-001")):
        assert rec.get("created_at"), rec
        assert rec.get("by_entity"), rec


def test_every_read_appends_to_fetched(env):
    """M-11 — via resolve(), not at the call site."""
    _, tools, st, _ = env
    st.fetched.clear()
    tools.get_relationship("relationship-001")
    tools.get_file_profile("file-002")
    tools.get_relationship("relationship-001")  # a repeat must not double-count
    assert [(f["ref_type"], f["ref_id"]) for f in st.fetched] == [
        ("file-relationship", "relationship-001"), ("file", "file-002")]
    assert all("outcome" in f for f in st.fetched), st.fetched


def test_fetched_outcome_tells_success_from_empty_from_error(env):
    """R-122 — the ledger entry must say what the read found, not just that a
    read happened, or the model has no way to tell a refusal from an empty
    result from success without re-fetching to find out."""
    _, tools, st, _ = env
    st.fetched.clear()
    tools.get_file_profile("file-002")
    outcome = next(f["outcome"] for f in st.fetched if f["ref_id"] == "file-002")
    assert outcome != "fetched" and "sheet" in outcome

    with pytest.raises(Exception):
        tools.get_question("no-such-question")
    assert not any(f["ref_id"] == "no-such-question" for f in st.fetched), (
        "a failed read must not be recorded as fetched"
    )


def test_resolve_records_value_hash_for_b2(env):
    """value_hash only for B2 (immutable — the record is its own value); full
    value for B3 (mutable state)."""
    store, _, st, _ = env
    ctx = {"case_id": CASE, "session": "session-1", "thread": "turn-001",
           "state": st, "fetched": []}
    # `recon` resolves to a MATCH now (`repo.get_match`); recon-001 is seeded.
    resolve(Reference("recon", "recon-001"), store=store, ctx=ctx)
    resolve(Reference("question", "q-02"), store=store, ctx=ctx)
    b2, b3 = ctx["fetched"]
    assert "value_hash" in b2 and "value" not in b2
    assert "value" in b3 and "value_hash" not in b3


def test_unresolvable_reference_returns_none_not_a_crash(env):
    store, _, st, _ = env
    ctx = {"case_id": CASE, "state": st}
    from store.refs import UnresolvableReference
    with pytest.raises(UnresolvableReference):
        resolve(Reference("recon", "recon-999"), store=store, ctx=ctx)


def test_findings_log_filters_by_ref(env):
    """Every reading of one record in order — what makes a disagreement
    inspectable."""
    _, tools, _, _ = env
    # The log's sources are relationship runs, working notes and append notes
    # (`findings.SOURCES`) — a relationship is what a run finding names.
    rows = tools.get_findings_log(ref_id="relationship-001")
    assert rows and all(r["ref"]["ref_id"] == "relationship-001" for r in rows)
    assert [r["seq"] for r in rows] == sorted(r["seq"] for r in rows)


def test_is_read_tool(env):
    assert is_read_tool("get_relationship")
    assert not is_read_tool("assign_task")
