"""test_db_runner.py — the pipeline with the database on both ends.

Against a real Postgres carrying the real `migrations/organization/` schema,
not a fixture: the whole point of these functions is the Bucket 7 round-trip,
and a hand-written schema would not exercise the constraints that make it
trustworthy (`payload->>'case_id' = case_id`, the composite `file_profiles`
FKs, the circular `case_metadata` reference).

**p1 is not run here.** It makes one LLM call per sheet and there is no
no-API-key path, so the p1 rows are seeded from the real output already on disk
for `chua-a-2026-02` — the same bytes `run_p1_for_file` would have written. Its
fetch/store plumbing is tested directly; only the model call is skipped.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

psycopg = pytest.importorskip("psycopg")
from psycopg_pool import ConnectionPool  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402

from pipeline import db_runner  # noqa: E402
from pipeline.db_runner import (  # noqa: E402
    P1_PHASES,
    P2A2_STAGES,
    PipelineIOError,
    fetch_workbook,
    list_workbooks,
    put_workbook,
    run_p2a2_for_case,
    run_p3_for_case,
)
from store.pg_store import PgStore  # noqa: E402

MIGRATIONS = ROOT / "backend" / "store" / "migrations" / "organization"
CASE_DIR = ROOT / "tests" / "fixtures" / "cases" / "chua-a-2026-02"
INPUT = ROOT / "tests" / "fixtures" / "input"
CONTAINER = "dbrunner_test"
PORT = 55445


def _docker_ok() -> bool:
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=15).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


@pytest.fixture(scope="session")
def dsn():
    if os.environ.get("PGSTORE_TEST_DSN"):
        yield os.environ["PGSTORE_TEST_DSN"]
        return
    if not _docker_ok():
        pytest.skip("docker unavailable and PGSTORE_TEST_DSN unset")
    subprocess.run(["docker", "rm", "-f", CONTAINER], capture_output=True)
    subprocess.run(["docker", "run", "-d", "--name", CONTAINER, "-e", "POSTGRES_PASSWORD=test",
                    "-p", f"{PORT}:5432", "postgres:16"], check=True, capture_output=True)
    url = f"postgresql://postgres:test@127.0.0.1:{PORT}/postgres"
    for _ in range(60):
        try:
            with psycopg.connect(url, connect_timeout=2) as c:
                c.execute("select 1")
            break
        except psycopg.Error:
            time.sleep(1)
    else:  # pragma: no cover
        pytest.fail("postgres never became ready")
    with psycopg.connect(url, autocommit=True) as c:
        c.execute("create or replace function jsonb_matches_schema(schema json, instance jsonb) "
                  "returns boolean language sql immutable as $$ select true $$")
    yield url
    subprocess.run(["docker", "rm", "-f", CONTAINER], capture_output=True)


@pytest.fixture()
def store(dsn) -> PgStore:
    schema = f"t{uuid.uuid4().hex[:12]}"
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute(f"create schema {schema}")
    pool = ConnectionPool(dsn, min_size=1, max_size=3, open=True,
                          kwargs={"options": f"-csearch_path={schema},public",
                                  "row_factory": dict_row})
    with pool.connection() as conn:
        for f in sorted(MIGRATIONS.glob("*.sql")):
            body = f.read_text()
            if "create extension" in body:
                continue
            conn.execute(body)
        conn.commit()
    s = PgStore(pool)
    yield s
    pool.close()
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute(f"drop schema {schema} cascade")


@pytest.fixture()
def case() -> dict:
    return json.loads((CASE_DIR / "case.json").read_text())


@pytest.fixture()
def seeded(store: PgStore, case: dict) -> PgStore:
    """A case with its workbooks uploaded and p1 output already in Bucket 7."""
    cid = case["case_id"]
    store.write("case_metadata", {
        "case_id": cid, "mode": "accounting", "registry_version": "v1", "measures": [],
        "catalogue_version": "v1", "tolerance_policies": {}, "tie_types": [],
        "period_start": "2026-02-01", "period_end": "2026-02-28",
    }, case_id=cid, by_entity="system")
    for i, e in enumerate(case["files"], start=1):
        fid = f"file-{i:03d}"
        wb = INPUT / e["file"]
        if wb.exists():
            put_workbook(store, wb, case_id=cid, file_id=fid)
        else:  # the workbook is not in the repo; the p1 rows still are
            store.ingest_raw("case_workbooks", {
                "file_id": fid, "filename": e["file"], "content_hash": "sha",
                "byte_size": 1, "uploaded_at": db_runner._now(), "content": b"x",
            }, case_id=cid)
        d = CASE_DIR / "p1" / f"r_{Path(e['file']).stem}"
        for phase, (artifact, prefix) in P1_PHASES.items():
            payload = json.loads((d / f"{phase}.json").read_text())
            store.write(artifact, {"id": f"{prefix}-{i:03d}", "file_id": fid,
                                   "backend": payload["backend"], "payload": payload},
                        case_id=cid, by_entity="system")
    return store


# ------------------------------------------------------------------- input --

def test_put_and_fetch_workbook_roundtrip(store: PgStore, case: dict):
    cid = case["case_id"]
    store.write("case_metadata", {
        "case_id": cid, "mode": "accounting", "registry_version": "v1", "measures": [],
        "catalogue_version": "v1", "tolerance_policies": {}, "tie_types": [],
        "period_start": "2026-02-01", "period_end": "2026-02-28",
    }, case_id=cid, by_entity="system")
    wb = next(p for p in (INPUT / e["file"] for e in case["files"]) if p.exists())
    info = put_workbook(store, wb, case_id=cid, file_id="file-001")
    assert info["byte_size"] == wb.stat().st_size

    name, blob = fetch_workbook(store, case_id=cid, file_id="file-001")
    assert name == wb.name
    assert blob == wb.read_bytes(), "the workbook must come back byte-identical"


def test_content_hash_is_computed_not_trusted(store: PgStore, case: dict, seeded):
    import hashlib
    cid = case["case_id"]
    wb = next(p for p in (INPUT / e["file"] for e in case["files"]) if p.exists())
    row = store.read("case_workbooks", case_id=cid, id="file-001")
    assert row["content_hash"] == hashlib.sha256(wb.read_bytes()).hexdigest()


def test_fetch_missing_workbook_says_what_to_do(store: PgStore, case: dict, seeded):
    with pytest.raises(PipelineIOError, match="put_workbook"):
        fetch_workbook(store, case_id=case["case_id"], file_id="file-099")


def test_list_workbooks(seeded: PgStore, case: dict):
    assert list_workbooks(seeded, case_id=case["case_id"]) == [
        "file-001", "file-002", "file-003", "file-004"]


# -------------------------------------------------------------------- p2a2 --

def test_p2a2_reads_p1_from_the_database_and_writes_every_stage(seeded: PgStore, case: dict):
    cid = case["case_id"]
    out = run_p2a2_for_case(seeded, case_id=cid, case=case)

    assert out["transactions"] == 4993, "same result as the directory-backed run"
    assert len(out["files"]) == 4
    for stage in P2A2_STAGES:
        row = seeded.read(f"p2a2_{stage}", case_id=cid)
        assert row["payload"], stage


def test_stage_payloads_match_what_the_directory_run_produced(seeded: PgStore, case: dict):
    """The two backends must agree on CONTENT — not on array order.

    They cannot agree on order, and the reason is worth knowing: **`jsonb` does
    not preserve object key order.** Postgres normalises it (shortest key
    first, then bytewise), so a payload written and read back iterates its keys
    differently than the dict that went in. p2a2 walks those keys while
    assembling, so a database-fed run emits `records[]` in a different order
    than a disk-fed one.

    Verified on chua-a-2026-02: identical 4993 `transaction_id`s, zero records
    differing in content, order different. Identity survives because a
    `transaction_id` is derived from a record's content, not its position — if
    it were positional this reordering would be a correctness bug rather than a
    cosmetic one.
    """
    cid = case["case_id"]
    run_p2a2_for_case(seeded, case_id=cid, case=case)
    for stage in ("1_records", "2_records_dims", "3_records_values"):
        on_disk = json.loads((CASE_DIR / "p2a2" / f"{stage}.json").read_text())["records"]
        in_db = seeded.read(f"p2a2_{stage}", case_id=cid)["payload"]["records"]
        assert len(in_db) == len(on_disk), stage
        by_id = {r["transaction_id"]: r for r in on_disk}
        assert {r["transaction_id"] for r in in_db} == set(by_id), f"{stage}: different records"
        assert all(r == by_id[r["transaction_id"]] for r in in_db), f"{stage}: content differs"

    # No arrays to reorder, so this one IS byte-equal across backends.
    on_disk = json.loads((CASE_DIR / "p2a2" / "5_case_shape.json").read_text())
    assert seeded.read("p2a2_5_case_shape", case_id=cid)["payload"] == on_disk


def test_transactions_land_in_case_all_transactions_not_bucket_7(seeded: PgStore, case: dict):
    """`5_case_all_transactions` is B2, one row per transaction — storing it in
    B7 as well would be a second copy of facts B2 owns."""
    cid = case["case_id"]
    run_p2a2_for_case(seeded, case_id=cid, case=case)
    doc = seeded.read("case_all_transactions", case_id=cid)
    assert len(doc["records"]) == 4993
    assert "p2a2_5_case_all_transactions" not in P2A2_STAGES


def test_case_metadata_pointers_are_set_after_the_rows(seeded: PgStore, case: dict):
    """Step 3 of the circular-FK write order. A pointer set before its row
    exists would fail the FK, so this passing IS the ordering being right."""
    cid = case["case_id"]
    before = seeded.read("case_metadata", case_id=cid)
    assert before["p2a2_1_records_id"] is None

    run_p2a2_for_case(seeded, case_id=cid, case=case)
    after = seeded.read("case_metadata", case_id=cid)
    for stage, prefix in P2A2_STAGES.items():
        assert after[f"p2a2_{stage}_id"] == f"{prefix}-001", stage


def test_p2a2_refuses_when_p1_output_is_missing(store: PgStore, case: dict):
    cid = case["case_id"]
    store.write("case_metadata", {
        "case_id": cid, "mode": "accounting", "registry_version": "v1", "measures": [],
        "catalogue_version": "v1", "tolerance_policies": {}, "tie_types": [],
        "period_start": "2026-02-01", "period_end": "2026-02-28",
    }, case_id=cid, by_entity="system")
    with pytest.raises(PipelineIOError, match="run p1 first|no workbook"):
        run_p2a2_for_case(store, case_id=cid, case=case)


def test_manifest_can_be_recovered_from_p2a2_0_case(seeded: PgStore, case: dict):
    """A second run needs no manifest passed in — the first stored it."""
    cid = case["case_id"]
    run_p2a2_for_case(seeded, case_id=cid, case=case)
    again = run_p2a2_for_case(seeded, case_id=cid)   # no `case=`
    assert again["transactions"] == 4993


def test_rerun_is_idempotent_in_ids(seeded: PgStore, case: dict):
    """Ids are derived from the file/case, never allocated, so a re-run
    overwrites its own rows instead of minting a second set."""
    cid = case["case_id"]
    run_p2a2_for_case(seeded, case_id=cid, case=case)
    run_p2a2_for_case(seeded, case_id=cid, case=case)
    with seeded._pool.connection() as conn:
        n = conn.execute("select count(*) from p2a2_1_records").fetchone()
        assert list(n.values())[0] == 1


# -------------------------------------------------------------------- p3 --

def test_run_p3_seeds_recon_data_once_all_roles_are_present(seeded: PgStore, case: dict):
    cid = case["case_id"]
    out = run_p3_for_case(seeded, case_id=cid)
    assert out["status"] == "seeded"
    # A kind is seeded when it has a live dispatch path in `recon_adapter.
    # live_worker` — every kind in `TIE_CATALOG` now does, plus the cross-tie
    # once its members exist. `recon-x01` is NOT in this set: it needs
    # recon-004/005/006 to already be seeded, which only happens within this
    # same call (see `test_run_p3_seeds_the_cross_tie_once_its_members_exist`
    # for that — asserted separately so this test's own point, "all seven
    # ties get a row", stays legible).
    assert set(out["written"]) == {"recon-001", "recon-002", "recon-003", "recon-004",
                                   "recon-005", "recon-006", "recon-007", "recon-x01"}
    row = seeded.read("recon_data_definition", case_id=cid, id="recon-001")
    assert row["side_a"]["file"] == "file-001"   # chua-a-Sales-Summary-...
    assert row["side_a"]["sheet"] == "Sheet1"
    assert row["side_b"]["file"] == "file-003"   # chua-a-CASH-IN-HAND-...


def test_run_p3_seeds_internal_consistency_from_its_targets(seeded: PgStore, case: dict):
    """tie-007 has no `Tie` — both sides are ranges in ONE sheet, derived from
    its `targets`. It is seeded because it DOES dispatch (a targets packet
    through `suba_tie_ai`), unlike per_tender/lag which still do not."""
    cid = case["case_id"]
    run_p3_for_case(seeded, case_id=cid)
    row = seeded.read("recon_data_definition", case_id=cid, id="recon-007")

    # Both sides are the credit-card workbook's SUMMARY sheet — same file, by
    # construction: an internal-consistency check has no counterpart document.
    assert row["side_a"]["file"] == row["side_b"]["file"] == "file-004"  # ...CREDIT-CARD...
    assert row["side_a"]["sheet"] == row["side_b"]["sheet"] == "SUMMARY "
    # targets ("E22","D5-D21"), ("E13","D5-D12") -> E13:E22 against D5:D21
    assert row["side_a"]["columns"] == ["E"]
    assert row["side_a"]["rows"] == {"start": 13, "end": 22}
    assert row["side_b"]["columns"] == ["D"]
    assert row["side_b"]["rows"] == {"start": 5, "end": 21}


def test_run_p3_seeds_lag_from_its_lag_spec(seeded: PgStore, case: dict):
    """tie-006 has two real files but no `Tie` — its RHS sums three columns at
    DIFFERENT day offsets, which a `Selector` cannot express. The row records
    the extent; the offsets stay in the catalogue, where the dispatcher reads
    them."""
    cid = case["case_id"]
    run_p3_for_case(seeded, case_id=cid)
    row = seeded.read("recon_data_definition", case_id=cid, id="recon-006")

    assert row["side_a"]["file"] == "file-001"          # Sales Summary
    assert row["side_a"]["columns"] == ["AH"]           # TNG
    assert row["side_a"]["date_column"] == "B"
    assert row["side_b"]["file"] == "file-004"          # Credit Card Recon
    assert row["side_b"]["sheet"] == "SINOPAY MERCHANT STATEMENT"
    assert row["side_b"]["columns"] == ["C", "F", "O"]
    # 702 + the largest offset (C is +1 day). Recording the nominal window
    # would understate the extent by exactly the row the rule depends on.
    assert row["side_b"]["rows"] == {"start": 675, "end": 703}


def test_run_p3_seeds_the_cross_tie_once_its_members_exist(seeded: PgStore, case: dict):
    """xtie-001 compares recon-004/005/006's OUTCOMES, not cells — its sides
    can only be built once those recon_ids exist as rows. Both sides carry
    the full member list (an N-way correlation, not database.md's illustrated
    two-sided example) rather than an arbitrary, unsupported split."""
    cid = case["case_id"]
    run_p3_for_case(seeded, case_id=cid)
    row = seeded.read("recon_data_definition", case_id=cid, id="recon-x01")

    assert row["recon_type"] == "cross-recon"
    assert row["side_a"] == row["side_b"] == {
        "recon_ids": ["recon-004", "recon-005", "recon-006"],
        "measure": "residual", "days": [],
    }
    # Independent lists, not the same object aliased into both sides — a
    # regression here would silently corrupt side_b through side_a.
    row["side_a"]["recon_ids"].append("recon-999")
    assert "recon-999" not in row["side_b"]["recon_ids"]


def test_run_p3_seeds_per_tender_from_its_tender_map(seeded: PgStore, case: dict):
    """tie-002 carries no `Tie` — eight independent tender columns, never one
    combined sum. The row records the full column set on each side; the
    per-tender pairing itself stays in the catalogue for the dispatcher."""
    cid = case["case_id"]
    run_p3_for_case(seeded, case_id=cid)
    row = seeded.read("recon_data_definition", case_id=cid, id="recon-002")

    assert row["side_a"]["file"] == "file-001"          # Sales Summary
    assert row["side_a"]["columns"] == ["AA", "AC", "AH", "AL", "R", "T", "V", "Z"]
    assert row["side_a"]["rows"] == {"start": 9, "end": 36}
    assert row["side_b"]["file"] == "file-002"          # Sales Payment Analysis
    assert row["side_b"]["columns"] == ["D", "F", "H", "J", "L", "N", "P", "R"]
    assert row["side_b"]["rows"] == {"start": 10, "end": 37}  # one row offset from side_a — a
                                                                # different header row, not a bug


def test_run_p3_no_longer_skips_any_tie_kind(seeded: PgStore, case: dict):
    """The last of the seven ties (`per_tender`) now has a dispatch path —
    every `tie-*` id gets a row. Only `xtie-001` seeds conditionally, in its
    own second pass."""
    cid = case["case_id"]
    run_p3_for_case(seeded, case_id=cid)
    seeded_ids = set(seeded.list_ids("recon_data_definition", case_id=cid))
    assert {f"recon-{n:03d}" for n in range(1, 8)} <= seeded_ids


def test_run_p3_is_idempotent(seeded: PgStore, case: dict):
    cid = case["case_id"]
    run_p3_for_case(seeded, case_id=cid)
    again = run_p3_for_case(seeded, case_id=cid)
    assert again == {"case_id": cid, "status": "already_seeded", "written": []}


def test_run_p3_waits_when_a_role_is_missing(store: PgStore, case: dict):
    """3 of 4 required files uploaded is a normal, expected mid-upload state,
    not an error — the case just is not ready for a coverage plan yet."""
    cid = case["case_id"]
    store.write("case_metadata", {
        "case_id": cid, "mode": "accounting", "registry_version": "v1", "measures": [],
        "catalogue_version": "v1", "tolerance_policies": {}, "tie_types": [],
        "period_start": "2026-02-01", "period_end": "2026-02-28",
    }, case_id=cid, by_entity="system")
    for i, e in enumerate(case["files"][:3], start=1):
        wb = INPUT / e["file"]
        if wb.exists():
            put_workbook(store, wb, case_id=cid, file_id=f"file-{i:03d}")

    out = run_p3_for_case(store, case_id=cid)
    assert out["status"] == "waiting_on_files"
    assert store.list_ids("recon_data_definition", case_id=cid) == []


def test_run_p3_matches_real_filenames_that_diverge_from_the_demo_fixture(store: PgStore, case: dict):
    """A live case's uploaded filenames diverge from the demo fixture's exact
    `chua-a-...xlsx` strings (prefix, punctuation, casing dropped) — this is
    the shape a case built through the app's own upload route actually has,
    and it must still resolve to the same four roles."""
    cid = case["case_id"]
    store.write("case_metadata", {
        "case_id": cid, "mode": "accounting", "registry_version": "v1", "measures": [],
        "catalogue_version": "v1", "tolerance_policies": {}, "tie_types": [],
        "period_start": "2026-02-01", "period_end": "2026-02-28",
    }, case_id=cid, by_entity="system")
    renamed = {
        "file-001": "Sales Summary - Feb'26",
        "file-002": "Sales Payment Analysis - Feb'26",
        "file-003": "CASH IN HAND REPORT (PAV) - 022026",
        "file-004": "CREDIT CARD RECONCILITION 2026 - CBSB",
    }
    for fid, name in renamed.items():
        store.ingest_raw("case_workbooks", {
            "file_id": fid, "filename": name, "content_hash": "sha",
            "byte_size": 1, "uploaded_at": db_runner._now(), "content": b"x",
        }, case_id=cid)

    out = run_p3_for_case(store, case_id=cid)
    assert out["status"] == "seeded"
    assert set(out["written"]) == {"recon-001", "recon-002", "recon-003", "recon-004",
                                   "recon-005", "recon-006", "recon-007", "recon-x01"}


# -------------------------------------------------------------- the wiring --

def test_ids_are_derived_from_file_id_never_counted():
    assert db_runner._seq_of("file-007") == "007"
    with pytest.raises(PipelineIOError, match="file_ref"):
        db_runner._seq_of("003")


def test_llm_io_is_not_stored():
    """`5_llm_in`/`5_llm_out` have no consumer and no table."""
    assert "5_llm_in" not in P1_PHASES and "5_llm_out" not in P1_PHASES
    assert set(P1_PHASES) == {"1_fidelity", "2_schema", "3_result", "4_clean"}


def test_no_module_level_path_or_dsn_constant():
    src = (ROOT / "backend" / "pipeline" / "db_runner.py").read_text()
    for line in src.splitlines():
        if line.startswith(("ROOT", "CASES_ROOT", "DSN", "DATABASE_URL", "INPUT")):
            pytest.fail(f"module-level path/DSN constant: {line}")
