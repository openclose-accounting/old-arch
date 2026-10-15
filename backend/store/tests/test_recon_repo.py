"""test_recon_repo.py — `ReconRepo`, the same tests against both adapters.

Parametrised like `test_parity.py`: the shared `dsn`/`pool` fixtures from
`conftest.py` spin up one throwaway Postgres for whichever tests need it. The
`json` parametrisation never touches `pool` — it is fetched lazily, only on
the `pg` branch — so this file still runs in full on a machine with no
Docker; only the `pg`-branch tests skip.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

psycopg = pytest.importorskip("psycopg")

from store.json_store import JsonStore  # noqa: E402
from store.pg_store import PgStore  # noqa: E402
from store.port import NotFound  # noqa: E402
from store.recon_repo import AlreadyMatched, JsonReconRepo, PgReconRepo  # noqa: E402

CASE = "case-01"

LHS_FILES = [{"file_id": "file-001", "sheets": ["Sheet1"]}]
RHS_FILES = [{"file_id": "file-002", "sheets": ["Sheet1"]}]

# Three rows: one lhs, two rhs (one a same-amount decoy for a second relationship
# proposal — `cccccccc` never matches `aaaaaaaa`'s amount in these tests).
TXNS = [
    {"transaction_id": "aaaaaaaa", "file_id": "file-001", "sheet": "Sheet1",
     "source_row": 2, "columns": {"Amount": 100}, "note": None, "edit_log": []},
    {"transaction_id": "bbbbbbbb", "file_id": "file-002", "sheet": "Sheet1",
     "source_row": 2, "columns": {"Amount": 100}, "note": None, "edit_log": []},
    {"transaction_id": "cccccccc", "file_id": "file-002", "sheet": "Sheet1",
     "source_row": 3, "columns": {"Amount": 50}, "note": None, "edit_log": []},
]

PARAMS = {
    "columns": {}, "sum-and-compare": {"field": "amount", "delta-type": "absolute",
                                        "delta-range": 0},
    "match-exactly": [], "space-nearest": [1, 1, 1],
    "max-days-before": [0, 0, 0], "max-days-after": [0, 0, 0], "batch-size": 20,
}

CASE_METADATA = {
    "name": "Case One", "mode": "accounting", "registry_version": "v1",
    "measures": [], "period_start": "2026-01-01", "period_end": "2026-01-31",
    "catalogue_version": "none", "tolerance_policies": {}, "tie_types": [],
}


def _rel() -> dict:
    return {"relationship_type": "value", "lhs": LHS_FILES, "rhs": RHS_FILES,
            "params": PARAMS, "by_entity": "system"}


def _match(rel_id: str, lhs_id: str = "aaaaaaaa", rhs_id: str = "bbbbbbbb") -> dict:
    return {
        "file_relationship_id": rel_id,
        "reason": "exact",
        "arithmetic_done": {"lhs_total": 100, "rhs_total": 100, "delta": 0},
        "evidence": ["amount"], "confidence": None, "runner_up": None, "review": None,
        "run": None, "by_entity": "system",
        "members": [{"transaction_id": lhs_id, "side": "lhs"},
                    {"transaction_id": rhs_id, "side": "rhs"}],
    }


def _read_match(repo, case_id: str, match_id: str) -> dict:
    """Peek past the `ReconRepo` API — there is no `get_match` — to check what
    an undone or rejected match actually left behind."""
    if isinstance(repo, JsonReconRepo):
        for p in repo._all_docs(case_id):
            doc = repo._read_doc(p)
            for m in doc["matches"]:
                if m["id"] == match_id:
                    return m
        raise NotFound(match_id)
    from psycopg.rows import dict_row
    with repo._pool.connection() as conn:
        row = conn.cursor(row_factory=dict_row).execute(
            "select * from recon_data where case_id = %s and id = %s",
            (case_id, match_id),
        ).fetchone()
        if row is None:
            raise NotFound(match_id)
        members = conn.cursor(row_factory=dict_row).execute(
            "select transaction_id, side, live from recon_data_members "
            "where case_id = %s and recon_id = %s", (case_id, match_id),
        ).fetchall()
    row["members"] = members
    return row


def _seed_pg_files(pg: PgStore) -> None:
    pg.ingest_raw("users", {"user_id": "usr-001", "clerk_user_id": "user_2recon"})
    for fid in ("file-001", "file-002"):
        pg.write("file_profiles", {
            "file_id": fid, "key": fid, "filename": f"{fid}.xlsx",
            "content_hash": "hash", "uploaded_at": "2026-01-01T00:00:00Z",
            "sheets": ["Sheet1"], "money_columns": [],
            "columns": [],
        }, case_id=CASE, by_entity="system")


@pytest.fixture(params=["json", "pg"])
def repo(request, tmp_path):
    if request.param == "json":
        store = JsonStore(tmp_path)
        store.write("case_metadata", CASE_METADATA, case_id=CASE, by_entity="system")
        store.write("case_all_transactions", {"records": TXNS}, case_id=CASE,
                    by_entity="system")
        return JsonReconRepo(tmp_path)

    pool = request.getfixturevalue("pool")
    pg = PgStore(pool)
    pg.write("case_metadata", CASE_METADATA, case_id=CASE, by_entity="system")
    _seed_pg_files(pg)
    pg.write("case_all_transactions", {"records": TXNS}, case_id=CASE, by_entity="system")
    return PgReconRepo(pool)


@pytest.fixture()
def rel_id(repo) -> str:
    return repo.create_relationship(CASE, _rel())


# --------------------------------------------------------------- the basics --

def test_relationship_ids_are_sequential(repo):
    r1 = repo.create_relationship(CASE, _rel())
    r2 = repo.create_relationship(CASE, _rel())
    assert r1 == "relationship-001"
    assert r2 == "relationship-002"


def test_get_relationship_round_trips_the_definition(repo, rel_id):
    got = repo.get_relationship(CASE, rel_id)
    assert got["id"] == rel_id
    assert got["relationship_type"] == "value"
    assert got["lhs"] == LHS_FILES
    assert got["rhs"] == RHS_FILES
    assert got["params"] == PARAMS
    assert got["runs"] == []


def test_open_run_and_set_and_close(repo, rel_id):
    run = repo.open_run(CASE, rel_id, session_id="session-1", by_entity="agent-recon-001")
    assert run == 1
    repo.set_batches(CASE, rel_id, run, 3)
    repo.close_run(CASE, rel_id, run, {
        "exit": "accepted", "checks": [{"check": "test", "result": "pass"}],
    })

    got = repo.get_relationship(CASE, rel_id)
    assert len(got["runs"]) == 1
    assert got["runs"][0]["batches"] == 3
    assert got["runs"][0]["gate"]["exit"] == "accepted"

    run2 = repo.open_run(CASE, rel_id, session_id="session-1", by_entity="agent-recon-001")
    assert run2 == 2


def test_run_rows_round_trip_dup_and_sum_group(repo, rel_id):
    run = repo.open_run(CASE, rel_id, session_id="session-1", by_entity="system")
    repo.upsert_run_rows(CASE, rel_id, run, [
        {"transaction_id": "aaaaaaaa", "strike": 0, "retired": False,
         "dup_group": "dup-001", "sum_group": None},
        {"transaction_id": "bbbbbbbb", "strike": 0, "retired": False,
         "dup_group": None, "sum_group": "grp-001"},
    ])

    rows = {r["transaction_id"]: r for r in repo.get_run_rows(CASE, rel_id, run)}
    assert rows["aaaaaaaa"]["dup_group"] == "dup-001"
    assert rows["aaaaaaaa"]["sum_group"] is None
    assert rows["bbbbbbbb"]["sum_group"] == "grp-001"

    # A later upsert that omits dup_group/sum_group must not be read back —
    # `batches.py` is the caller expected to carry them forward itself.
    repo.upsert_run_rows(CASE, rel_id, run, [
        {"transaction_id": "aaaaaaaa", "strike": 1, "retired": False},
    ])
    rows = {r["transaction_id"]: r for r in repo.get_run_rows(CASE, rel_id, run)}
    assert rows["aaaaaaaa"]["dup_group"] is None
    assert rows["aaaaaaaa"]["strike"] == 1

    # Rows from a different run never leak in.
    run2 = repo.open_run(CASE, rel_id, session_id="session-1", by_entity="system")
    assert repo.get_run_rows(CASE, rel_id, run2) == []


# ----------------------------------------------------------------- make --

def test_make_ids_are_sequential(repo, rel_id):
    m1 = repo.make_match(CASE, _match(rel_id, "aaaaaaaa", "bbbbbbbb"))
    assert m1 == "recon-001"

    rel2 = repo.create_relationship(CASE, _rel())
    m2 = repo.make_match(CASE, _match(rel2, "cccccccc", "bbbbbbbb"))
    assert m2 == "recon-002", "recon ids are case-wide, not per-relationship"


def test_second_live_match_on_same_transaction_raises_already_matched(repo, rel_id):
    repo.make_match(CASE, _match(rel_id, "aaaaaaaa", "bbbbbbbb"))

    with pytest.raises(AlreadyMatched) as exc:
        repo.make_match(CASE, _match(rel_id, "aaaaaaaa", "cccccccc"))
    assert "aaaaaaaa" in exc.value.transaction_ids


# ----------------------------------------------------------------- undo --

def test_undo_frees_the_transaction_and_keeps_the_old_match(repo, rel_id):
    match_id = repo.make_match(CASE, _match(rel_id, "aaaaaaaa", "bbbbbbbb"))

    repo.undo_match(CASE, match_id)
    assert repo.live_matches(CASE, rel_id) == []

    undone = _read_match(repo, CASE, match_id)
    assert undone["status"] == "undone"
    assert {m["transaction_id"] for m in undone["members"]} == {"aaaaaaaa", "bbbbbbbb"}

    # the same transaction can be matched again
    new_id = repo.make_match(CASE, _match(rel_id, "aaaaaaaa", "bbbbbbbb"))
    assert new_id != match_id
    live = repo.live_matches(CASE, rel_id)
    assert len(live) == 1 and live[0]["id"] == new_id


# --------------------------------------------------------------- accept --

def test_accept_sets_reviewed_by_user_id(repo, rel_id):
    match = _match(rel_id)
    match["by_entity"] = "agent-recon-001"
    match["review"] = "pending"
    match["confidence"] = "high"
    match["runner_up"] = {"ids": ["cccccccc"], "why": "different amount"}
    match_id = repo.make_match(CASE, match)

    repo.accept_match(CASE, match_id, "usr-001")

    got = _read_match(repo, CASE, match_id)
    assert got["review"] == "accepted"
    assert got["reviewed_by_user_id"] == "usr-001"


# --------------------------------------------------------------- reject --

def test_reject_deletes_the_match_and_records_the_pair(repo, rel_id):
    match_id = repo.make_match(CASE, _match(rel_id, "aaaaaaaa", "bbbbbbbb"))

    repo.reject_match(CASE, match_id, "usr-001")

    assert repo.live_matches(CASE, rel_id) == []
    with pytest.raises(NotFound):
        _read_match(repo, CASE, match_id)

    pairs = repo.rejected_pairs(CASE, rel_id)
    assert len(pairs) == 1
    assert set(pairs[0]["lhs"]) == {"aaaaaaaa"}
    assert set(pairs[0]["rhs"]) == {"bbbbbbbb"}
    assert pairs[0]["by_entity"] == "human"
    assert pairs[0]["by_user_id"] == "usr-001"


# ------------------------------------------------------------- unmatched --

def test_unmatched_is_the_relationships_rows_minus_live_members(repo, rel_id):
    before = repo.unmatched(CASE, rel_id)
    assert {u["transaction_id"] for u in before} == {"aaaaaaaa", "bbbbbbbb", "cccccccc"}

    repo.make_match(CASE, _match(rel_id, "aaaaaaaa", "bbbbbbbb"))

    after = repo.unmatched(CASE, rel_id)
    assert {u["transaction_id"] for u in after} == {"cccccccc"}
    assert after == [{"side": "rhs", "transaction_id": "cccccccc"}]


# ------------------------------------------------------------ ambiguous --

def test_flag_and_resolve_ambiguous(repo, rel_id):
    wid = repo.flag_ambiguous(CASE, rel_id, ["aaaaaaaa", "cccccccc"], "same amount, unclear",
                              "agent-recon-001", session="session-1")
    flags = repo.ambiguous_flags(CASE, rel_id)
    assert [f["id"] for f in flags] == [wid]
    assert flags[0]["transaction_ids"] == ["aaaaaaaa", "cccccccc"]
    assert flags[0]["note"] == "same amount, unclear"
    assert flags[0]["resolved"] is False
    assert flags[0]["resolution"] is None

    repo.resolve_flag(CASE, rel_id, wid, "the two are one payment, split across rows")

    # The row is UPDATED, not deleted — a resolved flag stays in the audit trail.
    flags = repo.ambiguous_flags(CASE, rel_id)
    assert [f["id"] for f in flags] == [wid]
    assert flags[0]["resolved"] is True
    assert flags[0]["resolution"] == "the two are one payment, split across rows"

    with pytest.raises(NotFound):
        repo.resolve_flag(CASE, rel_id, "wn-999")


def test_add_and_get_case_state_working_notes(repo, rel_id):
    wid = repo.add_case_state_working_note(
        CASE, note_type="hypothesis",
        pointed_id=[{"ref_type": "task", "ref_id": "task-001"}],
        content={"hypothesis": "card-swap netting explains the divergence",
                 "findings": ["Feb 6/7/16 net to zero"], "residual_gap": "Feb 5/11 still open"},
        by_entity="agent-recon-001", session="session-1")

    notes = repo.get_case_state_working_notes(CASE)
    assert [n["id"] for n in notes] == [wid]
    assert notes[0]["note_type"] == "hypothesis"
    assert notes[0]["note_content"][0]["hypothesis"] == "card-swap netting explains the divergence"
    assert notes[0]["note_content"][0]["residual_gap"] == "Feb 5/11 still open"

    assert [n["id"] for n in repo.get_case_state_working_notes(CASE, task_id="task-001")] == [wid]
    assert repo.get_case_state_working_notes(CASE, task_id="task-999") == []


# ----------------------------------------------------------------- report --

def test_report_counts_matched_and_unmatched(repo, rel_id):
    repo.make_match(CASE, _match(rel_id, "aaaaaaaa", "bbbbbbbb"))

    report = repo.report(CASE)
    rels = {r["id"]: r for r in report["relationships"]}
    assert rels[rel_id]["matched"] == 1
    assert rels[rel_id]["unmatched"] == {"lhs": 0, "rhs": 1}
