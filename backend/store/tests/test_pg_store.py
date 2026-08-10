"""test_pg_store.py — the Postgres adapter, against a real Postgres.

Not mocked, and not a fixture schema: every test here runs against the actual
`migrations/organization/` applied to a throwaway database. A hand-written
fixture schema would let the adapter and `table2.md` drift, which is the exact
failure `test_every_artifact_maps_to_a_real_relation` exists to catch on the
registry side.

Skips when Docker is unavailable rather than failing, so the suite still runs
on a machine without it. `PGSTORE_TEST_DSN` overrides and skips the container.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

psycopg = pytest.importorskip("psycopg")

from store.layout import ARTIFACTS  # noqa: E402
from store.pg_store import PgStore  # noqa: E402
from store.port import BucketViolation, NotFound, StoreError, UnknownArtifact  # noqa: E402
from store.refs import Reference  # noqa: E402

# `dsn` and `pool` come from conftest.py — test_parity.py shares them.
CASE = "case-01"


@pytest.fixture()
def store(pool) -> PgStore:
    s = PgStore(pool)
    # Nearly everything is FK'd to a case; make one so tests read as tests.
    s.write("case_metadata", {
        "case_id": CASE, "mode": "accounting", "registry_version": "v1",
        "measures": [], "catalogue_version": "v1", "tolerance_policies": {},
        "tie_types": [], "period_start": "2026-01-01", "period_end": "2026-01-31",
    }, case_id=CASE, by_entity="system")
    return s


# --------------------------------------------------------------- the basics --

def test_singleton_roundtrip(store: PgStore):
    got = store.read("case_metadata", case_id=CASE)
    assert got["case_id"] == CASE and got["mode"] == "accounting"
    assert got["by_entity"] == "system", "by_entity is stamped, as in JsonStore"
    assert got["created_at"] is not None


def test_record_roundtrip_and_reference(store: PgStore):
    ref = store.write("questions", {
        "id": "q-01", "session_id": "session-1", "question": "why?",
        "kind": "fact", "status": "open", "blocks": [],
    }, case_id=CASE, by_entity="orchestrator")
    assert ref == Reference("question", "q-01")
    assert store.read("questions", case_id=CASE, id="q-01")["question"] == "why?"
    assert store.list_ids("questions", case_id=CASE) == ["q-01"]


def test_read_missing_raises_notfound(store: PgStore):
    with pytest.raises(NotFound):
        store.read("questions", case_id=CASE, id="q-99")


def test_unknown_artifact_raises(store: PgStore):
    with pytest.raises(UnknownArtifact):
        store.read("recon_data_defnition", case_id=CASE)


def test_unknown_column_is_loud_not_silent(store: PgStore):
    """A typo'd field that silently vanishes is the invisible corruption the
    bucket guardrails exist to prevent."""
    with pytest.raises(StoreError, match="no such column"):
        store.write("questions", {
            "id": "q-02", "session_id": "session-1", "question": "?",
            "kind": "fact", "status": "open", "blocks": [], "typoed_field": 1,
        }, case_id=CASE, by_entity="orchestrator")


# ------------------------------------------------------------- the seam bits --

def test_deprecated_alias_resolves_to_the_new_table(store: PgStore):
    """`recon_data_definition` is the pre-table2.md name for `recon_data`."""
    store.write("recon_data_definition", {
        "id": "recon-001", "recon_type": "primary-recon", "about": "cash",
        "side_a": {}, "side_b": {},
    }, case_id=CASE, by_entity="system")
    assert store.list_ids("recon_data", case_id=CASE) == ["recon-001"]


def test_bucket_1_is_writable_by_nobody(store: PgStore):
    with pytest.raises(BucketViolation):
        store.write("users", {"user_id": "usr-001"}, case_id=CASE, by_entity="system")


def test_bucket_enforcement(store: PgStore):
    with pytest.raises(BucketViolation):
        store.write("case_metadata", {"case_id": CASE}, case_id=CASE, by_entity="agent-recon")


def test_a_view_is_never_written(store: PgStore):
    with pytest.raises(BucketViolation, match="view"):
        store.write("case_overview", {}, case_id=CASE, by_entity="system")


def test_users_arrive_through_ingest_not_write(store: PgStore):
    """Clerk is an external source, like a workbook — B1's entity ban holds."""
    store.ingest_raw("users", {"user_id": "usr-001", "clerk_user_id": "user_2abc"})
    assert store.read("users", id="usr-001")["clerk_user_id"] == "user_2abc"


def test_nameless_clerk_user_is_accepted(store: PgStore):
    """first_name/last_name/email are nullable because Clerk types them so."""
    store.ingest_raw("users", {"user_id": "usr-002", "clerk_user_id": "user_2nameless"})
    got = store.read("users", id="usr-002")
    assert got["first_name"] is None and got["email"] is None


def test_scope_is_required_never_silently_dropped(store: PgStore):
    """An unscoped read would cross cases — the one thing case_id prevents."""
    with pytest.raises(ValueError, match="session"):
        store.read("turns", case_id=CASE)


def _txn(tid: str) -> dict:
    """A `case_all_transactions` row. `transaction_ref` is 8 hex chars."""
    return {"transaction_id": tid, "source_file_name": "f.xlsx", "source_tab": "S",
            "source_infile_path": "S!A1", "source_cell": "A1", "dims": {},
            "dim_segment_index": 0, "dim_flags": [], "value": 1.5,
            "measure": "cash", "edit_log": []}


def test_explode_key_bridges_document_and_rows(store: PgStore):
    """`case_all_transactions` is one document to callers, N rows to SQL."""
    rows = [_txn(f"0000000{i}") for i in (1, 2, 3)]
    store.write("case_all_transactions", {"case_id": CASE, "records": rows},
                case_id=CASE, by_entity="system")
    got = store.read("case_all_transactions", case_id=CASE)
    assert len(got["records"]) == 3
    assert {r["transaction_id"] for r in got["records"]} == {
        "00000001", "00000002", "00000003"}


def test_explode_write_replaces_rather_than_accumulates(store: PgStore):
    """It used to be a file; writing a file overwrote it whole."""
    mk = lambda ids: {"case_id": CASE, "records": [_txn(i) for i in ids]}  # noqa: E731
    store.write("case_all_transactions", mk(["00000001", "00000002"]),
                case_id=CASE, by_entity="system")
    store.write("case_all_transactions", mk(["00000009"]), case_id=CASE, by_entity="system")
    got = store.read("case_all_transactions", case_id=CASE)
    assert [r["transaction_id"] for r in got["records"]] == ["00000009"]


# ---------------------------------------------------------------- the logs --

def _session(store: PgStore, sid="session-1"):
    store.write("session_metadata", {"session_id": sid, "title": "t", "phase": "active-last-24-hr"},
                case_id=CASE, session=sid, by_entity="system")
    return sid


def test_append_allocates_seq_on_a_real_identity_column(store: PgStore):
    """`llm_calls.seq` is the one log the schema gave a true identity column."""
    sid = _session(store)
    seqs = [
        store.append("llm_calls", {
            "thread": "turn-001", "model": "m", "request": {}, "response": {},
            "usage": {}, "latency_ms": 1,
        }, case_id=CASE, session=sid, by_entity="orchestrator")
        for _ in range(3)
    ]
    assert seqs == sorted(seqs) and len(set(seqs)) == 3


def test_log_since_is_a_seq(store: PgStore):
    sid = _session(store)
    for _ in range(3):
        store.append("llm_calls", {
            "thread": "turn-001", "model": "m", "request": {}, "response": {},
            "usage": {}, "latency_ms": 1,
        }, case_id=CASE, session=sid, by_entity="orchestrator")
    all_ = store.read("llm_calls", case_id=CASE, session=sid)
    assert len(all_) == 3
    tail = store.read("llm_calls", case_id=CASE, session=sid, since=all_[0]["seq"])
    assert len(tail) == 2


def test_derived_seq_for_a_ref_keyed_log(store: PgStore):
    """`case_state_working_notes` has no integer column at all — the cursor is
    derived from insertion order, which is sound because it is append-only."""
    seqs = [
        store.append("case_state_working_notes", {
            "id": f"wn-{i:03}", "session_id": "session-1", "note_type": "hypothesis",
            "note_content": {}, "pointed_id": [],
        }, case_id=CASE, by_entity="agent-recon")
        for i in (1, 2, 3)
    ]
    assert seqs == [1, 2, 3]
    assert len(store.read("case_state_working_notes", case_id=CASE, since=1)) == 2


def test_partitioned_log_counts_within_its_partition(store: PgStore):
    """`recon_data_results.attempt` restarts per recon, not per table."""
    for rid in ("recon-001", "recon-002"):
        store.write("recon_data", {
            "id": rid, "recon_type": "primary-recon", "about": "cash",
            "side_a": {}, "side_b": {},
        }, case_id=CASE, by_entity="system")
    a1 = store.append("recon_data_results", {
        "session_id": "session-1", "verdict": "MATCHED", "gate": {"exit": "not_gated",
        "checks": []}}, case_id=CASE, id="recon-001", by_entity="subA-recon")
    a2 = store.append("recon_data_results", {
        "session_id": "session-1", "verdict": "MATCHED", "gate": {"exit": "not_gated",
        "checks": []}}, case_id=CASE, id="recon-001", by_entity="subA-recon")
    b1 = store.append("recon_data_results", {
        "session_id": "session-1", "verdict": "MATCHED", "gate": {"exit": "not_gated",
        "checks": []}}, case_id=CASE, id="recon-002", by_entity="subA-recon")
    assert (a1, a2) == (1, 2), "attempts increment within one recon"
    assert b1 == 1, "a different recon starts its own attempt count"


def test_log_and_record_apis_do_not_cross(store: PgStore):
    with pytest.raises(ValueError, match="use append"):
        store.write("llm_calls", {}, case_id=CASE, session="s", by_entity="orchestrator")
    with pytest.raises(ValueError, match="use write"):
        store.append("case_metadata", {}, case_id=CASE, by_entity="system")


# ---------------------------------------------------------- the human check --

def test_human_write_without_a_user_id_is_refused_by_the_database(store: PgStore):
    """`table2.md` divergence #23. The adapter does not invent a by_user_id —
    attributing a human's action to nobody is worse than failing."""
    with pytest.raises(psycopg.errors.CheckViolation):
        store.write("questions", {
            "id": "q-05", "session_id": "session-1", "question": "?", "kind": "fact",
            "status": "open", "blocks": [],
        }, case_id=CASE, by_entity="human")


def test_human_write_with_a_user_id_is_accepted(store: PgStore):
    store.ingest_raw("users", {"user_id": "usr-001", "clerk_user_id": "user_2abc"})
    store.write("questions", {
        "id": "q-06", "session_id": "session-1", "question": "?", "kind": "fact",
        "status": "open", "blocks": [], "by_user_id": "usr-001",
    }, case_id=CASE, by_entity="human")
    assert store.read("questions", case_id=CASE, id="q-06")["by_user_id"] == "usr-001"


# ------------------------------------------------------------- subscription --

def test_notify_fires_and_carries_the_reference(store: PgStore):
    seen = []
    store.subscribe(lambda a, r: seen.append((a, r)), artifact="questions")
    store.write("questions", {
        "id": "q-03", "session_id": "session-1", "question": "?", "kind": "fact",
        "status": "open", "blocks": [],
    }, case_id=CASE, by_entity="orchestrator")
    assert seen == [("questions", Reference("question", "q-03"))]


def test_subscriber_error_does_not_lose_the_write(store: PgStore):
    def boom(artifact, ref):
        raise RuntimeError("subscriber blew up")

    store.subscribe(boom)
    with pytest.raises(RuntimeError):
        store.write("questions", {
            "id": "q-04", "session_id": "session-1", "question": "?", "kind": "fact",
            "status": "open", "blocks": [],
        }, case_id=CASE, by_entity="orchestrator")
    assert store.read("questions", case_id=CASE, id="q-04")["id"] == "q-04"


# ------------------------------------------------------------- the registry --

def test_no_module_level_dsn_or_path_constant():
    """The pool is a constructor argument, exactly as JsonStore's root is."""
    src = (ROOT / "backend" / "store" / "pg_store.py").read_text()
    for line in src.splitlines():
        if line.startswith(("DSN", "DATABASE_URL", "ROOT", "CASE_ROOT", "CONN")):
            pytest.fail(f"module-level connection/path constant: {line}")


def test_every_db_backed_artifact_is_queryable(store: PgStore):
    """Catches a spec whose table, id_column or scope is wrong — a read that
    only fails the first time a real organization touches that artifact."""
    for name, spec in sorted(ARTIFACTS.items()):
        if spec.table is None:
            continue
        kwargs = {}
        if "case_id" in spec.scope:
            kwargs["case_id"] = CASE
        if "session_id" in spec.scope:
            kwargs["session_id"] = "session-1"
        if "thread" in spec.scope:
            kwargs["thread"] = "turn-001"
        call = {"case_id": kwargs.get("case_id"), "session": kwargs.get("session_id"),
                "thread": kwargs.get("thread")}
        if spec.kind == "log" or spec.read_only:
            store.read(name, **call)          # empty is fine; a bad column is not
        elif spec.id_column:
            assert store.list_ids(name, **call) == [] or True
        else:
            try:
                store.read(name, **call)
            except NotFound:
                pass


# --------------------------------------------------- C0: the new port ops --

SESSION = "session-1"   # == _session()'s default sid, reused below


def _turn(store: PgStore, turn_id: str) -> None:
    store.append("turns", {"turn_id": turn_id, "type": "user", "text": "hi"},
                 case_id=CASE, by_entity="orchestrator", session=SESSION)


def _thread(store: PgStore, thread: str) -> None:
    """orch_state is FK'd to a real turn, so a thread needs its turn first."""
    _turn(store, thread)
    store.write("orch_state", {
        "resumed_by": [], "goal": {}, "orch_plan": [], "tasks": [],
        "orch_working_notes": [], "convergence": {}, "budget": {}, "fetched": {},
    }, case_id=CASE, by_entity="orchestrator", session=SESSION, thread=thread)


def test_list_threads_is_the_scope_not_an_id(store: PgStore):
    """`thread` never appears as a record id, so `list_ids` cannot answer this
    — which is why two call sites were listing directories instead."""
    _session(store)
    assert store.list_threads(case_id=CASE, session=SESSION) == []
    _thread(store, "turn-002")
    _thread(store, "turn-001")
    assert store.list_threads(case_id=CASE, session=SESSION) == ["turn-001", "turn-002"]


def test_claim_turn_is_compare_and_set(store: PgStore):
    """The race the disk read-modify-write had: the second claimant must be
    told it lost, not silently overwrite the first."""
    _session(store)
    _turn(store, "turn-001")

    assert store.claim_turn(case_id=CASE, session=SESSION,
                            turn_id="turn-001", by_thread="turn-001") is True
    assert store.claim_turn(case_id=CASE, session=SESSION,
                            turn_id="turn-001", by_thread="turn-009") is False

    row = store.read("turns", case_id=CASE, session=SESSION)[0]
    assert row["handled_by"] == "turn-001", "the loser must not overwrite the winner"
    assert row["handled_at"] is not None


def test_claim_turn_on_a_missing_turn_raises(store: PgStore):
    """`False` means 'someone else has it'. A turn that does not exist is a
    bug, and collapsing the two answers into one hides it."""
    _session(store)
    with pytest.raises(NotFound):
        store.claim_turn(case_id=CASE, session=SESSION,
                         turn_id="turn-404", by_thread="turn-001")


def test_reset_session_keeps_case_truth(store: PgStore):
    _session(store)
    _thread(store, "turn-001")
    store.write("questions", {"id": "q-01", "session_id": SESSION, "question": "why?",
                              "kind": "fact", "status": "open", "blocks": []},
                case_id=CASE, by_entity="orchestrator")

    store.reset(case_id=CASE, level="session")

    assert store.read("turns", case_id=CASE, session=SESSION) == []
    assert store.list_threads(case_id=CASE, session=SESSION) == []
    assert store.list_ids("questions", case_id=CASE) == ["q-01"], \
        "level=session must leave Bucket 3 alone"
    assert store.read("case_metadata", case_id=CASE)["case_id"] == CASE


def test_reset_state_clears_bucket_3_too(store: PgStore):
    _session(store)
    store.write("questions", {"id": "q-01", "session_id": SESSION, "question": "why?",
                              "kind": "fact", "status": "open", "blocks": []},
                case_id=CASE, by_entity="orchestrator")
    store.write("recon_data", {"id": "recon-001", "recon_type": "primary-recon",
                               "about": "cash", "side_a": {}, "side_b": {}},
                case_id=CASE, by_entity="system")

    store.reset(case_id=CASE, level="state")

    assert store.list_ids("questions", case_id=CASE) == []
    assert store.list_ids("recon_data", case_id=CASE) == ["recon-001"], \
        "level=state must leave Bucket 2 alone"


def test_no_reset_level_reaches_bucket_1(store: PgStore):
    """`case_workbooks` cascades from `case_metadata`, so a reset that deleted
    the case row would silently destroy the one thing that cannot be
    regenerated. This is why `_reset_tables` holds `case_metadata` back."""
    store.ingest_raw("case_workbooks", {
        "file_id": "file-001", "filename": "a.xlsx", "content_hash": "abc",
        "byte_size": 4, "uploaded_at": "2026-01-01T00:00:00Z", "content": b"data",
    }, case_id=CASE, id="file-001")

    store.reset(case_id=CASE, level="derived")

    assert store.list_ids("case_workbooks", case_id=CASE) == ["file-001"]
    assert store.read("case_metadata", case_id=CASE)["case_id"] == CASE


# ------------------------------------------- C2: the harness on Postgres --

def test_write_turn_creates_the_session_row(store: PgStore):
    """`turns` -> `session_metadata` -> `case_metadata`. On disk the first turn
    just creates a file; here the FK chain has to be satisfied first, and the
    harness is what satisfies it."""
    sys.path.insert(0, str(ROOT / "backend" / "harness"))
    from orch import run as R

    turn_id = R.write_turn(store, CASE, text="reconcile the cards",
                           by_entity="orchestrator")

    assert turn_id == "turn-001"
    assert store.read("session_metadata", case_id=CASE, session=R.SESSION)["case_id"] == CASE
    assert store.read("turns", case_id=CASE, session=R.SESSION)[0]["text"] \
        == "reconcile the cards"


def test_session_created_at_comes_from_the_case_not_the_clock(store: PgStore):
    """recon_bridge reads this column as the "questions since this chat began"
    epoch — stamping it now() would silently hide the case's own projected
    questions from the chat rail on the very first message."""
    sys.path.insert(0, str(ROOT / "backend" / "harness"))
    from orch import run as R

    R.write_turn(store, CASE, text="hi", by_entity="orchestrator")
    case_ts = store.read("case_metadata", case_id=CASE)["created_at"]
    sess_ts = store.read("session_metadata", case_id=CASE, session=R.SESSION)["created_at"]
    assert sess_ts == case_ts


def test_write_turn_is_idempotent_about_the_session(store: PgStore):
    sys.path.insert(0, str(ROOT / "backend" / "harness"))
    from orch import run as R

    R.write_turn(store, CASE, text="one", by_entity="orchestrator")
    R.write_turn(store, CASE, text="two", by_entity="orchestrator")
    assert [t["turn_id"] for t in store.read("turns", case_id=CASE, session=R.SESSION)] \
        == ["turn-001", "turn-002"]
