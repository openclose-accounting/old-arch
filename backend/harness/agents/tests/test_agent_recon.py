"""test_agent_recon.py — agent-recon's task loop (`agent_recon.py`,
`recon_adapter.py`).

The model is stubbed everywhere — the task loop's own turns AND, where a
test drives `start-batches`, the batch loop's turns get their own separate
stub. Only the loop, the tool wiring, the gate and the submission are real.

Run: `python3 -m pytest backend/harness/agents/tests/test_agent_recon.py -q`
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "harness"))
sys.path.insert(0, str(ROOT / "backend" / "harness" / "agents"))

import recon_adapter as VA  # noqa: E402
import agent_recon as VAg  # noqa: E402
from store.json_store import JsonStore  # noqa: E402
from store.recon_repo import JsonReconRepo  # noqa: E402

CASE = "case-01"
SESSION = "session-1"
ENTITY = "agent-recon-001"

PARAMS = {
    "columns": {"amount": {"file-001": "Amount", "file-002": "Total"},
               "date": {"file-001": "Date", "file-002": "Invoice Date"}},
    "sum-and-compare": {"field": "amount", "delta-type": "absolute", "delta-range": 0.01},
    "match-exactly": [],
    "match-within-delta": {"date": {"delta-type": "days", "delta-range": 1}},
    "space-nearest": [5, 10, 15], "max-days-before": [10, 10, 10], "max-days-after": [10, 10, 10],
    "batch-size": 20,
}


class StubLLM:
    def __init__(self, turns):
        self.turns = list(turns)
        self.calls = 0

    def __call__(self, messages, tools, *, case_id, actor, max_tokens=0, temperature=None,
                tags=None):
        self.calls += 1
        if self.turns:
            return self.turns.pop(0)
        return {"role": "assistant", "content": "nothing left to do", "tool_calls": None}


def _call(name, args=None, cid=None):
    return {"id": cid or f"call-{name}-{id(args)}", "type": "function",
           "function": {"name": name, "arguments": json.dumps(args or {})}}


def _turn(content, calls=None):
    return {"role": "assistant", "content": content, "tool_calls": calls}


def _txn(tid, file_id, day, amount):
    col = "Amount" if file_id == "file-001" else "Total"
    date_col = "Date" if file_id == "file-001" else "Invoice Date"
    return {"transaction_id": tid, "file_id": file_id, "sheet": "Sheet1", "source_row": 1,
           "columns": {col: amount, date_col: f"2026-01-{day:02d}"},
           "note": None, "edit_log": []}


@pytest.fixture()
def env(tmp_path):
    store = JsonStore(tmp_path)
    store.write("case_metadata", {
        "name": "Case One", "mode": "accounting", "registry_version": "v1", "measures": [],
        "period_start": "2026-01-01", "period_end": "2026-01-31",
    }, case_id=CASE, by_entity="system")
    repo = JsonReconRepo(tmp_path)
    for fid in ("file-001", "file-002"):
        store.write("file_profiles", {
            "file_id": fid, "key": fid, "filename": f"{fid}.xlsx", "content_hash": "h",
            "sheets": ["Sheet1"], "money_columns": [], "columns": [],
        }, case_id=CASE, id=fid, by_entity="system")
    return store, repo


def _run_task(store, repo, *, relationship_ids, complete_fn, batch_complete_fn=None,
             task_id="task-001"):
    return VAg.run_task(
        store, repo, CASE, task_id=task_id, gap_id="gap-01",
        dispatch="Bank statement and invoices uploaded. Reconcile February receipts.",
        relationship_ids=relationship_ids, entity=ENTITY, session=SESSION,
        complete_fn=complete_fn, batch_complete_fn=batch_complete_fn)


# ------------------------------------------------------------------- stop --

def test_stop_request_raises_before_the_first_turn(env):
    """`agent_recon.run`'s own turn loop checks `llm_client.check_stop` before
    calling the model at all — a task dispatched just as a stop landed must
    not spend even one more turn of its (`_MAX_TURNS`-sized) budget."""
    store, repo = env

    class Concluded:
        """The bound turn, already concluded by the Stop button."""
        def read(self, artifact, **kw):
            return [{"turn_id": "turn-001", "type": "user", "handled_by": "turn-001"}]

    llm = StubLLM([_turn("should never be reached")])
    token = VAg.llm_client.bind_turn(Concluded(), CASE, SESSION, "turn-001")
    try:
        with pytest.raises(VAg.llm_client.StopRequested):
            _run_task(store, repo, relationship_ids=[], complete_fn=llm)
    finally:
        VAg.llm_client.unbind_turn(token)

    assert llm.calls == 0


def test_stop_request_prevents_agent_recon_from_starting_a_model_turn(env):
    store, repo = env

    class StoppedTurn:
        def is_stop_requested(self, *, case_id, session, turn_id):
            return True

    llm = StubLLM([_turn("must not be called")])
    token = VAg.llm_client.bind_turn(
        StoppedTurn(), case_id=CASE, session=SESSION, turn_id="turn-001",
    )
    try:
        with pytest.raises(VAg.llm_client.StopRequested):
            _run_task(store, repo, relationship_ids=[], complete_fn=llm)
    finally:
        VAg.llm_client.unbind_turn(token)

    assert llm.calls == 0


def test_stop_during_agent_call_prevents_relationship_writes(env):
    store, repo = env
    store.write("case_all_transactions", {"records": [
        _txn("a1111111", "file-001", 10, 500), _txn("b1111111", "file-002", 10, 500),
    ]}, case_id=CASE, by_entity="system")

    def model(*args, **kwargs):
        store.request_stop(case_id=CASE, session=SESSION, turn_id="turn-001", requested_by="usr-001")
        return _turn("proposing a relationship", [_call("propose-relationship", {
            "about": "bank and invoices", "relationship-type": "value",
            "lhs": [{"file_id": "file-001", "sheets": ["Sheet1"]}],
            "rhs": [{"file_id": "file-002", "sheets": ["Sheet1"]}], "params": PARAMS,
        })])

    token = VAg.llm_client.bind_turn(store, case_id=CASE, session=SESSION, turn_id="turn-001")
    try:
        with pytest.raises(VAg.llm_client.StopRequested):
            _run_task(store, repo, relationship_ids=[], complete_fn=model)
    finally:
        VAg.llm_client.unbind_turn(token)

    assert repo.list_relationships(CASE) == []
    assert store.list_ids("recon_plan", case_id=CASE) == []
    assert store.list_ids("recon_agent_submitTo_orch", case_id=CASE, session=SESSION) == []


# ---------------------------------------------------------------- empty task --

def test_empty_relationship_ids_proposes_and_ends_blocked_on_plan_approval(env):
    store, repo = env
    store.write("case_all_transactions", {"records": [
        _txn("a1111111", "file-001", 10, 500), _txn("b1111111", "file-002", 10, 500)]},
        case_id=CASE, by_entity="system")

    llm = StubLLM([
        _turn("nothing serves this gap yet, proposing a relationship", calls=[
            _call("propose-relationship", {
                "about": "bank <-> invoices", "relationship-type": "value",
                "lhs": [{"file_id": "file-001", "sheets": ["Sheet1"]}],
                "rhs": [{"file_id": "file-002", "sheets": ["Sheet1"]}],
                "params": PARAMS,
            }),
        ]),
        _turn("putting the proposal to the user", calls=[
            _call("propose-plan", {"summary": "reconcile bank against invoices",
                                   "steps": [{"plan_id": "plan-01", "why": "the only pairing"}]}),
        ]),
    ])
    sub = _run_task(store, repo, relationship_ids=[], complete_fn=llm)

    assert sub.gate["passed"] is True
    assert sub.gate["blocked_on"]["ref_type"] == "question"
    qid = sub.gate["blocked_on"]["ref_id"]
    question = store.read("questions", case_id=CASE, id=qid)
    assert question["kind"] == "plan_approval"
    assert question["answer"] is None
    assert store.read("recon_plan", case_id=CASE, id="plan-01")["phase"] == "proposed"
    assert sub.produced == []


# -------------------------------------------------------- an approved relationship --

def _seed_approved_relationship(store, repo):
    rel_id = repo.create_relationship(CASE, {
        "relationship_type": "value",
        "lhs": [{"file_id": "file-001", "sheets": ["Sheet1"]}],
        "rhs": [{"file_id": "file-002", "sheets": ["Sheet1"]}],
        "params": PARAMS, "by_entity": "system",
    })
    store.write("recon_plan", {
        "id": "plan-01", "file_relationship_id": rel_id, "proposal": None,
        "about": "bank <-> invoices", "phase": "confirmed",
    }, case_id=CASE, id="plan-01", by_entity="agent-recon")
    # Two pairs, each 5-6 days apart — outside match-within-delta's 1-day
    # window (Phase 2 will not auto-match either), but inside
    # max-days-before/after (Phase 3's batch can). Two pairs rather than one
    # so each match has a real runner-up to cite (the other pair's row, at a
    # genuinely different date) instead of a lone decoy nothing ever resolves
    # — the latter would leave a permanently unmatched row and cap every
    # relationship's verdict at GENUINE_VARIANCE (: retired counts too).
    store.write("case_all_transactions", {"records": [
        _txn("a1111111", "file-001", 1, 500), _txn("b1111111", "file-002", 6, 500),
        _txn("a2222222", "file-001", 2, 500), _txn("b2222222", "file-002", 8, 500)]},
        case_id=CASE, by_entity="system")
    return rel_id


def test_an_approved_relationship_runs_rules_then_batches_and_ends_blocked_on_match_review(env):
    store, repo = env
    rel_id = _seed_approved_relationship(store, repo)

    task_llm = StubLLM([
        _turn("this relationship needs a run", calls=[
            _call("run-rules", {"relationship-id": rel_id}),
        ]),
        _turn("phase 3 has not started yet", calls=[
            _call("start-batches", {"relationship-id": rel_id}),
        ]),
    ])
    batch_llm = StubLLM([
        _turn("matching the pair", calls=[
            _call("make-match", {
                "lhs": ["a1111111"], "rhs": ["b1111111"], "reason": "exact",
                "evidence": ["date"], "confidence": "high",
                "runner-up": {"ids": ["b2222222"], "why": "same amount, wrong date"},
            }),
        ]),
    ])

    sub = _run_task(store, repo, relationship_ids=[rel_id], complete_fn=task_llm,
                    batch_complete_fn=batch_llm)

    live = repo.live_matches(CASE, rel_id)
    assert len(live) == 1
    assert live[0]["review"] == "pending"

    assert sub.gate["passed"] is True
    assert sub.gate["blocked_on"]["ref_type"] == "question"
    qid = sub.gate["blocked_on"]["ref_id"]
    question = store.read("questions", case_id=CASE, id=qid)
    assert question["kind"] == "match_review"
    assert question["blocks"] == [{"ref_type": "file-relationship", "ref_id": rel_id}]
    assert sub.produced == [{"ref_type": "file-relationship", "ref_id": rel_id}]


def test_a_second_call_to_the_same_open_match_review_does_not_mint_another(env):
    store, repo = env
    rel_id = _seed_approved_relationship(store, repo)
    task_llm = StubLLM([
        _turn("run it", calls=[_call("run-rules", {"relationship-id": rel_id})]),
        _turn("batch it", calls=[_call("start-batches", {"relationship-id": rel_id})]),
    ])
    batch_llm = StubLLM([
        _turn("matching", calls=[_call("make-match", {
            "lhs": ["a1111111"], "rhs": ["b1111111"], "reason": "exact",
            "evidence": ["date"], "confidence": "high",
            "runner-up": {"ids": ["b2222222"], "why": "same amount, wrong date"}})]),
    ])
    first = _run_task(store, repo, relationship_ids=[rel_id], complete_fn=task_llm,
                      batch_complete_fn=batch_llm, task_id="task-001")

    # A second task, nothing left to run (start-batches would refuse — the
    # model correctly does nothing) — must land on the SAME match_review card.
    second = _run_task(store, repo, relationship_ids=[rel_id],
                       complete_fn=StubLLM([]), task_id="task-002")
    assert second.gate["blocked_on"]["ref_id"] == first.gate["blocked_on"]["ref_id"]
    all_questions = [store.read("questions", case_id=CASE, id=qid)
                     for qid in store.list_ids("questions", case_id=CASE)]
    assert sum(1 for q in all_questions if q["kind"] == "match_review") == 1


# ------------------------------------------------------- accepted -> MATCHED --

def test_after_acceptance_a_new_task_returns_with_verdict_matched(env):
    store, repo = env
    rel_id = _seed_approved_relationship(store, repo)
    task_llm = StubLLM([
        _turn("run it", calls=[_call("run-rules", {"relationship-id": rel_id})]),
        _turn("batch it", calls=[_call("start-batches", {"relationship-id": rel_id})]),
    ])
    batch_llm = StubLLM([
        _turn("matching both pairs", calls=[
            _call("make-match", {
                "lhs": ["a1111111"], "rhs": ["b1111111"], "reason": "exact",
                "evidence": ["date"], "confidence": "high",
                "runner-up": {"ids": ["b2222222"], "why": "same amount, wrong date"}},
                cid="c1"),
            _call("make-match", {
                "lhs": ["a2222222"], "rhs": ["b2222222"], "reason": "exact",
                "evidence": ["date"], "confidence": "high",
                "runner-up": {"ids": ["b1111111"], "why": "same amount, wrong date"}},
                cid="c2"),
        ]),
    ])
    _run_task(store, repo, relationship_ids=[rel_id], complete_fn=task_llm,
             batch_complete_fn=batch_llm)

    live = repo.live_matches(CASE, rel_id)
    assert len(live) == 2
    for m in live:
        repo.accept_match(CASE, m["id"], "usr-001")

    sub = _run_task(store, repo, relationship_ids=[rel_id], complete_fn=StubLLM([]),
                    task_id="task-002")

    assert sub.gate["passed"] is True
    assert "blocked_on" not in sub.gate

    import value_recon.verdict as verdict_mod
    assert verdict_mod.verdict(repo, CASE, rel_id) == "MATCHED"
    assert store.read("recon_plan", case_id=CASE, id="plan-01")["phase"] == "tied"


# --------------------------------------------------- checkout — promote notes --

def test_checkout_promotes_only_the_fully_resolved_hypothesis(env):
    """SUBMIT promotes a `hypothesis` working note this
    task wrote into `append_note_accrued` only once its latest entry has
    `residual_gap: null`. A note with an open gap stays a working note."""
    store, repo = env
    store.write("case_all_transactions", {"records": [
        _txn("a1111111", "file-001", 10, 500), _txn("b1111111", "file-002", 10, 500)]},
        case_id=CASE, by_entity="system")

    task_llm = StubLLM([
        _turn("recording two working notes before deciding what to do next", calls=[
            _call("add-case-state-working-note", {
                "note-type": "hypothesis",
                "hypothesis": "card-swap netting explains the divergence",
                "findings": ["Feb 6/7/16 net to zero across card families"],
                "residual-gap": None,
            }, cid="c1"),
            _call("add-case-state-working-note", {
                "note-type": "hypothesis",
                "hypothesis": "a second, still-open hypothesis",
                "findings": [],
                "residual-gap": "still unexplained",
            }, cid="c2"),
        ]),
    ])

    sub = _run_task(store, repo, relationship_ids=[], complete_fn=task_llm)

    notes = repo.get_case_state_working_notes(CASE)
    assert len(notes) == 2
    resolved_note = next(n for n in notes if n["note_content"][-1]["residual_gap"] is None)
    open_note = next(n for n in notes if n["note_content"][-1]["residual_gap"] is not None)

    assert sub.produced == [{"ref_type": "append-note", "ref_id": sub.produced[0]["ref_id"]}]
    promoted_id = sub.produced[0]["ref_id"]

    accrued = store.read("append_note_accrued", case_id=CASE)
    assert len(accrued) == 1
    promoted = accrued[0]
    assert promoted["append_note_id"] == promoted_id
    assert promoted["message"] == "card-swap netting explains the divergence"
    assert promoted["empirical_evidence"] == ["Feb 6/7/16 net to zero across card families"]
    assert {"ref_type": "working-note", "ref_id": resolved_note["id"]} in promoted["appended_to"]

    # The still-open hypothesis is neither discarded nor promoted.
    assert not any(a["append_note_id"] != promoted_id for a in accrued)


# ------------------------------------------------- file profiling / sampling --

def _mark_profiled(store, file_id, *, fid_id="fid-001", sch_id="sch-001"):
    """Sets `file_profiles`' FK pointers the way `db_runner.run_p1_for_file`
    would, without running real p1 extraction — enough to exercise the
    lookup path (`_p1_ids`/`_has_p1_output`) these tests are about."""
    profile = store.read("file_profiles", case_id=CASE, id=file_id)
    store.write("file_profiles", {**profile, "p1_1_fidelity_id": fid_id,
                                  "p1_2_schema_id": sch_id},
               case_id=CASE, id=file_id, by_entity="system")
    store.write("p1_1_fidelity", {"id": fid_id, "file_id": file_id, "backend": "ai",
                                  "payload": {"phase": "1_fidelity", "sheets": {}}},
               case_id=CASE, by_entity="system")
    store.write("p1_2_schema", {"id": sch_id, "file_id": file_id, "backend": "ai",
                                "payload": {"phase": "2_schema", "sheets": []}},
               case_id=CASE, by_entity="system")


def test_has_p1_output_resolves_via_file_profiles_pointer_not_file_id(env):
    """The bug: `p1_1_fidelity`/`p1_2_schema` are keyed by their OWN generated
    id (`fid-NNN`/`sch-NNN`), never by `file_id` — looking either up with
    `id=file_id` directly matches nothing, ever, so a genuinely profiled file
    used to report `False` forever."""
    store, repo = env
    assert VA._has_p1_output(store, CASE, "file-001") is False
    _mark_profiled(store, "file-001")
    assert VA._has_p1_output(store, CASE, "file-001") is True


def test_get_fidelity_snapshot_refuses_cleanly_when_never_profiled(env):
    store, repo = env
    out = VA._get_fidelity_snapshot(store, CASE, "file-001", "Sheet1")
    assert out == {"refused": "no p1 output for 'file-001'"}


def test_get_fidelity_snapshot_samples_real_rows_once_profiled(env):
    """Reads `case_all_transactions` — the resolved rows `build_rows` already
    wrote — rather than re-deriving them from the raw p1 payload a second,
    independent way."""
    store, repo = env
    _mark_profiled(store, "file-001")
    store.write("case_all_transactions", {"records": [
        {"transaction_id": "a1111111", "file_id": "file-001", "sheet": "Sheet1",
         "source_row": 3, "columns": {"Amount": 700, "Date": "2026-01-11"}},
        {"transaction_id": "a2222222", "file_id": "file-001", "sheet": "Sheet1",
         "source_row": 2, "columns": {"Amount": 500, "Date": "2026-01-10"}},
        {"transaction_id": "a3333333", "file_id": "file-002", "sheet": "Sheet1",
         "source_row": 2, "columns": {"Total": 500, "Invoice Date": "2026-01-10"}},
    ]}, case_id=CASE, by_entity="system")

    out = VA._get_fidelity_snapshot(store, CASE, "file-001", "Sheet1")

    assert "refused" not in out
    assert out["columns_shown"] == 2
    assert [r["source_row"] for r in out["rows"]] == [2, 3]  # sorted, not insertion order
    assert out["rows"][0]["Amount"] == 500
    assert out["rows"][0]["Date"] == "2026-01-10"
    # file-002's row never leaks into file-001's snapshot.
    assert all("Total" not in r for r in out["rows"])


def test_get_fidelity_snapshot_from_row_pages_and_caps_at_20(env):
    store, repo = env
    _mark_profiled(store, "file-001")
    store.write("case_all_transactions", {"records": [
        {"transaction_id": f"a{n:07d}", "file_id": "file-001", "sheet": "Sheet1",
         "source_row": n, "columns": {"Amount": n}} for n in range(1, 30)]},
        case_id=CASE, by_entity="system")

    out = VA._get_fidelity_snapshot(store, CASE, "file-001", "Sheet1", from_row=10)

    assert len(out["rows"]) == 20
    assert out["rows"][0]["source_row"] == 10
    assert out["rows"][-1]["source_row"] == 29


def _write_workbook_bytes(store, file_id: str, blob: bytes = b"not a real xlsx") -> None:
    import hashlib as _hashlib

    store.ingest_raw("case_workbooks", {
        "file_id": file_id, "filename": f"{file_id}.xlsx",
        "content_hash": _hashlib.sha256(blob).hexdigest(), "byte_size": len(blob),
        "uploaded_at": "2026-01-01:00:00+00:00", "content": blob,
    }, case_id=CASE, id=file_id)


def test_ensure_file_profiled_records_a_note_and_blocks_a_same_task_retry(env, monkeypatch):
    store, repo = env
    _write_workbook_bytes(store, "file-001")

    import pipeline.db_runner as db_runner

    def _boom(*a, **kw):
        raise ValueError("corrupt workbook")

    monkeypatch.setattr(db_runner, "run_p1_for_file", _boom)

    failed: set = set()
    budget = VA.ProfileBudget(limit=5)

    first = VA.ensure_file_profiled(store, CASE, "file-001", budget=budget,
                                    failed_profiles=failed, by_entity=ENTITY, session=SESSION)
    assert first["status"] == "extraction_failed"
    assert "file-001" in failed
    assert budget.used == 1

    notes = store.read("append_note_accrued", case_id=CASE)
    assert len(notes) == 1
    assert notes[0]["type"] == "correction"
    assert "corrupt workbook" in notes[0]["message"]
    assert notes[0]["appended_to"] == [{"ref_type": "file", "ref_id": "file-001"}]

    second = VA.ensure_file_profiled(store, CASE, "file-001", budget=budget,
                                     failed_profiles=failed, by_entity=ENTITY, session=SESSION)
    assert second["status"] == "already_failed_this_task"
    assert budget.used == 1  # the refusal did not spend the budget again


def test_get_file_profile_reports_when_it_was_last_profiled(env):
    store, repo = env
    before = VA._file_profile_detail(store, CASE, "file-001")
    assert before["profiled_at"] is None

    _mark_profiled(store, "file-001")
    store.write("p1_1_fidelity", {
        "id": "fid-001", "file_id": "file-001", "backend": "ai",
        "created_at": "2026-02-03:05:06+00:00",
        "payload": {"phase": "1_fidelity", "sheets": {}},
    }, case_id=CASE, by_entity="system")

    after = VA._file_profile_detail(store, CASE, "file-001")
    assert after["profiled_at"] == "2026-02-03:05:06+00:00"


def test_task_tools_sizes_the_profile_budget_to_what_this_case_actually_needs(env, monkeypatch):
    """Not a fixed guess: exactly the files reporting `profiled: false` this
    case has (both, here), plus one for a stale-file surprise `_files_view`
    can't see coming — not a hardcoded constant that happens to be smaller
    than an ordinary case's file count."""
    store, repo = env
    _write_workbook_bytes(store, "file-001")
    _write_workbook_bytes(store, "file-002")

    import pipeline.db_runner as db_runner
    calls = {"n": 0}

    def _boom(*a, **kw):
        calls["n"] += 1
        raise ValueError("still broken")

    monkeypatch.setattr(db_runner, "run_p1_for_file", _boom)

    tools = VA.task_tools(store, repo, CASE, task_id="task-001", session=SESSION,
                          by_entity=ENTITY, failed_this_task=set())

    # Two DIFFERENT unprofiled files, each a real attempt — budget sized to 2
    # (not a fixed 2 that happened to already be spent by file-001 alone).
    r1 = tools["ensure_file_profiled"](file_id="file-001")
    r2 = tools["ensure_file_profiled"](file_id="file-002")
    assert r1["status"] == r2["status"] == "extraction_failed"
    assert calls["n"] == 2

    # A THIRD call, same file again, is refused by the per-file guard —
    # never even reaches the budget, let alone spends a real attempt.
    r1_again = tools["ensure_file_profiled"](file_id="file-001")
    assert r1_again["status"] == "already_failed_this_task"
    assert calls["n"] == 2


def test_start_batches_tool_forwards_this_task_s_session(env, monkeypatch):
    """`start_batches` scopes its writes and audit rows by `session` — a
    `session` silently lost between here and there would file a recon batch's
    work under no conversation at all. Caught by nothing else: every other call this
    task makes goes through `store`/`repo`, which don't need `session` to
    work at all, so only this one tool's own plumbing proves it arrives."""
    store, repo = env
    captured = {}
    monkeypatch.setattr(VA, "_start_batches",
                        lambda *a, **kw: captured.update(kw) or {"ok": True})

    tools = VA.task_tools(store, repo, CASE, task_id="task-001", session=SESSION,
                          by_entity=ENTITY, failed_this_task=set())
    tools["start_batches"](relationship_id="relationship-001")

    assert captured["session"] == SESSION
