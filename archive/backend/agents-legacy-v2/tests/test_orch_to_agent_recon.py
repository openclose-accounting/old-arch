"""The orch -> agent-recon handoff, end to end.

Every other test in this directory exercises one layer with the ones around it
stubbed. This one runs the whole chain on a real projected case:

    orch `assign_task`  ->  Task(recon_ids=[])
                        ->  recon_adapter.run_task
                        ->  agent_recon.run           (scripted model)
                        ->  ensure_measures_assigned  (stubbed assigner)
                        ->  propose_recon             (real compiler)
                        ->  recon row + submission

Only two things are stubbed, and both for the same reason — they are the only
steps that spend an LLM call: the decider's `complete_fn`, and the measure
assigner underneath `ensure_measures_assigned`. Everything between them is the
code that actually shipped.

The case is projected with NO measures assigned (`measures_assigned == (0, N)`),
which is the state a freshly uploaded case is really in and the state every
failure this file guards against showed up in.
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
sys.path.insert(0, str(ROOT / "backend" / "harness" / "agents"))
sys.path.insert(0, str(ROOT / "backend" / "services" / "p3-reconciliation"))

import recon_adapter as A  # noqa: E402
from orch import state as S  # noqa: E402
from orch.tools_action import ActionTools  # noqa: E402
from store import project  # noqa: E402
from store.json_store import JsonStore  # noqa: E402

CASE = "chua-a-2026-02"
SRC = ROOT / "tests" / "fixtures" / "cases" / CASE


@pytest.fixture(scope="module")
def base(tmp_path_factory):
    s = JsonStore(tmp_path_factory.mktemp("sandbox"))
    project.run(SRC, s, CASE)
    return s


@pytest.fixture()
def store(base, tmp_path):
    s = JsonStore(tmp_path)
    shutil.copytree(base.root / "cases", s.root / "cases")
    return s


@pytest.fixture()
def unlabelled(store):
    """The starting state this whole file is about: transactions, no measures."""
    labelled, total = A.measures_assigned(store, CASE)
    assert (labelled, total) == (0, 4993), "fixture drifted; these tests assume no measures"
    return store


# The label the real assigner would put on a `clearing.cash` row, keyed off the
# leaf of `source_infile_path` — the same text a model reads to make that call.
_CASH_LEAF = ("cash",)


def _stub_assigner(store, *, case_id):
    """What `run_measures_for_case` does, without the model call.

    The judgement is stubbed; the LABEL is not. Each record gets a real
    `measure_path` derived from the leaf of its own `source_infile_path`, so the
    inventory the planner reads is assembled by the REAL
    `build_measure_inventory` over really-labelled records — including its
    `ROLLUP_FLAGS` filtering, which is what stops a subtotal row being counted as
    a day.
    """
    doc = store.read("case_all_transactions", case_id=case_id)
    records = doc.get("records") or []
    n = 0
    for r in records:
        leaf = (r.get("source_infile_path") or "").split(".")[-1].strip().lower()
        if not leaf:
            continue
        r["measure"] = ("clearing.cash" if any(c in leaf for c in _CASH_LEAF)
                        else "revenue.other")
        n += 1
    store.write("case_all_transactions", {**doc, "records": records},
                case_id=case_id, by_entity="system")
    return {"patterns": n, "flagged": []}


class ScriptedModel:
    """Replays a list of assistant turns and records what it was SHOWN.

    `seen[i]` is the full message list as it stood for call `i`, which is what
    lets a test assert on what reached the model rather than only on what came
    back out.
    """

    def __init__(self, turns):
        self.turns = list(turns)
        self.seen: list[list[dict]] = []

    def __call__(self, messages, tools, *, case_id, actor, max_tokens=1500):
        self.seen.append([dict(m) for m in messages])
        return self.turns.pop(0) if self.turns else {"role": "assistant",
                                                     "content": "done", "tool_calls": None}


def _turn(content, *calls):
    return {"role": "assistant", "content": content,
            "tool_calls": [{"id": f"c{i}", "type": "function",
                            "function": {"name": n, "arguments": json.dumps(a)}}
                           for i, (n, a) in enumerate(calls)] or None}


def _planning_of(messages) -> dict:
    """The planning view as the model last saw it, from anywhere in the history.

    Deliberately scans EVERY user message, not just `messages[1]`: a refreshed
    view arriving as a later turn is exactly what these tests are checking for,
    and reading only the opening dispatch would report the stale one forever —
    which is the bug, not the assertion.
    """
    latest = {}
    for m in messages:
        if m.get("role") != "user":
            continue
        try:
            body = json.loads(m.get("content") or "")
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(body, dict) and "planning" in body:
            latest = body["planning"]
    return latest


def test_the_orch_dispatches_a_gap_it_has_no_recons_for(store):
    """The routing half, at the orch's own tool layer.

    An empty `recon_ids` is the whole point on a case nothing has planned yet,
    and it must produce a real Task — this is the step that used to raise
    `TypeError: missing 1 required positional argument: 'recon_ids'` and hand
    the model an error it read as "create the recons yourself first".
    """
    st = S.OrchState(case_id=CASE, session="session-1", answers_turn="turn-001",
                     user_intent="do recon on this case")
    st.objectives = [S.Objective("obj-01", "reconcile the case")]
    st.orch_plan = [S.Gap("gap-01", "obj-01", "nothing is reconciled yet")]
    actions = ActionTools(store, st, session="session-1")

    out = actions.dispatch("assign_task", {
        "gap_id": "gap-01",
        "dispatch": "nothing exists yet — work out what this case needs"})

    assert "error" not in out, out
    task = st.tasks[-1]
    assert task.recon_ids == [] and task.status == "queued"
    assert st.gap("gap-01").status == "assigned"


def test_the_inventory_reaches_the_planner_after_measures_are_assigned(
        unlabelled, monkeypatch):
    """The regression that mattered most, and the hardest to see.

    `ensure_measures_assigned` returns a STATUS, never data — by design, so the
    inventory is not in context twice. The design sentence continues "the
    inventory itself reaches you in the dispatch", and the dispatch is built ONCE,
    before the loop. So on a case with no measures the planner was told to call
    this tool, called it, got `assigned: true, labelled: 2408` back — and went on
    reasoning against a `planning` block that still read `measures_assigned: 0,
    measure_inventory: []`.

    It then narrated "now that measures are assigned I will review the inventory"
    for the rest of its budget and never called `propose_recon`, because there was
    genuinely nothing to propose from. Correct behaviour, impossible position.

    A status-only return is only honest if the thing it changed is re-observed.
    """
    monkeypatch.setattr("pipeline.db_runner.run_measures_for_case", _stub_assigner,
                        raising=False)
    model = ScriptedModel([
        _turn("no measures yet, so there is nothing symbolic to plan over",
              ("ensure_measures_assigned", {})),
        _turn("reading the inventory now"),
    ])

    task = S.Task("task-001", "gap-01", 1, recon_ids=[], dispatch="work out what this needs")
    A.run_task(unlabelled, CASE, task, session="session-1", worker=lambda *a, **k: {},
               decider=A.agent_recon_decider(complete_fn=model))

    assert len(model.seen) >= 2, "the model never got a second turn"
    before = _planning_of(model.seen[0])
    after = _planning_of(model.seen[-1])

    assert before["measures_assigned"] == 0 and before["measure_inventory"] == []
    assert after["measures_assigned"] > 0, (
        "the planner is still being shown `measures_assigned: 0` after "
        "ensure_measures_assigned succeeded — it has nothing to propose from")
    assert after["measure_inventory"], "the inventory never reached the planner"


def test_a_proposal_reaches_the_real_compiler_and_its_verdict_comes_back(
        unlabelled, monkeypatch):
    """The chain, end to end: the orch's task becomes a symbolic proposal, and
    that proposal is compiled by the code that actually ships.

    What this asserts is that `propose_recon` was REACHED with the model's own
    symbolic arguments, that the real compiler ran on them, and that its verdict
    came back to the model as something it can act on.

    It deliberately does NOT assert a recon row appears. Compilation needs
    measures assigned the way the real assigner assigns them, and `_stub_assigner`
    cannot do that on this fixture: SPA is transposed — its `source_infile_path`
    leaves are DATES, not measure names — so no label derived from text can put a
    shared measure on both sides. Asserting a written row here would mean either
    weakening the stub into something that no longer resembles labelling, or
    asserting on a pre-existing fixture recon and calling it new. Successful
    compilation is covered where it belongs, over real specs, in
    `backend/pipeline/tests/test_recon_compiler.py`.
    """
    monkeypatch.setattr("pipeline.db_runner.run_measures_for_case", _stub_assigner,
                        raising=False)
    proposal = {
        "about": "cash takings <-> cash in hand", "kind": "ai_simple",
        "lhs": {"role": "SS", "measures": ["clearing.cash"]},
        "rhs": {"role": "CIH", "measures": ["clearing.cash"]},
        "relationship_type": "cash", "grain": "day", "tolerance_policy": "exact"}
    model = ScriptedModel([
        _turn("nothing is labelled, so there is nothing to plan over yet",
              ("ensure_measures_assigned", {})),
        _turn("SS and CIH both report cash takings, so they must agree by day",
              ("propose_recon", proposal)),
        _turn("noted"),
    ])

    task = S.Task("task-001", "gap-01", 1, recon_ids=[], dispatch="work out what this needs")
    sub = A.run_task(unlabelled, CASE, task, session="session-1",
                     worker=lambda *a, **k: {},
                     decider=A.agent_recon_decider(complete_fn=model))

    assert len(model.seen) >= 3, "the loop never reached the proposal turn"
    results = [json.loads(m["content"]) for m in model.seen[-1] if m.get("role") == "tool"]
    verdicts = [r for r in results if "written" in r]
    assert verdicts, "propose_recon was never reached, or returned nothing usable"

    verdict = verdicts[-1]
    if verdict["written"]:
        # The compiled row has to say WHERE. An id with no located sides is the
        # empty shell the propose/compile step exists to prevent.
        defn = unlabelled.read("recon_data", case_id=CASE, id=verdict["recon_id"])
        assert defn["side_a"] and defn["side_b"] and defn["spec"], defn
    else:
        # A refusal is a real outcome, and it has to be actionable: the model can
        # only revise if the reason names what could not be found.
        assert verdict["error"], verdict
        assert "clearing.cash" in verdict["error"] or "date column" in verdict["error"]

    assert sub.task_id == "task-001"


def test_the_gate_reports_a_task_that_created_nothing(unlabelled, monkeypatch):
    """The honest failure, kept honest.

    A task dispatched with no recons that also proposes none has not advanced its
    gap, and the submission has to say so — otherwise the orch reads silence as
    "ran and found nothing" and re-plans around a system that never ran.
    """
    monkeypatch.setattr("pipeline.db_runner.run_measures_for_case", _stub_assigner,
                        raising=False)
    model = ScriptedModel([_turn("I have nothing to add")])

    task = S.Task("task-001", "gap-01", 1, recon_ids=[], dispatch="work out what this needs")
    sub = A.run_task(unlabelled, CASE, task, session="session-1",
                     worker=lambda *a, **k: {},
                     decider=A.agent_recon_decider(complete_fn=model))

    assert sub.gate_errors, "a task that created nothing reported no error"
    assert any("no recons" in e or "created none" in e for e in sub.gate_errors), \
        sub.gate_errors


def test_a_measure_a_file_does_not_report_is_refused_with_the_reason(
        unlabelled, monkeypatch):
    """`propose_recon` compiles symbolic sides into real coordinates, so a side
    naming a measure that file never reports cannot be located — and must come
    back as an answerable refusal, not a written row.

    A recon row with no locatable side is the empty shell the whole propose/compile
    step exists to prevent: it would sit in the directory forever with a null
    verdict, counted by `case_overview` as work that exists.
    """
    monkeypatch.setattr("pipeline.db_runner.run_measures_for_case", _stub_assigner,
                        raising=False)
    model = ScriptedModel([
        _turn("labelling first", ("ensure_measures_assigned", {})),
        _turn("SPA should carry cash too",
              ("propose_recon", {
                  "about": "cash takings <-> payment analysis",
                  "kind": "ai_simple",
                  "lhs": {"role": "SS", "measures": ["clearing.cash"]},
                  "rhs": {"role": "SPA", "measures": ["clearing.cash"]},
                  "relationship_type": "cash", "grain": "day",
                  "tolerance_policy": "exact"})),
        _turn("refused, and I can see why"),
    ])

    before_ids = set(unlabelled.list_ids("recon_data", case_id=CASE))
    task = S.Task("task-001", "gap-01", 1, recon_ids=[], dispatch="work out what this needs")
    A.run_task(unlabelled, CASE, task, session="session-1", worker=lambda *a, **k: {},
               decider=A.agent_recon_decider(complete_fn=model))

    assert set(unlabelled.list_ids("recon_data", case_id=CASE)) == before_ids, \
        "an uncompilable recon was written anyway"

    results = [json.loads(m["content"]) for m in model.seen[-1] if m.get("role") == "tool"]
    refusal = next(r for r in results if r.get("written") is False)
    # The reason has to name the measure and the file, or the model cannot revise:
    # "it failed" sends it round the same loop again.
    assert "clearing.cash" in refusal["error"]
    assert "Sales-Payment-Analysis" in refusal["error"]
