"""files.py — the case's source workbooks and their extracted grids.

Mirrors `frontend/lib/api/files.ts`.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, Response, UploadFile

from ..deps import Tenant, TenantDep, require_case

router = APIRouter(tags=["files"])

# What p1 can open. Checked here rather than left to openpyxl so a wrong file is a 415
# at the door instead of a traceback three stages later.
ALLOWED_SUFFIXES = {".xlsx", ".xls", ".csv"}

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


@router.post("/cases/{case_id}/files", status_code=201)
async def upload_files(
    case_id: str,
    files: list[UploadFile] = File(...),
    t: Tenant = TenantDep,
):
    """Put workbooks on a case. The step `POST /cases` deliberately does not do.

    Two rows per file, and both are needed before the UI can show anything:

      * `case_workbooks` — the bytes, Bucket 1, so it goes through `ingest_raw`.
        A workbook is an external source and no entity may author one.
      * `file_profiles` — the index row the file pane lists from. Written with
        empty `sheets` / `money_columns` / `columns` because nothing has looked
        inside the file yet; they are `not null` but not "known at upload".

    Extraction is NOT run here. p1 is one LLM call per sheet — minutes, not the
    life of an HTTP request — so it is its own POST below, and `prepped` on the
    profile row is how the pane tells the two states apart.
    """
    require_case(t, case_id)
    if not files:
        raise HTTPException(status_code=422, detail="no files in the request")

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

    written = []
    for upload in files:
        filename = Path(upload.filename or "").name
        if not filename:
            raise HTTPException(status_code=422, detail="a file arrived with no name")
        suffix = Path(filename).suffix.lower()
        if suffix not in ALLOWED_SUFFIXES:
            raise HTTPException(
                status_code=415,
                detail=f"{filename}: {suffix or 'no extension'} is not a workbook "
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

        file_id = f"file-{next_n:03d}"
        next_n += 1
        content_hash = hashlib.sha256(blob).hexdigest()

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
            "outlet": None,
            "uploaded_at": now,
            # Not yet known — p1 has not run. `not null` with an empty value is the
            # honest encoding of "no sheets found yet"; null would mean the same thing
            # in a column that is not allowed to say it.
            "sheets": [],
            "money_columns": [],
            # An ARRAY — `file_profiles_j_columns` is a list of column descriptors, so
            # `{}` is a domain violation rather than an empty value.
            "columns": [],
        }, case_id=case_id, id=file_id, by_entity="system")

        written.append({"file_id": file_id, "filename": filename,
                        "byte_size": len(blob)})

    return {"files": written}


@router.post("/cases/{case_id}/files/{file_id}/extract")
def extract_file(case_id: str, file_id: str, t: Tenant = TenantDep):
    """Run p1 over one uploaded workbook and store the four phase rows.

    **Slow and expensive: one LLM call per sheet.** Separate from the upload for
    exactly that reason — an upload should not be able to time out because the
    extractor is thinking, and a failed extraction should not lose the bytes.

    Synchronous rather than a background task: a caller that gets a 200 has a
    grid to render, and a caller that gets a 502 knows it. A background task
    would turn a model failure into a file that is silently never prepped.
    """
    require_case(t, case_id)

    from pipeline.db_runner import PipelineIOError, run_p1_for_file  # noqa: PLC0415

    try:
        return run_p1_for_file(t.store, case_id=case_id, file_id=file_id)
    except PipelineIOError as exc:
        # The workbook is not in `case_workbooks` — upload it first. The caller's
        # mistake, not ours.
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 — extraction is the untrusted half
        # openpyxl choking on the file, or the model failing. 502: the request was
        # fine, the thing it delegated to was not.
        raise HTTPException(
            status_code=502,
            detail=f"extraction failed for {file_id}: {type(exc).__name__}: {exc}",
        ) from exc
