"""Fixture-driven tests — mirror p2b-task.md's Tests checklist and
p2b-design.md's Edge cases list. Every test runs against backend="heuristic"
(or a hand-written agent_fn stub) — no network / ANTHROPIC_API_KEY needed.
Run: `python tests/test_pipeline.py` or `python -m pytest`.
"""

from __future__ import annotations

import dataclasses
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent          # p2b-transaction-categorization/
BACKEND = ROOT.parent                                   # backend/
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(BACKEND / "p2a-shape-board"))

from shape_board.pipeline import run as p2a_run          # noqa: E402

from categorize import harness, operator, pipeline        # noqa: E402


# ---------------------------------------------------------------------------
# Fixture — mirrors mike-a from p2b-spec.md / p2b-design.md's worked example
# ---------------------------------------------------------------------------

def _mike_a_clean(extra_expenses: dict | None = None, extra_misc: dict | None = None):
    expenses = {
        "Internet_and_TV": 60,
        "Insurance": 900,
        "Property_Taxes": 1200,
        "Lawn_Maint": 100,
        "Cleaning": 50,
    }
    expenses.update(extra_expenses or {})
    data = {
        "Income": {
            "INCOME": {
                "RENTAL_INCOME": 1000,
                "REAL_ESTATE_1099": 500,
                "SOCIAL_SECURITY": 200,
                "TOTAL": 1700,
            }
        },
        "Expenses": {
            "RENTAL_PROPERTY_EXPENSES": expenses,
        },
    }
    if extra_misc:
        data["Expenses"]["MISC"] = extra_misc
    return {"file": "mike-a.xlsx", "phase": "4_clean", "data": data}


def _fixture(**kwargs):
    shape, position_map, board = p2a_run(_mike_a_clean(**kwargs), "mike-a", 2024, "individual", "ID")
    return (
        dataclasses.asdict(shape),
        [dataclasses.asdict(r) for r in position_map],
        dataclasses.asdict(board),
    )


def _id_for(position_map: list[dict], path: str) -> str:
    for r in position_map:
        if r["source_infile_path"] == path:
            return r["transaction_id"]
    raise KeyError(path)


def _record_for(position_map: list[dict], path: str) -> dict:
    for r in position_map:
        if r["source_infile_path"] == path:
            return r
    raise KeyError(path)


def _tmp_workspace():
    return Path(tempfile.mkdtemp(prefix="p2b-workspace-"))


def _run(*args, **kwargs):
    """pipeline.run, but always in an isolated workspace unless the caller
    supplies its own — prevents tests from writing into (or reading stale
    memory from) the real backend/p2b-transaction-categorization/workspace/
    used by actual CLI runs. agent_id defaults to A-1/A-2 every run, so
    without this every test/run sharing those ids would see each other's
    leftover memory files."""
    kwargs.setdefault("workspace_root", _tmp_workspace())
    return pipeline.run(*args, **kwargs)


def _run_and_persist(*args, **kwargs):
    kwargs.setdefault("workspace_root", _tmp_workspace())
    kwargs.setdefault("output_root", Path(tempfile.mkdtemp(prefix="p2b-output-")))
    return pipeline.run_and_persist(*args, **kwargs)


# --- whole-group batch -------------------------------------------------------

def test_whole_group_batch_shared_value():
    shape, position_map, board = _fixture()
    board, position_map, _ = _run(shape, board, position_map, "mike-a", 2024, "individual", "ID",
                 backend="heuristic")
    lawn = _record_for(position_map, "RENTAL_PROPERTY_EXPENSES.Lawn_Maint")
    cleaning = _record_for(position_map, "RENTAL_PROPERTY_EXPENSES.Cleaning")
    assert lawn["board_position"] == cleaning["board_position"] == "schedule_e.expenses.other"
    assert lawn["flag_type"] is None and cleaning["flag_type"] is None


# --- clean assignment carries the full uniform object -----------------------

def test_clean_assignment_full_uniform_object():
    shape, position_map, board = _fixture()
    board, position_map, _ = _run(shape, board, position_map, "mike-a", 2024, "individual", "ID",
                 backend="heuristic")
    insurance = _record_for(position_map, "RENTAL_PROPERTY_EXPENSES.Insurance")
    assert insurance["board_position"] == "schedule_e.expenses.insurance"
    assert "flag_type" in insurance and insurance["flag_type"] is None
    assert "flag_description" in insurance and insurance["flag_description"] is None


# --- one child deviates from its parent group --------------------------------

def test_child_deviates_flags_requires_more_information():
    shape, position_map, board = _fixture()
    note_id = _id_for(position_map, "RENTAL_PROPERTY_EXPENSES.Internet_and_TV")
    client_notes = [{
        "note_id": "n-042", "applies_to": note_id,
        "info": "Internet and TV — personal/business split unconfirmed",
        "source": "intake", "created_at": "2024-11-02",
    }]
    board, position_map, _ = _run(shape, board, position_map, "mike-a", 2024, "individual", "ID",
                 backend="heuristic", client_notes=client_notes)
    internet = _record_for(position_map, "RENTAL_PROPERTY_EXPENSES.Internet_and_TV")
    assert internet["flag_type"] == "requires_more_information"
    # siblings still batch cleanly
    insurance = _record_for(position_map, "RENTAL_PROPERTY_EXPENSES.Insurance")
    assert insurance["flag_type"] is None
    assert insurance["board_position"] == "schedule_e.expenses.insurance"


# --- taxonomy gap -------------------------------------------------------------

def test_taxonomy_gap_flags_other():
    shape, position_map, board = _fixture(extra_misc={"Something_Unusual": 42})
    board, position_map, _ = _run(shape, board, position_map, "mike-a", 2024, "individual", "ID",
                 backend="heuristic")
    weird = _record_for(position_map, "MISC.Something_Unusual")
    assert weird["flag_type"] == "other"
    assert weird["board_position"] is None
    assert "flagged" in board["columns"]
    assert weird["transaction_id"] in board["columns"]["flagged"]


# --- concurrent clash --------------------------------------------------------

def test_concurrent_clash_holds_and_flags_conflict():
    shape, position_map, board = _fixture()
    path = "RENTAL_PROPERTY_EXPENSES.Insurance"
    tid = _id_for(position_map, path)

    board, position_map, held = operator.apply(
        {path: {"position": "schedule_e.expenses.insurance", "flag_type": None, "flag_description": None}},
        "A-1", "Expenses", board, position_map,
    )
    board, position_map, held = operator.apply(
        {path: {"position": "schedule_e.expenses.other", "flag_type": None, "flag_description": None}},
        "A-2", "Expenses", board, position_map, held=held,
    )
    record = _record_for(position_map, path)
    assert record["flag_type"] == "conflict"
    assert tid in held
    assert tid in board["columns"]["flagged"]


# --- self-report done but leaves a scoped id unresolved -> harness re-prompts

def test_self_report_done_but_unresolved_triggers_reprompt():
    shape, position_map, board = _fixture()
    calls = []

    def agent_fn(session, focus, memory_in):
        calls.append((focus, memory_in))
        paths = harness.paths_in_focus(focus)
        out = {}
        for path in paths:
            if path.endswith("Internet_and_TV") and "RENTAL_PROPERTY_EXPENSES.Insurance" in paths:
                continue  # omit on Expenses' first turn — self-reports "done" but leaves it unresolved
            out[path] = {"position": "schedule_e.expenses.other", "flag_type": None, "flag_description": None}
        return out, f"turn {len(calls)} memory"

    board, position_map, run_records = _run(
        shape, board, position_map, "mike-a", 2024, "individual", "ID",
        backend="heuristic", agent_fn=agent_fn,
    )
    expenses_record = next(r for r in run_records if r["packet"].input_range["sheet"] == "Expenses")
    assert len(expenses_record["transcript"]) == 2
    assert expenses_record["transcript"][1].reprompt_reason is not None
    internet = _record_for(position_map, "RENTAL_PROPERTY_EXPENSES.Internet_and_TV")
    assert internet["board_position"] == "schedule_e.expenses.other"


# --- step/turn cap hit -> remaining ids force-flagged ------------------------

def test_step_turn_cap_force_flags_remaining():
    shape, position_map, board = _fixture()

    def agent_fn(session, focus, memory_in):
        return {}, None  # never resolves anything

    board, position_map, _ = _run(
        shape, board, position_map, "mike-a", 2024, "individual", "ID",
        backend="heuristic", agent_fn=agent_fn, max_turns=1,
    )
    insurance = _record_for(position_map, "RENTAL_PROPERTY_EXPENSES.Insurance")
    assert insurance["flag_type"] == "other"
    assert "cap" in insurance["flag_description"].lower()
    assert insurance["transaction_id"] in board["columns"]["flagged"]


# --- large shape -> skim-then-page ------------------------------------------

def test_large_shape_skim_then_page():
    extra = {f"Misc_Item_{i}": i for i in range(30)}
    shape, position_map, board = _fixture(extra_expenses=extra)
    board, position_map, run_records = _run(
        shape, board, position_map, "mike-a", 2024, "individual", "ID",
        backend="heuristic", leaf_threshold=10, page_leaf_cap=10,
    )
    expenses_record = next(r for r in run_records if r["packet"].input_range["sheet"] == "Expenses")
    assert expenses_record["session"].assemble_mode == "large_shape_skim_then_page"
    assert len(expenses_record["transcript"]) > 1
    assert expenses_record["report"].unresolved == []


# --- memory pattern reused across turns --------------------------------------

def test_memory_pattern_reused_across_turns():
    shape, position_map, board = _fixture()
    seen_memory_in = []

    def agent_fn(session, focus, memory_in):
        sheet = session.assembled_context["sheet"]
        if sheet != "Expenses":
            return {p: {"position": "schedule_e.expenses.other", "flag_type": None, "flag_description": None}
                    for p in harness.paths_in_focus(focus)}, None
        seen_memory_in.append(memory_in)
        paths = harness.paths_in_focus(focus)
        first_turn = "RENTAL_PROPERTY_EXPENSES.Insurance" in paths
        out = {}
        for path in paths:
            if path.endswith("Internet_and_TV") and first_turn:
                continue
            out[path] = {"position": "schedule_e.expenses.other", "flag_type": None, "flag_description": None}
        memory_out = "learned: Internet_and_TV pending" if first_turn else None
        return out, memory_out

    board, position_map, run_records = _run(
        shape, board, position_map, "mike-a", 2024, "individual", "ID",
        backend="heuristic", agent_fn=agent_fn,
    )
    expenses_record = next(r for r in run_records if r["packet"].input_range["sheet"] == "Expenses")
    turn1_memory_after = expenses_record["transcript"][0].memory_after
    assert turn1_memory_after == "learned: Internet_and_TV pending"
    assert seen_memory_in[1] == turn1_memory_after


# --- concurrent agents keep separate memory files ----------------------------

def test_concurrent_agents_separate_memory_files():
    shape, position_map, board = _fixture()
    workspace_root = _tmp_workspace()
    note_id = _id_for(position_map, "RENTAL_PROPERTY_EXPENSES.Internet_and_TV")
    client_notes = [{
        "note_id": "n-042", "applies_to": note_id,
        "info": "Internet and TV — personal/business split unconfirmed",
        "source": "intake", "created_at": "2024-11-02",
    }]
    _run(shape, board, position_map, "mike-a", 2024, "individual", "ID",
                 backend="heuristic", client_notes=client_notes, workspace_root=workspace_root)

    income_mem = workspace_root / "A-1" / "p2b-memory.md"
    expenses_mem = workspace_root / "A-2" / "p2b-memory.md"
    assert not income_mem.exists()  # Income sheet resolves entirely clean -> no memory written
    assert expenses_mem.exists()
    assert "Internet_and_TV" in expenses_mem.read_text()


# --- memory.md snapshot on multi-turn only -----------------------------------

def test_memory_snapshot_written_on_multiturn_only():
    shape, position_map, board = _fixture()
    workspace_root = _tmp_workspace()
    output_root = Path(tempfile.mkdtemp(prefix="p2b-output-"))
    note_id = _id_for(position_map, "RENTAL_PROPERTY_EXPENSES.Internet_and_TV")
    client_notes = [{
        "note_id": "n-042", "applies_to": note_id,
        "info": "Internet and TV — personal/business split unconfirmed",
        "source": "intake", "created_at": "2024-11-02",
    }]
    out_dir = _run_and_persist(
        shape, board, position_map, "mike-a", 2024, "individual", "ID",
        backend="heuristic", client_notes=client_notes,
        workspace_root=workspace_root, output_root=output_root,
    )
    assert not (out_dir / "runs" / "A-1" / "memory.md").exists()  # Income: single clean turn
    assert (out_dir / "runs" / "A-2" / "memory.md").exists()      # Expenses: flagged item


# --- computed total -> skip --------------------------------------------------

def test_computed_total_skips_with_null_board_position():
    shape, position_map, board = _fixture()
    board, position_map, _ = _run(shape, board, position_map, "mike-a", 2024, "individual", "ID",
                 backend="heuristic")
    total = _record_for(position_map, "INCOME.TOTAL")
    assert total["board_position"] is None
    assert total["flag_type"] is None
    assert total["note"] is not None
    assert total["transaction_id"] in board["columns"]["skip"]


# --- no amount ever enters a p2b artifact ------------------------------------

_ALLOWED_NUMERIC_KEYS = {
    "tax_year", "turn", "assigned", "turns", "version",
    "max_turns", "max_steps", "leaf_threshold", "page_leaf_cap",
}


def test_no_amount_ever_in_persisted_artifacts():
    shape, position_map, board = _fixture()
    workspace_root = _tmp_workspace()
    output_root = Path(tempfile.mkdtemp(prefix="p2b-output-"))
    out_dir = _run_and_persist(
        shape, board, position_map, "mike-a", 2024, "individual", "ID",
        backend="heuristic", workspace_root=workspace_root, output_root=output_root,
    )
    import json as _json

    for f in out_dir.rglob("*.json"):
        _assert_no_stray_numbers(_json.loads(f.read_text()), path=str(f))


def _assert_no_stray_numbers(node, *, path, key=None):
    if isinstance(node, dict):
        for k, v in node.items():
            _assert_no_stray_numbers(v, path=path, key=k)
    elif isinstance(node, list):
        for v in node:
            _assert_no_stray_numbers(v, path=path, key=key)
    elif isinstance(node, (int, float)) and not isinstance(node, bool):
        assert key in _ALLOWED_NUMERIC_KEYS, f"unexpected numeric leaf under key={key!r} in {path}"


if __name__ == "__main__":
    import traceback

    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    passed = 0
    for fn in fns:
        try:
            fn()
            print(f"  PASS  {fn.__name__}")
            passed += 1
        except Exception:
            print(f"  FAIL  {fn.__name__}")
            traceback.print_exc()
    print(f"\n{passed}/{len(fns)} passed")
    sys.exit(0 if passed == len(fns) else 1)
