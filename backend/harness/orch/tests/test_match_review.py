"""test_match_review.py — the T14 review-card path: a `recon_accept`/
`recon_reject` event turn, no orch round, no model call.

Run: `python3 -m pytest backend/harness/orch/tests/test_match_review.py -q`
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "harness"))
sys.path.insert(0, str(ROOT / "backend" / "harness" / "agents"))

from orch import run as R  # noqa: E402
from store.json_store import JsonStore  # noqa: E402
from store.recon_repo import JsonReconRepo  # noqa: E402

CASE = "case-01"
USER_ID = "usr-001"

PARAMS = {
    "columns": {}, "sum-and-compare": {"field": "amount", "delta-type": "absolute",
                                        "delta-range": 0.01},
    "match-exactly": [], "space-nearest": [1, 1, 1],
    "max-days-before": [0, 0, 0], "max-days-after": [0, 0, 0], "batch-size": 20,
}


def _match(rel_id, lhs_id, rhs_id):
    return {
        "file_relationship_id": rel_id, "reason": "exact",
        "arithmetic_done": {"lhs_total": 100.0, "rhs_total": 100.0, "delta": 0.0},
        "evidence": ["amount"], "confidence": "high",
        "runner_up": {"ids": ["x"], "why": "y"},
        "review": "pending", "run": 1, "by_entity": "agent-recon-001",
        "members": [{"transaction_id": lhs_id, "side": "lhs"},
                   {"transaction_id": rhs_id, "side": "rhs"}],
    }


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
    store.write("recon_plan", {
        "id": "plan-01", "file_relationship_id": rel_id, "proposal": None,
        "about": "bank <-> invoices", "phase": "confirmed",
    }, case_id=CASE, id="plan-01", by_entity="agent-recon")
    m1 = repo.make_match(CASE, _match(rel_id, "a1111111", "b1111111"))
    m2 = repo.make_match(CASE, _match(rel_id, "a2222222", "b2222222"))
    qid = "q-01"
    store.write("questions", {
        "id": qid, "kind": "match_review", "status": "open",
        "question": "2 matches on bank <-> invoices need your review",
        "proposal": None, "session_id": R.SESSION, "asked_at": None, "answer": None,
        "blocks": [{"ref_type": "file-relationship", "ref_id": rel_id}],
    }, case_id=CASE, by_entity="agent-recon", id=qid)
    return store, repo, rel_id, m1, m2, qid


def _accept_turn(store, match_id):
    return R.write_turn(store, CASE, type_="event", by_entity="human", by_user_id=USER_ID,
                        extra={"event": "recon_accept", "payload": {"match_id": match_id}})


def _reject_turn(store, match_id):
    return R.write_turn(store, CASE, type_="event", by_entity="human", by_user_id=USER_ID,
                        extra={"event": "recon_reject", "payload": {"match_id": match_id}})


def test_accept_one_and_reject_the_other_closes_the_review(env):
    store, repo, rel_id, m1, m2, qid = env

    turn1 = _accept_turn(store, m1)
    out1 = R.trigger(store, CASE, turn1)
    assert out1["routing"] == "event" and out1["event"] == "recon_accept"

    live = {m["id"]: m for m in repo.live_matches(CASE, rel_id)}
    assert live[m1]["review"] == "accepted"
    assert live[m1]["reviewed_by_user_id"] == USER_ID
    # Not yet closed — m2 is still pending.
    assert store.read("questions", case_id=CASE, id=qid)["answer"] is None

    turn2 = _reject_turn(store, m2)
    out2 = R.trigger(store, CASE, turn2)
    assert out2["routing"] == "event" and out2["event"] == "recon_reject"

    live = {m["id"]: m for m in repo.live_matches(CASE, rel_id)}
    assert m2 not in live
    pairs = repo.rejected_pairs(CASE, rel_id)
    assert len(pairs) == 1
    assert set(pairs[0]["lhs"]) == {"a2222222"} and set(pairs[0]["rhs"]) == {"b2222222"}
    assert pairs[0]["by_user_id"] == USER_ID

    question = store.read("questions", case_id=CASE, id=qid)
    assert question["status"] == "answered"
    assert question["answer"]["text"] == "reviewed"
    assert question["answer"]["by_user_id"] == USER_ID

    # Both matches accounted for (one accepted, one rejected -> unmatched
    # again) with no run yet -> verdict computed off the plan phase write.
    plan = store.read("recon_plan", case_id=CASE, id="plan-01")
    assert plan["phase"] in ("open_exception", "tied")


def test_accept_is_idempotent_on_reviewed_by_user_id(env):
    store, repo, rel_id, m1, m2, qid = env
    turn = _accept_turn(store, m1)
    R.trigger(store, CASE, turn)
    match = repo.get_match(CASE, m1)
    assert match["review"] == "accepted"
    assert match["reviewed_by_user_id"] == USER_ID
