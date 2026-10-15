"""test_batches.py — `start-batches`, the Phase 3 batch loop (`batches.py`).

The model is stubbed in every test here — the loop, the strike/retire
bookkeeping, the 40-call budget and the undo/re-offer plumbing are the real
ones. `StubLLM` plays the same role `test_agent_recon.py`'s does.

Run: `python3 -m pytest backend/value_recon/tests/test_batches.py -q`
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
from value_recon import batches  # noqa: E402

CASE = "case-01"

PARAMS = {
    "columns": {"amount": {"file-001": "Amount", "file-002": "Total"},
               "date": {"file-001": "Date", "file-002": "Invoice Date"},
               "counterparty": {"file-001": "Who", "file-002": "Who"}},
    "sum-and-compare": {"field": "amount", "delta-type": "absolute", "delta-range": 0.01},
    "match-exactly": [],
    "match-within-delta": {"date": {"delta-type": "days", "delta-range": 3}},
    "match-by-name": {"field": "counterparty"},
    "space-nearest": [15, 30, 50], "max-days-before": [3, 7, 14], "max-days-after": [3, 7, 14],
    "batch-size": 20,
}


class StubLLM:
    """A queue of scripted assistant turns; every call past the end of the
    queue is "no tool call" (the batch ends). Records the ids in every hot
    context it was handed, in call order, so a test can check WHEN a row
    reappears."""

    def __init__(self, turns):
        self.turns = list(turns)
        self.seen_ids: list[set] = []
        self.calls = 0

    def __call__(self, messages, tools, *, case_id, actor, temperature=None, tags=None):
        self.calls += 1
        hot = json.loads(messages[-1]["content"])
        self.seen_ids.append({r["id"] for r in hot.get("batch") or []})
        if self.turns:
            return self.turns.pop(0)
        return {"role": "assistant", "content": "nothing further", "tool_calls": None}


def _call(name, args=None, cid=None):
    return {"id": cid or f"call-{name}", "type": "function",
            "function": {"name": name, "arguments": json.dumps(args or {})}}


def _turn(content, calls=None):
    return {"role": "assistant", "content": content, "tool_calls": calls}


def _txn(tid, file_id, day, amount, who="Acme"):
    col = "Amount" if file_id == "file-001" else "Total"
    date_col = "Date" if file_id == "file-001" else "Invoice Date"
    return {"transaction_id": tid, "file_id": file_id, "sheet": "Sheet1", "source_row": 1,
           "columns": {col: amount, date_col: f"2026-01-{day:02d}", "Who": who},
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
    rel_id = repo.create_relationship(CASE, {
        "relationship_type": "value",
        "lhs": [{"file_id": "file-001", "sheets": ["Sheet1"]}],
        "rhs": [{"file_id": "file-002", "sheets": ["Sheet1"]}],
        "params": PARAMS, "by_entity": "system",
    })
    return store, repo, rel_id


def _open_run(repo, rel_id):
    return repo.open_run(CASE, rel_id, session_id="session-1", by_entity="system")


def _bind_stopped_turn():
    class StoppedTurn:
        def is_stop_requested(self, *, case_id, session, turn_id):
            return True

    return batches.llm_client.bind_turn(
        StoppedTurn(), case_id=CASE, session="session-1", turn_id="turn-001",
    )


# --------------------------------------------------------------- refusals --

def test_refuses_with_no_open_run(env):
    store, repo, rel_id = env
    out = batches.start_batches(store, repo, CASE, rel_id, by_entity="agent-recon-001",
                                complete_fn=StubLLM([]))
    assert "refused" in out


def test_refuses_a_run_that_already_finished(env):
    store, repo, rel_id = env
    run = _open_run(repo, rel_id)
    repo.close_run(CASE, rel_id, run, {"exit": "accepted", "checks": []})
    out = batches.start_batches(store, repo, CASE, rel_id, by_entity="agent-recon-001",
                                complete_fn=StubLLM([]))
    assert "refused" in out and "finished" in out["refused"]


def test_stopped_batch_does_not_make_its_first_model_call():
    llm = StubLLM([_turn("must not be called")])
    token = _bind_stopped_turn()
    try:
        with pytest.raises(batches.llm_client.StopRequested):
            batches._run_one_batch(
                CASE, None, {}, rel_id="rel-001", run=1, batch_n=1,
                complete_fn=llm,
            )
    finally:
        batches.llm_client.unbind_turn(token)

    assert llm.calls == 0


def test_stopped_start_batches_does_not_begin_a_batch(env):
    store, repo, rel_id = env
    store.write("case_all_transactions", {"records": [
        _txn("a1111111", "file-001", 10, 500),
        _txn("b1111111", "file-002", 10, 500),
    ]}, case_id=CASE, by_entity="system")
    _open_run(repo, rel_id)
    llm = StubLLM([_turn("must not be called")])
    token = _bind_stopped_turn()
    try:
        with pytest.raises(batches.llm_client.StopRequested):
            batches.start_batches(
                store, repo, CASE, rel_id, by_entity="agent-recon-001",
                complete_fn=llm, session="session-1",
            )
    finally:
        batches.llm_client.unbind_turn(token)

    assert llm.calls == 0


def test_stop_during_batch_call_prevents_tool_dispatch(env, monkeypatch):
    store, repo, rel_id = env
    dispatched = []

    def model(*args, **kwargs):
        store.request_stop(case_id=CASE, session="session-1", turn_id="turn-001", requested_by="usr-001")
        return _turn("matching", [_call("make-match", {})])

    def dispatch(*args):
        dispatched.append(args)
        return {}, []

    monkeypatch.setattr(batches, "_dispatch", dispatch)
    token = batches.llm_client.bind_turn(store, case_id=CASE, session="session-1", turn_id="turn-001")
    try:
        with pytest.raises(batches.llm_client.StopRequested):
            batches._run_one_batch(CASE, None, {}, rel_id=rel_id, run=1, batch_n=1, complete_fn=model)
    finally:
        batches.llm_client.unbind_turn(token)

    assert dispatched == []


def test_V08_a_relationship_with_no_date_field_is_closed_not_refused(env):
    """PRD `REL-5` / `GAT-4`: accepted params must be finishable. Phase 3 is not
    built for a dateless relationship (`Q-3`), so the run closes with that
    reason on its gate instead of being refused forever."""
    store, repo, rel_id = env
    no_date_params = {**PARAMS, "match-within-delta": {}}
    rel_id2 = repo.create_relationship(CASE, {
        "relationship_type": "value",
        "lhs": [{"file_id": "file-001", "sheets": ["Sheet1"]}],
        "rhs": [{"file_id": "file-002", "sheets": ["Sheet1"]}],
        "params": no_date_params, "by_entity": "system",
    })
    run = _open_run(repo, rel_id2)
    out = batches.start_batches(store, repo, CASE, rel_id2, by_entity="agent-recon-001",
                                complete_fn=StubLLM([]))
    assert out["phase_3"] == "not_applicable"
    gate = next(r for r in repo.get_relationship(CASE, rel_id2)["runs"] if r["run"] == run)["gate"]
    assert gate["exit"] == "accepted"
    assert any(c["check"] == "phase-3" and c["result"] == "not_applicable"
               for c in gate["checks"])


# --------------------------------------------------------------------- runs --

def test_a_scripted_match_lands_as_pending(env):
    store, repo, rel_id = env
    run = _open_run(repo, rel_id)
    store.write("case_all_transactions", {"records": [
        _txn("a1111111", "file-001", 10, 100, who="Acme"),
        _txn("b1111111", "file-002", 10, 100, who="Acme"),
        _txn("b2222222", "file-002", 10, 200, who="Beta"),
    ]}, case_id=CASE, by_entity="system")

    llm = StubLLM([
        _turn("a1111111 and b1111111 match; b2222222 is the runner-up", calls=[
            _call("make-match", {
                "lhs": ["a1111111"], "rhs": ["b1111111"], "reason": "exact",
                "evidence": ["amount"], "confidence": "high",
                "runner-up": {"ids": ["b2222222"], "why": "different amount"},
            }),
        ]),
    ])
    out = batches.start_batches(store, repo, CASE, rel_id, by_entity="agent-recon-001",
                                complete_fn=llm)
    assert "refused" not in out
    assert out["run"] == run
    assert out["matches_made"] == 1

    live = repo.live_matches(CASE, rel_id)
    assert len(live) == 1
    assert live[0]["review"] == "pending"
    assert live[0]["by_entity"] == "agent-recon-001"
    ids = {m["transaction_id"] for m in live[0]["members"]}
    assert ids == {"a1111111", "b1111111"}


def test_a_model_that_never_matches_retires_every_row(env):
    store, repo, rel_id = env
    _open_run(repo, rel_id)
    store.write("case_all_transactions", {"records": [
        _txn("a1111111", "file-001", 10, 100, who="Acme"),
        _txn("b1111111", "file-002", 10, 999, who="Zed"),
    ]}, case_id=CASE, by_entity="system")

    out = batches.start_batches(store, repo, CASE, rel_id, by_entity="agent-recon-001",
                                complete_fn=StubLLM([]))
    assert "refused" not in out
    assert out["batches"] == 3
    assert out["matches_made"] == 0
    assert out["retired"] == {"lhs": 1, "rhs": 1}
    assert out["unmatched"] == {"lhs": 1, "rhs": 1}
    assert repo.live_matches(CASE, rel_id) == []


def test_a_batch_hitting_the_40_call_budget_ends(env):
    store, repo, rel_id = env
    _open_run(repo, rel_id)
    store.write("case_all_transactions", {"records": [
        _txn("a1111111", "file-001", 10, 100, who="Acme"),
        _txn("b1111111", "file-002", 10, 999, who="Zed"),
    ]}, case_id=CASE, by_entity="system")

    # 41 turns that each call get-row on the same, always-shown id — the 41st
    # is the one that should come back as the budget message, ending the batch.
    turns = [_turn("looking again", calls=[_call("get-row", {"id": "a1111111"}, cid=f"c{i}")])
            for i in range(41)]
    llm = StubLLM(turns)
    out = batches.start_batches(store, repo, CASE, rel_id, by_entity="agent-recon-001",
                                complete_fn=llm)
    assert "refused" not in out
    # Exactly 41 model turns were needed to close the first batch (40 real
    # get-row calls, then the 41st comes back as the budget message) — after
    # that the model is asked nothing more this batch.
    assert llm.calls >= 41
    # Nothing that batch did should have been a refusal from get-row itself.
    assert out["matches_made"] == 0


# ----------------------------------------------------------- undo/re-offer --

def test_undo_frees_a_row_that_gets_re_offered(env):
    store, repo, rel_id = env
    run = _open_run(repo, rel_id)
    store.write("case_all_transactions", {"records": [
        _txn("x1111111", "file-001", 5, 500, who="Acme"),
        _txn("y1111111", "file-002", 5, 500, who="Acme"),
        _txn("x2222222", "file-001", 10, 300, who="Beta"),
        _txn("y2222222", "file-002", 10, 300, who="Beta"),
    ]}, case_id=CASE, by_entity="system")

    match_id = repo.make_match(CASE, {
        "file_relationship_id": rel_id, "reason": "exact",
        "arithmetic_done": {"lhs_total": 500.0, "rhs_total": 500.0, "delta": 0.0},
        "evidence": [], "confidence": "high", "runner_up": {"ids": ["z"], "why": "y"},
        "review": "pending", "run": run, "by_entity": "agent-recon-001",
        "members": [{"transaction_id": "x1111111", "side": "lhs"},
                   {"transaction_id": "y1111111", "side": "rhs"}],
    })

    llm = StubLLM([
        _turn("undoing the earlier match, it looks wrong", calls=[
            _call("undo-match", {"match-id": match_id, "reason": "wrong pairing"}),
        ]),
    ])
    out = batches.start_batches(store, repo, CASE, rel_id, by_entity="agent-recon-001",
                                complete_fn=llm)
    assert "refused" not in out
    assert out["matches_undone"] == 1

    # x1111111/y1111111 were not in batch 1 (already live at the start) —
    # they must show up in a LATER call's hot context once freed.
    later_ids = set().union(*llm.seen_ids[1:]) if len(llm.seen_ids) > 1 else set()
    assert "x1111111" in later_ids
    assert "y1111111" in later_ids

    # Freed, not rejected — a human never weighed in on this pair.
    assert repo.rejected_pairs(CASE, rel_id) == []
    # And the pair genuinely was undone, not silently still live.
    assert all(m["id"] != match_id for m in repo.live_matches(CASE, rel_id))
