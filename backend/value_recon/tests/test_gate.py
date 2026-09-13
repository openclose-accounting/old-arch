"""test_gate.py — `end_of_run_gate` (`gate.py`), re-reading everything from
the database rather than trusting the loop's memory (`recon-crux.md` § 4,
`reAct.md` § 13.3).

Run: `python3 -m pytest backend/value_recon/tests/test_gate.py -q`
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

from store.json_store import JsonStore  # noqa: E402
from store.recon_repo import JsonReconRepo  # noqa: E402
from value_recon import gate  # noqa: E402

CASE = "case-01"

PARAMS = {
    "columns": {"amount": {"file-001": "Amount", "file-002": "Total"},
               "date": {"file-001": "Date", "file-002": "Invoice Date"}},
    "sum-and-compare": {"field": "amount", "delta-type": "absolute", "delta-range": 0.01},
    "match-exactly": [],
    "match-within-delta": {"date": {"delta-type": "days", "delta-range": 3}},
    "space-nearest": [15, 30, 50], "max-days-before": [3, 7, 14], "max-days-after": [3, 7, 14],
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
    store.write("case_all_transactions", {"records": [
        _txn("a1111111", "file-001", 10, 100),   # matched to b1111111
        _txn("b1111111", "file-002", 10, 100),
        _txn("c1111111", "file-001", 12, 50),     # left unmatched
        _txn("d1111111", "file-002", 12, 70),     # left unmatched
    ]}, case_id=CASE, by_entity="system")
    run = repo.open_run(CASE, rel_id, session_id="session-1", by_entity="system")
    repo.make_match(CASE, {
        "file_relationship_id": rel_id, "reason": "exact",
        "arithmetic_done": {"lhs_total": 100.0, "rhs_total": 100.0, "delta": 0.0},
        "evidence": [], "confidence": None, "runner_up": None, "review": None,
        "run": run, "by_entity": "system",
        "members": [{"transaction_id": "a1111111", "side": "lhs"},
                   {"transaction_id": "b1111111", "side": "rhs"}],
    })
    return store, repo, rel_id, run


def test_a_clean_run_passes_with_rows_unmatched(env):
    store, repo, rel_id, run = env
    result = gate.end_of_run_gate(store, repo, CASE, rel_id, run)
    assert result["exit"] == "accepted"
    assert "exit_code" not in result
    for check in result["checks"]:
        assert check["result"] == "pass", check


def test_evidence_free_system_matches_do_not_fail_schema(env):
    """Phase 1/2 matches carry `evidence: []` by design (`rules.py`) — the
    schema check must not treat emptiness itself as an error."""
    store, repo, rel_id, run = env
    result = gate.end_of_run_gate(store, repo, CASE, rel_id, run)
    schema_check = next(c for c in result["checks"] if c["check"] == "schema")
    assert schema_check["result"] == "pass"


def test_tampering_a_members_amount_fails_re_sum(env):
    store, repo, rel_id, run = env
    doc = store.read("case_all_transactions", case_id=CASE)
    for r in doc["records"]:
        if r["transaction_id"] == "b1111111":
            r["columns"]["Total"] = 999
    store.write("case_all_transactions", doc, case_id=CASE, by_entity="system")

    result = gate.end_of_run_gate(store, repo, CASE, rel_id, run)
    assert result["exit"] == "forced_invalid_outcome"
    assert result["exit_code"] == 2
    re_sum = next(c for c in result["checks"] if c["check"] == "re-sum")
    assert re_sum["result"] == "fail"
    assert re_sum["errors"]


def test_a_second_live_match_on_the_same_transaction_fails_one_live_match(env):
    store, repo, rel_id, run = env
    # Bypass `JsonReconRepo.make_match`'s own AlreadyMatched check by writing
    # straight to the document, the way `notes/todo.md` T10's test asks:
    # "inserting a second live match (bypassing the index in the JSON repo)".
    path = repo._doc_path(CASE, rel_id)
    doc = repo._read_doc(path)
    doc["matches"].append({
        "id": "recon-999", "file_relationship_id": rel_id, "status": "live",
        "reason": "exact", "arithmetic_done": {"lhs_total": 100.0, "rhs_total": 100.0,
                                                "delta": 0.0},
        "evidence": [], "confidence": None, "runner_up": None, "review": None, "run": run,
        "created_at": "2026-01-01T00:00:00.000Z", "by_entity": "system", "by_user_id": None,
        "members": [{"transaction_id": "a1111111", "side": "lhs"},
                   {"transaction_id": "d1111111", "side": "rhs"}],
    })
    repo._write_doc(path, doc)

    result = gate.end_of_run_gate(store, repo, CASE, rel_id, run)
    assert result["exit"] == "forced_invalid_outcome"
    one_live = next(c for c in result["checks"] if c["check"] == "one-live-match")
    assert one_live["result"] == "fail"
    assert "a1111111" in one_live["errors"][0]
