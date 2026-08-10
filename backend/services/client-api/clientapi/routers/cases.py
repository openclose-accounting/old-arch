"""cases.py — the case list, one case, and its sessions.

Mirrors `frontend/lib/api/cases.ts`.
"""

from __future__ import annotations

import datetime as _dt

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..deps import ActorDep, Tenant, TenantDep, require_case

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
def create_session(case_id: str, body: NewSession, t: Tenant = TenantDep,
                   user_id: str = ActorDep):
    """A new conversation on the same case.

    Sessions are containers for Bucket 4; case state (Bucket 3) outlives all of
    them, which is why this creates a row and touches nothing else.

    Written through `Store`, not the read model: this is an artifact the harness
    also writes, and two writers with two code paths is how the shapes drift.

    `user_id` is stamped here and only here. It is the one record of whose
    conversation this is — `turns` and everything else session-scoped dropped
    their own copy and resolve through this row — so the actor has to be
    resolved on this route even though creating a session writes nothing else
    about them.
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
            "user_id": user_id,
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
    """What the caller supplies. Note what is NOT here: `case_id`.

    An id is minted by the system (`read.next_case_number()` -> `case-NNN`,
    following the `case` ref_type), never typed by a user. The two are different
    things and conflating them is a one-way mistake: `case_id` is what findings,
    turns, questions and every `Reference` point at, so if it doubles as the label
    then renaming a client rewrites identifiers that history depends on. `name` is
    free text the user owns and can change; `case_id` is opaque and permanent.

    The existing `chua-a-2026-02` / `mike-a-2024` slugs are from before this split
    and stay valid — `next_case_number()` skips them rather than renumbering.

    `extra="forbid"` is what makes the rule enforceable rather than aspirational.
    Pydantic's default is to DROP unknown fields, so a client that posted
    `case_id` would get a 501/201 back and go on believing it had chosen the id.
    Rejecting it is the difference between minting ids and merely preferring to.
    """

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    mode: str
    # Both optional, and neither is asked for at `/case/new` any more. `case_metadata`
    # dropped `not null` on them (see the 2026-08-11 adhoc migration): the opener rarely
    # knows the period when the workbooks land, and `case_prep.dims` only consults the
    # bounds to break date ambiguities it cannot break alone — absent them it takes the
    # documented default and flags the record. Requiring them bought a guess, not a fact.
    #
    # Kept on the body rather than deleted because intake still has them when it has
    # them, and the column is still there to hold them.
    period_start: _dt.date | None = None
    period_end: _dt.date | None = None
    # `None` and `[]` mean the same thing here and both are accepted: a case may be opened
    # with no workbooks at all and have them uploaded afterwards (the upload is its own
    # multipart POST, never part of this body). Normalised so no reader has to test for
    # both — `extra="forbid"` above governs unknown KEYS, not this.
    files: list[NewCaseFile] | None = None

    @field_validator("files", mode="after")
    @classmethod
    def _no_files_is_empty(cls, v: list[NewCaseFile] | None) -> list[NewCaseFile]:
        return v or []

    @model_validator(mode="after")
    def _period_is_both_or_neither(self) -> NewCase:
        """`case_metadata_period_pair` and `case_metadata_period`, checked here so the
        user sees a 422 naming the field rather than a 500 from Postgres."""
        if (self.period_start is None) != (self.period_end is None):
            raise ValueError("period_start and period_end must be given together, or neither")
        if (
            self.period_start is not None
            and self.period_end is not None
            and self.period_end < self.period_start
        ):
            raise ValueError("period_end is before period_start")
        return self


@router.post("/cases", status_code=501)
def create_case(body: NewCase, t: Tenant = TenantDep):
    """NOT IMPLEMENTED, deliberately and loudly.

    The id half is settled: the request carries a `name` and the id is minted here
    (see `NewCase`), so nothing about this route asks a user to invent a
    `case_id`. What is still missing is everything else a case row needs.

    `spec2.md` `F-02` recorded this as blocked on p1 being callable rather than a
    CLI script. **That blocker is gone** — `pipeline.db_runner.run_case` is a
    callable stage against a `Store`, with `python -m pipeline` over it. Two
    remain:

      1. `case_metadata` is `not null` on `measures`, `tolerance_policies`,
         `tie_types`, `registry_version` and `catalogue_version`. Nothing in this
         service produces them: they are snapshotted from the versioned registry
         and tie catalogue, and the only code that assembles them today is
         `store/project.py`'s disk projection and `seed_dev.build_case_metadata`.
      2. `case_metadata` has no `name` column yet, so there is nowhere to put the
         field this route now accepts.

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
                "case_metadata.name does not exist yet — this route accepts a name "
                "and mints case_id itself, but there is no column to store it in",
                "case_metadata.measures / tolerance_policies / tie_types / "
                "registry_version / catalogue_version have no producer outside "
                "store/project.py and seed_dev.build_case_metadata",
            ],
            "resolved": [
                "F-02: p1 is now a callable stage (pipeline.db_runner.run_case)",
            ],
        },
    )
