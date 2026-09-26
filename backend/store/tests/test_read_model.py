"""test_read_model.py — the SQL behind the client, against a real Postgres.

The complement to `client-api/tests/test_routers.py`: that file proves the
wiring with every query stubbed, this one proves the queries with no HTTP
involved. Neither is sufficient alone — a stubbed router test passes happily
against SQL that names a column that does not exist, which is the bug class
this file exists to catch.

Populated on purpose. Running these against the dev seed would prove almost
nothing: the seed is "only what a human authored", so it has no recons, no
sessions and no findings, and every list would come back empty whether the SQL
were right or wrong. Each fixture here inserts the rows needed to make the
result non-trivial.

Reuses `conftest.py`'s `pool` — one schema per test off the shared container.
"""

from __future__ import annotations

import datetime as _dt
import json

import pytest

pytestmark = pytest.mark.skip(
    reason="legacy read-model contract; superseded by test_read_model_current.py"
)

from store.read_model import PgReadModel

NOW = _dt.datetime(2026, 2, 1, 9, 0, tzinfo=_dt.timezone.utc)
CASE = "chua-a-2026-02"

_EMPTY_MEASURES = json.dumps({})
_EMPTY_POLICIES = json.dumps({})
_EMPTY_TIE_TYPES = json.dumps({})


@pytest.fixture()
def seeded(pool):
    """One case with a bit of everything the client reads."""
    with pool.connection() as c:
        c.execute(
            """
            insert into users (user_id, clerk_user_id, email, first_name, last_name, created_at)
            values ('usr-001', 'user_2abc', 'a@b.c', 'Ada', 'L', %s)
            """,
            (NOW,),
        )
        c.execute(
            """
            insert into organization_metadata
              (only_row, organization_id, entity_type, country, client_notes,
               created_at, updated_at, by_entity)
            values (true, 'organization-dev', 'sdn_bhd', 'Malaysia', '{}', %s, %s, 'system')
            """,
            (NOW, NOW),
        )
        c.execute(
            """
            insert into case_metadata
              (case_id, name, mode, registry_version, measures,
               period_start, period_end,
               created_at, by_entity)
            values (%s, 'Chua A — February 2026', 'accounting', 'acc-1.0', %s, '1.0', %s, %s,
                    '2026-02-01', '2026-02-28', %s, 'system')
            """,
            (CASE, _EMPTY_MEASURES, _EMPTY_POLICIES, _EMPTY_TIE_TYPES, NOW),
        )
        # --- files, and one p1 extraction ---
        #
        # Inserted with a null pointer and updated after `p1_3_result` exists:
        # `file_profiles_p1_3_result_fk` points forward, and `p1_3_result` is
        # keyed by the file it describes, so the two reference each other. Same
        # circular-FK dance the schema spells out for `case_metadata`'s p2a2
        # pointers, and the reason those columns are nullable at all.
        c.execute(
            """
            insert into file_profiles
              (case_id, file_id, key, filename, content_hash, outlet, uploaded_at,
               by_entity, sheets, money_columns, columns, p1_3_result_id)
            values (%s, 'file-001', 'SS', 'sales.xlsx', 'h1', 'SS', %s, 'system',
                    '{Sheet1}', '{}', '[]', null),
                   (%s, 'file-002', 'CC', 'cash.xlsx',  'h2', null, %s, 'system',
                    '{Sheet1}', '{}', '[]', null)
            """,
            (CASE, NOW, CASE, NOW),
        )
        c.execute(
            """
            insert into p1_3_result (case_id, id, file_id, created_at, by_entity, backend, payload)
            values (%s, 'res-001', 'file-001', %s, 'system', 'openai', %s)
            """,
            (CASE, NOW, json.dumps({
                "file": "sales.xlsx", "path": "/x", "backend": "openai", "phase": "3_result",
                "sheets": [{"sheet": "Sheet1", "tables": [{
                    "table_title": "Sales",
                    "rows": [
                        {"key": "r1", "values": {"Amount": {"value": 10},
                                                 "Date": {"value": "2026-02-01"}}},
                        {"key": "r2", "values": {"Amount": {"value": 20}}},
                    ]}]}],
            })),
        )
        c.execute(
            "update file_profiles set p1_3_result_id = 'res-001' "
            "where case_id = %s and file_id = 'file-001'",
            (CASE,),
        )
        # --- a transaction, and a note on it ---
        c.execute(
            """
            insert into case_all_transactions
              (case_id, transaction_id, source_file_name, source_tab, source_infile_path,
               source_cell, dims, dim_flags, value, value_formatted, note,
               edit_log, created_at, updated_at)
            values (%s, '1d53e6f1', 'sales.xlsx', 'Sheet1', '/x', 'B2',
                    %s, '{}', 10.0, '10.00', null, '[]', %s, %s)
            """,
            (CASE, json.dumps({"period": "2026-02", "grain": "day", "outlet": "SS"}), NOW, NOW),
        )
        c.execute(
            """
            insert into append_note_accrued
              (case_id, append_note_id, created_at, by_entity, session_id, appended_to,
               type, message, empirical_evidence, status)
            values (%s, 'note-001', %s, 'profiler', 'session-1', %s,
                    'general_note', 'looks off', '{}', 'current'),
                   (%s, 'note-002', %s, 'profiler', 'session-1', %s,
                    'correction', 'unrelated', '{}', 'current')
            """,
            (CASE, NOW, json.dumps([{"ref_type": "transaction", "ref_id": "1d53e6f1"}]),
             CASE, NOW, json.dumps([{"ref_type": "file", "ref_id": "file-002"}])),
        )
        # --- recon: a definition, two attempts, and a plan row ---
        c.execute(
            """
            insert into recon_data (case_id, id, recon_type, about, side_a, side_b,
                                    created_at, by_entity)
            values (%s, 'recon-01', 'primary-recon', 'cash vs sales', %s, %s, %s, 'system')
            """,
            (CASE, json.dumps({"k": "a"}), json.dumps({"k": "b"}), NOW),
        )
        for attempt, verdict, lhs in ((1, "GENUINE_VARIANCE", 90), (2, "MATCHED", 100)):
            c.execute(
                """
                insert into recon_data_results
                  (case_id, recon_id, attempt, created_at, session_id, by_entity,
                   verdict, matched, lhs_sum, rhs_sum, residuals, gate)
                values (%s, 'recon-01', %s, %s, 'session-1', 'agent-recon',
                        %s, 'yes', %s, 100, %s, %s)
                """,
                (CASE, attempt, NOW, verdict, lhs,
                 json.dumps([{"day": f"2026-02-0{attempt}", "diff": 10 - attempt}]),
                 json.dumps({"exit": "not_gated", "checks": []})),
            )
        c.execute(
            """
            insert into recon_plan (case_id, id, recon_id, about, phase, created_at, by_entity)
            values (%s, 'plan-01', 'recon-01', 'tie cash', 'tied', %s, 'system')
            """,
            (CASE, NOW),
        )
        # --- questions ---
        c.execute(
            """
            insert into questions (case_id, id, created_at, by_entity, session_id,
                                   question, kind, status, blocks, answer)
            values (%s, 'q-01', %s, 'orchestrator', 'session-1', 'why?', 'fact', 'open', '[]', null),
                   (%s, 'q-02', %s, 'orchestrator', 'session-1', 'when?', 'decision',
                    'answered', '[]', %s)
            """,
            (CASE, NOW, CASE, NOW,
             json.dumps({"text": "friday", "answered_at": NOW.isoformat(), "by_entity": "human"})),
        )
        # --- a session, a user turn, a reply with chunks ---
        c.execute(
            """
            insert into session_metadata (case_id, session_id, created_at, title, phase, user_id)
            values (%s, 'session-1', %s, 'First look', 'active-last-24-hr', 'usr-001')
            """,
            (CASE, NOW),
        )
        # No `by_user_id` on the turn: the session above carries the user, and the
        # read model joins it back on.
        c.execute(
            """
            insert into turns (case_id, session_id, turn_id, created_at, type,
                               by_entity, text)
            values (%s, 'session-1', 'turn-001', %s, 'user', 'human', 'hello')
            """,
            (CASE, NOW),
        )
        c.execute(
            """
            insert into orch_submitTo_user
              (case_id, reply_id, created_at, by_entity, answers_turn, reply, "references")
            values (%s, 'reply-001', %s, 'orchestrator', 'turn-001', 'hi back', '[]')
            """,
            (CASE, NOW),
        )
        c.execute(
            """
            insert into orch_submitTo_user_streamingchunks (case_id, reply_id, seq, text)
            values (%s, 'reply-001', 1, 'hi '), (%s, 'reply-001', 2, 'back')
            """,
            (CASE, CASE),
        )
        c.commit()
    return PgReadModel(pool)


# --- dashboard -------------------------------------------------------------


def test_list_cases_joins_the_overview_view(seeded):
    cases = seeded.list_cases()
    assert [c["case_id"] for c in cases] == [CASE]
    ov = cases[0]["overview"]
    assert ov["files"]["total"] == 2
    assert ov["transactions"]["rows"] == 1
    assert ov["questions"] == {"open": 1, "answered": 1}
    assert ov["recons"]["by_phase"] == {"tied": 1}


def test_get_case_carries_the_versions_the_list_omits(seeded):
    detail = seeded.get_case(CASE)
    assert detail["registry_version"] == "acc-1.0"
    assert seeded.get_case("nope") is None


# --- files -----------------------------------------------------------------


def test_prepped_is_derived_from_the_p1_pointer(seeded):
    files = {f["file_id"]: f for f in seeded.list_files(CASE)}
    assert files["file-001"]["prepped"] is True
    assert files["file-002"]["prepped"] is False
    assert files["file-001"]["outlet"] == "SS"


def test_file_demo_reshapes_the_stored_payload(seeded):
    demo = seeded.file_demo(CASE, "file-001")
    table = demo["sheets"][0]["tables"][0]
    assert table["table_title"] == "Sales"
    assert set(table["columns"]) == {"Amount", "Date"}
    assert [r["key"] for r in table["rows"]] == ["r1", "r2"]
    assert table["rows"][0]["cells"]["Amount"]["value"] == 10


def test_file_demo_column_order_is_lost_to_jsonb():
    """Pins a known defect so it cannot be mistaken for working.

    The payload is inserted Amount-then-Date and comes back Date-then-Amount:
    `jsonb` normalises object key order on write (shortest key first), so the
    spreadsheet's column order is destroyed before any query runs. On disk this
    worked, because the file was text.

    Asserted rather than skipped: this is the visible regression from moving p1
    output into Postgres, and the fix is an ordered `file_profiles.columns[]`
    until column order is stored explicitly. When that lands, this test SHOULD fail — that is the
    signal to delete it.
    """
    payload = {"sheets": [{"sheet": "S", "tables": [{
        "table_title": None,
        "rows": [{"key": "r1", "values": {"Amount": {}, "Date": {}}}],
    }]}]}
    # The dict here is still in authored order; what the database returns is not.
    from store.read_model import _reshape_p1_result
    assert _reshape_p1_result(payload, "file-001")["sheets"][0]["tables"][0]["columns"] \
        == ["Amount", "Date"], "pure-Python reshape preserves order; jsonb is what loses it"


def test_file_demo_survives_a_sheet_p1_failed_on():
    """A sheet the extractor errored on is stored with an explicit `"tables": null`.

    `.get("tables", [])` does not help — the key is PRESENT and null, so the default
    never applies and the reshape iterated None. One failed sheet therefore 500'd the
    whole file, which is exactly when a user most wants to see the sheets that worked.
    """
    from store.read_model import _reshape_p1_result

    payload = {"sheets": [
        {"sheet": "Income", "status": "error", "error": "no api key", "tables": None},
        {"sheet": "Expenses", "status": "ok", "tables": [
            {"table_title": "T", "rows": [{"key": "r1", "values": {"Amount": "1"}}]},
        ]},
    ]}
    out = _reshape_p1_result(payload, "file-001")

    failed, ok = out["sheets"]
    # The failed sheet still appears, empty but ANNOTATED — without the status the
    # pane cannot tell a failed extraction from a genuinely blank sheet.
    assert failed["sheet"] == "Income" and failed["tables"] == []
    assert failed["status"] == "error" and failed["error"] == "no api key"
    # ...and the sheet beside it is unaffected.
    assert ok["tables"][0]["columns"] == ["Amount"]


def test_file_demo_is_none_before_p1_runs(seeded):
    assert seeded.file_demo(CASE, "file-002") is None


# --- workspace -------------------------------------------------------------


def test_workspace_returns_plan_and_recon_report(seeded):
    ws = seeded.get_workspace(CASE)
    assert [p["id"] for p in ws["plan"]] == ["plan-01"]
    assert ws["plan"][0]["phase"] == "tied"
    assert len(ws["recons"]) == 1
    # The view folds in the LATEST attempt, not the first.
    assert ws["recons"][0]["latest_verdict"] == "MATCHED"
    assert ws["recons"][0]["attempts"] == 2


def test_get_recon_agrees_with_the_report_about_latest(seeded):
    """Two definitions of "latest" is how a directory row and its detail drift."""
    detail = seeded.get_recon(CASE, "recon-01")
    report = seeded.get_workspace(CASE)["recons"][0]
    assert detail["latest_verdict"] == report["latest_verdict"] == "MATCHED"
    assert detail["attempts"] == report["attempts"] == 2
    assert detail["residual_days"] == report["residual_days"]
    # …and the signed amounts behind those days, which is what makes the
    # directory row enough to net one recon's residual against another's
    # without fetching either in full.
    assert report["residuals"] == [{"day": "2026-02-02", "diff": 8}]
    assert [r["day"] for r in report["residuals"]] == report["residual_days"]
    # …plus the bulky fields the directory leaves out
    assert detail["side_a"] == {"k": "a"}
    assert float(detail["lhs_sum"]) == 100.0
    assert detail["gate"]["exit"] == "not_gated"


def test_get_recon_unknown_is_none(seeded):
    assert seeded.get_recon(CASE, "recon-99") is None


def test_questions_filter(seeded):
    assert len(seeded.list_questions(CASE)) == 2
    assert [q["id"] for q in seeded.list_questions(CASE, "open")] == ["q-01"]
    answered = seeded.list_questions(CASE, "answered")
    assert answered[0]["answer"]["text"] == "friday"


def test_findings_view_orders_and_cursors(seeded):
    findings = seeded.list_findings(CASE)
    # 2 recon results + 2 append notes
    assert len(findings) == 4
    seqs = [f["seq"] for f in findings]
    assert seqs == sorted(seqs)
    # `since` is a seq, not an offset
    assert seeded.list_findings(CASE, since=seqs[1]) == findings[2:]


def test_notes_filter_by_reference(seeded):
    assert len(seeded.list_notes(CASE)) == 2
    only = seeded.list_notes(CASE, "transaction", "1d53e6f1")
    assert [n["append_note_id"] for n in only] == ["note-001"]


# --- records ---------------------------------------------------------------


def test_transaction_carries_its_notes(seeded):
    txn = seeded.get_transaction(CASE, "1d53e6f1")
    assert txn["source_cell"] == "B2"
    assert txn["dims"]["outlet"] == "SS"
    assert [n["append_note_id"] for n in txn["notes"]] == ["note-001"]
    assert seeded.get_transaction(CASE, "deadbeef") is None


def test_audit_trail_unions_and_narrows(seeded):
    entries = seeded.audit_trail(CASE)
    kinds = {e["ref_type"] for e in entries}
    assert {"recon-plan", "question", "append-note", "reply"} <= kinds
    narrowed = seeded.audit_trail(CASE, "question", "q-01")
    assert len(narrowed) == 1 and narrowed[0]["ref_id"] == "q-01"


# --- chat ------------------------------------------------------------------


def test_chat_returns_replies_as_a_map(seeded):
    chat = seeded.get_chat(CASE, "session-1")
    assert [t["turn_id"] for t in chat["turns"]] == ["turn-001"]
    assert chat["compaction"] is None
    assert seeded.get_chat(CASE, "session-9") is None


def test_streaming_is_open_until_the_assistant_turn_lands(seeded, pool):
    """The assistant turn IS the completion signal — there is no status column
    to fall out of sync with it."""
    streaming = seeded.get_streaming(CASE, "session-1")
    assert streaming["reply_id"] == "reply-001"
    assert streaming["done"] is False
    assert [c["text"] for c in streaming["chunks"]] == ["hi ", "back"]
    # …and `since` skips what the client already holds
    assert [c["seq"] for c in seeded.get_streaming(CASE, "session-1", since=1)["chunks"]] == [2]

    with pool.connection() as c:
        c.execute(
            """
            insert into turns (case_id, session_id, turn_id, created_at, type,
                               by_entity, reply_id)
            values (%s, 'session-1', 'turn-002', %s, 'assistant', 'orchestrator', 'reply-001')
            """,
            (CASE, NOW),
        )
        c.commit()
    # Closed, and with nothing unsent -> not streaming at all.
    assert seeded.get_streaming(CASE, "session-1") is None
    # The chat fold now resolves the reply the assistant turn points at.
    chat = seeded.get_chat(CASE, "session-1")
    assert chat["replies"]["reply-001"]["reply"] == "hi back"


def test_progress_reflects_the_working_thread(seeded, pool):
    """`get_progress` is None until a round has actually run, non-None while the
    thread is unclaimed, and None again once `handled_by` lands — the same
    signal `orch.run.trigger` sets, not a status column of its own."""
    # No `orch_state` row yet (round 1 has not committed) -> nothing to show.
    assert seeded.get_progress(CASE, "session-1") is None

    with pool.connection() as c:
        c.execute(
            """
            insert into orch_state
              (case_id, session_id, thread, created_at, updated_at, resumed_by,
               goal, orch_plan, tasks, orch_working_notes, convergence, budget, fetched)
            values (%s, 'session-1', 'turn-001', %s, %s, '[]',
                    %s, %s, '[]', '[]', %s, %s, '[]')
            """,
            (CASE, NOW, NOW,
             json.dumps({"user_intent": "hello", "objectives": []}),
             json.dumps([
                 {"id": "gap-01", "objective_id": "obj-01", "description": "determine filing status",
                  "depends_on": [], "resolution_plan": None, "status": "resolved",
                  "resolved_by": [], "blocked_on": None},
                 {"id": "gap-02", "objective_id": "obj-01", "description": "check deduction limits",
                  "depends_on": [], "resolution_plan": None, "status": "dispatched",
                  "resolved_by": [], "blocked_on": None},
             ]),
             json.dumps({"rounds_without_new_records": 0, "last_seen": {}}),
             json.dumps({"rounds_used": 1, "max_rounds": 8, "dispatches_used": 0})),
        )
        c.commit()

    progress = seeded.get_progress(CASE, "session-1")
    assert progress["gaps"] == [
        {"id": "gap-01", "description": "determine filing status", "status": "resolved"},
        {"id": "gap-02", "description": "check deduction limits", "status": "dispatched"},
    ]

    with pool.connection() as c:
        c.execute(
            "update turns set handled_by = 'turn-001' "
            "where case_id = %s and session_id = 'session-1' and turn_id = 'turn-001'",
            (CASE,),
        )
        c.commit()
    # Claimed -> the thread is done, whatever `orch_state` still says.
    assert seeded.get_progress(CASE, "session-1") is None


def test_progress_shows_activity_before_orch_state_exists(seeded, pool):
    """`ActivityFeed` writes its document from round 1's very first tool call —
    strictly before `S.save` ever runs. Gaps come back empty at that point
    (there is no plan yet), but the activity feed must not be empty too."""
    assert seeded.get_progress(CASE, "session-1") is None  # nothing logged yet

    with pool.connection() as c:
        c.execute(
            """
            insert into orch_activity (case_id, session_id, thread, created_at, updated_at, feed)
            values (%s, 'session-1', 'turn-001', %s, %s, %s)
            """,
            (CASE, NOW, NOW, json.dumps([
                {"round": 1, "category": "retrieve", "tool": "get_recon",
                 "description": "recon 01"},
                {"round": 1, "category": "think", "tool": None,
                 "description": "checking the numbers"},
                {"round": 1, "category": "dispatch", "tool": "assign_task",
                 "description": "a task against gap-01"},
            ])),
        )
        c.commit()

    progress = seeded.get_progress(CASE, "session-1")
    assert progress["gaps"] == [], "no orch_state row yet -> no gaps, not an error"
    assert [a["category"] for a in progress["activity"]] == ["retrieve", "think", "dispatch"]
    # document order, exactly as written — not re-sorted
    assert progress["activity"][0]["description"] == "recon 01"
    assert progress["activity"][1]["tool"] is None, "`think` entries carry no tool name"
    assert progress["activity"][2]["tool"] == "assign_task"


def test_working_covers_the_gap_before_progress_exists(seeded, pool):
    """The client polls on `working`, not on `progress`/`streaming` — those are
    both null in the window between "turn posted" and "first round committed",
    and `working` is precisely the field that stays true across it, so the
    client never stops asking before there is anything to show."""
    chat = seeded.get_chat(CASE, "session-1")
    assert chat["working"] is True
    assert chat["progress"] is None
    # `session-1`'s turn-001 already has an open `orch_submitTo_user`
    # (the `seeded` fixture), so `streaming` is non-null here too — but
    # `working` does not depend on that either; a session with neither would
    # still need `working` true to keep the client polling.

    with pool.connection() as c:
        c.execute(
            "update turns set handled_by = 'turn-001' "
            "where case_id = %s and session_id = 'session-1' and turn_id = 'turn-001'",
            (CASE,),
        )
        c.commit()
    assert seeded.get_chat(CASE, "session-1")["working"] is False


def test_working_is_false_with_no_turns_at_all(seeded, pool):
    with pool.connection() as c:
        c.execute(
            "insert into session_metadata (case_id, session_id, created_at, title, phase)"
            " values (%s, 'session-empty', %s, 'quiet', 'active-last-24-hr')",
            (CASE, NOW),
        )
        c.commit()
    assert seeded.get_chat(CASE, "session-empty")["working"] is False


# --- the collapsed queries, against the implementations they replaced ------
#
# `get_chat` and `get_workspace` each became ONE statement because each round
# trip to a managed database costs ~70ms whatever it returns — chat was eight
# of them for 2.4KB. The risk that buys is a large SQL statement quietly
# drifting from the shape the client expects, so `_get_chat_multi_query` is
# kept beside `get_chat` purely as the oracle these diff against.


def _normalise(o):
    """Postgres renders a timestamp inside `jsonb` as an ISO string and trims
    trailing zeros from the microseconds ('.37391'); psycopg hands back a
    `datetime` for a plain column. Same instant, different Python type — and
    identical once serialised, since the client parses both with `Date()`.
    This is the only difference the collapse introduces, so it is normalised
    here rather than asserted around."""
    import datetime as _d
    import re as _re

    if isinstance(o, _d.datetime):
        return o.astimezone(_d.timezone.utc).isoformat().replace("+00:00", "Z")
    if isinstance(o, str):
        try:
            padded = _re.sub(r"\.(\d+)", lambda m: "." + m.group(1).ljust(6, "0")[:6],
                             o.replace("Z", "+00:00"))
            return _normalise(_d.datetime.fromisoformat(padded))
        except (ValueError, TypeError):
            return o
    if isinstance(o, dict):
        return {k: _normalise(v) for k, v in sorted(o.items())}
    if isinstance(o, list):
        return [_normalise(x) for x in o]
    return o


def test_collapsed_chat_matches_the_multi_query_original(seeded, pool):
    """Every branch that made the original eight statements: turns, the
    replies they name, an open stream, and a live thread's progress."""
    assert _normalise(seeded.get_chat(CASE, "session-1")) == \
        _normalise(seeded._get_chat_multi_query(CASE, "session-1"))

    # …and with an orch_state row present, so `progress` is non-null too.
    with pool.connection() as c:
        c.execute(
            """
            insert into orch_state
              (case_id, session_id, thread, created_at, updated_at, resumed_by,
               goal, orch_plan, tasks, orch_working_notes, convergence, budget, fetched)
            values (%s, 'session-1', 'turn-001', %s, %s, '[]', %s, %s,
                    '[]', '[]', %s, %s, '[]')
            """,
            (CASE, NOW, NOW,
             json.dumps({"user_intent": "hello", "objectives": []}),
             json.dumps([{"id": "gap-01", "objective_id": "obj-01",
                          "description": "determine filing status", "depends_on": [],
                          "resolution_plan": None, "status": "resolved",
                          "resolved_by": [], "blocked_on": None}]),
             json.dumps({"rounds_without_new_records": 0, "last_seen": {}}),
             json.dumps({"rounds_used": 1, "max_rounds": 8, "dispatches_used": 0})),
        )
        # …and an activity document on the same thread, so `progress.activity`
        # is exercised too, not just `progress.gaps`.
        c.execute(
            """
            insert into orch_activity (case_id, session_id, thread, created_at, updated_at, feed)
            values (%s, 'session-1', 'turn-001', %s, %s, %s)
            """,
            (CASE, NOW, NOW, json.dumps([
                {"round": 1, "category": "retrieve", "tool": "get_recon",
                 "description": "recon 01"},
                {"round": 1, "category": "plan", "tool": "update_gap",
                 "description": "gap-01 → resolved"},
            ])),
        )
        c.commit()

    collapsed = seeded.get_chat(CASE, "session-1")
    assert collapsed["progress"] is not None, "the branch under test must be live"
    assert collapsed["streaming"] is not None, "ditto — an open reply exists"
    assert len(collapsed["progress"]["activity"]) == 2, "the branch under test must be live"
    assert _normalise(collapsed) == _normalise(seeded._get_chat_multi_query(CASE, "session-1"))


def test_collapsed_chat_agrees_on_a_session_that_is_not_there(seeded):
    """A missing session is `None`, never an empty chat — the one distinction a
    single `left join`ed row could most easily lose."""
    assert seeded.get_chat(CASE, "session-9") is None
    assert seeded._get_chat_multi_query(CASE, "session-9") is None


def test_collapsed_chat_agrees_on_a_session_with_no_turns(seeded, pool):
    """The other half of the pair above: a real session with nothing in it must
    come back as an EMPTY chat, not as `None`."""
    with pool.connection() as c:
        c.execute(
            "insert into session_metadata (case_id, session_id, created_at, title, phase)"
            " values (%s, 'session-empty', %s, 'quiet', 'active-last-24-hr')",
            (CASE, NOW),
        )
        c.commit()
    collapsed = seeded.get_chat(CASE, "session-empty")
    assert collapsed is not None and collapsed["turns"] == []
    assert _normalise(collapsed) == _normalise(seeded._get_chat_multi_query(CASE, "session-empty"))


def test_collapsed_workspace_orders_and_defaults_like_the_original(seeded, pool):
    """`order by id` and the empty-case default are the two things the
    two-statement version got for free and this one has to say explicitly."""
    with pool.connection() as c:
        # Inserted out of order, so the ordering is actually exercised.
        for rid, about, phase in [("plan-09", "ninth", "tied"),
                                  ("plan-04", "fourth", "proposed")]:
            c.execute(
                "insert into recon_plan (case_id, id, recon_id, about, phase,"
                " created_at, by_entity) values (%s,%s,null,%s,%s,%s,'system')",
                (CASE, rid, about, phase, NOW),
            )
        c.commit()

    ws = seeded.get_workspace(CASE)
    ids = [p["id"] for p in ws["plan"]]
    assert ids == sorted(ids), "plan must stay ordered by id"
    assert "plan-04" in ids and "plan-09" in ids
    assert isinstance(ws["recons"], list)

    # A case with no recons at all: `recon_data_report` GROUPs BY case_id, so it
    # has no row — which must read as [], not as a missing key or None.
    empty = seeded.get_workspace("no-such-case")
    assert empty == {"plan": [], "recons": []}


# --- settings & allocation -------------------------------------------------


def test_organization_profile_and_members(seeded):
    prof = seeded.organization_profile()
    assert prof["entity_type"] == "sdn_bhd" and prof["country"] == "Malaysia"
    assert [m["user_id"] for m in seeded.list_members()] == ["usr-001"]


def test_user_lookup_by_clerk_id(seeded):
    assert seeded.user_by_clerk_id("user_2abc")["user_id"] == "usr-001"
    assert seeded.user_by_clerk_id("user_nope") is None


def test_next_session_number_is_max_not_count(seeded, pool):
    assert seeded.next_session_number(CASE) == 2
    with pool.connection() as c:
        c.execute(
            """
            insert into session_metadata (case_id, session_id, created_at, title, phase)
            values (%s, 'session-7', %s, 'later', 'inactive')
            """,
            (CASE, NOW),
        )
        c.commit()
    # A count would say 3 here and reuse session-3, silently merging conversations.
    assert seeded.next_session_number(CASE) == 8


def test_next_user_number_never_reuses(seeded, pool):
    """`users` rows are never deleted — every `by_user_id` in the database is an
    FK into this table. Reusing a number would re-point one accountant's whole
    history at another."""
    assert seeded.next_user_number() == 2
    with pool.connection() as c:
        c.execute(
            "insert into users (user_id, clerk_user_id, created_at) "
            "values ('usr-042', 'user_2zzz', %s)",
            (NOW,),
        )
        c.commit()
    assert seeded.next_user_number() == 43
