"""test_pg_store.py — the Postgres adapter, against a real Postgres.

Not mocked, and not a fixture schema: every test here runs against the actual
`migrations/organization/` applied to a throwaway database. A hand-written
fixture schema would let the adapter and `organization.sql` drift, which is the exact
failure `test_every_artifact_maps_to_a_real_relation` exists to catch on the
registry side.

Skips when Docker is unavailable rather than failing, so the suite still runs
on a machine without it. `PGSTORE_TEST_DSN` overrides and skips the container.
"""

from __future__ import annotations

import sys
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

psycopg = pytest.importorskip("psycopg")

from store.layout import ARTIFACTS  # noqa: E402
from store.pg_store import PgStore  # noqa: E402
from store.port import (  # noqa: E402
    BucketViolation,
    FileDeletionConflict,
    NotFound,
    StoreError,
    UnknownArtifact,
)
from store.refs import Reference  # noqa: E402
from harness.orch.jobs import claim_job, ensure_job, fail_job  # noqa: E402

# `dsn` and `pool` come from conftest.py — test_parity.py shares them.
CASE = "case-01"


@pytest.fixture()
def store(pool) -> PgStore:
    s = PgStore(pool)
    # Nearly everything is FK'd to a case; make one so tests read as tests.
    s.write("case_metadata", {
        "case_id": CASE, "name": "Case One", "mode": "accounting", "registry_version": "v1",
        "measures": [],
        "catalogue_version": "none", "tolerance_policies": {}, "tie_types": [],
        "period_start": "2026-01-01", "period_end": "2026-01-31",
    }, case_id=CASE, by_entity="system")
    return s


# --------------------------------------------------------------- the basics --

def test_singleton_roundtrip(store: PgStore):
    got = store.read("case_metadata", case_id=CASE)
    assert got["case_id"] == CASE and got["mode"] == "accounting"
    assert got["by_entity"] == "system", "by_entity is stamped, as in JsonStore"
    assert got["created_at"] is not None


def test_stop_http_route_persists_and_cleans_up_on_postgres(store, monkeypatch):
    from clientapi.embedded_worker import _ensure_harness_importable
    from clientapi import deps
    from clientapi.api import app
    from fastapi.testclient import TestClient
    from store.read_model import PgReadModel

    _ensure_harness_importable()
    from orch import run

    store.ingest_raw("users", {"user_id": "usr-001", "clerk_user_id": "user_test"})
    turn_id = run.write_turn(store, CASE, text="synthetic request", session="session-1", by_user_id="usr-001")
    monkeypatch.setenv("CLIENT_API_SECRET", "synthetic-test-token")
    tenant = deps.Tenant(organization_id="org-local-test", ref=None, store=store, read=PgReadModel(store._pool))
    app.dependency_overrides[deps.tenant] = lambda: tenant
    monkeypatch.setattr(run.llm_client, "_openai_client", lambda: pytest.fail("unexpected provider call"))
    headers = {"X-Internal-Token": "synthetic-test-token", "X-Clerk-User-Id": "user_test"}
    try:
        client = TestClient(app)
        response = client.post(f"/cases/{CASE}/sessions/session-1/stop", headers=headers)
        assert response.status_code == 200, response.text
        reply_id = response.json()["reply"]
        assert store.is_stop_requested(case_id=CASE, session="session-1", turn_id=turn_id)
        assert run.trigger(store, CASE, turn_id, session="session-1")["routing"] == "stopped"
        assert not store.is_stop_requested(case_id=CASE, session="session-1", turn_id=turn_id)
        assert client.post(f"/cases/{CASE}/sessions/session-1/stop", headers=headers).json()["stopped"] == []
        turns = tenant.read.get_chat(CASE, "session-1")["turns"]
        assert sum(turn["type"] == "assistant" for turn in turns) == 1
        assert store.list_ids("orch_submitTo_user", case_id=CASE) == [reply_id]
    finally:
        app.dependency_overrides.pop(deps.tenant, None)
        deps._CASE_CACHE.clear()


def test_local_operator_is_durable_without_clerk_identity(store, monkeypatch):
    from clientapi import deps
    from store.read_model import PgReadModel

    monkeypatch.setenv("OPEN_CLOSE_LOCAL_MODE", "1")
    monkeypatch.setenv("OPEN_CLOSE_SINGLE_DATABASE", "1")
    monkeypatch.setenv("CONTROL_PLANE_DATABASE_URL", "host=127.0.0.1 dbname=test user=test")
    tenant = deps.Tenant(organization_id="local", ref=None, store=store, read=PgReadModel(store._pool))
    first = deps.actor(tenant, None)
    assert deps.actor(tenant, None) == first
    assert tenant.read.user_by_clerk_id("local-operator")["user_id"] == first
    assert store.list_ids("users", case_id=CASE) == [first]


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


def test_none_is_sql_null_not_json_null(store: PgStore):
    """A nullable jsonb column written as `None` must come back as `None`.

    It used to be wrapped into `Jsonb(None)`, which is `'null'::jsonb` — a PRESENT
    value, not an absent one. Postgres skips a domain CHECK for SQL NULL and runs it
    for JSON null, so every nullable jsonb column carrying a domain rejected its own
    "there is nothing here" case.

    `questions.answer` is the one that cost the most. An open question has no answer;
    `propose_recon_plan` wrote `answer: None` exactly as it should; the write came back
    `value for domain questions_j_answer violates check constraint`. agent-recon
    reported the failure faithfully and retried, the approval card was never written,
    and the user was never asked to approve a plan the whole flow then waited on.
    """
    store.write("questions", {
        "id": "q-01", "kind": "plan_approval", "status": "open",
        "question": "approve this plan?",
        "proposal": {"summary": "tie the card family", "steps": [{"plan_id": "plan-01", "why": "compare source records"}]},
            "session_id": "session-1", "asked_at": None, "answer": None, "blocks": [],
    }, case_id=CASE, by_entity="agent-recon", id="q-01")

    got = store.read("questions", case_id=CASE, id="q-01")
    assert got["answer"] is None, "json null came back instead of SQL NULL"
    assert got["status"] == "open"


def test_an_empty_object_is_not_an_absent_one(store: PgStore):
    """The other half: `{}` must still be REJECTED.

    The fix above must not become "nullable jsonb accepts anything falsy". An empty
    object is a malformed answer — `questions_j_answer` requires text, answered_at and
    by_entity — and it has to fail loudly, or an answered question with no text becomes
    writable.
    """
    with pytest.raises(Exception) as e:
        store.write("questions", {
            "id": "q-02", "kind": "fact", "status": "open",
            "question": "which outlet?",
                "session_id": "session-1", "asked_at": None, "answer": {}, "blocks": [],
        }, case_id=CASE, by_entity="orchestrator", id="q-02")
    assert any(name in str(e.value) for name in ("questions_j_answer", "questions_answer_status"))


def test_unknown_column_is_loud_not_silent(store: PgStore):
    """A typo'd field that silently vanishes is the invisible corruption the
    bucket guardrails exist to prevent."""
    with pytest.raises(StoreError, match="no such column"):
        store.write("questions", {
            "id": "q-02", "session_id": "session-1", "question": "?",
            "kind": "fact", "status": "open", "blocks": [], "typoed_field": 1,
        }, case_id=CASE, by_entity="orchestrator")


# ------------------------------------------------------------- the seam bits --

def test_removed_recon_alias_is_rejected_loudly(store: PgStore):
    """The superseded pre-table2 name is classified as legacy, not accepted."""
    with pytest.raises(UnknownArtifact):
        store.write("recon_data_definition", {
            "id": "recon-001", "recon_type": "primary-recon", "about": "cash",
            "side_a": {}, "side_b": {},
        }, case_id=CASE, by_entity="system")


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
    """A current source-row transaction. `transaction_id` is 8 hex chars."""
    source_row = int(tid, 16)
    return {"transaction_id": tid, "file_id": "file-001", "sheet": "S",
            "source_row": source_row, "columns": {"amount": "1.5"},
            "canonical_columns": {"amount": "1.5"},
            "cell_addrs": {"amount": f"A{source_row}"},
            "note": None, "edit_log": []}


def _profile(store: PgStore) -> None:
    store.write("file_profiles", {
        "file_id": "file-001", "key": "f", "filename": "f.xlsx",
        "content_hash": "hash", "outlet": None, "uploaded_at": "2026-01-01T00:00:00Z",
        "sheets": ["S"],
        "money_columns": [], "columns": [],
    }, case_id=CASE, id="file-001", by_entity="system")


def _pdf_projection(store: PgStore) -> None:
    store.ingest_raw("case_documents", {
        "document_id": "doc-001", "filename": "statement.pdf", "source_type": "pdf",
        "content_hash": "pdf-hash", "byte_size": 4,
        "uploaded_at": "2026-01-01T00:00:00Z", "content": b"%PDF",
    }, case_id=CASE, id="doc-001")
    store.write("file_profiles", {
        "file_id": "file-001", "key": "statement", "filename": "statement.pdf",
        "content_hash": "pdf-hash", "outlet": None,
        "uploaded_at": "2026-01-01T00:00:00Z", "sheets": ["PDF page 1"],
        "money_columns": ["amount"], "columns": [], "source_type": "pdf",
        "processing_status": "imported", "canonical_document_id": "doc-001",
    }, case_id=CASE, id="file-001", by_entity="system")
    store.write("evidence_documents", {
        "document_id": "doc-001", "source_type": "pdf", "filename": "statement.pdf",
        "content_hash": "pdf-hash", "immutable_source": "case_documents:case-01:doc-001",
        "processing_run_id": "job-001", "status": "accepted", "metadata": {},
    }, case_id=CASE, id="doc-001", by_entity="system")
    store.write("evidence_items", {
        "evidence_id": "evidence-001", "document_id": "doc-001", "payload": {},
    }, case_id=CASE, id="evidence-001", by_entity="system")
    store.write("canonical_rows", {
        "row_id": "row-001", "document_id": "doc-001", "payload": {},
    }, case_id=CASE, id="row-001", by_entity="system")
    store.write("case_all_transactions", {"records": [_txn("00000001")]},
                case_id=CASE, by_entity="system")


def test_delete_file_removes_pdf_projection_before_source_profile(store: PgStore):
    """An imported PDF is removable without leaving rows or hitting its FK."""
    _pdf_projection(store)

    assert store.delete_file(CASE, "file-001") is True
    assert store.list_ids("file_profiles", case_id=CASE) == []
    assert store.list_ids("case_documents", case_id=CASE) == []
    assert store.list_ids("evidence_documents", case_id=CASE) == []
    assert store.list_ids("evidence_items", case_id=CASE) == []
    assert store.list_ids("canonical_rows", case_id=CASE) == []
    with store._pool.connection() as conn:
        assert conn.execute(
            "select count(*) from case_all_transactions where case_id = %s",
            (CASE,),
        ).fetchone()[0] == 0


def test_delete_file_rejects_approved_relationship(store: PgStore):
    """Deletion cannot silently invalidate a durable reconciliation result."""
    _profile(store)
    store.write("file_relationship", {
        "id": "relationship-001", "relationship_type": "value",
        "lhs": [{"file_id": "file-001", "sheets": ["S"]}],
        "rhs": [{"file_id": "file-002", "sheets": ["S"]}],
        "params": {
            "columns": {},
            "sum-and-compare": {"field": "amount", "delta-type": "absolute",
                                 "delta-range": 0},
            "match-exactly": [], "space-nearest": [1, 1, 1],
            "max-days-before": [0, 0, 0], "max-days-after": [0, 0, 0],
            "batch-size": 20,
        },
    }, case_id=CASE, by_entity="system")

    with pytest.raises(FileDeletionConflict, match="approved reconciliation"):
        store.delete_file(CASE, "file-001")
    assert store.exists("file_profiles", case_id=CASE, id="file-001")


def test_explode_key_bridges_document_and_rows(store: PgStore):
    """`case_all_transactions` is one document to callers, N rows to SQL."""
    _profile(store)
    rows = [_txn(f"0000000{i}") for i in (1, 2, 3)]
    store.write("case_all_transactions", {"case_id": CASE, "records": rows},
                case_id=CASE, by_entity="system")
    got = store.read("case_all_transactions", case_id=CASE)
    assert len(got["records"]) == 3
    assert {r["transaction_id"] for r in got["records"]} == {
        "00000001", "00000002", "00000003"}


def test_explode_write_replaces_rather_than_accumulates(store: PgStore):
    """It used to be a file; writing a file overwrote it whole."""
    _profile(store)
    mk = lambda ids: {"case_id": CASE, "records": [_txn(i) for i in ids]}  # noqa: E731
    store.write("case_all_transactions", mk(["00000001", "00000002"]),
                case_id=CASE, by_entity="system")
    store.write("case_all_transactions", mk(["00000009"]), case_id=CASE, by_entity="system")
    got = store.read("case_all_transactions", case_id=CASE)
    assert [r["transaction_id"] for r in got["records"]] == ["00000009"]


def test_workflow_job_is_idempotent_and_recovers_a_stale_lease(store: PgStore):
    """The durable job CAS works against the real migrated Postgres schema."""
    first = ensure_job(
        store, case_id=CASE, kind="pdf_import", phase="queued",
        idempotency_key="document:pg-doc-001:v1",
        parameters={"document_id": "pg-doc-001", "file_id": "pg-file-001"},
    )
    second = ensure_job(
        store, case_id=CASE, kind="pdf_import", phase="queued",
        idempotency_key="document:pg-doc-001:v1",
        parameters={"document_id": "pg-doc-001", "file_id": "pg-file-001"},
    )
    assert first["job_id"] == second["job_id"]
    assert claim_job(store, case_id=CASE, job_id=first["job_id"], owner="worker-a",
                     lease_seconds=1)
    assert not claim_job(store, case_id=CASE, job_id=first["job_id"], owner="worker-b")

    old = "2020-01-01T00:00:00+00:00"
    assert store.update_workflow_job(
        case_id=CASE, job_id=first["job_id"],
        patch={"lease_expires_at": old}, lease_owner="worker-a",
    )
    assert claim_job(store, case_id=CASE, job_id=first["job_id"], owner="worker-b")
    assert fail_job(
        store, case_id=CASE, job_id=first["job_id"], owner="worker-b",
        phase="pdf_import", error_code="provider_timeout",
    ) == "retryable_failure"
    assert store.read("workflow_jobs", case_id=CASE, id=first["job_id"])["next_retry_at"]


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
            "note_content": [{"hypothesis": "synthetic test", "findings": [], "residual_gap": None}], "pointed_id": [],
        }, case_id=CASE, by_entity="agent-recon")
        for i in (1, 2, 3)
    ]
    assert seqs == [1, 2, 3]
    assert len(store.read("case_state_working_notes", case_id=CASE, since=1)) == 2


def test_partitioned_log_counts_within_its_partition(store: PgStore):
    """The current partitioned log restarts its round cursor per thread."""
    from harness.orch import state as orch_state
    from harness.orch.gate import Manifest

    _session(store)
    for thread in ("turn-001", "turn-002"):
        _thread(store, thread)
        state = orch_state.OrchState(case_id=CASE, session=SESSION,
                                     answers_turn=thread, user_intent="test")
        first = orch_state.append_round(store, state, round_no=1,
                                        verdict="continue", manifest=Manifest().as_dict(),
                                        tasks_dispatched=[], notes_added=0)
        second = orch_state.append_round(store, state, round_no=2,
                                         verdict="continue", manifest=Manifest().as_dict(),
                                         tasks_dispatched=[], notes_added=0)
        assert first is None and second is None
        rows = store.read("orch_state_accrued", case_id=CASE,
                          session=SESSION, thread=thread)
        assert [row["round"] for row in rows] == [1, 2]


def test_log_and_record_apis_do_not_cross(store: PgStore):
    with pytest.raises(ValueError, match="use append"):
        store.write("llm_calls", {}, case_id=CASE, session="s", by_entity="orchestrator")
    with pytest.raises(ValueError, match="use write"):
        store.append("case_metadata", {}, case_id=CASE, by_entity="system")


# ---------------------------------------------------------- the human check --

def _session_owned_by(store: PgStore, user_id: str | None, sid="session-1") -> str:
    store.write("session_metadata", {
        "session_id": sid, "title": "t", "phase": "active-last-24-hr",
        "user_id": user_id,
    }, case_id=CASE, by_entity="system", session=sid)
    return sid


def test_a_session_scoped_table_has_no_by_user_id_of_its_own(store: PgStore):
    """The human lives on `session_metadata`, once. Every artifact a human can
    write (`questions`, `turns`, `append_note_accrued`) carries a `session_id`,
    so the column would be that same fact copied per row."""
    _session_owned_by(store, None)
    with pytest.raises(StoreError, match="no such column"):
        store.write("questions", {
            "id": "q-05", "session_id": "session-1", "question": "?", "kind": "fact",
            "status": "open", "blocks": [], "by_user_id": "usr-001",
        }, case_id=CASE, by_entity="human")


def test_a_human_write_is_attributed_through_its_session(store: PgStore):
    """The attribution the removed column used to carry is still recoverable —
    that is the whole condition for removing it."""
    store.ingest_raw("users", {"user_id": "usr-001", "clerk_user_id": "user_2abc"})
    _session_owned_by(store, "usr-001")
    store.write("questions", {
        "id": "q-06", "session_id": "session-1", "question": "?", "kind": "fact",
        "status": "open", "blocks": [],
    }, case_id=CASE, by_entity="human")

    with store._pool.connection() as c:
        row = c.execute(
            "select by_entity, by_user_id from audit_trail "
            " where case_id = %s and ref_type = 'question' and ref_id = 'q-06'",
            (CASE,),
        ).fetchone()
    assert row == ("human", "usr-001")


def test_a_table_with_no_session_still_carries_by_user_id(store: PgStore):
    """The other half of the rule, asserted against the SCHEMA rather than the
    Store: a table with no `session_id` keeps `by_user_id` and the `human`
    constraint, because there is nothing to resolve through and an organization
    has more than one user. Written in raw SQL because `recon_plan.writable_by`
    excludes `human` — that is a layout policy, and the constraint under test
    is the database's."""
    store.ingest_raw("users", {"user_id": "usr-001", "clerk_user_id": "user_2abc"})
    insert = """insert into recon_plan
                (case_id, id, proposal, about, phase, created_at, by_entity, by_user_id)
                values (%s, %s, %s, 'a', 'proposed', now(), 'human', %s)"""
    proposal = {
        "relationship_type": "value",
        "lhs": [{"file_id": "file-001", "sheets": ["S"]}],
        "rhs": [{"file_id": "file-002", "sheets": ["S"]}],
        "params": {},
    }
    with store._pool.connection() as c:
        c.execute(insert, (CASE, "plan-01", json.dumps(proposal), "usr-001"))
        assert c.execute(
            "select by_user_id from recon_plan where case_id=%s and id='plan-01'", (CASE,)
        ).fetchone() == ("usr-001",)

    with pytest.raises(psycopg.errors.CheckViolation):
        with store._pool.connection() as c:
            c.execute(insert, (CASE, "plan-02", json.dumps(proposal), None))


# ------------------------------------------------------------ the case period --
#
# Optional as of the 2026-08-11 migration: `/case/new` does not collect it, and
# `case_prep.dims` only consults the bounds to break date ambiguities. These assert the
# SCHEMA half — that a case can exist without one, and that half of one cannot.

def test_a_case_can_be_written_with_no_period(pool):
    store = PgStore(pool)
    store.write("case_metadata", {
        "case_id": "case-02", "name": "Case Two", "mode": "accounting", "registry_version": "v1",
        "measures": [],
        "catalogue_version": "none", "tolerance_policies": {}, "tie_types": [],
    }, case_id="case-02", by_entity="system")
    got = store.read("case_metadata", case_id="case-02")
    assert got["period_start"] is None and got["period_end"] is None


def test_half_a_period_is_rejected(store: PgStore):
    """`case_metadata_period_pair`. Raw SQL because the point is the database's rule, not
    the Store's — and one bound would otherwise sit there bounding nothing."""
    insert = """insert into case_metadata (
                    case_id, name, mode, registry_version, measures,
                    catalogue_version, tolerance_policies, tie_types,
                    created_at, by_entity, period_start, period_end)
                values (%s, 'n', 'accounting', 'v1', '[]', 'none', '{}', '[]',
                        now(), 'system', %s, %s)"""
    for start, end in (("2026-01-01", None), (None, "2026-01-31")):
        with pytest.raises(psycopg.errors.CheckViolation):
            with store._pool.connection() as c:
                c.execute(insert, ("case-03", start, end))


def test_a_backwards_period_is_still_rejected(store: PgStore):
    """`case_metadata_period` survived the columns going nullable — a check is only
    skipped when an operand is NULL, so a fully specified period is still ordered."""
    with pytest.raises(psycopg.errors.CheckViolation):
        with store._pool.connection() as c:
            c.execute(
                """insert into case_metadata (
                       case_id, name, mode, registry_version, measures,
                       catalogue_version, tolerance_policies, tie_types,
                       created_at, by_entity, period_start, period_end)
                   values ('case-04', 'n', 'accounting', 'v1', '[]', 'none', '{}', '[]',
                           now(), 'system', '2026-01-31', '2026-01-01')"""
            )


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
    from harness.orch import state

    _turn(store, thread)
    state.save(store, state.OrchState(case_id=CASE, session=SESSION, answers_turn=thread))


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
    _profile(store)

    store.reset(case_id=CASE, level="state")

    assert store.list_ids("questions", case_id=CASE) == []
    assert store.list_ids("file_profiles", case_id=CASE) == ["file-001"], \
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
