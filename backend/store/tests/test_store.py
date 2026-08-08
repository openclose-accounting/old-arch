"""① Store port + JSON adapter — the tests `notes/agent-task.md` ① specifies.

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

from store.json_store import JsonStore  # noqa: E402
from store.layout import ARTIFACTS  # noqa: E402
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
        "recon", "recon-plan", "transaction", "transaction-group", "working-note",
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


def test_record_id_comes_from_the_id_field(store: JsonStore):
    ref = store.write("questions", {"id": "q-01", "text": "?"},
                      case_id=CASE, by_entity="orchestrator")
    assert ref == Reference("question", "q-01")
    assert store.list_ids("questions", case_id=CASE) == ["q-01"]


def test_list_ids_handles_directory_shaped_records(store: JsonStore):
    for rid in ("recon-004", "recon-001"):
        store.write("recon_data_definition", {"id": rid}, case_id=CASE, by_entity="system")
    assert store.list_ids("recon_data_definition", case_id=CASE) == ["recon-001", "recon-004"]


def test_log_and_record_apis_do_not_cross(store: JsonStore):
    with pytest.raises(ValueError):
        store.write("append_note_accrued", {}, case_id=CASE, by_entity="system")
    with pytest.raises(ValueError):
        store.append("case_metadata", {}, case_id=CASE, by_entity="system")


def test_every_artifact_spec_is_wellformed():
    """The registry is transcription, so a transcription slip is what this
    catches: 24 artifacts, every bucket in 1..6, no duplicate paths."""
    assert len(ARTIFACTS) == 24
    assert all(1 <= s.bucket <= 6 for s in ARTIFACTS.values())
    paths = [s.path for s in ARTIFACTS.values()]
    assert len(paths) == len(set(paths))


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
