"""files.py — the case's source workbooks and their extracted grids.

Mirrors `frontend/lib/api/files.ts`.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import sys
import threading
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, Response, UploadFile

from ..deps import RequireAdminDep, Tenant, TenantDep, require_case

try:
    from harness.orch.jobs import ensure_job, cancel_job
except ModuleNotFoundError:  # API tests import the backend without the harness path.
    try:
        from orch.jobs import ensure_job, cancel_job
    except ModuleNotFoundError:
        from ..deps import ensure_store_importable
        ensure_store_importable()
        from pathlib import Path as _Path
        sys.path.insert(0, str(_Path(__file__).resolve().parents[4] / "harness"))
        from orch.jobs import ensure_job, cancel_job

router = APIRouter(tags=["files"])

# In-flight extractions, keyed by (case_id, file_id) -> the cancel flag `extract_file`
# is polling. Module-level and process-local: FastAPI runs each sync route in its own
# threadpool worker, so a concurrent POST .../extract/cancel lands on a different thread
# than the one running the extraction and needs a shared place to signal it. Only holds
# an entry while that specific extraction is actually running — cleared in `finally`, so
# a stale event never outlives the request that made it.
#
# The event is only a low-latency wake-up. Durable workflow-job cancellation below is
# the correctness source, so a different worker process observes the same request.
_cancel_events: dict[tuple[str, str], threading.Event] = {}
_cancel_lock = threading.Lock()

# What p1 can open. Checked here rather than left to openpyxl so a wrong file is a 415
# at the door instead of a traceback three stages later.
ALLOWED_SUFFIXES = {".xlsx", ".xls", ".csv", ".pdf"}
PDF_PROFILES = frozenset({"bank_statement", "invoice"})

# Workbooks live in `case_workbooks.content` as `bytea`, so an upload is held in memory
# and then in a row. The real ceiling is what the extractor can chew through; this is a
# guard against the accidental 2GB, not a product limit.
MAX_BYTES = 50 * 1024 * 1024


@router.get("/cases/{case_id}/files")
def list_files(case_id: str, t: Tenant = TenantDep):
    require_case(t, case_id)
    return {"files": t.read.list_files(case_id)}


@router.get("/cases/{case_id}/files/{file_id}/demo")
def file_demo(case_id: str, file_id: str, response: Response, t: Tenant = TenantDep):
    """The read-only spreadsheet grid for one file.

    Keyed by `file_id` (`file-NNN`), not by filename. The disk version this
    replaces took a filename because that was all it had; `file_profiles` mints
    the id precisely so a renamed or re-uploaded workbook does not become a
    different record.

    404 when p1 has not produced a grid yet. That is a normal state during upload
    rather than an error, and the client's `scopedFetchOrNull` turns it back into
    `null` — the one status where an empty render is honest.
    """
    require_case(t, case_id)
    demo = t.read.file_demo(case_id, file_id)
    if demo is None:
        response.status_code = 404
        return {"detail": f"no extraction for file {file_id!r} yet"}
    return demo


@router.delete("/cases/{case_id}/files/{file_id}", status_code=204)
def delete_file(case_id: str, file_id: str, t: Tenant = TenantDep, _admin: None = RequireAdminDep):
    """Delete one file outright — its bytes, its profile, its p1 output. Irreversible.

    Admin-gated the same way `DELETE /cases/{case_id}` is: losing an uploaded
    workbook and everything p1 made from it is exactly as unrecoverable as
    losing the case it lives on, so it gets the same boundary.

    An extraction already running for this file is asked to stop first
    (best-effort, via `_cancel_events`) — without that, a p1 run that started
    before the delete could still finish afterward and write fresh `p1_*` rows
    for a `file_id` this call is in the middle of removing.
    """
    require_case(t, case_id)
    with _cancel_lock:
        event = _cancel_events.get((case_id, file_id))
    if event is not None:
        event.set()
    _cancel_extraction_job(t, case_id, file_id)
    try:
        deleted = t.store.delete_file(case_id, file_id)
    except Exception as exc:
        from store.port import FileDeletionConflict  # noqa: PLC0415
        if isinstance(exc, FileDeletionConflict):
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        raise
    if not deleted:
        raise HTTPException(status_code=404, detail=f"no such file: {file_id!r}")


@router.post("/cases/{case_id}/files", status_code=201)
async def upload_files(
    case_id: str,
    files: list[UploadFile] = File(...),
    outlets: list[str] | None = Form(default=None),
    pdf_profile: str = Form(default="bank_statement"),
    t: Tenant = TenantDep,
):
    """Put workbooks on a case. The step `POST /cases` deliberately does not do.

    Two rows per file, and both are needed before the UI can show anything:

      * `case_workbooks` — the bytes, Bucket 1, so it goes through `ingest_raw`.
        A workbook is an external source and no entity may author one.
      * `file_profiles` — the index row the file pane lists from. Written with
        empty `sheets` / `money_columns` / `columns` because nothing has looked
        inside the file yet; they are `not null` but not "known at upload".

    Extraction is not run IN this request. p1 is one LLM call per sheet —
    minutes, not the life of an HTTP request — so it is kicked off in a
    durable workflow job; no request-owned background thread runs extraction.
    rather than awaited here, and `prepped` on the profile row is how the pane
    tells "uploaded" from "extracted" apart while that runs. `POST
    .../extract` below still exists for a manual retry.
    """
    require_case(t, case_id)
    if not files:
        raise HTTPException(status_code=422, detail="no files in the request")
    pdf_profile = pdf_profile.strip().lower()
    if pdf_profile not in PDF_PROFILES:
        raise HTTPException(
            status_code=422,
            detail="pdf_profile must be bank_statement or invoice",
        )
    outlet_values = outlets or []
    if outlet_values and len(outlet_values) != len(files):
        raise HTTPException(
            status_code=422,
            detail="outlets must contain one value per uploaded file",
        )

    # `put_workbook` reads a path; these bytes are already in memory, so this writes the
    # same two `ingest_raw` fields directly rather than round-tripping through a temp
    # file. `content_hash` is computed here for the same reason it is computed there —
    # it is what `file_profiles` carries, and taking it on trust from a client is how a
    # duplicate upload stops being detectable.
    now = _dt.datetime.now(_dt.timezone.utc)
    # Allocated once and incremented locally: `next_file_number` is a max over rows this
    # loop is itself writing, so re-reading it per file inside one request is a race with
    # nothing but itself.
    next_n = t.read.next_file_number(case_id)
    existing_document_ids = t.store.list_ids("case_documents", case_id=case_id)
    next_doc_n = 1
    for existing_id in existing_document_ids:
        try:
            next_doc_n = max(next_doc_n, int(existing_id.removeprefix("doc-")) + 1)
        except ValueError:
            continue

    # Validate and buffer every file before mutating the case. Otherwise a valid
    # first file followed by an invalid second file returns 415/422 but leaves a
    # partial upload behind, which is especially confusing for a multi-file drop.
    prepared_uploads: list[tuple[str, str, bytes, str, str | None]] = []
    for index, upload in enumerate(files):
        filename = Path(upload.filename or "").name
        if not filename:
            raise HTTPException(status_code=422, detail="a file arrived with no name")
        suffix = Path(filename).suffix.lower()
        if suffix not in ALLOWED_SUFFIXES:
            raise HTTPException(
                status_code=415,
                detail=f"{filename}: {suffix or 'no extension'} is not a supported document "
                       f"(expected one of {sorted(ALLOWED_SUFFIXES)})",
            )

        blob = await upload.read()
        if not blob:
            # `case_workbooks_size` would reject this anyway; saying so by name beats a
            # check violation rendered as a 500.
            raise HTTPException(status_code=422, detail=f"{filename} is empty")
        if len(blob) > MAX_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"{filename} is {len(blob)} bytes; the limit is {MAX_BYTES}",
            )
        outlet = outlet_values[index].strip() or None if outlet_values else None
        prepared_uploads.append((filename, suffix, blob, hashlib.sha256(blob).hexdigest(), outlet))

    written = []
    documents_written = []
    for filename, suffix, blob, content_hash, outlet in prepared_uploads:
        file_id = f"file-{next_n:03d}"
        next_n += 1

        if suffix == ".pdf":
            document_id = f"doc-{next_doc_n:03d}"
            next_doc_n += 1
            t.store.ingest_raw("case_documents", {
                "document_id": document_id,
                "filename": filename,
                "source_type": "pdf",
                "content_hash": content_hash,
                "byte_size": len(blob),
                "uploaded_at": now,
                "content": blob,
            }, case_id=case_id, id=document_id)
            t.store.write("file_profiles", {
                "file_id": file_id,
                "key": Path(filename).stem[:60],
                "filename": filename,
                "content_hash": content_hash,
                "outlet": outlet,
                "uploaded_at": now,
                "sheets": [],
                "money_columns": [],
                "columns": [],
                "source_type": "pdf",
                # The durable workflow job is queued separately. The profile is
                # already uploaded, which is the status accepted by the persisted
                # file-profile contract before PDF import begins.
                "processing_status": "uploaded",
                "canonical_document_id": document_id,
                "document_profile": pdf_profile,
            }, case_id=case_id, id=file_id, by_entity="system")
            ensure_job(
                t.store,
                case_id=case_id,
                kind="pdf_import",
                phase="queued",
                idempotency_key=f"pdf:{document_id}:{content_hash}",
                parameters={"document_id": document_id, "file_id": file_id,
                            "profile": pdf_profile,
                            "engine": _pdf_engine()},
            )
            documents_written.append({"document_id": document_id, "file_id": file_id,
                                      "filename": filename, "byte_size": len(blob)})
            continue

        t.store.ingest_raw("case_workbooks", {
            "file_id": file_id,
            "filename": filename,
            "content_hash": content_hash,
            "byte_size": len(blob),
            "uploaded_at": now,
            "content": blob,
        }, case_id=case_id)

        t.store.write("file_profiles", {
            "file_id": file_id,
            # `key` is the mnemonic the UI shows instead of `file-003`. The stem is the
            # best name available before anything has read the sheets; profiling
            # replaces it with something meaningful.
            "key": Path(filename).stem[:60],
            "filename": filename,
            "content_hash": content_hash,
            "outlet": outlet,
            "uploaded_at": now,
            # Not yet known — p1 has not run. `not null` with an empty value is the
            # honest encoding of "no sheets found yet"; null would mean the same thing
            # in a column that is not allowed to say it.
            "sheets": [],
            "money_columns": [],
            # An ARRAY — `file_profiles_j_columns` is a list of column descriptors, so
            # `{}` is a domain violation rather than an empty value.
            "columns": [],
            "document_profile": None,
        }, case_id=case_id, id=file_id, by_entity="system")

        ensure_job(
            t.store,
            case_id=case_id,
            kind="spreadsheet_extraction",
            phase="queued",
            idempotency_key=f"spreadsheet:{file_id}:{content_hash}",
            parameters={"file_id": file_id, "content_hash": content_hash},
        )

        written.append({"file_id": file_id, "filename": filename,
                        "byte_size": len(blob)})

    return {"files": written, "documents": documents_written}


@router.post("/cases/{case_id}/files/{file_id}/extract")
def extract_file(case_id: str, file_id: str, t: Tenant = TenantDep):
    """Run p1 over one uploaded workbook and store the four phase rows, then
    refresh the case's transactions (p2a2) over every file prepped so far.

    **p1 is slow and expensive: one LLM call per sheet.** Separate from the
    upload for exactly that reason — an upload should not be able to time out
    because the extractor is thinking, and a failed extraction should not lose
    the bytes. (`upload_files` now fires this same work automatically in the
    background the moment a file lands, so this route's main job in the
    ordinary case is a manual retry — but it is still the one that renders a
    grid synchronously, so the frontend keeps a definite 200/409/502 to act on.)

    Synchronous rather than a background task, from this route's side: a
    caller that gets a 200 has a grid to render, and a caller that gets a 502
    knows it.

    Still cancellable: `_run_extraction` runs in this call's own threadpool worker
    (that is what makes it "synchronous" rather than blocking the whole
    service), so a concurrent `POST .../extract/cancel` can reach it and flip
    the flag it polls between sheets. See `_cancel_events` above and
    `ExtractionCancelled` below.
    """
    require_case(t, case_id)

    from pipeline.db_runner import PipelineIOError  # noqa: PLC0415
    from sheet_extractor.pipeline import ExtractionCancelled  # noqa: PLC0415

    try:
        result = _run_extraction(t, case_id, file_id)
    except PipelineIOError as exc:
        # The workbook is not in `case_workbooks` — upload it first. The caller's
        # mistake, not ours.
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ExtractionCancelled as exc:
        # Not an error: the caller asked for this. 409 rather than 200, so the
        # frontend can tell "cancelled" apart from "extracted" without parsing
        # the body — and rather than 502, so it doesn't read as a model failure.
        raise HTTPException(status_code=409, detail=str(exc) or "extraction cancelled") from exc
    except Exception as exc:  # noqa: BLE001 — extraction is the untrusted half
        # openpyxl choking on the file, or the model failing. 502: the request was
        # fine, the thing it delegated to was not.
        raise HTTPException(
            status_code=502,
            detail=f"extraction failed for {file_id}: {type(exc).__name__}: {exc}",
        ) from exc
    return result


def _run_extraction(t: Tenant, case_id: str, file_id: str) -> dict:
    """Run the shared spreadsheet-import operation with HTTP cancellation."""
    with _cancel_lock:
        if (case_id, file_id) in _cancel_events:
            return {"case_id": case_id, "file_id": file_id, "skipped": "already extracting"}
        event = threading.Event()
        _cancel_events[(case_id, file_id)] = event
    try:
        from document_import.service import extract_spreadsheet  # noqa: PLC0415

        return extract_spreadsheet(
            t.store,
            t.read,
            case_id=case_id,
            file_id=file_id,
            cancel_check=event.is_set,
        )
    finally:
        with _cancel_lock:
            _cancel_events.pop((case_id, file_id), None)


@router.post("/cases/{case_id}/files/{file_id}/extract/cancel")
def cancel_extraction(case_id: str, file_id: str, t: Tenant = TenantDep):
    """Durably ask an extraction to stop before its next sheet.

    Best-effort and always 200: by the time this lands, the extraction may
    already finished, failed, or never started — none of those is this route's
    problem to report as an error, since from the caller's point of view
    "there is nothing left to cancel" is the same successful outcome as "it
    stopped". `cancelled` in the body says whether a pending durable job or
    active local fast path was found.
    """
    require_case(t, case_id)
    with _cancel_lock:
        event = _cancel_events.get((case_id, file_id))
    if event is not None:
        event.set()
    durable = _cancel_extraction_job(t, case_id, file_id)
    cancelled = event is not None or durable
    if cancelled:
        _mark_file_extraction_canceled(t, case_id, file_id)
    return {"cancelled": cancelled}


def _cancel_extraction_job(t: Tenant, case_id: str, file_id: str) -> bool:
    """Cancel the durable job as the source of truth; the event is only latency."""
    try:
        profile = t.store.read("file_profiles", case_id=case_id, id=file_id)
    except Exception:
        return False
    content_hash = profile.get("content_hash")
    if not content_hash:
        return False
    source_type = profile.get("source_type") or "spreadsheet"
    if source_type == "pdf":
        document_id = profile.get("canonical_document_id")
        if not document_id:
            return False
        job = ensure_job(
            t.store, case_id=case_id, kind="pdf_import", phase="queued",
            idempotency_key=f"pdf:{document_id}:{content_hash}",
            parameters={"document_id": document_id, "file_id": file_id,
                        "profile": profile.get("document_profile") or "bank_statement",
                        "engine": _pdf_engine()},
        )
        if job.get("status") == "canceled":
            return True
        return cancel_job(t.store, case_id=case_id, job_id=job["job_id"])
    job = ensure_job(
        t.store, case_id=case_id, kind="spreadsheet_extraction", phase="queued",
        idempotency_key=f"spreadsheet:{file_id}:{content_hash}",
        parameters={"file_id": file_id, "content_hash": content_hash},
    )
    if job.get("status") == "canceled":
        return True
    return cancel_job(t.store, case_id=case_id, job_id=job["job_id"])


def _mark_file_extraction_canceled(t: Tenant, case_id: str, file_id: str) -> None:
    """Project durable job cancellation into the file/document read models.

    A canceled job is not a successful import, but it is also not still running.
    Keeping the source uploaded and marking its processing state explicitly lets
    the file navigator stop showing a permanent spinner after a user cancels.
    """
    try:
        profile = t.store.read("file_profiles", case_id=case_id, id=file_id)
    except Exception:  # noqa: BLE001 - cancellation should remain best effort
        return
    if profile.get("processing_status") in {"imported", "failed"}:
        return
    t.store.write(
        "file_profiles",
        {**profile, "processing_status": "canceled"},
        case_id=case_id,
        id=file_id,
        by_entity="system",
    )

    document_id = profile.get("canonical_document_id")
    if profile.get("source_type") != "pdf" or not document_id:
        return
    try:
        document = t.store.read("evidence_documents", case_id=case_id, id=document_id)
    except Exception:  # noqa: BLE001 - the document may not exist yet
        return
    if document.get("status") != "processing":
        return
    t.store.write(
        "evidence_documents",
        {**document, "status": "canceled"},
        case_id=case_id,
        id=document_id,
        by_entity="system",
    )


def _pdf_engine() -> str:
    """Resolve PDF routing once at the upload boundary."""
    from contracts.config import pdf_extraction_engine  # noqa: PLC0415

    return pdf_extraction_engine()
