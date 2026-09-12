"""test_agent_recon.py — agent-recon's task loop (`agent_recon.py`,
`recon_adapter.py`), `reAct.md` § 9.1–§ 9.7.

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
    # relationship's verdict at GENUINE_VARIANCE (T11: retired counts too).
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
    """`reAct.md` `R-120`: SUBMIT promotes a `hypothesis` working note this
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
    assert open_note["id"] != resolved_note["id"]
