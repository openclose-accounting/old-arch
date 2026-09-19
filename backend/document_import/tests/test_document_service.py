from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import pytest

fitz = pytest.importorskip("fitz")

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

from document_import.service import import_pdf  # noqa: E402
from store.json_store import JsonStore  # noqa: E402
from harness.agents.recon_adapter import _files_view, _has_p1_output  # noqa: E402


def test_pdf_service_persists_source_evidence_and_rows(tmp_path):
    pdf_path = tmp_path / "statement.pdf"
    pdf = fitz.open()
    page = pdf.new_page()
    page.insert_text((72, 72), "2026-02-01 CARD SETTLEMENT RM 100.10 RM 100.10")
    pdf.save(pdf_path)
    pdf.close()
    content = pdf_path.read_bytes()
    digest = hashlib.sha256(content).hexdigest()
    store = JsonStore(tmp_path / "case-store")
    store.ingest_raw("case_documents", {
        "document_id": "doc-001", "filename": pdf_path.name,
        "source_type": "pdf", "content_hash": digest, "byte_size": len(content),
        "uploaded_at": "2026-09-19T00:00:00+00:00", "content": content,
    }, case_id="case-1", id="doc-001")

    result = import_pdf(
        store, case_id="case-1", document_id="doc-001", file_id="file-001",
        processing_run_id="job-001", profile="bank_statement",
    )
    assert result["row_count"] == 1
    assert store.read("evidence_documents", case_id="case-1", id="doc-001")["status"] == "accepted"
    assert store.list_ids("evidence_items", case_id="case-1")
    assert store.list_ids("canonical_rows", case_id="case-1")
    profile = store.read("file_profiles", case_id="case-1", id="file-001")
    assert profile["source_type"] == "pdf"
    assert profile["processing_status"] == "imported"
    assert _has_p1_output(store, "case-1", "file-001")
    assert _files_view(store, "case-1")[0]["profiled"] is True
