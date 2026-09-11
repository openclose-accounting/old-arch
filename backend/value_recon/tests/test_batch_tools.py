"""test_batch_tools.py — the seven batch tools (`batch_tools.py`).

Run: `python3 -m pytest backend/value_recon/tests/test_batch_tools.py -q`
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

from store.json_store import JsonStore  # noqa: E402
from store.recon_repo import JsonReconRepo  # noqa: E402
from value_recon.batch_tools import BatchTools  # noqa: E402

CASE = "case-01"
REL_ID = "relationship-001"
RUN = 1

PARAMS = {
    "columns": {"amount": {"file-001": "Amount", "file-002": "Total"},
               "date": {"file-001": "Date", "file-002": "Invoice Date"},
               "currency": {"file-001": "Ccy", "file-002": "Currency"},
               "counterparty": {"file-001": "Who", "file-002": "Who"}},
    "sum-and-compare": {"field": "amount", "delta-type": "absolute", "delta-range": 0.01},
    "match-exactly": ["currency"],
    "match-within-delta": {"date": {"delta-type": "days", "delta-range": 3}},
    "match-by-name": {"field": "counterparty"},
    "space-nearest": [15, 30, 50], "max-days-before": [3, 7, 14], "max-days-after": [3, 7, 14],
    "batch-size": 20,
}


def _txn(tid, file_id, day, amount, ccy="USD", who=None):
    col = "Amount" if file_id == "file-001" else "Total"
    date_col = "Date" if file_id == "file-001" else "Invoice Date"
    return {"transaction_id": tid, "file_id": file_id, "sheet": "Sheet1", "source_row": 1,
            "columns": {col: amount, date_col: f"2026-01-{day:02d}", "Ccy" if file_id == "file-001"
                       else "Currency": ccy, "Who": who},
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
    txns = [
        _txn("a1111111", "file-001", 10, 100, who="Acme"),
        _txn("a2222222", "file-001", 10, 200, who="Beta"),
        _txn("b1111111", "file-002", 10, 100, who="Acme"),
        _txn("b2222222", "file-002", 10, 200, who="Beta"),
        _txn("b3333333", "file-002", 10, 100, who="Acme"),   # a runner-up for a1111111
    ]
    store.write("case_all_transactions", {"records": txns}, case_id=CASE, by_entity="system")
    rel = repo.get_relationship(CASE, rel_id)
    return store, repo, rel


def _tools(store, repo, rel, *, batch_ids=("a1111111", "a2222222", "b1111111", "b2222222",
                                          "b3333333"),
          combos=None, undone=None):
    batch_rows = [{"id": tid, "side": "lhs" if tid.startswith("a") else "rhs", "strike": 1}
                 for tid in batch_ids]
    return BatchTools(store, repo, CASE, rel, RUN, batch_rows, combos or [], rel["params"],
                      "agent-recon-001", undone if undone is not None else set(),
                      session="session-1")


def _runner_up(ids=("b3333333",), why="same amount, different day"):
    return {"ids": list(ids), "why": why}


# --------------------------------------------------------------- plusminus-range --

def test_plusminus_range_refuses_ids_not_in_batch(env):
    store, repo, rel = env
    t = _tools(store, repo, rel, batch_ids=("a1111111",))
    out = t.plusminus_range(rows=["a2222222"])
    assert "refused" in out


def test_plusminus_range_finds_the_other_side_and_adds_to_shown(env):
    store, repo, rel = env
    t = _tools(store, repo, rel, batch_ids=("a1111111",))
    out = t.plusminus_range(rows=["a1111111"])
    ids = {r["transaction_id"] for r in out["a1111111"]}
    assert "b1111111" in ids
    assert "b1111111" in t.shown


def test_plusminus_range_refuses_a_grouped_row(env):
    store, repo, rel = env
    batch_rows = [{"id": "grp-001", "side": "lhs", "strike": 1, "amount": 300,
                  "date": "2026-01", "members": ["a1111111", "a2222222"]}]
    t = BatchTools(store, repo, CASE, rel, RUN, batch_rows, [], rel["params"],
                  "agent-recon-001", set(), session="session-1")
    out = t.plusminus_range(rows=["grp-001"])
    assert "refused" in out["grp-001"]


# ------------------------------------------------------------------------ get-row --

def test_get_row_refuses_an_id_not_shown(env):
    store, repo, rel = env
    t = _tools(store, repo, rel, batch_ids=("a1111111",))
    out = t.get_row(id="b1111111")
    assert "refused" in out


def test_get_row_returns_every_column(env):
    store, repo, rel = env
    t = _tools(store, repo, rel)
    out = t.get_row(id="a1111111")
    assert out["transaction_id"] == "a1111111"
    assert out["columns"]["Amount"] == 100


# --------------------------------------------------------------------- lookup-name --

def test_lookup_name_is_the_temporary_stub(env):
    store, repo, rel = env
    t = _tools(store, repo, rel)
    assert t.lookup_name(name="Acme") == {"resolved": None, "note": "alias table not built yet"}


# ----------------------------------------------------------------------- test-sum --

def test_test_sum_refuses_ids_not_shown(env):
    store, repo, rel = env
    t = _tools(store, repo, rel, batch_ids=("a1111111",))
    out = t.test_sum(ids=["b1111111"], target=100)
    assert "refused" in out


def test_test_sum_reports_delta_and_within(env):
    store, repo, rel = env
    t = _tools(store, repo, rel)
    out = t.test_sum(ids=["a1111111"], target=100)
    assert out == {"sum": 100.0, "delta": 0.0, "within": True}
    out2 = t.test_sum(ids=["a1111111"], target=90)
    assert out2["within"] is False


# --------------------------------------------------------------------- make-match --

def test_make_match_refuses_a_bad_reason(env):
    store, repo, rel = env
    t = _tools(store, repo, rel)
    out = t.make_match(lhs=["a1111111"], rhs=["b1111111"], reason="close-enough",
                       evidence=["amount"], confidence="high", runner_up=_runner_up())
    assert "refused" in out


def test_make_match_refuses_bad_evidence(env):
    store, repo, rel = env
    t = _tools(store, repo, rel)
    out = t.make_match(lhs=["a1111111"], rhs=["b1111111"], reason="exact",
                       evidence=["vibes"], confidence="high", runner_up=_runner_up())
    assert "refused" in out


def test_make_match_refuses_bad_confidence(env):
    store, repo, rel = env
    t = _tools(store, repo, rel)
    out = t.make_match(lhs=["a1111111"], rhs=["b1111111"], reason="exact",
                       evidence=["name"], confidence="certain", runner_up=_runner_up())
    assert "refused" in out


def test_make_match_refuses_a_malformed_runner_up(env):
    store, repo, rel = env
    t = _tools(store, repo, rel)
    out = t.make_match(lhs=["a1111111"], rhs=["b1111111"], reason="exact",
                       evidence=["name"], confidence="high", runner_up={"ids": []})
    assert "refused" in out


def test_make_match_refuses_an_id_not_shown(env):
    store, repo, rel = env
    t = _tools(store, repo, rel, batch_ids=("a1111111", "b1111111"))
    out = t.make_match(lhs=["a1111111"], rhs=["b1111111"], reason="exact",
                       evidence=["name"], confidence="high",
                       runner_up=_runner_up(ids=["b3333333"]))
    assert "refused" in out   # b3333333 (the runner-up) was never shown


def test_make_match_refuses_a_date_outside_the_current_range(env):
    store, repo, rel = env
    far = _txn("c9999999", "file-002", 30, 100, who="Acme")  # 20 days from a1111111's 01-10
    doc = store.read("case_all_transactions", case_id=CASE)
    doc["records"].append(far)
    store.write("case_all_transactions", doc, case_id=CASE, by_entity="system")
    t = _tools(store, repo, rel, batch_ids=("a1111111", "c9999999", "b3333333"))
    out = t.make_match(lhs=["a1111111"], rhs=["c9999999"], reason="exact",
                       evidence=["name"], confidence="high",
                       runner_up=_runner_up(ids=["b3333333"]))
    assert "refused" in out


def test_make_match_refuses_totals_too_far_apart(env):
    store, repo, rel = env
    t = _tools(store, repo, rel, batch_ids=("a1111111", "a2222222", "b1111111", "b2222222"))
    out = t.make_match(lhs=["a1111111"], rhs=["b2222222"], reason="rounding",
                       evidence=["name"], confidence="high",
                       runner_up=_runner_up(ids=["b1111111"]))
    assert "refused" in out


def test_make_match_refuses_exact_with_a_nonzero_delta(env):
    store, repo, rel = env
    doc = store.read("case_all_transactions", case_id=CASE)
    doc["records"].append(_txn("a3333333", "file-001", 10, 100.5, who="Acme"))
    store.write("case_all_transactions", doc, case_id=CASE, by_entity="system")
    t = _tools(store, repo, rel, batch_ids=("a3333333", "b1111111", "b3333333"))
    out = t.make_match(lhs=["a3333333"], rhs=["b1111111"], reason="exact",
                       evidence=["name"], confidence="high",
                       runner_up=_runner_up(ids=["b3333333"]))
    assert "refused" in out


def test_make_match_refuses_evidence_that_does_not_separate_the_choice(env):
    store, repo, rel = env
    t = _tools(store, repo, rel)
    # a1111111 and b3333333 (the runner-up) share the same name "Acme" —
    # "name" cannot be the deciding evidence here.
    out = t.make_match(lhs=["a1111111"], rhs=["b1111111"], reason="exact",
                       evidence=["name"], confidence="high",
                       runner_up=_runner_up(ids=["b3333333"]))
    assert "refused" in out


def test_make_match_succeeds(env):
    store, repo, rel = env
    t = _tools(store, repo, rel)
    out = t.make_match(lhs=["a2222222"], rhs=["b2222222"], reason="exact",
                       evidence=["amount"], confidence="high",
                       runner_up=_runner_up(ids=["b3333333"]))
    assert "id" in out and out["id"].startswith("recon-")
    assert out["arithmetic-done"] == {"lhs_total": 200.0, "rhs_total": 200.0, "delta": 0.0}


def test_make_match_refuses_the_same_pair_again_already_live(env):
    store, repo, rel = env
    t = _tools(store, repo, rel)
    first = t.make_match(lhs=["a2222222"], rhs=["b2222222"], reason="exact",
                         evidence=["amount"], confidence="high",
                         runner_up=_runner_up(ids=["b3333333"]))
    assert "id" in first
    again = t.make_match(lhs=["a2222222"], rhs=["b2222222"], reason="exact",
                         evidence=["amount"], confidence="high",
                         runner_up=_runner_up(ids=["b3333333"]))
    assert "refused" in again and "live match" in again["refused"]


def test_make_match_refuses_a_pair_rejected_by_a_user(env):
    store, repo, rel = env
    match_id = repo.make_match(CASE, {
        "file_relationship_id": REL_ID, "reason": "exact",
        "arithmetic_done": {"lhs_total": 200.0, "rhs_total": 200.0, "delta": 0.0},
        "evidence": [], "confidence": "high", "runner_up": {"ids": ["x"], "why": "y"},
        "review": "pending", "run": RUN, "by_entity": "agent-recon-001",
        "members": [{"transaction_id": "a2222222", "side": "lhs"},
                   {"transaction_id": "b2222222", "side": "rhs"}],
    })
    repo.reject_match(CASE, match_id, "usr-001")
    t = _tools(store, repo, rel)
    out = t.make_match(lhs=["a2222222"], rhs=["b2222222"], reason="exact",
                       evidence=["amount"], confidence="high",
                       runner_up=_runner_up(ids=["b3333333"]))
    assert "refused" in out


def test_make_match_refuses_a_pair_undone_this_run(env):
    store, repo, rel = env
    undone = {(("a2222222",), ("b2222222",))}
    t = _tools(store, repo, rel, undone=undone)
    out = t.make_match(lhs=["a2222222"], rhs=["b2222222"], reason="exact",
                       evidence=["amount"], confidence="high",
                       runner_up=_runner_up(ids=["b3333333"]))
    assert "refused" in out


# --------------------------------------------------------------------- undo-match --

def test_undo_match_refuses_a_human_made_match(env):
    store, repo, rel = env
    match_id = repo.make_match(CASE, {
        "file_relationship_id": REL_ID, "reason": "exact",
        "arithmetic_done": {"lhs_total": 100.0, "rhs_total": 100.0, "delta": 0.0},
        "evidence": [], "confidence": None, "runner_up": None, "review": None, "run": None,
        "by_entity": "human", "by_user_id": "usr-001",
        "members": [{"transaction_id": "a1111111", "side": "lhs"},
                   {"transaction_id": "b1111111", "side": "rhs"}],
    })
    t = _tools(store, repo, rel)
    out = t.undo_match(match_id=match_id, reason="test")
    assert "refused" in out


def test_undo_match_refuses_an_accepted_match(env):
    store, repo, rel = env
    match_id = repo.make_match(CASE, {
        "file_relationship_id": REL_ID, "reason": "exact",
        "arithmetic_done": {"lhs_total": 100.0, "rhs_total": 100.0, "delta": 0.0},
        "evidence": [], "confidence": "high", "runner_up": {"ids": ["x"], "why": "y"},
        "review": "pending", "run": RUN, "by_entity": "agent-recon-001",
        "members": [{"transaction_id": "a1111111", "side": "lhs"},
                   {"transaction_id": "b1111111", "side": "rhs"}],
    })
    repo.accept_match(CASE, match_id, "usr-001")
    t = _tools(store, repo, rel)
    out = t.undo_match(match_id=match_id, reason="test")
    assert "refused" in out


def test_undo_match_succeeds_and_frees_the_pair(env):
    store, repo, rel = env
    match_id = repo.make_match(CASE, {
        "file_relationship_id": REL_ID, "reason": "exact",
        "arithmetic_done": {"lhs_total": 100.0, "rhs_total": 100.0, "delta": 0.0},
        "evidence": [], "confidence": "high", "runner_up": {"ids": ["x"], "why": "y"},
        "review": "pending", "run": RUN, "by_entity": "agent-recon-001",
        "members": [{"transaction_id": "a1111111", "side": "lhs"},
                   {"transaction_id": "b1111111", "side": "rhs"}],
    })
    t = _tools(store, repo, rel)
    out = t.undo_match(match_id=match_id, reason="test")
    assert out == {"id": match_id, "status": "undone"}
    assert (("a1111111",), ("b1111111",)) in t.undone_this_run
    assert repo.live_matches(CASE, REL_ID) == []


# ----------------------------------------------------------------- flag-ambiguous --

def test_flag_ambiguous_refuses_ids_not_shown(env):
    store, repo, rel = env
    t = _tools(store, repo, rel, batch_ids=("a1111111",))
    out = t.flag_ambiguous(ids=["b1111111"], note="unclear")
    assert "refused" in out


def test_flag_ambiguous_succeeds(env):
    store, repo, rel = env
    t = _tools(store, repo, rel)
    out = t.flag_ambiguous(ids=["a1111111", "b1111111"], note="unclear")
    assert "seq" in out


# --------------------------------------------------------------------- append-note --

def test_append_note_mints_sequential_ids(env):
    store, repo, rel = env
    t = _tools(store, repo, rel)
    first = t.append_note(appended_to=[{"ref_type": "transaction", "ref_id": "a1111111"}],
                          type="general_note", message="looks like a weekend batch")
    second = t.append_note(appended_to=[{"ref_type": "transaction", "ref_id": "a2222222"}],
                           type="general_note", message="second note")
    assert first["id"] == "note-001"
    assert second["id"] == "note-002"
    entries = store.read("append_note_accrued", case_id=CASE)
    assert len(entries) == 2
    assert entries[0]["message"] == "looks like a weekend batch"
