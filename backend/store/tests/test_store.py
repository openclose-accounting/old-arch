"""Tests for the storage interface and JSON file adapter.

Run: `python3 -m pytest backend/store/tests -q`
"""

from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "harness"))

from store.json_store import JsonStore  # noqa: E402
from store.layout import ARTIFACTS, DEPRECATED_ALIASES  # noqa: E402
from store.port import BucketViolation, NotFound, UnknownArtifact  # noqa: E402
from store.refs import REF_TYPES, RESOLVERS, TAG_TYPES, Reference  # noqa: E402

CASE = "case-test"


@pytest.fixture()
def store(tmp_path: Path) -> JsonStore:
    return JsonStore(tmp_path)


def test_ref_types_closed():
    """Two copies that must be edited together is the point: editing one and
    not the other fails here."""
    assert REF_TYPES == (
        "recon", "recon-plan", "transaction", "file-relationship", "working-note",
        "append-note", "defect", "file", "column", "cell", "objective", "gap",
        "task", "question", "turn", "reply", "software-improvement", "case",
    )
    assert len(REF_TYPES) == 18
    assert TAG_TYPES == ("date", "tender", "measure")


def test_every_ref_type_has_a_resolver():
    """R-53's closure test. A Reference the orch is handed with no tool to
    follow it is a dead pointer, and this is the only thing that catches one.

    The registry is populated as a side effect of importing ④'s read tools —
    the read-tool set and the resolver registry are the same object, which is
    what stops them being two lists that can disagree. The import is therefore
    the subject of this test, not incidental to it.
    """
    import orch.tools_read  # noqa: F401 — populates RESOLVERS

    missing = [rt for rt in REF_TYPES if rt not in RESOLVERS]
    assert not missing, f"no resolver for: {missing}"


def test_bucket_enforcement(store: JsonStore):
    with pytest.raises(BucketViolation):
        store.write("case_all_transactions", {"rows": []},
                    case_id=CASE, by_entity="orchestrator")
    store.write("case_all_transactions", {"rows": []}, case_id=CASE, by_entity="system")
    assert store.read("case_all_transactions", case_id=CASE)["rows"] == []


def test_bucket_1_is_writable_by_nobody(store: JsonStore):
    for entity in ("system", "orchestrator", "human", "profiler"):
        with pytest.raises(BucketViolation):
            store.write("case_manifest", {"a": 1}, case_id=CASE, by_entity=entity)
    store.ingest_raw("case_manifest", {"a": 1}, case_id=CASE)
    assert store.read("case_manifest", case_id=CASE)["a"] == 1


def test_seq_monotonic_under_threads(store: JsonStore):
    """8 threads x 50 appends to one log => seqs are exactly 1..400."""
    def worker():
        for _ in range(50):
            store.append("append_note_accrued", {"note": "x"},
                         case_id=CASE, by_entity="system")

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    entries = store.read("append_note_accrued", case_id=CASE)
    seqs = sorted(e["seq"] for e in entries)
    assert seqs == list(range(1, 401)), f"got {len(seqs)} entries, {len(set(seqs))} unique"


def test_singleton_write_is_atomic(store: JsonStore):
    store.write("case_metadata", {"v": 1}, case_id=CASE, by_entity="system")
    store.write("case_metadata", {"v": 2}, case_id=CASE, by_entity="system")
    assert store.read("case_metadata", case_id=CASE)["v"] == 2
    leftovers = list((store.root / "cases" / CASE).rglob("*.tmp"))
    assert leftovers == []


def test_notify_fires_before_write_returns(store: JsonStore):
    order: list[str] = []
    store.subscribe(lambda a, r: order.append("subscriber"))
    store.write("case_metadata", {"v": 1}, case_id=CASE, by_entity="system")
    order.append("after_write")
    assert order == ["subscriber", "after_write"]


def test_subscriber_error_does_not_lose_the_write(store: JsonStore):
    def boom(artifact, ref):
        raise RuntimeError("subscriber exploded")

    store.subscribe(boom)
    with pytest.raises(RuntimeError):
        store.write("case_metadata", {"v": 7}, case_id=CASE, by_entity="system")
    # The write landed anyway — it had already happened when the subscriber ran.
    assert store.read("case_metadata", case_id=CASE)["v"] == 7


def test_unknown_artifact_raises(store: JsonStore):
    with pytest.raises(UnknownArtifact):
        store.read("case_metadta", case_id=CASE)
    with pytest.raises(UnknownArtifact):
        store.write("nope", {}, case_id=CASE, by_entity="system")
    assert not (store.root / "cases" / CASE).exists()


def test_read_missing_raises_notfound(store: JsonStore):
    with pytest.raises(NotFound):
        store.read("case_metadata", case_id=CASE)
    # A log that does not exist yet is empty, not missing — nothing has been
    # appended, which is a different thing from a record that should be there.
    assert store.read("append_note_accrued", case_id=CASE) == []


def test_log_since_is_a_seq(store: JsonStore):
    for i in range(5):
        store.append("append_note_accrued", {"i": i}, case_id=CASE, by_entity="system")
    assert [e["i"] for e in store.read("append_note_accrued", case_id=CASE, since=3)] == [3, 4]


def test_trace_uses_its_declared_identity_cursor(store: JsonStore):
    for i in range(3):
        assert store.append("orch_trace", {"event": f"step-{i}"},
                            case_id=CASE, session="session-1", by_entity="system") == i + 1

    rows = store.read("orch_trace", case_id=CASE, session="session-1", since=1)
    assert [row["id"] for row in rows] == [2, 3]
    assert [row["event"] for row in rows] == ["step-1", "step-2"]


def test_trace_cursor_preserves_existing_seq_logs(store: JsonStore):
    spec = store._spec("orch_trace")
    path = store._path(spec, case_id=CASE, id=None, session="session-1", thread=None)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"event": "old", "seq": 4}\n', encoding="utf-8")
    original = path.read_bytes()

    assert store.append("orch_trace", {"event": "new"}, case_id=CASE,
                        session="session-1", by_entity="system") == 5
    rows = store.read("orch_trace", case_id=CASE, session="session-1", since=3)
    assert [row["event"] for row in rows] == ["old", "new"]
    assert rows[1]["id"] == 5
    assert path.read_bytes().startswith(original)


def test_round_log_preserves_supplied_rounds_and_filters_by_round(store: JsonStore):
    for round_no in (2, 5):
        assert store.append("orch_state_accrued", {"round": round_no},
                            case_id=CASE, session="session-1", thread="turn-001",
                            by_entity="system") == round_no

    rows = store.read("orch_state_accrued", case_id=CASE, session="session-1",
                      thread="turn-001", since=2)
    assert [row["round"] for row in rows] == [5]


def test_record_id_comes_from_the_id_field(store: JsonStore):
    ref = store.write("questions", {"id": "q-01", "text": "?"},
                      case_id=CASE, by_entity="orchestrator")
    assert ref == Reference("question", "q-01")
    assert store.list_ids("questions", case_id=CASE) == ["q-01"]


def test_list_ids_handles_directory_shaped_records(store: JsonStore):
    """A record whose path is `{id}/<file>.json` has its id as a DIRECTORY, not
    a filename — `list_ids` must read directory names for it. `recon_data`
    (`recon_data/{id}/definition.json`) and the four `p1_*` stages are the live
    artifacts shaped this way. This used to exercise `recon_data_definition`,
    an alias the value-recon rewrite removed; the code path it covers did not
    go anywhere."""
    for rid in ("recon-004", "recon-001"):
        store.write("recon_data", {"id": rid}, case_id=CASE, by_entity="system")
    assert store.list_ids("recon_data", case_id=CASE) == ["recon-001", "recon-004"]


def test_read_many_preserves_requested_order_and_omits_missing_records(store: JsonStore):
    for record_id in ("q-001", "q-002"):
        store.write("questions", {"id": record_id}, case_id=CASE,
                    by_entity="orchestrator", id=record_id)

    rows = store.read_many(
        "questions", ["q-002", "q-missing", "q-001"], case_id=CASE,
    )
    assert [row["id"] for row in rows] == ["q-002", "q-001"]


def test_log_and_record_apis_do_not_cross(store: JsonStore):
    with pytest.raises(ValueError):
        store.write("append_note_accrued", {}, case_id=CASE, by_entity="system")
    with pytest.raises(ValueError):
        store.append("case_metadata", {}, case_id=CASE, by_entity="system")


def test_every_artifact_spec_is_wellformed():
    """The registry is transcription, so a transcription slip is what this
    catches: 44 artifacts, every bucket in 1..7, no duplicate paths.

    24 before `organization.sql` landed, then 30 (`users`,
    `orch_submitTo_user_streamingchunks`, four read-only views; the renames
    `client_metadata` / `recon_data_definition` / `defects` kept the count flat
    and live on in `DEPRECATED_ALIASES`). Then 44: Bucket 7 added four p1 stage
    tables, nine p2a2 stage tables, and `case_workbooks`. Then 43: the
    value-recon rewrite (`3bb610e`) removed `recon_data_report`,
    `recon_data_results` and `transaction_group` — `recon_repo` owns what they
    covered — and added `file_relationship` and its `file_relationship_report`
    view. The `recon_data_definition` alias went with them. Now 44 again:
    `orch_trace` (B5) — the harness's own observe/read/action/gate/critic/
    dispatch/emit trace, entity-tagged, beside `llm_calls`. OpenClose adds six
    source, evidence, row, workflow-job, and sign-off artifacts, followed by
    durable session stop requests, bringing the count to 51.
    """
    # OpenClose document review history is a first-class Bucket 5 artifact.
    assert len(ARTIFACTS) == 52
    # 1..7 — `organization.sql` added Bucket 7 for pipeline stage output, which is
    # what the program EMITTED rather than what the system CONCLUDED (B2).
    assert all(1 <= s.bucket <= 7 for s in ARTIFACTS.values())
    # Views carry no path — they are queries, not files.
    paths = [s.path for s in ARTIFACTS.values() if s.path]
    assert len(paths) == len(set(paths))


def test_bucket_7_is_system_written_and_verbatim():
    """B7 holds what a stage emitted. Only `system` may write it — a stage is
    run by the harness, never authored by an agent — and `case_workbooks` is
    B1, so no entity may write it at all."""
    b7 = {n: s for n, s in ARTIFACTS.items() if s.bucket == 7}
    assert len(b7) == 13, "4 p1 + 9 p2a2"
    for name, spec in b7.items():
        assert spec.writable_by == frozenset({"system"}), name
        assert spec.table is not None, name
        assert not spec.read_only, name
    assert ARTIFACTS["case_workbooks"].bucket == 1
    assert ARTIFACTS["case_workbooks"].writable_by == frozenset()


def test_every_artifact_maps_to_a_real_relation():
    """`layout.py` is now the source of truth for the DB too, so a table name
    that does not exist in the migration is caught here rather than at the
    first query against a live organization."""
    import re
    sql = "\n".join(p.read_text() for p in sorted(
        (ROOT / "backend" / "store" / "migrations" / "organization").glob("*.sql")))
    # Lowercased on both sides: the DDL writes `orch_submitTo_user` unquoted,
    # and Postgres folds unquoted identifiers, so the real relation name is
    # `orch_submitto_user`. `spec.table` holds what the catalog holds, because
    # `sql.Identifier` quotes it and a quoted camelCase name matches nothing.
    relations = {r.lower() for r in re.findall(
        r"^create (?:table|view) (?:if not exists )?(\w+)", sql, re.M)}
    for spec in ARTIFACTS.values():
        if spec.table is None:
            continue  # disk-only, e.g. case_manifest
        assert spec.table == spec.table.lower(), f"{spec.name}: table must be lowercase"
        assert spec.table in relations, f"{spec.name} -> unknown relation {spec.table}"


def test_aliases_point_at_real_artifacts():
    """A deprecated name that resolves to nothing is worse than no alias."""
    for old, new in DEPRECATED_ALIASES.items():
        assert old not in ARTIFACTS, f"{old} is deprecated but still canonical"
        assert new in ARTIFACTS, f"alias {old} -> missing artifact {new}"


def test_created_at_and_by_entity_are_stamped(store: JsonStore):
    store.write("questions", {"id": "q-01"}, case_id=CASE, by_entity="orchestrator")
    rec = store.read("questions", case_id=CASE, id="q-01")
    assert rec["by_entity"] == "orchestrator"
    assert rec["created_at"].endswith("+00:00")
    assert "ts" not in rec, "timestamps are created_at, never ts"


def test_no_module_level_path_constant():
    """The root is a constructor argument. A module constant here is what made
    orchestrator.py runnable exactly once."""
    src = (ROOT / "backend" / "store" / "json_store.py").read_text()
    for line in src.splitlines():
        if line.startswith(("ROOT", "CASE_ROOT", "SANDBOX", "RECON_ROOT")):
            pytest.fail(f"module-level path constant: {line}")


def test_reference_is_hashable_and_rejects_unknown_types():
    assert len({Reference("recon", "recon-004"), Reference("recon", "recon-004")}) == 1
    with pytest.raises(ValueError):
        Reference("tie", "tie-004")


# --------------------------------------------------- C0: the new port ops --
#
# Deliberately mirrors test_pg_store.py's C0 block assertion for assertion.
# The two adapters agreeing here is what makes the harness's store swappable;
# where they cannot agree (Bucket 1 under a `derived` reset) the difference is
# asserted rather than papered over.

SESSION = "session-1"


def _turn(store: JsonStore, turn_id: str) -> None:
    store.append("turns", {"turn_id": turn_id, "type": "user", "text": "hi"},
                 case_id=CASE, by_entity="orchestrator", session=SESSION)


def _thread(store: JsonStore, thread: str) -> None:
    _turn(store, thread)
    store.write("orch_state", {
        "resumed_by": [], "goal": {}, "orch_plan": [], "tasks": [],
        "orch_working_notes": [], "convergence": {}, "budget": {}, "fetched": {},
    }, case_id=CASE, by_entity="orchestrator", session=SESSION, thread=thread)


def test_list_threads_is_the_scope_not_an_id(store: JsonStore):
    assert store.list_threads(case_id=CASE, session=SESSION) == []
    _thread(store, "turn-002")
    _thread(store, "turn-001")
    assert store.list_threads(case_id=CASE, session=SESSION) == ["turn-001", "turn-002"]


def test_claim_turn_is_compare_and_set(store: JsonStore):
    """The race this replaces: the old `_mark_handled` read the whole log,
    edited one row and wrote it all back, so the second writer's stale copy
    silently dropped the first writer's mark."""
    _turn(store, "turn-001")

    assert store.claim_turn(case_id=CASE, session=SESSION,
                            turn_id="turn-001", by_thread="turn-001") is True
    assert store.claim_turn(case_id=CASE, session=SESSION,
                            turn_id="turn-001", by_thread="turn-009") is False

    row = store.read("turns", case_id=CASE, session=SESSION)[0]
    assert row["handled_by"] == "turn-001", "the loser must not overwrite the winner"
    assert row["handled_at"] is not None


def test_claim_turn_on_a_missing_turn_raises(store: JsonStore):
    _turn(store, "turn-001")
    with pytest.raises(NotFound):
        store.claim_turn(case_id=CASE, session=SESSION,
                         turn_id="turn-404", by_thread="turn-001")


def test_claim_turn_preserves_the_rest_of_the_log(store: JsonStore):
    """A rewrite is the file engine's only way to express an update, so the
    thing to prove is that it is not lossy."""
    for i in (1, 2, 3):
        _turn(store, f"turn-{i:03d}")
    store.claim_turn(case_id=CASE, session=SESSION,
                     turn_id="turn-002", by_thread="turn-002")

    rows = store.read("turns", case_id=CASE, session=SESSION)
    assert [r["turn_id"] for r in rows] == ["turn-001", "turn-002", "turn-003"]
    assert [r["seq"] for r in rows] == [1, 2, 3], "seq must survive the rewrite"
    assert [r.get("handled_by") for r in rows] == [None, "turn-002", None]


def test_claim_turn_and_append_do_not_interleave(store: JsonStore):
    """Both take the same per-path lock, so a concurrent append cannot land
    inside a claim's read-modify-write and be lost."""
    _turn(store, "turn-001")
    errors: list[BaseException] = []

    def claim():
        try:
            store.claim_turn(case_id=CASE, session=SESSION,
                             turn_id="turn-001", by_thread="turn-001")
        except BaseException as e:  # noqa: BLE001
            errors.append(e)

    def append(i):
        try:
            _turn(store, f"turn-{i:03d}")
        except BaseException as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=claim)] + [
        threading.Thread(target=append, args=(i,)) for i in range(2, 12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors
    rows = store.read("turns", case_id=CASE, session=SESSION)
    assert len(rows) == 11, "no append may be lost to the claim's rewrite"
    assert sorted(r["seq"] for r in rows) == list(range(1, 12))


def test_reset_session_keeps_case_truth(store: JsonStore):
    _thread(store, "turn-001")
    store.write("questions", {"id": "q-01", "text": "why?", "status": "open"},
                case_id=CASE, by_entity="orchestrator", id="q-01")
    store.write("case_metadata", {"case_id": CASE, "mode": "accounting"},
                case_id=CASE, by_entity="system")

    store.reset(case_id=CASE, level="session")

    assert store.read("turns", case_id=CASE, session=SESSION) == []
    assert store.list_threads(case_id=CASE, session=SESSION) == []
    assert store.list_ids("questions", case_id=CASE) == ["q-01"], \
        "level=session must leave Bucket 3 alone"
    assert store.read("case_metadata", case_id=CASE)["case_id"] == CASE


def test_reset_state_clears_bucket_3_too(store: JsonStore):
    store.write("questions", {"id": "q-01", "text": "why?", "status": "open"},
                case_id=CASE, by_entity="orchestrator", id="q-01")
    store.write("recon_data", {"id": "recon-001", "about": "cash"},
                case_id=CASE, by_entity="system", id="recon-001")

    store.reset(case_id=CASE, level="state")

    assert store.list_ids("questions", case_id=CASE) == []
    assert store.list_ids("recon_data", case_id=CASE) == ["recon-001"], \
        "level=state must leave Bucket 2 alone"


def test_no_reset_level_reaches_bucket_1(store: JsonStore):
    store.ingest_raw("case_manifest", {"case_id": CASE}, case_id=CASE)

    store.reset(case_id=CASE, level="derived")

    assert store.read("case_manifest", case_id=CASE)["case_id"] == CASE


def test_reset_rejects_an_unknown_level(store: JsonStore):
    with pytest.raises(ValueError, match="unknown reset level"):
        store.reset(case_id=CASE, level="everything")


def test_both_adapters_implement_the_whole_port():
    """The check that `exists` failed for years: it was on both adapters and
    absent from `port.Store`, so call sites could not rely on it and reached
    for the filesystem instead. A method the protocol names and an adapter
    lacks is caught here rather than at the first swap.
    """
    from store.port import Store

    pytest.importorskip("psycopg")
    from store.pg_store import PgStore

    declared = {n for n in vars(Store) if not n.startswith("_")}
    assert declared, "the protocol must declare something"
    for impl in (JsonStore, PgStore):
        missing = sorted(n for n in declared if not callable(getattr(impl, n, None)))
        assert not missing, f"{impl.__name__} does not implement: {missing}"
