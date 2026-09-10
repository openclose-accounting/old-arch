"""files.py — the case's source workbooks and their extracted grids.

Mirrors `frontend/lib/api/files.ts`.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import logging
import threading
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, Response, UploadFile

from ..deps import RequireAdminDep, Tenant, TenantDep, require_case

router = APIRouter(tags=["files"])
_log = logging.getLogger(__name__)

# In-flight extractions, keyed by (case_id, file_id) -> the cancel flag `extract_file`
# is polling. Module-level and process-local: FastAPI runs each sync route in its own
# threadpool worker, so a concurrent POST .../extract/cancel lands on a different thread
# than the one running the extraction and needs a shared place to signal it. Only holds
# an entry while that specific extraction is actually running — cleared in `finally`, so
# a stale event never outlives the request that made it.
#
# Process-local means a cancel only reaches an extraction running in the SAME worker
# process. Fine for this service's current single-process deployment; if that changes,
# this registry needs to move somewhere shared (e.g. the store) to keep working.
_cancel_events: dict[tuple[str, str], threading.Event] = {}
_cancel_lock = threading.Lock()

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
    if not t.store.delete_file(case_id, file_id):
        raise HTTPException(status_code=404, detail=f"no such file: {file_id!r}")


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
    """Run p1 over one uploaded workbook and store the four phase rows, then
    refresh the case's transactions (p2a2) over every file prepped so far.

    **p1 is slow and expensive: one LLM call per sheet.** Separate from the
    upload for exactly that reason — an upload should not be able to time out
    because the extractor is thinking, and a failed extraction should not lose
    the bytes.

    Synchronous rather than a background task: a caller that gets a 200 has a
    grid to render, and a caller that gets a 502 knows it. A background task
    would turn a model failure into a file that is silently never prepped.

    Still cancellable, though: this call runs in its own threadpool worker (that
    is what makes it "synchronous" rather than blocking the whole service), so a
    concurrent `POST .../extract/cancel` can reach it and flip the flag it polls
    between sheets. See `_cancel_events` above and `ExtractionCancelled` below.

    p2a2 (`_refresh_case_transactions`) runs right after, in the same request —
    not a separate step the caller has to remember to trigger. It is cheap (no
    model call, `case_prep/pipeline.py`) so paying for it on every file's turn
    is fine, and it is best-effort: this file's own p1 output is already
    durable by the time it runs, so a p2a2 hiccup must not turn a successful
    extraction into a failed response.
    """
    require_case(t, case_id)

    from pipeline.db_runner import PipelineIOError, run_p1_for_file  # noqa: PLC0415
    from sheet_extractor.pipeline import ExtractionCancelled  # noqa: PLC0415

    event = threading.Event()
    with _cancel_lock:
        _cancel_events[(case_id, file_id)] = event
    try:
        result = run_p1_for_file(t.store, case_id=case_id, file_id=file_id,
                                  cancel_check=event.is_set)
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
    finally:
        with _cancel_lock:
            _cancel_events.pop((case_id, file_id), None)

    _refresh_case_transactions(t, case_id)
    _refresh_recon_plan(t, case_id)
    return result


def _refresh_case_transactions(t: Tenant, case_id: str) -> None:
    """Re-run p2a2 over every currently-prepped file, so `case_all_transactions`
    picks up this file the moment its own p1 finishes rather than waiting on a
    separate step someone has to remember to run.

    The manifest is rebuilt from `file_profiles` (plus `case_metadata` for
    `mode`/`period`) on every call rather than read back from a prior
    `p2a2_0_case` row — cheap, since p2a2 does no model call, and it means a
    file that is not prepped YET is simply left out this time and picked up
    the next time some other file's own extraction calls this again. `case_id`
    doubles as `client_id`: p2a2's manifest wants a namespace for
    `transaction_id` hashing (`case_prep/ids.py`), and nothing in
    `case_metadata` models a separate "client" the case belongs to. `mode` and
    `period` are carried along even though nothing in `case_prep/` reads them
    off the manifest — `p2a2_0_case_envelope` (`001_init.sql`) requires the
    stored payload to have all four keys, `case_id`/`files`/`period`/`mode`,
    not just the two the pipeline itself actually uses.

    Best-effort by design: this always runs after a file's own p1 output is
    already durable, so a p2a2 failure here (a bad manifest shape, a model in
    another file's output p2a2 cannot parse) must not turn that already-successful
    extraction into an error response to the caller who triggered it.

    One filename per manifest entry, keeping whichever prepped file with that
    name uploaded LAST: `transaction_id` is hashed from `(client_id,
    source_file_name, ...)` (`case_prep/ids.py`), never `file_id`, so two
    `file_profiles` rows that happen to share a filename — a workbook
    re-uploaded rather than replaced through `superseded_by`, which nothing
    sets automatically today — would otherwise mint the same id twice and
    fail the `case_all_transactions` primary key. Silently preferring the
    newer upload is the same call `superseded_by`'s own name implies a newer
    upload should win, just made here in code instead of in a column nothing
    writes yet.
    """
    from pipeline.db_runner import run_p2a2_for_case  # noqa: PLC0415

    case_row = t.read.get_case(case_id)
    latest_by_filename: dict[str, dict] = {}
    for f in t.read.list_files(case_id):
        if not f["prepped"]:
            continue
        current = latest_by_filename.get(f["filename"])
        if current is None or f["uploaded_at"] > current["uploaded_at"]:
            latest_by_filename[f["filename"]] = f

    manifest = {
        "case_id": case_id,
        "client_id": case_id,
        "mode": case_row["mode"] if case_row else None,
        "period": {
            "start": str(case_row["period_start"]) if case_row and case_row["period_start"] else None,
            "end": str(case_row["period_end"]) if case_row and case_row["period_end"] else None,
        },
        "files": [
            {"file": f["filename"], "outlet": f["outlet"]}
            for f in latest_by_filename.values()
        ],
    }
    if not manifest["files"]:
        return
    try:
        run_p2a2_for_case(t.store, case_id=case_id, case=manifest)
    except Exception:
        _log.exception("p2a2 refresh failed for case %s after a file extraction", case_id)


def _refresh_recon_plan(t: Tenant, case_id: str) -> None:
    """Seed `recon_data` from this case's spec pack the moment its four
    required workbooks are all uploaded and prepped, so "do recon" has
    something real to assign instead of the orchestrator finding an empty
    coverage plan on every case built through the live upload path.

    Best-effort, same posture as `_refresh_case_transactions` right above:
    an already-successful extraction must not turn into an error response
    because plan-seeding hiccups, and it is safe to call on every file's
    turn — `run_p3_for_case` is a no-op until every role is matched (and on a
    case with no spec pack at all), and additive-only once it is.
    """
    from pipeline.db_runner import run_p3_for_case  # noqa: PLC0415

    try:
        run_p3_for_case(t.store, case_id=case_id)
    except Exception:
        _log.exception("recon-plan refresh failed for case %s after a file extraction", case_id)


@router.post("/cases/{case_id}/files/{file_id}/extract/cancel")
def cancel_extraction(case_id: str, file_id: str, t: Tenant = TenantDep):
    """Ask an in-flight extraction to stop before its next sheet.

    Best-effort and always 200: by the time this lands, the extraction may
    already have finished, failed, or never started (nothing in `_cancel_events`
    for this file) — none of those is this route's problem to report as an
    error, since from the caller's point of view "there is nothing left to
    cancel" is the same successful outcome as "it stopped". `cancelled` in the
    body says which case it was, for a UI that wants to know.
    """
    require_case(t, case_id)
    with _cancel_lock:
        event = _cancel_events.get((case_id, file_id))
    if event is not None:
        event.set()
    return {"cancelled": event is not None}
