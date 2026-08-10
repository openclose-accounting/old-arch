"""files.py — the case's source workbooks and their extracted grids.

Mirrors `frontend/lib/api/files.ts`.
"""

from __future__ import annotations

from fastapi import APIRouter, Response

from ..deps import Tenant, TenantDep, require_case

router = APIRouter(tags=["files"])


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
