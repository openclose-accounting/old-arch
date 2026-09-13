"""test_verdict.py — `verdict()` and `phase_for()` (`verdict.py`, T11).

Run: `python3 -m pytest backend/value_recon/tests/test_verdict.py -q`
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

from store.json_store import JsonStore  # noqa: E402
from store.recon_repo import JsonReconRepo  # noqa: E402
from value_recon import verdict as V  # noqa: E402

CASE = "case-01"

PARAMS = {
    "columns": {}, "sum-and-compare": {"field": "amount", "delta-type": "absolute",
                                        "delta-range": 0.01},
    "match-exactly": [], "space-nearest": [1, 1, 1],
    "max-days-before": [0, 0, 0], "max-days-after": [0, 0, 0], "batch-size": 20,
}


def _txn(tid, file_id, amount):
    return {"transaction_id": tid, "file_id": file_id, "sheet": "Sheet1", "source_row": 1,
           "columns": {"Amount": amount}, "note": None, "edit_log": []}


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


def _match(rel_id, lhs_id, rhs_id, *, delta=0.0, review=None, by_entity="system",
          extra_members=None):
    members = [{"transaction_id": lhs_id, "side": "lhs"},
              {"transaction_id": rhs_id, "side": "rhs"}]
    if extra_members:
        members.extend(extra_members)
    return {
        "file_relationship_id": rel_id, "reason": "exact",
        "arithmetic_done": {"lhs_total": 100.0, "rhs_total": 100.0 - delta, "delta": delta},
        "evidence": [], "confidence": None, "runner_up": None, "review": review,
        "run": 1, "by_entity": by_entity, "members": members,
    }


def test_invalid_outcome_wins_over_everything_else(env):
    store, repo, rel_id = env
    run = repo.open_run(CASE, rel_id, session_id="s1", by_entity="system")
    repo.close_run(CASE, rel_id, run, {"exit": "forced_invalid_outcome", "checks": []})
    assert V.verdict(repo, CASE, rel_id) == "INVALID_OUTCOME"
    assert V.phase_for("INVALID_OUTCOME") is None


def test_a_pending_review_is_parked(env):
    store, repo, rel_id = env
    store.write("case_all_transactions", {"records": [
        _txn("a1111111", "file-001", 100), _txn("b1111111", "file-002", 100)]},
        case_id=CASE, by_entity="system")
    repo.make_match(CASE, _match(rel_id, "a1111111", "b1111111", review="pending",
                                 by_entity="agent-recon-001"))
    assert V.verdict(repo, CASE, rel_id) == "PARKED"
    assert V.phase_for("PARKED") is None


def test_an_unmatched_row_is_genuine_variance(env):
    store, repo, rel_id = env
    store.write("case_all_transactions", {"records": [
        _txn("a1111111", "file-001", 100), _txn("b1111111", "file-002", 100),
        _txn("c1111111", "file-001", 50)]},
        case_id=CASE, by_entity="system")
    repo.make_match(CASE, _match(rel_id, "a1111111", "b1111111"))
    assert V.verdict(repo, CASE, rel_id) == "GENUINE_VARIANCE"
    assert V.phase_for("GENUINE_VARIANCE") == "open_exception"


def test_every_row_matched_exactly_is_matched(env):
    store, repo, rel_id = env
    store.write("case_all_transactions", {"records": [
        _txn("a1111111", "file-001", 100), _txn("b1111111", "file-002", 100)]},
        case_id=CASE, by_entity="system")
    repo.make_match(CASE, _match(rel_id, "a1111111", "b1111111"))
    assert V.verdict(repo, CASE, rel_id) == "MATCHED"
    assert V.phase_for("MATCHED") == "tied"


def test_a_nonzero_delta_is_matched_with_explanations(env):
    store, repo, rel_id = env
    store.write("case_all_transactions", {"records": [
        _txn("a1111111", "file-001", 100), _txn("b1111111", "file-002", 99)]},
        case_id=CASE, by_entity="system")
    repo.make_match(CASE, _match(rel_id, "a1111111", "b1111111", delta=1.0))
    assert V.verdict(repo, CASE, rel_id) == "MATCHED_WITH_EXPLANATIONS"
    assert V.phase_for("MATCHED_WITH_EXPLANATIONS") == "tied"


def test_more_than_two_members_is_matched_with_explanations(env):
    store, repo, rel_id = env
    store.write("case_all_transactions", {"records": [
        _txn("a1111111", "file-001", 500), _txn("b1111111", "file-002", 485),
        _txn("b2222222", "file-002", 15)]},
        case_id=CASE, by_entity="system")
    repo.make_match(CASE, _match(rel_id, "a1111111", "b1111111",
                                 extra_members=[{"transaction_id": "b2222222", "side": "rhs"}]))
    assert V.verdict(repo, CASE, rel_id) == "MATCHED_WITH_EXPLANATIONS"


def test_no_runs_and_no_matches_is_matched_when_nothing_is_unmatched(env):
    # An edge case worth pinning: a relationship with no rows at all — no
    # run yet, nothing live, nothing unmatched — reads as MATCHED rather
    # than raising on an empty `runs` list.
    store, repo, rel_id = env
    store.write("case_all_transactions", {"records": []}, case_id=CASE, by_entity="system")
    assert V.verdict(repo, CASE, rel_id) == "MATCHED"
