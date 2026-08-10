"""cases.py — the case list, one case, and its sessions.

Mirrors `frontend/lib/api/cases.ts`.
"""

from __future__ import annotations

import datetime as _dt

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..deps import Tenant, TenantDep, require_case

router = APIRouter(tags=["cases"])


@router.get("/cases")
def list_cases(t: Tenant = TenantDep):
    """Every case in the resolved organization.

    No organization appears in this path, and none is accepted as a parameter —
    the connection already points at exactly one (`routing.md` T-02). That is
    what makes "list all cases" safe to expose without a tenant filter in the
    query: there is nothing else in the database to list.
    """
    return {"cases": t.read.list_cases()}


@router.get("/cases/{case_id}")
def get_case(case_id: str, t: Tenant = TenantDep):
    detail = t.read.get_case(case_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"no such case: {case_id!r}")
    return detail


@router.get("/cases/{case_id}/sessions")
def list_sessions(case_id: str, t: Tenant = TenantDep):
    require_case(t, case_id)
    return {"sessions": t.read.list_sessions(case_id)}


class NewSession(BaseModel):
    title: str = Field(min_length=1, max_length=200)


@router.post("/cases/{case_id}/sessions", status_code=201)
def create_session(case_id: str, body: NewSession, t: Tenant = TenantDep):
    """A new conversation on the same case.

    Sessions are containers for Bucket 4; case state (Bucket 3) outlives all of
    them, which is why this creates a row and touches nothing else.

    Written through `Store`, not the read model: this is an artifact the harness
    also writes, and two writers with two code paths is how the shapes drift.
    """
    require_case(t, case_id)

    now = _dt.datetime.now(_dt.timezone.utc)
    # `session-N`, because `session_ref` is `^session-[0-9]+$`. A timestamped id
    # would be more obviously unique and would be rejected by the domain — the
    # schema decided this, not this route.
    session_id = f"session-{t.read.next_session_number(case_id)}"
    t.store.write(
        "session_metadata",
        {
            "case_id": case_id,
            "session_id": session_id,
            "title": body.title,
            # A session is active the moment it is created — the enum's own
            # word for "now", not a separate boolean.
            "phase": "active-last-24-hr",
            "created_at": now,
        },
        case_id=case_id,
        session=session_id,
        by_entity="system",
    )
    return {"session_id": session_id}


class NewCaseFile(BaseModel):
    filename: str
    outlet: str | None = None


class NewCase(BaseModel):
    case_id: str = Field(min_length=1, max_length=120)
    mode: str
    period_start: _dt.date
    period_end: _dt.date
    files: list[NewCaseFile] = []


@router.post("/cases", status_code=501)
def create_case(body: NewCase, t: Tenant = TenantDep):
    """NOT IMPLEMENTED, deliberately and loudly.

    `spec2.md` `F-02` records this as blocked on p1 being callable rather than a
    CLI script. Standing it up now would need more than that: `case_metadata` is
    `not null` on `measures`, `tolerance_policies`, `tie_types`,
    `registry_version` and `catalogue_version`, and nothing in this service can
    produce them — they come from the registry and the tie catalogue, and the
    only code that assembles them today is the disk projection in
    `store/project.py`.

    A 501 that names the gap is the honest answer. The alternative — inserting a
    case with invented defaults — creates a row that satisfies the schema and
    describes nothing, and every recon run against it would be wrong in a way no
    error message would explain.
    """
    raise HTTPException(
        status_code=501,
        detail={
            "error": "case creation is not implemented",
            "blocked_on": [
                "F-02: p1 extraction is a CLI script, not a callable stage",
                "case_metadata.measures / tolerance_policies / tie_types have no "
                "producer outside store/project.py's disk projection",
            ],
        },
    )
