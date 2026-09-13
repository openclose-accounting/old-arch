"""workspace.py — the centre pane: what the system has concluded about the case.

Mirrors `frontend/lib/api/workspace.ts`. Reconciliation-shaped because
reconciliation is the only work that exists (`spec2.md` `F-05`).
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from ..deps import Tenant, TenantDep, require_case

router = APIRouter(tags=["workspace"])


@router.get("/cases/{case_id}/workspace")
def get_workspace(case_id: str, t: Tenant = TenantDep):
    """`recon_plan` + the `file_relationship_report` view in one response —
    the pane renders both, and splitting them is two round trips for one
    screen."""
    require_case(t, case_id)
    return t.read.get_relationships(case_id)


@router.get("/cases/{case_id}/relationships/{relationship_id}")
def get_relationship(case_id: str, relationship_id: str, t: Tenant = TenantDep):
    require_case(t, case_id)
    detail = t.read.get_relationship(case_id, relationship_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"no such relationship: {relationship_id!r}")
    return detail


@router.get("/cases/{case_id}/questions")
def list_questions(
    case_id: str,
    status: str | None = Query(default=None, pattern="^(open|answered|withdrawn)$"),
    t: Tenant = TenantDep,
):
    """`status` is validated by pattern rather than passed through, because it is
    interpolated against a Postgres enum: an unconstrained value would turn a
    typo into a 500 from the cast instead of a 422 from the boundary."""
    require_case(t, case_id)
    return {"questions": t.read.list_questions(case_id, status)}


@router.get("/cases/{case_id}/findings")
def list_findings(case_id: str, since: int = 0, t: Tenant = TenantDep):
    """The `orch_findings_log` view, as an ordered feed with a cursor.

    `since` is a seq, not an offset — the same contract `port.Store` uses for
    logs, so a client that has seen seq N asks for what came after N rather than
    re-reading a window that may have grown underneath it.
    """
    require_case(t, case_id)
    return {"findings": t.read.list_findings(case_id, since)}


@router.get("/cases/{case_id}/notes")
def list_notes(
    case_id: str,
    ref_type: str | None = None,
    ref_id: str | None = None,
    t: Tenant = TenantDep,
):
    """Notes appended to one record, by reference.

    Both halves of the reference or neither: a `ref_type` alone would quietly
    widen to "every note of this type on the case", which answers a different
    question than the overlay asked.
    """
    if (ref_type is None) != (ref_id is None):
        raise HTTPException(
            status_code=422,
            detail="ref_type and ref_id must be given together",
        )
    require_case(t, case_id)
    return {"notes": t.read.list_notes(case_id, ref_type, ref_id)}
