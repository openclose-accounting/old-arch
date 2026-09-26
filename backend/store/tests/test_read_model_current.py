"""Current PgReadModel proof against the live organization schema.

The older read-model test file is retained as a historical record but targets
the removed pre-relationship schema. These tests cover the current query port.
"""

from __future__ import annotations

import datetime as dt
import json

import pytest

from store.pg_store import PgStore
from store.read_model import PgReadModel, _reshape_p1_result


CASE = "case-01"
SESSION = "session-1"
NOW = dt.datetime(2026, 2, 1, 9, 0, tzinfo=dt.timezone.utc)


@pytest.fixture()
def seeded(pool):
    store = PgStore(pool)
    store.ingest_raw("users", {
        "user_id": "usr-001", "clerk_user_id": "user_2abc",
        "email": "a@b.c", "first_name": "Ada", "last_name": "L",
        "created_at": NOW,
    })
    store.write("case_metadata", {
        "case_id": CASE, "name": "Case One", "mode": "accounting",
        "entity_type": "sole_trader", "country": "Malaysia",
        "client_notes": [], "registry_version": "acc-1.0", "measures": [],
        "catalogue_version": "none", "tolerance_policies": {}, "tie_types": [],
        "period_start": "2026-01-01", "period_end": "2026-01-31",
    }, case_id=CASE, by_entity="system")
    for fid, name, ready in (("file-001", "sales.xlsx", True),
                             ("file-002", "cash.xlsx", False)):
        store.write("file_profiles", {
            "file_id": fid, "key": fid, "filename": name,
            "content_hash": fid, "outlet": None,
            "uploaded_at": NOW, "sheets": ["Sheet1"],
            "money_columns": [], "columns": [],
        }, case_id=CASE, id=fid, by_entity="system")
        if ready:
            payload = {
                "file": name, "path": "/tmp/" + name,
                "backend": "openai", "phase": "3_result",
                "sheets": [{"sheet": "Sheet1", "tables": [{
                    "table_title": "Sales",
                    "rows": [{"key": "r1", "values": {
                        "Amount": {"value": 10},
                        "Date": {"value": "2026-01-01"},
                    }}],
                }]}],
            }
            store.write("p1_3_result", {
                "id": "res-001", "file_id": fid,
                "backend": "openai", "payload": payload,
            }, case_id=CASE, by_entity="system")
            profile = store.read("file_profiles", case_id=CASE, id=fid)
            store.write("file_profiles", {**profile, "p1_3_result_id": "res-001"},
                        case_id=CASE, by_entity="system")
    store.write("case_all_transactions", {"records": [{
        "transaction_id": "1d53e6f1", "file_id": "file-001", "sheet": "Sheet1",
        "source_row": 2, "columns": {"amount": "10.00", "date": "2026-01-01"},
        "canonical_columns": {"amount": "10.00", "date": "2026-01-01"},
        "cell_addrs": {"amount": "B2", "date": "A2"},
        "note": None, "edit_log": [],
    }]}, case_id=CASE, by_entity="system")
    store.write("session_metadata", {
        "session_id": SESSION, "title": "First look", "phase": "active-last-24-hr",
        "user_id": "usr-001",
    }, case_id=CASE, session=SESSION, by_entity="system")
    store.write("questions", {
        "id": "q-01", "session_id": SESSION, "question": "Review this file?",
        "kind": "fact", "status": "open", "blocks": [],
    }, case_id=CASE, by_entity="orchestrator")
    store.append("turns", {"turn_id": "turn-001", "type": "user", "text": "hello"},
                 case_id=CASE, by_entity="human", session=SESSION)
    store.append("turns", {"turn_id": "turn-002", "type": "assistant",
                            "reply_id": "reply-001"},
                 case_id=CASE, by_entity="orchestrator", session=SESSION)
    store.write("orch_submitTo_user", {
        "reply_id": "reply-001", "answers_turn": "turn-001", "reply": "hi back",
        "references": [],
    }, case_id=CASE, by_entity="orchestrator")
    return PgReadModel(pool)


def test_current_dashboard_and_file_projection(seeded):
    cases = seeded.list_cases()
    assert [row["case_id"] for row in cases] == [CASE]
    assert cases[0]["overview"]["files"]["total"] == 2
    assert cases[0]["overview"]["transactions"]["rows"] == 1
    detail = seeded.get_case(CASE)
    assert detail["registry_version"] == "acc-1.0"
    files = {row["file_id"]: row for row in seeded.list_files(CASE)}
    assert files["file-001"]["prepped"] is True
    assert files["file-002"]["prepped"] is False
    assert files["file-001"]["canonical_document_id"] is None
    assert seeded.file_demo(CASE, "file-001")["sheets"][0]["tables"][0]["rows"][0]["cells"]["Amount"]["value"] == 10
    assert seeded.file_demo(CASE, "file-002") is None


def test_current_relationship_and_record_queries(seeded):
    assert seeded.get_relationships(CASE) == {"plan": [], "relationships": []}
    txn = seeded.get_transaction(CASE, "1d53e6f1")
    assert txn["file_id"] == "file-001"
    assert txn["columns"]["amount"] == "10.00"
    assert txn["notes"] == []
    assert len(seeded.list_transactions(CASE, file_id="file-001")) == 1
    assert seeded.get_transaction(CASE, "missing") is None


def test_current_questions_chat_and_members(seeded):
    assert [q["id"] for q in seeded.list_questions(CASE, status="open")] == ["q-01"]
    chat = seeded.get_chat(CASE, SESSION)
    assert chat["turns"][0]["turn_id"] == "turn-001"
    assert chat["replies"]["reply-001"]["reply"] == "hi back"
    assert seeded.get_chat(CASE, "missing") is None
    assert seeded.user_by_clerk_id("user_2abc")["user_id"] == "usr-001"
    assert seeded.user_by_clerk_id("missing") is None
    assert seeded.list_members()[0]["user_id"] == "usr-001"


def test_working_stops_after_reply_to_a_resumed_thread(seeded):
    """A resumed answer is completed by the thread's later assistant turn.

    The assistant reply intentionally keeps `answers_turn` pointed at the
    original thread turn. The read model must still stop polling after the
    newest user answer has been handled.
    """
    store = PgStore(seeded._pool)
    store.append("turns", {
        "turn_id": "turn-003", "type": "user", "text": "yes",
    }, case_id=CASE, by_entity="human", session=SESSION)
    with seeded._pool.connection() as connection:
        connection.execute(
            "update turns set handled_by = 'turn-001', handled_at = %s "
            "where case_id = %s and session_id = %s and turn_id = %s",
            (NOW, CASE, SESSION, "turn-003"),
        )
        connection.commit()
    store.append("turns", {
        "turn_id": "turn-004", "type": "assistant", "reply_id": "reply-002",
    }, case_id=CASE, by_entity="orchestrator", session=SESSION)
    store.write("orch_submitTo_user", {
        "reply_id": "reply-002", "answers_turn": "turn-001",
        "reply": "Understood.", "references": [],
    }, case_id=CASE, by_entity="orchestrator")

    assert seeded.get_chat(CASE, SESSION)["working"] is False


def test_current_id_allocation_and_reshape_contract(seeded):
    assert seeded.next_session_number(CASE) == 2
    assert seeded.next_file_number(CASE) == 3
    payload = {"sheets": [{"sheet": "S", "tables": None, "status": "error",
                            "error": "bad input"}]}
    out = _reshape_p1_result(payload, "file-001")
    assert out["sheets"][0]["tables"] == []
    assert out["sheets"][0]["status"] == "error"
