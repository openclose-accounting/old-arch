"""test_replay.py — the replay test (`replay.py`, T15). Monitoring only:
these tests build a small, hand-written `llm_calls` transcript for one
batch (rather than driving a real batch loop) so the comparison logic is
exercised without a network call anywhere.

Run: `python3 -m pytest backend/value_recon/tests/test_replay.py -q`
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

from store.json_store import JsonStore  # noqa: E402
from store.recon_repo import JsonReconRepo  # noqa: E402
from value_recon import replay as replay_mod  # noqa: E402

CASE = "case-01"
SESSION = "session-1"

PARAMS = {
    "columns": {"amount": {"file-001": "Amount", "file-002": "Total"},
               "date": {"file-001": "Date", "file-002": "Invoice Date"}},
    "sum-and-compare": {"field": "amount", "delta-type": "absolute", "delta-range": 0.01},
    "match-exactly": [],
    "match-within-delta": {"date": {"delta-type": "days", "delta-range": 3}},
    "space-nearest": [15, 30, 50], "max-days-before": [10, 10, 10], "max-days-after": [10, 10, 10],
    "batch-size": 20,
}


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
    rel_id = repo.create_relationship(CASE, {
        "relationship_type": "value",
        "lhs": [{"file_id": "file-001", "sheets": ["Sheet1"]}],
        "rhs": [{"file_id": "file-002", "sheets": ["Sheet1"]}],
        "params": PARAMS, "by_entity": "system",
    })
    store.write("case_all_transactions", {"records": [
        _txn("a1111111", "file-001", 1, 500), _txn("b1111111", "file-002", 6, 500),
        _txn("b2222222", "file-002", 8, 500)]},
        case_id=CASE, by_entity="system")
    run = repo.open_run(CASE, rel_id, session_id=SESSION, by_entity="system")
    return store, repo, rel_id, run


def _hot():
    return {
        "batch": [
            {"id": "a1111111", "side": "lhs", "strike": 1, "amount": 500.0},
            {"id": "b1111111", "side": "rhs", "strike": 1, "amount": 500.0},
            {"id": "b2222222", "side": "rhs", "strike": 1, "amount": 500.0},
        ],
        "params": PARAMS, "combinations": [], "case_notes": [],
        "period": {"start": "2026-01-01", "end": "2026-01-31"},
    }


def _make_match_call(cid="c1"):
    return {"id": cid, "type": "function", "function": {"name": "make-match", "arguments": json.dumps({
        "lhs": ["a1111111"], "rhs": ["b1111111"], "reason": "exact",
        "evidence": ["date"], "confidence": "high",
        "runner-up": {"ids": ["b2222222"], "why": "same amount, wrong date"},
    })}}


def _seed_llm_calls(store, rel_id, run, *, batch=1):
    """Two rows: the model matches a1111111/b1111111, then stops."""
    hot = _hot()
    turn1 = {"role": "assistant", "content": "matching", "tool_calls": [_make_match_call()]}
    messages_after_turn1 = [
        {"role": "system", "content": "prompt"},
        {"role": "user", "content": json.dumps(hot)},
        turn1,
        {"role": "tool", "tool_call_id": "c1",
        "content": json.dumps({"id": "recon-001", "arithmetic-done": {
            "lhs_total": 500.0, "rhs_total": 500.0, "delta": 0.0}})},
    ]
    turn2 = {"role": "assistant", "content": "done", "tool_calls": None}

    store.append("llm_calls", {
        "created_at": "2026-01-01T00:00:00.000Z", "by_entity": "agent-recon",
        "model": "gpt-4o-mini",
        "request": {"model": "gpt-4o-mini", "messages": messages_after_turn1[:2]},
        "response": turn1, "usage": {}, "latency_ms": 10,
        "relationship_id": rel_id, "run": run, "batch": batch,
    }, case_id=CASE, by_entity="system", session=SESSION)
    store.append("llm_calls", {
        "created_at": "2026-01-01T00:00:01.000Z", "by_entity": "agent-recon",
        "model": "gpt-4o-mini",
        "request": {"model": "gpt-4o-mini", "messages": messages_after_turn1},
        "response": turn2, "usage": {}, "latency_ms": 10,
        "relationship_id": rel_id, "run": run, "batch": batch,
    }, case_id=CASE, by_entity="system", session=SESSION)


class StubLLM:
    def __init__(self, turns):
        self.turns = list(turns)

    def __call__(self, messages, tools, *, case_id, actor, temperature=None, tags=None):
        if self.turns:
            return self.turns.pop(0)
        return {"role": "assistant", "content": "done", "tool_calls": None}


def test_no_batches_is_a_clean_empty_report(env):
    store, repo, rel_id, run = env
    out = replay_mod.replay(store, repo, CASE, rel_id, run, session=SESSION, sample=1, seed=1)
    assert out == {"batches": 0, "flipped": 0, "flip_rate": 0.0}


def test_the_same_decision_is_not_a_flip(env):
    store, repo, rel_id, run = env
    _seed_llm_calls(store, rel_id, run, batch=1)
    replay_llm = StubLLM([
        {"role": "assistant", "content": "matching", "tool_calls": [_make_match_call(cid="r1")]},
    ])
    out = replay_mod.replay(store, repo, CASE, rel_id, run, session=SESSION, sample=1, seed=1,
                            complete_fn=replay_llm)
    assert out["batches"] == 1
    assert out["flipped"] == 0
    assert out["flip_rate"] == 0.0


def test_a_different_decision_is_a_flip(env):
    store, repo, rel_id, run = env
    _seed_llm_calls(store, rel_id, run, batch=1)
    # This time the (replayed) model matches nothing.
    replay_llm = StubLLM([])
    out = replay_mod.replay(store, repo, CASE, rel_id, run, session=SESSION, sample=1, seed=1,
                            complete_fn=replay_llm)
    assert out["batches"] == 1
    assert out["flipped"] == 1
    assert out["flip_rate"] == 1.0


def test_replay_never_writes_to_the_real_repo(env):
    store, repo, rel_id, run = env
    _seed_llm_calls(store, rel_id, run, batch=1)
    replay_llm = StubLLM([
        {"role": "assistant", "content": "matching", "tool_calls": [_make_match_call(cid="r1")]},
    ])
    replay_mod.replay(store, repo, CASE, rel_id, run, session=SESSION, sample=1, seed=1,
                      complete_fn=replay_llm)
    assert repo.live_matches(CASE, rel_id) == []
    assert repo.rejected_pairs(CASE, rel_id) == []


def test_sample_never_exceeds_the_batches_available(env):
    store, repo, rel_id, run = env
    _seed_llm_calls(store, rel_id, run, batch=1)
    out = replay_mod.replay(store, repo, CASE, rel_id, run, session=SESSION, sample=5, seed=1,
                            complete_fn=StubLLM([]))
    assert out["batches"] == 1
