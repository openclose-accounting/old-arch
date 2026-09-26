"""cases.py — the case list, one case, and its sessions.

Mirrors `frontend/lib/api/cases.ts`.
"""

from __future__ import annotations

import datetime as _dt

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..deps import (
    ActorDep,
    RequireAdminDep,
    Tenant,
    TenantDep,
    forget_case,
    require_case,
)

router = APIRouter(tags=["cases"])


@router.get("/cases")
def list_cases(t: Tenant = TenantDep):
    """Every case in the resolved organization.

    No organization appears in this path, and none is accepted as a parameter —
    the connection already points at exactly one organization database. That is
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


class RenameSession(BaseModel):
    title: str = Field(min_length=1, max_length=200)


@router.patch("/cases/{case_id}/sessions/{session_id}")
def rename_session(
    case_id: str, session_id: str, body: RenameSession,
    t: Tenant = TenantDep, _actor: str = ActorDep,
):
    """Change one session's label — never admin-gated, unlike `rename_case`:
    this is a member's own conversation, not a record every other member
    reads. `ActorDep` still runs, same posture as `post_turn` — it is what
    refuses a caller who is not a member of this organization, whether or
    not the id lands in a column here.

    Also what a person reaches for to override an auto-generated title
    (`orch/run.py`'s `_maybe_title_session`) they don't like — that function
    checks the CURRENT title against its own defaults before ever writing,
    so a title set here, through this route, is exactly as untouchable to it
    afterward as one set by hand always was.
    """
    require_case(t, case_id)
    if not t.store.exists("session_metadata", case_id=case_id, session=session_id):
        raise HTTPException(status_code=404, detail=f"no such session: {session_id!r}")
    t.store.rename_session(case_id, session_id, body.title)
    return {"session_id": session_id, "title": body.title}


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
    # The client this case is about — required, unlike period below: an opener
    # rarely knows a workbook's date range up front, but essentially always
    # knows who the client is. Moved here from a singleton `organization_metadata`
    # row (`backend/store/schema/organization.sql` § "One identity table, not two — resolved reversed")
    # because a tenant database holds many cases across many clients, not one;
    # the DB column stays nullable regardless, for the cases (literally) that
    # predate this column and have no correct value to backfill.
    entity_type: str = Field(min_length=1)
    country: str = Field(min_length=1)
    client_notes: list[str] = Field(default_factory=list)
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


@router.post("/cases", status_code=201)
def create_case(body: NewCase, t: Tenant = TenantDep):
    """Mint a `case_id` and write the one row a case IS: `case_metadata`.

    This was a 501 until both of the gaps it named were closed, and the docstring
    keeps them written down because the shape of the route follows from them:

      1. `case_metadata.name` now exists (2026-08-11 adhoc migration), so the
         `name` this route has always accepted has somewhere to go.
      2. The config-derived `not null` columns now have a producer outside
         `seed_dev`: `contracts.config.case_metadata_config`. That is the same
         function `seed_dev.build_case_metadata` calls, deliberately — a seeded
         case and a created one must snapshot the registry by one code path, or
         the two drift and only a recon run finds out.

    The old blocker was that the spreadsheet pipeline only ran as a command-line script. That blocker was already gone:
    `pipeline.db_runner.run_case` is a callable stage. p1 is still NOT kicked
    here, because there is nothing to run it over — see `files` below.

    `by_entity="system"`, not the requesting user, and that is the schema's call
    rather than a shortcut: `case_metadata`'s `writable_by` is `('system',)`
    (`layout.py:75`) and its `case_metadata_by_entity_actor` check ties
    `by_user_id` to `by_entity = 'human'`. Who opened a case is recorded by the
    sessions and turns on it, not by the case row.
    """
    # Declared filenames are not workbooks. Bytes reach the system through p1
    # (`put_workbook`), and this service has no upload route yet — so accepting a
    # `files` list here would return 201 for a case whose files silently do not
    # exist. Refusing names the missing piece instead; `files: []` and `null`
    # (the form's default now that workbooks are optional) both pass.
    if body.files:
        raise HTTPException(
            status_code=501,
            detail={
                "error": "workbook upload is not implemented",
                "blocked_on": [
                    "client-api has no multipart upload route — file BYTES have no way "
                    "in, and case_workbooks/file_profiles rows are written by "
                    "pipeline.db_runner.put_workbook from real bytes, never from a "
                    "declared filename",
                ],
                "workaround": "create the case with no files; upload is a separate step",
            },
        )

    # Imported here, not at module scope: `backend/` only reaches sys.path when `deps`
    # runs `ensure_store_importable()`, which is after this module is imported. Same
    # reason `create_session`'s siblings defer their `store` imports.
    from contracts.config import (  # noqa: PLC0415
        ConfigError,
        case_metadata_config,
    )

    try:
        config = case_metadata_config(mode=body.mode)
    except ConfigError as exc:
        # A bad `mode` lands here (no registry declares it) alongside a genuinely
        # broken install. 400 rather than 500: the enum is the caller's to get right.
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    # `case-NNN`, minted — never the name, never anything the caller sent. See `NewCase`.
    case_id = f"case-{t.read.next_case_number():03d}"
    t.store.write(
        "case_metadata",
        {
            "case_id": case_id,
            "name": body.name,
            "mode": body.mode,
            "entity_type": body.entity_type,
            "country": body.country,
            "client_notes": body.client_notes,
            **config,
            # Nullable and both-or-neither since the 2026-08-11 migration; the form no
            # longer asks, so these are almost always None. `case_prep.dims` handles it.
            "period_start": body.period_start,
            "period_end": body.period_end,
        },
        case_id=case_id,
        by_entity="system",
    )
    return {"case_id": case_id}


class RenameCase(BaseModel):
    name: str = Field(min_length=1, max_length=200)


@router.patch("/cases/{case_id}")
def rename_case(
    case_id: str, body: RenameCase, t: Tenant = TenantDep, _admin: None = RequireAdminDep,
):
    """Change the case's label. Admin-only, same posture as `delete_case` —
    a rename is a smaller edit than a delete, but it is still an edit to a
    record every other member reads, not something the person opening a
    workbook should be doing by accident."""
    require_case(t, case_id)
    t.store.rename_case(case_id, body.name)
    return {"case_id": case_id, "name": body.name}


@router.delete("/cases/{case_id}", status_code=204)
def delete_case(case_id: str, t: Tenant = TenantDep, _admin: None = RequireAdminDep):
    """Delete the case and everything under it. Irreversible.

    `RequireAdminDep` runs before the body, so a non-admin gets 403 without
    this route ever touching the database — the frontend's own `deleteCase`
    action checks the same thing first, but that check is UX, not the
    boundary; this one is.

    `require_case` first, not just a bare delete, so a case belonging to
    another organization (or one that never existed) 404s rather than
    reporting success for a delete that deleted nothing — `PgStore.delete_case`
    would happily return `False` for either, but 204-for-nothing-happened is
    exactly the silent-success shape the no-fallback rule bans.
    """
    require_case(t, case_id)
    t.store.delete_case(case_id)
    # `require_case` caches existence proofs for `CASE_TTL_SECONDS`; without
    # this the case it just deleted keeps answering 200-with-nothing for that
    # window instead of 404.
    forget_case(t.organization_id, case_id)
