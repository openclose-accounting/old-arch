"""Case-owned PDF import service.

Stackifier does extraction/review persistence in its own SQLite model. This
module uses that engine as an adapter only, then commits the immutable source,
canonical evidence document/items, and canonical rows to the OpenClose Store.
"""

from __future__ import annotations

import os
import sys
import tempfile
import hashlib
import uuid
from pathlib import Path
from datetime import datetime, timezone
from typing import Any, Callable

from contracts.evidence import EvidenceDocument
from document_import.stackifier_adapter import PDFImportCancelled, StackifierDocumentImportSkill
from document_import.spreadsheet_adapter import SpreadsheetImportSkill


def extract_spreadsheet(
    store,
    read,
    *,
    case_id: str,
    file_id: str,
    cancel_check: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """Run the durable spreadsheet-import operation for one uploaded file.

    HTTP routes and background workers call this same operation. The route may
    provide a low-latency cancellation callback; the workflow job remains the
    correctness source because its durable ``canceled`` state is checked here
    between sheets by the P1 runner.
    """
    from harness.orch.jobs import claim_job, ensure_job, fail_job, succeed_job
    from pipeline.db_runner import run_p1_for_file

    profile = store.read("file_profiles", case_id=case_id, id=file_id)
    content_hash = str(profile["content_hash"])
    job = ensure_job(
        store,
        case_id=case_id,
        kind="spreadsheet_extraction",
        phase="queued",
        idempotency_key=f"spreadsheet:{file_id}:{content_hash}",
        parameters={"file_id": file_id, "content_hash": content_hash},
    )
    owner = f"extractor:{uuid.uuid4().hex}"
    if not claim_job(store, case_id=case_id, job_id=job["job_id"], owner=owner):
        return {
            "case_id": case_id,
            "file_id": file_id,
            "skipped": "job_owned_or_complete",
            "job_id": job["job_id"],
        }

    def cancellation_requested() -> bool:
        if cancel_check is not None and cancel_check():
            return True
        try:
            current = store.read("workflow_jobs", case_id=case_id, id=job["job_id"])
        except Exception:
            return False
        return current.get("status") == "canceled"

    try:
        result = run_p1_for_file(
            store,
            case_id=case_id,
            file_id=file_id,
            cancel_check=cancellation_requested,
        )
        persist_spreadsheet_rows(
            store,
            case_id=case_id,
            file_id=file_id,
            filename=str(profile["filename"]),
            content_hash=content_hash,
        )
        # ``run_p1_for_file`` updates the profile with its artifact pointers
        # and discovered sheet names. Re-read before changing lifecycle state;
        # writing the upload-time snapshot here would erase those pointers and
        # make a successful extraction appear unprepared in the read model.
        current_profile = store.read("file_profiles", case_id=case_id, id=file_id)
        store.write(
            "file_profiles",
            {**current_profile, "source_type": "spreadsheet", "processing_status": "imported"},
            case_id=case_id,
            id=file_id,
            by_entity="system",
        )
        succeed_job(
            store,
            case_id=case_id,
            job_id=job["job_id"],
            owner=owner,
            phase="spreadsheet_extracted",
            result_reference=f"file:{file_id}",
        )
    except Exception as exc:
        fail_job(
            store,
            case_id=case_id,
            job_id=job["job_id"],
            owner=owner,
            phase="spreadsheet_extraction",
            error_code=type(exc).__name__,
            retryable=not isinstance(exc, ValueError),
        )
        raise

    refresh_case_transactions(store, read, case_id=case_id)
    return result


def refresh_case_transactions(store, read, *, case_id: str) -> None:
    """Refresh the reconciliation projection after a spreadsheet import.

    P2A2 is deterministic and has no model call, so it remains part of the
    import operation rather than a separate user-visible job. A refresh
    failure is logged but cannot erase the already-durable P1 result.
    """
    from pipeline.db_runner import run_p2a2_for_case

    case_row = read.get_case(case_id)
    latest_by_filename: dict[str, dict] = {}
    for file_profile in read.list_files(case_id):
        if not file_profile["prepped"]:
            continue
        current = latest_by_filename.get(file_profile["filename"])
        if current is None or file_profile["uploaded_at"] > current["uploaded_at"]:
            latest_by_filename[file_profile["filename"]] = file_profile

    manifest = {
        "case_id": case_id,
        "client_id": case_id,
        "mode": case_row["mode"] if case_row else None,
        "period": {
            "start": str(case_row["period_start"])
            if case_row and case_row["period_start"]
            else None,
            "end": str(case_row["period_end"])
            if case_row and case_row["period_end"]
            else None,
        },
        "files": [
            {"file": file_profile["filename"], "outlet": file_profile["outlet"]}
            for file_profile in latest_by_filename.values()
        ],
    }
    if not manifest["files"]:
        return
    try:
        run_p2a2_for_case(store, case_id=case_id, case=manifest)
    except Exception:
        import logging

        logging.getLogger(__name__).exception(
            "P2A2 refresh failed for case %s after spreadsheet extraction", case_id
        )


def stackifier_root() -> Path:
    """Resolve the configured Stackifier checkout or its workspace sibling."""
    configured = os.environ.get("STACKIFIER_ROOT")
    if configured:
        return Path(configured).resolve()
    return Path(__file__).resolve().parents[3] / "stackifier-the-wrapper"


def _pdf_page_count(content: bytes) -> int:
    """Read page count once so the Stackifier adapter processes every page."""
    try:
        import pymupdf as fitz  # type: ignore[import-not-found]
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise ValueError("PDF rendering dependency is unavailable") from exc
    try:
        pdf = fitz.open(stream=content, filetype="pdf")
    except Exception as exc:  # noqa: BLE001
        raise ValueError("document is not a readable PDF") from exc
    try:
        if pdf.page_count < 1:
            raise ValueError("PDF must contain at least one page")
        return int(pdf.page_count)
    finally:
        pdf.close()


def _mark_pdf_import_failure(store, *, case_id: str, document_id: str,
                             file_id: str, error: Exception) -> None:
    """Project an import exception into the durable document/file read models."""
    from store.port import NotFound

    try:
        document = store.read("evidence_documents", case_id=case_id, id=document_id)
        store.write(
            "evidence_documents",
            {**document, "status": "failed_retryable",
             "metadata": {**(document.get("metadata") or {}),
                          "error_code": type(error).__name__, "error": str(error)}},
            case_id=case_id, id=document_id, by_entity="system",
        )
    except NotFound:
        pass
    try:
        profile = store.read("file_profiles", case_id=case_id, id=file_id)
        store.write(
            "file_profiles",
            {**profile, "processing_status": "failed"},
            case_id=case_id, id=file_id, by_entity="system",
        )
    except NotFound:
        pass


def import_pdf(
    store,
    *,
    case_id: str,
    document_id: str,
    file_id: str,
    profile: str = "bank_statement",
    processing_run_id: str,
    engine: str = "deterministic",
    cancel_check: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """Import one stored PDF and persist its canonical evidence and rows.

    The selected engine may call Reducto; deterministic mode stays local. On
    failure, the document and file profile are marked retryable/failed before
    the exception is re-raised.
    """
    def check_canceled() -> None:
        if cancel_check is not None and cancel_check():
            _mark_pdf_import_canceled(
                store, case_id=case_id, document_id=document_id, file_id=file_id,
            )
            raise PDFImportCancelled("PDF import canceled")

    check_canceled()
    source = store.read("case_documents", case_id=case_id, id=document_id)
    content = source.get("content")
    if not isinstance(content, (bytes, bytearray)):
        raise ValueError("case document content is not binary")
    document = EvidenceDocument(
        document_id=document_id,
        source_type="pdf",
        filename=str(source["filename"]),
        content_hash=str(source["content_hash"]),
        immutable_source=f"case_documents:{case_id}:{document_id}",
        processing_run_id=processing_run_id,
        status="processing",
        metadata={"profile": profile, "engine": engine, "storage": "case_documents"},
    )
    store.write(
        "evidence_documents", document.to_dict(),
        case_id=case_id, id=document_id, by_entity="system",
    )
    try:
        existing_profile = store.read("file_profiles", case_id=case_id, id=file_id)
    except Exception:
        existing_profile = None
    if existing_profile is not None:
        store.write("file_profiles", {**existing_profile, "processing_status": "processing"},
                    case_id=case_id, id=file_id, by_entity="system")
    try:
        check_canceled()
        page_count = _pdf_page_count(bytes(content))
        check_canceled()
    except Exception as exc:
        _mark_pdf_import_failure(store, case_id=case_id, document_id=document_id,
                                 file_id=file_id, error=exc)
        raise
    document = EvidenceDocument(
        document_id=document.document_id,
        source_type=document.source_type,
        filename=document.filename,
        content_hash=document.content_hash,
        immutable_source=document.immutable_source,
        processing_run_id=document.processing_run_id,
        status=document.status,
        metadata={**document.metadata, "page_count": page_count},
    )
    store.write("evidence_documents", document.to_dict(), case_id=case_id,
                id=document_id, by_entity="system")
    skill = StackifierDocumentImportSkill()
    try:
        check_canceled()
        with tempfile.TemporaryDirectory(prefix="openclose-pdf-") as tmp:
            pdf_path = Path(tmp) / document.filename
            pdf_path.write_bytes(bytes(content))
            root = stackifier_root()
            sys.path.insert(0, str(root))
            try:
                from stackifier.result_store import ResultStore  # sibling dependency, lazy boundary
            finally:
                sys.path.remove(str(root))

            result_store = ResultStore(Path(tmp) / "stackifier.sqlite3")
            try:
                result = skill.process_pdf(
                    pdf_path=pdf_path,
                    document=document,
                    profile=profile,
                    stackifier_root=stackifier_root(),
                    stackifier_store=result_store,
                    engine=engine,
                    idempotency_key=processing_run_id,
                    cancel_check=cancel_check,
                )
            finally:
                result_store.close()
            check_canceled()
    except PDFImportCancelled:
        _mark_pdf_import_canceled(
            store, case_id=case_id, document_id=document_id, file_id=file_id,
        )
        raise
    except Exception as exc:
        _mark_pdf_import_failure(store, case_id=case_id, document_id=document_id,
                                 file_id=file_id, error=exc)
        raise

    completed = EvidenceDocument(
        document_id=document.document_id,
        source_type=document.source_type,
        filename=document.filename,
        content_hash=document.content_hash,
        immutable_source=document.immutable_source,
        processing_run_id=document.processing_run_id,
        status=result.status,
        metadata={**document.metadata, "validation_issues": list(result.validation_issues)},
    )
    store.write(
        "evidence_documents", completed.to_dict(),
        case_id=case_id, id=document_id, by_entity="system",
    )
    for item in result.evidence:
        store.write(
            "evidence_items",
            {"evidence_id": item.evidence_id, "document_id": document_id,
             "payload": item.to_dict()},
            case_id=case_id, id=item.evidence_id, by_entity="system",
        )
    for row in result.rows:
        store.write(
            "canonical_rows",
            {"row_id": row.row_id, "document_id": document_id,
             "payload": row.to_dict()},
            case_id=case_id, id=row.row_id, by_entity="system",
        )
    _project_pdf_rows_to_reconciliation(
        store, case_id=case_id, file_id=file_id, document=document, rows=result.rows,
        uploaded_at=source.get("uploaded_at") or datetime.now(timezone.utc).isoformat(),
    )
    return {
        "document_id": document_id,
        "evidence_count": len(result.evidence),
        "row_count": len(result.rows),
        "status": result.status,
        "validation_issues": list(result.validation_issues),
    }


def _mark_pdf_import_canceled(store, *, case_id: str, document_id: str,
                              file_id: str) -> None:
    """Project a cooperative worker stop into the file and document states."""
    try:
        profile = store.read("file_profiles", case_id=case_id, id=file_id)
    except Exception:
        profile = None
    if profile is not None and profile.get("processing_status") not in {"imported", "failed"}:
        store.write(
            "file_profiles", {**profile, "processing_status": "canceled"},
            case_id=case_id, id=file_id, by_entity="system",
        )
    try:
        document = store.read("evidence_documents", case_id=case_id, id=document_id)
    except Exception:
        return
    if document.get("status") == "processing":
        store.write(
            "evidence_documents", {**document, "status": "canceled"},
            case_id=case_id, id=document_id, by_entity="system",
        )


def _project_pdf_rows_to_reconciliation(store, *, case_id: str, file_id: str,
                                        document: EvidenceDocument,
                                        rows, uploaded_at) -> None:
    """Expose reviewed PDF rows through the existing reconciliation boundary.

    The projection is deliberately mechanical: it does not categorize or
    match anything. It gives the existing relationship engine a source-row
    shape with exact textual money values and preserves the canonical payload
    as the authoritative evidence record.
    """
    pages = sorted({
        f"PDF page {locator.page}"
        for row in rows
        for locator in row.source_locators
        if locator.page is not None
    }) or ["PDF page 1"]
    fields = sorted({
        field_name
        for row in rows
        for field_name in (row.fields or {})
    })
    money_columns = sorted({
        field_name
        for row in rows
        for field_name in (row.money_fields or {})
    })
    columns = [{"column": name, "column_header": name, "measure": None}
               for name in fields]
    store.write(
        "file_profiles",
        {"file_id": file_id, "key": Path(document.filename).stem[:60],
         "filename": document.filename, "content_hash": document.content_hash,
         "outlet": None, "uploaded_at": uploaded_at, "sheets": pages,
         "money_columns": money_columns, "columns": columns,
         "source_type": "pdf", "processing_status": "imported",
         "canonical_document_id": document.document_id,
         "document_profile": document.metadata.get("profile")},
        case_id=case_id, id=file_id, by_entity="system",
    )
    additions = []
    for ordinal, row in enumerate(rows, start=1):
        payload = row.to_dict()
        transaction_id = hashlib.sha256(
            f"{case_id}|{document.document_id}|{row.row_id}".encode()
        ).hexdigest()[:8]
        fields = dict(payload.get("fields") or {})
        additions.append({
            "transaction_id": transaction_id,
            "file_id": file_id,
            "sheet": next((f"PDF page {locator.page}"
                           for locator in row.source_locators
                           if locator.page is not None), f"PDF page {ordinal}"),
            "source_row": ordinal,
            "columns": fields,
            "canonical_columns": fields,
            "cell_addrs": {},
            "note": None,
            "edit_log": [],
        })
    store.replace_file_transactions(
        case_id=case_id, file_id=file_id, records=additions, by_entity="system"
    )


def persist_spreadsheet_rows(store, *, case_id: str, file_id: str,
                             filename: str, content_hash: str) -> dict[str, int | str]:
    """Project the existing transaction rows into the shared evidence boundary."""
    from store.port import NotFound

    processing_run_id = f"spreadsheet-p1:{file_id}:{content_hash[:16]}"
    document = EvidenceDocument(
        document_id=file_id,
        source_type="spreadsheet",
        filename=filename,
        content_hash=content_hash,
        immutable_source=f"case_workbooks:{case_id}:{file_id}",
        processing_run_id=processing_run_id,
        status="imported",
        metadata={"legacy_authority": "case_all_transactions"},
    )
    store.write("evidence_documents", document.to_dict(), case_id=case_id,
                id=file_id, by_entity="system")
    # Postgres represents this singleton as exploded rows. An extracted
    # workbook with no recognized rows is still a valid, durable projection,
    # so the empty table must read as an empty envelope rather than a missing
    # artifact. JsonStore already preserves that distinction naturally.
    try:
        envelope = store.read("case_all_transactions", case_id=case_id)
    except NotFound:
        envelope = {"records": []}
    rows = [row for row in envelope.get("records", []) if row.get("file_id") == file_id]
    skill = SpreadsheetImportSkill()
    evidence_count = 0
    for row in rows:
        canonical, evidence = skill.from_tax_row(document=document, row=row)
        for item in evidence:
            store.write(
                "evidence_items",
                {"evidence_id": item.evidence_id, "document_id": file_id,
                 "payload": item.to_dict()},
                case_id=case_id, id=item.evidence_id, by_entity="system",
            )
        store.write(
            "canonical_rows",
            {"row_id": canonical.row_id, "document_id": file_id,
             "payload": canonical.to_dict()},
            case_id=case_id, id=canonical.row_id, by_entity="system",
        )
        evidence_count += len(evidence)
    return {"document_id": file_id, "row_count": len(rows), "evidence_count": evidence_count}
