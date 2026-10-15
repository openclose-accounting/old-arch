"""test_sheet_backfill.py — `file_profiles.sheets` gets refreshed off p1's own
schema phase the moment extraction writes it, instead of sitting at the `[]`
the upload endpoint stamps in before anything has looked inside the file.

Runs against `JsonStore`, not Postgres: `_sheet_names` and `_link_file` are
pure derivation + a `Store.write`, neither Bucket-7-FK-shaped, so the
docker-backed round-trip in `test_db_runner.py` is not needed to exercise
this path.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

from pipeline.db_runner import _link_file, _sheet_names  # noqa: E402
from store.json_store import JsonStore  # noqa: E402

CASE = "case-test"
FILE_ID = "file-006"

SCHEMA_PAYLOAD = {
    "phase": "2_schema",
    "sheets": [
        {"sheet": "CASH COLLECTION", "status": "ok"},
        {"sheet": "CR.CARD COLLECTION", "status": "ok"},
        {"sheet": "POS SALES REPORT", "status": "ok"},
        {"sheet": "CIH", "status": "ok"},
        # A sheet p1 could not map to a table is still a sheet in the workbook.
        {"sheet": "Notes", "status": "error", "error": "no table found"},
    ],
}

IDS = {
    "p1_1_fidelity": "fid-006", "p1_2_schema": "sch-006",
    "p1_3_result": "res-006", "p1_4_clean": "cln-006",
}


@pytest.fixture()
def store(tmp_path):
    return JsonStore(tmp_path)


def _seed_profile(store) -> None:
    store.write("file_profiles", {
        "file_id": FILE_ID, "key": "CASH IN HAND REPORT", "filename": "CASH IN HAND REPORT.xlsx",
        "content_hash": "0" * 64, "outlet": None, "uploaded_at": "2026-08-23:00:00Z",
        "supersedes": None, "superseded_by": None,
        "sheets": [], "money_columns": [], "columns": [],
    }, case_id=CASE, id=FILE_ID, by_entity="system")


def _seed_workbook(store) -> None:
    store.ingest_raw("case_workbooks", {
        "file_id": FILE_ID,
        "filename": "CASH IN HAND REPORT.xlsx",
        "content_hash": "a" * 64,
        "byte_size": 1,
        "uploaded_at": "2026-08-23T00:00:00Z",
        "content": b"x",
    }, case_id=CASE)


def test_sheet_names_dedupes_and_keeps_order_regardless_of_status():
    assert _sheet_names(SCHEMA_PAYLOAD) == [
        "CASH COLLECTION", "CR.CARD COLLECTION", "POS SALES REPORT", "CIH", "Notes",
    ]


def test_sheet_names_empty_schema_is_empty_list():
    assert _sheet_names({"sheets": []}) == []
    assert _sheet_names({}) == []


def test_link_file_backfills_sheets_alongside_the_pointers(store):
    _seed_profile(store)

    ok = _link_file(store, case_id=CASE, file_id=FILE_ID, ids=IDS,
                    schema_payload=SCHEMA_PAYLOAD)
    assert ok is True

    profile = store.read("file_profiles", case_id=CASE, id=FILE_ID)
    assert profile["sheets"] == [
        "CASH COLLECTION", "CR.CARD COLLECTION", "POS SALES REPORT", "CIH", "Notes",
    ]
    assert profile["p1_2_schema_id"] == "sch-006"
    # Catalogue-derived fields are untouched — no tie catalogue exists in this
    # test, and `_link_file` must not invent values for them.
    assert profile["money_columns"] == []
    assert profile["columns"] == []


def test_link_file_without_schema_payload_only_updates_pointers(store):
    """Callers that don't pass `schema_payload` (none exist today, but the
    parameter is optional) must not accidentally wipe a previously-derived
    `sheets` list back to empty."""
    _seed_profile(store)
    store.write("file_profiles", {
        **store.read("file_profiles", case_id=CASE, id=FILE_ID),
        "sheets": ["Sheet1"],
    }, case_id=CASE, id=FILE_ID, by_entity="system")

    _link_file(store, case_id=CASE, file_id=FILE_ID, ids=IDS)

    profile = store.read("file_profiles", case_id=CASE, id=FILE_ID)
    assert profile["sheets"] == ["Sheet1"]
    assert profile["p1_2_schema_id"] == "sch-006"


def test_link_file_builds_profile_from_uploaded_workbook_when_missing(store):
    _seed_workbook(store)

    ok = _link_file(store, case_id=CASE, file_id=FILE_ID, ids=IDS,
                    schema_payload=SCHEMA_PAYLOAD)
    assert ok is True

    profile = store.read("file_profiles", case_id=CASE, id=FILE_ID)
    assert profile["filename"] == "CASH IN HAND REPORT.xlsx"
    assert profile["content_hash"] == "a" * 64
    assert profile["sheets"] == _sheet_names(SCHEMA_PAYLOAD)
    assert profile["p1_2_schema_id"] == "sch-006"


def test_link_file_without_profile_or_uploaded_workbook_is_a_noop(store):
    ok = _link_file(store, case_id=CASE, file_id=FILE_ID, ids=IDS,
                    schema_payload=SCHEMA_PAYLOAD)

    assert ok is False
