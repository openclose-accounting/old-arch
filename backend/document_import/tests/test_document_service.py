from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import pytest

fitz = pytest.importorskip("fitz")

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

from document_import.service import import_pdf, stackifier_root  # noqa: E402
from document_import.stackifier_adapter import (  # noqa: E402
    PDFImportCancelled,
    StackifierImportError,
)

# `import_pdf` runs the real Stackifier processor, so these need that checkout
# present. Resolved through the production helper rather than a path rebuilt
# here, so this guard cannot disagree with where the code actually looks.
# CI has no checkout (the repo is private), so these skip there.
if not (stackifier_root() / "stackifier").is_dir():
    pytest.skip("Stackifier checkout is not available", allow_module_level=True)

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
    assert profile["document_profile"] == "bank_statement"
    assert _has_p1_output(store, "case-1", "file-001")
    assert _files_view(store, "case-1")[0]["profiled"] is True


def test_pdf_service_passes_all_pages_to_stackifier(tmp_path):
    pdf_path = tmp_path / "multi-page-statement.pdf"
    pdf = fitz.open()
    pdf.new_page().insert_text((72, 72), "2026-02-01 CARD SETTLEMENT RM 100.10")
    pdf.new_page().insert_text((72, 72), "2026-02-02 CARD SETTLEMENT RM 200.20")
    pdf.save(pdf_path)
    pdf.close()
    content = pdf_path.read_bytes()
    store = JsonStore(tmp_path / "case-store")
    store.ingest_raw(
        "case_documents",
        {
            "document_id": "doc-multi", "filename": pdf_path.name,
            "source_type": "pdf", "content_hash": hashlib.sha256(content).hexdigest(),
            "byte_size": len(content), "uploaded_at": "2026-09-19T00:00:00+00:00",
            "content": content,
        },
        case_id="case-1", id="doc-multi",
    )

    import_pdf(
        store, case_id="case-1", document_id="doc-multi", file_id="file-multi",
        processing_run_id="job-multi", profile="bank_statement",
    )

    metadata = store.read("evidence_documents", case_id="case-1", id="doc-multi")["metadata"]
    assert metadata["page_count"] == 2


def test_pdf_projection_preserves_transactions_from_other_files(tmp_path):
    pdf_path = tmp_path / "second-statement.pdf"
    pdf = fitz.open()
    pdf.new_page().insert_text((72, 72), "2026-02-01 CARD SETTLEMENT RM 100.10 RM 100.10")
    pdf.save(pdf_path)
    pdf.close()
    content = pdf_path.read_bytes()
    store = JsonStore(tmp_path / "case-store")
    store.write(
        "case_all_transactions",
        {"records": [{
            "transaction_id": "spreadsheet-row-001",
            "file_id": "spreadsheet-001",
            "sheet": "Sales",
            "source_row": 2,
            "columns": {"amount": "200.00"},
            "canonical_columns": {"amount": "200.00"},
            "cell_addrs": {},
            "note": None,
            "edit_log": [],
        }]},
        case_id="case-1", by_entity="system",
    )
    store.ingest_raw(
        "case_documents",
        {
            "document_id": "statement-001", "filename": pdf_path.name,
            "source_type": "pdf", "content_hash": hashlib.sha256(content).hexdigest(),
            "byte_size": len(content), "uploaded_at": "2026-09-19T00:00:00+00:00",
            "content": content,
        },
        case_id="case-1", id="statement-001",
    )

    import_pdf(
        store, case_id="case-1", document_id="statement-001", file_id="second-pdf-file",
        processing_run_id="job-second-statement", profile="bank_statement",
    )

    records = store.read("case_all_transactions", case_id="case-1")["records"]
    assert any(row["file_id"] == "spreadsheet-001" for row in records)
    assert any(row["file_id"] == "second-pdf-file" for row in records)


def test_pdf_provider_failure_projects_durable_failed_state(tmp_path, monkeypatch):
    pdf = fitz.open()
    pdf.new_page().insert_text((72, 72), "provider failure")
    content = pdf.tobytes()
    pdf.close()
    store = JsonStore(tmp_path / "case-store")
    digest = hashlib.sha256(content).hexdigest()
    store.ingest_raw("case_documents", {
        "document_id": "doc-fail", "filename": "failed.pdf", "source_type": "pdf",
        "content_hash": digest, "byte_size": len(content), "content": content,
    }, case_id="case-1", id="doc-fail")
    store.write("file_profiles", {
        "file_id": "file-fail", "filename": "failed.pdf", "content_hash": digest,
        "source_type": "pdf", "processing_status": "uploaded",
        "canonical_document_id": "doc-fail", "document_profile": "bank_statement",
        "sheets": [], "money_columns": [], "columns": [], "uploaded_at": "now",
    }, case_id="case-1", id="file-fail", by_entity="system")

    def fail(*args, **kwargs):
        raise StackifierImportError("provider timeout")

    monkeypatch.setattr("document_import.service.StackifierDocumentImportSkill.process_pdf", fail)
    with pytest.raises(StackifierImportError, match="provider timeout"):
        import_pdf(store, case_id="case-1", document_id="doc-fail", file_id="file-fail",
                   processing_run_id="job-fail")

    assert store.read("evidence_documents", case_id="case-1", id="doc-fail")["status"] == "failed_retryable"
    assert store.read("file_profiles", case_id="case-1", id="file-fail")["processing_status"] == "failed"


def test_pdf_cancel_preserves_source_without_persisting_partial_evidence(tmp_path, monkeypatch):
    pdf = fitz.open()
    pdf.new_page().insert_text((72, 72), "2026-02-01 CARD SETTLEMENT RM 100.10")
    content = pdf.tobytes()
    pdf.close()
    digest = hashlib.sha256(content).hexdigest()
    store = JsonStore(tmp_path / "case-store")
    store.ingest_raw("case_documents", {
        "document_id": "doc-cancel", "filename": "cancel.pdf", "source_type": "pdf",
        "content_hash": digest, "byte_size": len(content), "content": content,
    }, case_id="case-1", id="doc-cancel")
    store.write("file_profiles", {
        "file_id": "file-cancel", "filename": "cancel.pdf", "content_hash": digest,
        "source_type": "pdf", "processing_status": "uploaded",
        "canonical_document_id": "doc-cancel", "document_profile": "bank_statement",
        "sheets": [], "money_columns": [], "columns": [], "uploaded_at": "now",
    }, case_id="case-1", id="file-cancel", by_entity="system")

    checks = 0

    def cancel_after_preflight():
        nonlocal checks
        checks += 1
        return checks >= 5

    def cancel_at_stackifier_boundary(_self, **kwargs):
        assert kwargs["cancel_check"] is cancel_after_preflight
        assert kwargs["cancel_check"]()
        raise PDFImportCancelled("PDF import canceled")

    monkeypatch.setattr(
        "document_import.service.StackifierDocumentImportSkill.process_pdf",
        cancel_at_stackifier_boundary,
    )

    with pytest.raises(PDFImportCancelled):
        import_pdf(
            store, case_id="case-1", document_id="doc-cancel", file_id="file-cancel",
            processing_run_id="job-cancel", cancel_check=cancel_after_preflight,
        )

    assert store.read("case_documents", case_id="case-1", id="doc-cancel")["content"] == content
    assert store.read("file_profiles", case_id="case-1", id="file-cancel")["processing_status"] == "canceled"
    assert store.read("evidence_documents", case_id="case-1", id="doc-cancel")["status"] == "canceled"
    assert store.list_ids("evidence_items", case_id="case-1") == []
    assert store.list_ids("canonical_rows", case_id="case-1") == []
