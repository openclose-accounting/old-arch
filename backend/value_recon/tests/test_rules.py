"""test_rules.py — Phases 1–2 (`run-rules`).

Run: `python3 -m pytest backend/value_recon/tests/test_rules.py -q`
"""

from __future__ import annotations

import random
import sys
from decimal import Decimal
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

from store.json_store import JsonStore  # noqa: E402
from store.recon_repo import JsonReconRepo  # noqa: E402
from value_recon import rules  # noqa: E402
from value_recon.rules import RowView, _candidates, _mark_duplicates, _row_view  # noqa: E402

CASE = "case-01"
CASE_METADATA = {
    "name": "Case One", "mode": "accounting", "registry_version": "v1",
    "measures": [], "period_start": "2026-01-01", "period_end": "2026-06-30",
}


def _mk_store(tmp_path):
    store = JsonStore(tmp_path)
    store.write("case_metadata", CASE_METADATA, case_id=CASE, by_entity="system")
    return store


def _seed_relationship(store, repo, *, lhs_file: str, rhs_file: str, params: dict) -> str:
    for fid in (lhs_file, rhs_file):
        if not store.exists("file_profiles", case_id=CASE, id=fid):
            store.write("file_profiles", {
                "file_id": fid, "key": fid, "filename": f"{fid}.xlsx", "content_hash": "h",
                "sheets": ["Sheet1"], "money_columns": [], "columns": [],
            }, case_id=CASE, id=fid, by_entity="system")
    rel_id = repo.create_relationship(CASE, {
        "relationship_type": "value",
        "lhs": [{"file_id": lhs_file, "sheets": ["Sheet1"]}],
        "rhs": [{"file_id": rhs_file, "sheets": ["Sheet1"]}],
        "params": params, "by_entity": "system",
    })
    plan_ids = store.list_ids("recon_plan", case_id=CASE)
    n = len(plan_ids) + 1
    plan_id = f"plan-{n:02d}"
    store.write("recon_plan", {
        "id": plan_id, "file_relationship_id": rel_id, "proposal": None,
        "about": "test", "phase": "confirmed",
    }, case_id=CASE, id=plan_id, by_entity="orchestrator")
    return rel_id


def _write_txns(store, txns: list) -> None:
    doc = {"records": []}
    try:
        doc = store.read("case_all_transactions", case_id=CASE)
    except Exception:
        pass
    doc["records"] = (doc.get("records") or []) + txns
    store.write("case_all_transactions", doc, case_id=CASE, by_entity="system")


def _txn(tid, file_id, row, **cols):
    return {"transaction_id": tid, "file_id": file_id, "sheet": "Sheet1",
            "source_row": row, "columns": cols, "note": None, "edit_log": []}


# ------------------------------------------------------------ domain 1: cash --

CASH_PARAMS = {
    "columns": {"amount": {"file-001": "Amount", "file-002": "Total"},
               "date": {"file-001": "Date", "file-002": "Invoice Date"},
               "currency": {"file-001": "Ccy", "file-002": "Currency"}},
    "sum-and-compare": {"field": "amount", "delta-type": "absolute", "delta-range": 0.01},
    "match-exactly": ["currency"],
    "match-within-delta": {"date": {"delta-type": "days", "delta-range": 2}},
    "space-nearest": [15, 30, 50], "max-days-before": [3, 7, 14], "max-days-after": [3, 7, 14],
    "batch-size": 20,
}


def test_classic_transactions_with_a_2_day_lag(tmp_path):
    store = _mk_store(tmp_path)
    repo = JsonReconRepo(tmp_path)
    rel_id = _seed_relationship(store, repo, lhs_file="file-001", rhs_file="file-002",
                                params=CASH_PARAMS)
    _write_txns(store, [
        _txn("a1111111", "file-001", 2, Amount=100, Date="2026-01-01", Ccy="USD"),
        _txn("b1111111", "file-002", 2, Total=100, **{"Invoice Date": "2026-01-03"}, Currency="USD"),
    ])
    out = rules.run_rules(store, repo, CASE, rel_id, session="session-1",
                          failed_this_task=set())
    assert out["matched"] == 1
    assert out["unmatched"] == {"lhs": 0, "rhs": 0}

    live = repo.live_matches(CASE, rel_id)
    assert len(live) == 1
    assert live[0]["reason"] == "exact"
    assert live[0]["arithmetic_done"] == {"lhs_total": 100.0, "rhs_total": 100.0, "delta": 0.0}
    assert {m["transaction_id"] for m in live[0]["members"]} == {"a1111111", "b1111111"}


def test_two_lhs_rows_with_the_same_single_rhs_candidate_match_neither(tmp_path):
    store = _mk_store(tmp_path)
    repo = JsonReconRepo(tmp_path)
    rel_id = _seed_relationship(store, repo, lhs_file="file-001", rhs_file="file-002",
                                params=CASH_PARAMS)
    _write_txns(store, [
        _txn("a1111111", "file-001", 2, Amount=100, Date="2026-01-01", Ccy="USD"),
        _txn("a2222222", "file-001", 3, Amount=100, Date="2026-01-01", Ccy="USD"),
        _txn("b1111111", "file-002", 2, Total=100, **{"Invoice Date": "2026-01-01"}, Currency="USD"),
    ])
    out = rules.run_rules(store, repo, CASE, rel_id, session="session-1",
                          failed_this_task=set())
    # a1111111 and a2222222 share exact_key+amount, so they are ALSO a Phase 1
    # with-duplicates-group on lhs — excluded from Phase 2 on that ground too.
    # Use distinct dates to keep them OUT of a duplicates group and prove the
    # "two candidates, one back-reference" rule specifically.
    assert out["matched"] == 0
    assert out["unmatched"] == {"lhs": 2, "rhs": 1}
    assert repo.live_matches(CASE, rel_id) == []


def test_two_lhs_rows_wanting_one_rhs_row_neither_matches_even_without_duplicates(tmp_path):
    store = _mk_store(tmp_path)
    repo = JsonReconRepo(tmp_path)
    rel_id = _seed_relationship(store, repo, lhs_file="file-001", rhs_file="file-002",
                                params=CASH_PARAMS)
    _write_txns(store, [
        # Different dates -> NOT a with-duplicates-group (amount ties but the
        # dup check only looks at exact_key + amount, which DOES still match —
        # so use different currencies... no: match-exactly is currency only.
        # Make amounts differ slightly so they are not Phase-1 duplicates, but
        # both still land inside rhs's absolute delta-range.
        _txn("a1111111", "file-001", 2, Amount=Decimal("100.00"), Date="2026-01-01", Ccy="USD"),
        _txn("a2222222", "file-001", 3, Amount=Decimal("100.01"), Date="2026-01-01", Ccy="USD"),
        _txn("b1111111", "file-002", 2, Total=Decimal("100.005"), **{"Invoice Date": "2026-01-01"},
             Currency="USD"),
    ])
    out = rules.run_rules(store, repo, CASE, rel_id, session="session-1",
                          failed_this_task=set())
    assert out["matched"] == 0
    assert repo.live_matches(CASE, rel_id) == []


def test_a_with_duplicates_row_is_never_matched_by_phase_2(tmp_path):
    store = _mk_store(tmp_path)
    repo = JsonReconRepo(tmp_path)
    rel_id = _seed_relationship(store, repo, lhs_file="file-001", rhs_file="file-002",
                                params=CASH_PARAMS)
    _write_txns(store, [
        _txn("a1111111", "file-001", 2, Amount=100, Date="2026-01-01", Ccy="USD"),
        _txn("a2222222", "file-001", 3, Amount=100, Date="2026-01-01", Ccy="USD"),
        _txn("b1111111", "file-002", 2, Total=100, **{"Invoice Date": "2026-01-01"}, Currency="USD"),
        _txn("b2222222", "file-002", 3, Total=100, **{"Invoice Date": "2026-01-01"}, Currency="USD"),
    ])
    out = rules.run_rules(store, repo, CASE, rel_id, session="session-1",
                          failed_this_task=set())
    assert out["matched"] == 0
    assert out["dup_groups"] == 2   # one on each side
    assert out["unmatched"] == {"lhs": 2, "rhs": 2}


# --------------------------------------------------------- shuffle order --

def test_candidate_order_does_not_change_the_outcome():
    """recon-crux: "candidates are counted before anything is matched, so any
    order gives the same result" — exercised directly on the pure helpers,
    shuffled many times."""
    params = CASH_PARAMS
    lhs_txns = [_txn(f"a{i:07d}", "file-001", i, Amount=100 + i, Date="2026-01-01", Ccy="USD")
               for i in range(8)]
    rhs_txns = [_txn(f"b{i:07d}", "file-002", i, Total=100 + i,
                     **{"Invoice Date": "2026-01-01"}, Currency="USD")
               for i in range(8)]

    def _matched_pairs(lhs_order, rhs_order):
        lhs_rows = [_row_view(t, "lhs", params, {"date"}) for t in lhs_order]
        rhs_rows = [_row_view(t, "rhs", params, {"date"}) for t in rhs_order]
        cands = _candidates(lhs_rows, rhs_rows, params)
        pairs = set()
        for a in lhs_rows:
            if len(cands[a.id]) != 1:
                continue
            b = cands[a.id][0]
            back = cands[b.id]
            if len(back) == 1 and back[0].id == a.id:
                pairs.add((a.id, b.id))
        return pairs

    baseline = _matched_pairs(lhs_txns, rhs_txns)
    assert len(baseline) == 8
    for _ in range(5):
        shuffled_l = lhs_txns[:]
        shuffled_r = rhs_txns[:]
        random.shuffle(shuffled_l)
        random.shuffle(shuffled_r)
        assert _matched_pairs(shuffled_l, shuffled_r) == baseline


# --------------------------------------------------------- domain 2: stock --

STOCK_MOVEMENT_PARAMS = {
    "columns": {"qty": {"file-001": "Qty", "file-002": "Quantity"},
               "date": {"file-001": "Date", "file-002": "Movement Date"},
               "sku": {"file-001": "SKU", "file-002": "Item"},
               "uom": {"file-001": "UOM", "file-002": "Unit"}},
    "sum-and-compare": {"field": "qty", "delta-type": "absolute", "delta-range": 0},
    "match-exactly": ["sku", "uom"],
    "match-within-delta": {"date": {"delta-type": "days", "delta-range": 2}},
    "space-nearest": [15, 30, 50], "max-days-before": [2, 5, 10], "max-days-after": [2, 5, 10],
    "batch-size": 20,
}


def test_stock_movements(tmp_path):
    store = _mk_store(tmp_path)
    repo = JsonReconRepo(tmp_path)
    rel_id = _seed_relationship(store, repo, lhs_file="file-001", rhs_file="file-002",
                                params=STOCK_MOVEMENT_PARAMS)
    _write_txns(store, [
        _txn("a1111111", "file-001", 2, Qty=10, Date="2026-01-01", SKU="ABC", UOM="EA"),
        _txn("b1111111", "file-002", 2, Quantity=10, **{"Movement Date": "2026-01-02"},
             Item="ABC", Unit="EA"),
    ])
    out = rules.run_rules(store, repo, CASE, rel_id, session="session-1",
                          failed_this_task=set())
    assert out["matched"] == 1


def test_stock_movements_different_sku_never_candidates(tmp_path):
    store = _mk_store(tmp_path)
    repo = JsonReconRepo(tmp_path)
    rel_id = _seed_relationship(store, repo, lhs_file="file-001", rhs_file="file-002",
                                params=STOCK_MOVEMENT_PARAMS)
    _write_txns(store, [
        _txn("a1111111", "file-001", 2, Qty=10, Date="2026-01-01", SKU="ABC", UOM="EA"),
        _txn("b1111111", "file-002", 2, Quantity=10, **{"Movement Date": "2026-01-01"},
             Item="XYZ", Unit="EA"),
    ])
    out = rules.run_rules(store, repo, CASE, rel_id, session="session-1",
                          failed_this_task=set())
    assert out["matched"] == 0


# ----------------------------------------------------- domain 3: balances --

STOCK_BALANCE_PARAMS = {
    "columns": {"qty": {"file-001": "Qty", "file-002": "Balance"},
               "sku": {"file-001": "SKU", "file-002": "Item"},
               "location": {"file-001": "Loc", "file-002": "Warehouse"}},
    "sum-and-compare": {"field": "qty", "delta-type": "absolute", "delta-range": 0},
    "match-exactly": ["sku", "location"],
    "space-nearest": [15, 30, 50], "max-days-before": [0, 0, 0], "max-days-after": [0, 0, 0],
    "batch-size": 20,
}


def test_stock_balances_one_row_per_sku_and_location(tmp_path):
    store = _mk_store(tmp_path)
    repo = JsonReconRepo(tmp_path)
    rel_id = _seed_relationship(store, repo, lhs_file="file-001", rhs_file="file-002",
                                params=STOCK_BALANCE_PARAMS)
    _write_txns(store, [
        _txn("a1111111", "file-001", 2, Qty=50, SKU="ABC", Loc="WH1"),
        _txn("a2222222", "file-001", 3, Qty=30, SKU="ABC", Loc="WH2"),
        _txn("b1111111", "file-002", 2, Balance=50, Item="ABC", Warehouse="WH1"),
        _txn("b2222222", "file-002", 3, Balance=30, Item="ABC", Warehouse="WH2"),
    ])
    out = rules.run_rules(store, repo, CASE, rel_id, session="session-1",
                          failed_this_task=set())
    assert out["matched"] == 2
    assert out["unmatched"] == {"lhs": 0, "rhs": 0}


def test_stock_balances_several_rows_per_sku_need_sum_grouped_by(tmp_path):
    """recon-crux: "If a side has several rows per sku, set sum-grouped-by:
    sku and they are summed first." """
    store = _mk_store(tmp_path)
    repo = JsonReconRepo(tmp_path)
    params = dict(STOCK_BALANCE_PARAMS)
    params["sum-grouped-by"] = {"field": "sku"}
    rel_id = _seed_relationship(store, repo, lhs_file="file-001", rhs_file="file-002",
                                params=params)
    _write_txns(store, [
        # Two lhs lots of the same sku+location — folds to one grp- row of 80.
        _txn("a1111111", "file-001", 2, Qty=50, SKU="ABC", Loc="WH1"),
        _txn("a2222222", "file-001", 3, Qty=30, SKU="ABC", Loc="WH1"),
        _txn("b1111111", "file-002", 2, Balance=80, Item="ABC", Warehouse="WH1"),
    ])
    out = rules.run_rules(store, repo, CASE, rel_id, session="session-1",
                          failed_this_task=set())
    assert out["sum_groups"] == 1
    assert out["matched"] == 1
    live = repo.live_matches(CASE, rel_id)
    assert {m["transaction_id"] for m in live[0]["members"]} == \
        {"a1111111", "a2222222", "b1111111"}
    assert live[0]["arithmetic_done"] == {"lhs_total": 80.0, "rhs_total": 80.0, "delta": 0.0}


# ------------------------------------------------------------------- misc --

def test_refuses_when_rel_id_failed_earlier_this_task(tmp_path):
    store = _mk_store(tmp_path)
    repo = JsonReconRepo(tmp_path)
    rel_id = _seed_relationship(store, repo, lhs_file="file-001", rhs_file="file-002",
                                params=CASH_PARAMS)
    out = rules.run_rules(store, repo, CASE, rel_id, session="session-1",
                          failed_this_task={rel_id})
    assert "refused" in out


def test_refuses_when_no_plan_entry_points_at_the_relationship(tmp_path):
    store = _mk_store(tmp_path)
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
        "params": CASH_PARAMS, "by_entity": "system",
    })
    out = rules.run_rules(store, repo, CASE, rel_id, session="session-1",
                          failed_this_task=set())
    assert "refused" in out


def test_run_rows_carry_strike_zero_and_group_ids(tmp_path):
    store = _mk_store(tmp_path)
    repo = JsonReconRepo(tmp_path)
    rel_id = _seed_relationship(store, repo, lhs_file="file-001", rhs_file="file-002",
                                params=CASH_PARAMS)
    _write_txns(store, [
        _txn("a1111111", "file-001", 2, Amount=100, Date="2026-01-01", Ccy="USD"),
        _txn("a2222222", "file-001", 3, Amount=100, Date="2026-01-01", Ccy="USD"),
        _txn("b1111111", "file-002", 2, Total=100, **{"Invoice Date": "2026-01-01"}, Currency="USD"),
    ])
    rules.run_rules(store, repo, CASE, rel_id, session="session-1", failed_this_task=set())

    # JsonReconRepo keeps run rows on the relationship document.
    doc = repo._read_doc(repo._doc_path(CASE, rel_id))
    rows_by_id = {r["transaction_id"]: r for r in doc["run_rows"]}
    assert rows_by_id["a1111111"]["strike"] == 0
    assert rows_by_id["a1111111"]["dup_group"] is not None
    assert rows_by_id["a2222222"]["dup_group"] == rows_by_id["a1111111"]["dup_group"]
    assert rows_by_id["b1111111"]["dup_group"] is None
