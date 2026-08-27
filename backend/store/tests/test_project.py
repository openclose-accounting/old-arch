"""② Projection — the tests `notes/agent-task.md` ② specifies, against the
real chua-a-2026-02 sources. No fixtures: the point of this step is that it
reshapes what is actually on disk.

Run: `python3 -m pytest backend/store/tests/test_project.py -q`
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

from store import project  # noqa: E402
from store.json_store import JsonStore  # noqa: E402
from store.recon_report import build_recon_report  # noqa: E402

CASE = "chua-a-2026-02"
SRC = ROOT / "tests" / "fixtures" / "cases" / CASE


@pytest.fixture(scope="module")
def projected(tmp_path_factory):
    root = tmp_path_factory.mktemp("sandbox")
    store = JsonStore(root)
    rep = project.run(SRC, store, CASE)
    return store, rep


def _all_records(store: JsonStore) -> list[tuple[Path, object]]:
    out = []
    base = store.root / "cases" / CASE
    for p in sorted(base.rglob("*.json")):
        out.append((p, json.loads(p.read_text())))
    for p in sorted(base.rglob("*.jsonl")):
        for line in p.read_text().splitlines():
            if line.strip():
                out.append((p, json.loads(line)))
    return out


def test_counts(projected):
    """Hard-coded from ⓪'s audit. A count that moves means a source changed and
    the projection needs re-reading, which is exactly when you want telling."""
    store, rep = projected
    assert rep.counts["file_profiles"] == 4
    assert rep.counts["case_all_transactions"] == 4993
    assert rep.counts["recon_data_definition"] == 7
    assert rep.counts["append_note_accrued"] >= 6
    assert rep.counts["questions"] == 2
    assert rep.counts["recon_plan"] == 9


def test_completed_session_is_selected():
    """session-10 has seven tie files and an UNAPPROVED plan — selecting on
    work/tie alone picks it and test_counts still passes at 7, because the
    number of files coincides. The recon ids are what give it away: the
    completed run produced xtie-001, the abandoned one produced tie-002."""
    chosen = project._latest_work_session(SRC)
    assert chosen.name == "session-9"
    assert (chosen / "work" / "tie" / "xtie-001.json").exists()


def test_recon_ids_prove_the_right_session(projected):
    store, _ = projected
    ids = store.list_ids("recon_data_definition", case_id=CASE)
    assert "recon-x01" in ids, "the cross-recon is missing — wrong source session"
    assert "recon-002" not in ids, "recon-002 only exists in the abandoned session-10"
    assert len(ids) == 7


def test_projection_is_idempotent(tmp_path):
    """Run twice into two roots, assert byte-identical output for every
    artifact. Non-negotiable: if this fails, ids are being assigned from
    something unstable."""
    a, b = tmp_path / "a", tmp_path / "b"
    project.run(SRC, JsonStore(a), CASE)
    project.run(SRC, JsonStore(b), CASE)

    fa = sorted(p.relative_to(a) for p in (a / "cases").rglob("*") if p.is_file())
    fb = sorted(p.relative_to(b) for p in (b / "cases").rglob("*") if p.is_file())
    assert fa == fb, "different files written across runs"
    for rel in fa:
        assert (a / rel).read_bytes() == (b / rel).read_bytes(), f"{rel} differs across runs"


def test_no_legacy_ids_leak(projected):
    """tie-NNN / xtie-NNN / hyp-<slug> are legacy. `_legacy_id` is the only
    permitted home for them — a code id with no row in database.md's Reference
    table means the code has not migrated."""
    store, _ = projected
    bad = []
    for path, rec in _all_records(store):
        if not isinstance(rec, dict):
            continue
        for key, val in rec.items():
            if key == "_legacy_id":
                continue
            if key in ("id", "ref_id", "recon_id", "append_note_id") and isinstance(val, str):
                if val.startswith(("tie-", "xtie-", "hyp-")):
                    bad.append((path.name, key, val))
    assert not bad, f"legacy ids leaked outside _legacy_id: {bad[:10]}"


def test_no_legacy_ids_in_nested_refs(projected):
    """The same rule one level down — `blocks[].ref_id` is where it would
    realistically slip through."""
    store, _ = projected
    for qid in store.list_ids("questions", case_id=CASE):
        q = store.read("questions", case_id=CASE, id=qid)
        for block in q.get("blocks", []):
            assert not block["ref_id"].startswith(("tie-", "xtie-")), block


def test_every_recon_result_has_a_gate(projected):
    """Even if `checks` is empty. A missing `gate` key and an empty `checks`
    list mean different things, and ⑦ reads them differently."""
    store, _ = projected
    for rid in store.list_ids("recon_data_definition", case_id=CASE):
        for r in store.read("recon_data_results", case_id=CASE, id=rid):
            assert "gate" in r, f"{rid} attempt {r.get('attempt')} has no gate"
            assert "checks" in r["gate"]


def test_migrated_gates_are_not_synthesised(projected):
    """Historical rounds persisted only the exit name. Project them as
    checks: [] with the migration note preserved — never a synthesised passing
    check. The difference from a real gate result must stay visible."""
    store, _ = projected
    for rid in store.list_ids("recon_data_definition", case_id=CASE):
        for r in store.read("recon_data_results", case_id=CASE, id=rid):
            gate = r["gate"]
            if gate["checks"] == []:
                assert gate.get("note"), f"{rid}: empty checks with no migration note"


def test_match_is_renamed_to_matched(projected):
    store, _ = projected
    results = store.read("recon_data_results", case_id=CASE, id="recon-004")
    assert "matched" in results[0]
    assert "match" not in results[0]
    assert results[0]["matched"] == "22/28"


def test_narrative_is_dropped(projected):
    """Prose does not cross a layer boundary (R-22); a result is a
    measurement."""
    store, _ = projected
    for rid in store.list_ids("recon_data_definition", case_id=CASE):
        for r in store.read("recon_data_results", case_id=CASE, id=rid):
            assert "narrative" not in r


def test_e22_reaches_append_notes(projected):
    """The flags half of ⑩'s acceptance target. An empty append_note_accrued
    would silently make that test unpassable, which is why ② must not emit it
    empty."""
    store, _ = projected
    notes = store.read("append_note_accrued", case_id=CASE)
    e22 = [n for n in notes if n["pointed_at"]["ref_id"].endswith("!E22")]
    assert len(e22) == 1
    assert e22[0]["defect_class"] == "suspect_cross_period_formula"
    assert e22[0]["note_type"] == "correction"
    assert e22[0]["by_entity"] == "profiler"


def test_file_profiles_come_from_the_profiler(projected):
    """Not from p1 — ⓪'s audit corrects dashboard.md P-02 on this. sha256 IS
    content_hash, and the per-sheet structure is the profiler's."""
    store, _ = projected
    prof = store.read("file_profiles", case_id=CASE, id="file-001")
    assert prof["by_entity"] == "profiler"
    assert len(prof["content_hash"]) == 64
    assert prof["key"] == "SS"
    assert prof["sheets"]["Sheet1"]["header_row"] == 7
    assert prof["outlet"] == "PAV"


def test_content_hash_matches_the_real_file(projected):
    """Both sides of ⑧'s staleness comparison originate here, so the hash has
    to be the hash of the file as it is now."""
    store, _ = projected
    prof = store.read("file_profiles", case_id=CASE, id="file-001")
    real = project._sha256(ROOT / "tests" / "fixtures" / "input" / prof["file_name"])
    assert prof["content_hash"] == real


def test_file_ids_follow_manifest_order(projected):
    """Manifest order, not directory order — directory order varies by
    filesystem and would make the projection non-reproducible."""
    store, _ = projected
    manifest = json.loads((SRC / "case.json").read_text())
    for i, entry in enumerate(manifest["files"], start=1):
        prof = store.read("file_profiles", case_id=CASE, id=f"file-{i:03d}")
        assert prof["file_name"] == entry["file"]


def test_p03_fields_are_routed_not_dropped(projected):
    """P-03/P-04: all four fields are in the intake manifest. This is the
    routing decision, and it is what closes both flags."""
    store, _ = projected
    meta = store.read("case_metadata", case_id=CASE)
    client = store.read("client_metadata", case_id=CASE)
    assert meta["period"] == {"start": "2026-02-01", "end": "2026-02-28"}
    assert client["entity_type"] == "sdn_bhd"
    assert client["country"] == "Malaysia"
    assert store.read("file_profiles", case_id=CASE, id="file-001")["outlet"] == "PAV"


def test_case_metadata_snapshots_the_config(projected):
    """B2 specifies that a case snapshots the registry at creation — this is
    what lets a run read against the rules in force."""
    store, _ = projected
    meta = store.read("case_metadata", case_id=CASE)
    assert meta["measures"], "registry measures not snapshotted"
    assert meta["registry_version"] == "acct-1.0"
    assert (store.config_root / "registry" / "acct-1.0" / "acct-1.0.json").exists()


def test_recon_definitions_carry_their_executable_spec(projected):
    """The spec rides on the row, so a recon is executable from what the case
    holds rather than from a table compiled into the application."""
    store, _ = projected
    kinds = {}
    for rid in store.list_ids("recon_data_definition", case_id=CASE):
        spec = store.read("recon_data_definition", case_id=CASE, id=rid).get("spec")
        assert spec, f"{rid} has no spec"
        kinds[rid] = spec["kind"]
    assert kinds["recon-004"] == "ai_composite_paired"
    assert kinds["recon-006"] == "lag"
    assert kinds["recon-007"] == "internal_consistency"
    assert kinds["recon-x01"] == "cross_recon"


def test_transaction_group_is_present_but_empty(projected):
    """Blocked on `measure`, which is null on all 4993 rows. Present so
    case_overview() returns a real zero rather than failing."""
    store, _ = projected
    assert (store.root / "cases" / CASE / "b2-derived" / "transaction_group").is_dir()
    assert store.list_ids("transaction_group", case_id=CASE) == []


def test_measure_is_null_everywhere(projected):
    """The recorded reason transaction_group is out of scope for v1. If this
    ever fails, a producer has appeared and the deferral should be revisited."""
    store, rep = projected
    assert rep.nulls["case_all_transactions.measure"] == 4993


def test_report_carries_residual_amounts_not_just_days(projected):
    """The directory has to be able to answer a cross-family question on its
    own. `residual_days` says WHICH days are off; netting one family's residual
    against another's is arithmetic on the signed diffs, so the amounts travel
    with the days. Postgres derives the same two fields in the view
    (`001_init.sql`) — a store that returned only days here would make the
    orch's reasoning depend on which adapter it was running against."""
    store, _ = projected
    rows = {r["id"]: r for r in build_recon_report(store, CASE)}
    assert rows, "no recons projected"

    with_residuals = [r for r in rows.values() if r["residual_days"]]
    assert with_residuals, "no recon has a residual day — nothing to net"
    for row in with_residuals:
        assert [r["day"] for r in row["residuals"]] == row["residual_days"], row["id"]
        assert all(isinstance(r.get("diff"), (int, float)) for r in row["residuals"]), row["id"]

    # A recon with no result yet, and one that matched cleanly, both carry an
    # empty list rather than a missing key — `[]` is "nothing to net", and it
    # must not read as "not fetched".
    assert all(isinstance(r["residuals"], list) for r in rows.values())


def test_run_narrative_does_not_promote(projected):
    """notes.jsonl is run narrative and belongs to a run that is over — R-46's
    filter applied retroactively. Only hypotheses become working notes."""
    store, rep = projected
    notes = [
        n for wid in store.list_ids("case_state_working_notes", case_id=CASE)
        for n in store.read("case_state_working_notes", case_id=CASE, id=wid)
    ]
    assert all(n["note_type"] == "hypothesis" for n in notes)
    assert not any("Battery complete" in json.dumps(n) for n in notes)


def test_tie_outcomes_are_not_duplicated_as_working_notes(projected):
    """findings.jsonl rows of type tie_outcome are ALREADY recon_data.results.
    Project only what is not already a measurement."""
    store, _ = projected
    for wid in store.list_ids("case_state_working_notes", case_id=CASE):
        for n in store.read("case_state_working_notes", case_id=CASE, id=wid):
            assert "verdict" not in n

def test_questions_block_the_recon_not_a_gap(projected):
    """questions is case-scoped and outlives the thread-scoped gap that would
    dangle, so `blocks` points at the recon."""
    store, _ = projected
    q2 = store.read("questions", case_id=CASE, id="q-02")
    assert q2["status"] == "open"
    assert q2["blocks"] == [{"ref_type": "recon", "ref_id": "recon-x01"}]
    q1 = store.read("questions", case_id=CASE, id="q-01")
    assert q1["status"] == "answered"
    assert q1["blocks"] == [{"ref_type": "recon", "ref_id": "recon-007"}]


def test_report_records_every_null_and_inference(projected):
    """Silence is the failure mode: a projection that quietly drops half the
    residuals looks identical to one that worked."""
    _, rep = projected
    assert rep.nulls, "a projection with no recorded nulls is not being honest"
    assert any("kind" in i for i in rep.inferences)
    assert rep.as_dict()["counts"]["file_profiles"] == 4
