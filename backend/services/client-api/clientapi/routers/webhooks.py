"""webhooks.py — Clerk facts landing in our own storage.

Three things, not two:

1. `users` in the TENANT database (`organization.sql` B1). Not an auth table — it
   keeps the rows `by_user_id` points at in step with the identity provider.
   Without it, a name changed in Clerk never reaches the database, and a
   second member invited to an organization has no row for any
   human-authored record to reference.
2. `organizations.name` in the CONTROL PLANE. Clerk owns the organization's
   name — nothing in this app writes it any other way (`settings.py` has no
   name field) — so `organization.updated` is what keeps the control plane's
   copy from silently drifting out of sync with it.
3. Provisioning itself. Organizations are created through Clerk's own
   `CreateOrganization` popup now (`select-organization/page.tsx`), not a
   form in this app — Clerk collects name and logo, nothing else, so
   `organization.created` is the only signal this backend gets that a new
   organization exists and needs a Neon database. Nothing case-specific
   (`entity_type`/`country`/`client_notes`) is seeded here — those live on
   `case_metadata` now, one row per case, collected when a case is created.

Nothing here authenticates anybody.

Not tenant-scoped by header
---------------------------
Every other case route takes `X-Clerk-Organization-Id` from a verified browser
session. This one cannot: the caller is Clerk, via the Next handler at
`frontend/app/api/webhooks/clerk/route.ts`, and the organization arrives in the
BODY. Signature verification happens there — `verifyWebhook` against
`CLERK_WEBHOOK_SIGNING_SECRET` — and `deps.require_internal_caller` guarantees
that handler is the only thing that can reach this route.

`user.*` events carry no organization of their own. The Next handler looks up
the user's memberships in Clerk and forwards the event once per organization,
so a name edited in Settings reaches every tenant database that user is in.

Bucket 1, so `ingest_raw`
-------------------------
No entity may "write" B1; the entity ban is absolute. `ingest_raw` is the seam a
loader uses instead, and `users` arrives through it for the same reason a
workbook does: the source is outside the system.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException
from pydantic import BaseModel

from ..deps import ensure_store_importable
from ..deps import router as get_router
from ..onboarding import start_provisioning
from .members import upsert_user

router = APIRouter(tags=["webhooks"])

#: Events that carry a full user payload we can project. Fanned out per
#: organization by the Next handler — Clerk sends them with none attached.
_USER_EVENTS = {"user.created", "user.updated"}
#: Events that carry `public_user_data` and their own organization.
_MEMBERSHIP_EVENTS = {
    "organizationMembership.created",
    "organizationMembership.updated",
}
#: Clerk is the only place an organization's name is edited (`settings.py`
#: dropped its own name field for exactly this reason); this keeps the control
#: plane's copy from drifting out from under it.
_ORGANIZATION_EVENTS = {"organization.updated"}
#: Acknowledged and deliberately ignored — see `_IGNORED_REASON`.
_IGNORED_EVENTS = {
    "organizationMembership.deleted",
    "user.deleted",
}

_IGNORED_REASON = (
    "users rows are never deleted: every by_user_id in the database is a foreign "
    "key into this table, so removing one would orphan the audit trail it exists "
    "to support. There is no soft-delete column either — membership is Clerk's "
    "fact, not the tenant database's."
)


class ClerkEvent(BaseModel):
    clerk_organization_id: str
    type: str
    data: dict[str, Any]
    #: `organization.created` only: the creator's profile, looked up from Clerk
    #: by the Next handler. The event itself carries just `created_by`, and
    #: without this the first member was seeded with a null name and email
    #: until a membership event happened to be redelivered.
    creator: dict[str, Any] | None = None


def _primary_email(data: dict) -> str | None:
    """Clerk sends every address plus a pointer at the primary one.

    Falls back to the first address rather than null when the pointer is absent:
    an account always has at least one address at this point, and `users.email` is
    `unique` but nullable, so a null is a real value meaning "none on file".
    """
    addresses = data.get("email_addresses") or []
    primary_id = data.get("primary_email_address_id")
    for a in addresses:
        if a.get("id") == primary_id:
            return a.get("email_address")
    return addresses[0].get("email_address") if addresses else None


def _projection(event: ClerkEvent) -> dict | None:
    """The Clerk event -> the columns `users` holds. `None` = not projectable."""
    d = event.data
    if event.type in _USER_EVENTS:
        return {
            "clerk_user_id": d.get("id"),
            "email": _primary_email(d),
            "first_name": d.get("first_name"),
            "last_name": d.get("last_name"),
        }
    if event.type in _MEMBERSHIP_EVENTS:
        # A membership event carries a REDUCED user record. `identifier` is the
        # email; there is no `email_addresses` array on this shape.
        pud = d.get("public_user_data") or {}
        return {
            "clerk_user_id": pud.get("user_id"),
            "email": pud.get("identifier"),
            "first_name": pud.get("first_name"),
            "last_name": pud.get("last_name"),
        }
    return None


def _handle_organization_created(event: ClerkEvent, background: BackgroundTasks) -> dict:
    """Claim the organization and schedule provisioning.

    `start_provisioning` is shared with the waiting room's "try again"
    (`onboarding.py`), and the claim inside it is what makes a redelivered
    webhook — or one racing a retry — a no-op report of where things already
    stand, rather than a second Neon project.
    """
    name = event.data.get("name") or "Untitled organization"
    created_by = event.data.get("created_by")
    if not created_by:
        raise HTTPException(status_code=422, detail="organization.created carries no created_by")

    creator = event.creator or {}
    return start_provisioning(
        background,
        clerk_organization_id=event.clerk_organization_id,
        organization_name=name,
        clerk_user_id=created_by,
        email=creator.get("email"),
        first_name=creator.get("first_name"),
        last_name=creator.get("last_name"),
    )


@router.post("/webhooks/clerk")
def clerk_webhook(event: ClerkEvent, background: BackgroundTasks):
    # Imported here, not at module scope, because `backend/` reaches `sys.path`
    # at runtime. Asked for explicitly rather than relying on `get_router()`
    # having done it as a side effect — that coupling breaks the moment anything
    # supplies its own router, which is exactly what the tests do.
    ensure_store_importable()

    if event.type == "organization.created":
        return _handle_organization_created(event, background)

    r = get_router()
    from store import routing as R

    try:
        ref = r.resolve_organization(event.clerk_organization_id)
    except R.UnknownOrganization:
        # 202, not 404. This fires between sign-up and onboarding, when the
        # organization genuinely has no database yet — and a 4xx would make Clerk
        # retry an event that can never succeed.
        return {"status": "ignored", "reason": "organization not provisioned"}
    except R.OrganizationNotReady:
        # 503 so Clerk DOES retry: provisioning finishes in seconds, and dropping
        # the event would leave the member permanently absent.
        raise HTTPException(status_code=503, detail="organization not ready; retry")

    if event.type in _ORGANIZATION_EVENTS:
        name = event.data.get("name")
        if name:
            with r._control_pool.connection() as conn:
                conn.execute(
                    "update organizations set name = %s where organization_id = %s",
                    (name, ref.organization_id),
                )
                conn.commit()
            # `Router` caches resolved routes for `organization_ttl` seconds,
            # and `name` is a field on the cached `OrganizationRef` — without
            # this the rename is invisible to every request for that window,
            # which is the exact staleness the cache's docstring says callers
            # that change routing facts are responsible for correcting.
            r.invalidate_organization(ref)
        return {"status": "updated", "organization_id": ref.organization_id}

    if event.type == "organization.deleted":
        # SOFT delete — never DELETE the row or touch the tenant database.
        # `delete-organization.tsx` only ever deletes the CLERK organization;
        # this is the other half, catching that fact so a deleted org stops
        # being routable and stops appearing anywhere in onboarding_status()
        # (it now reads exactly like one that never existed), while the Neon
        # project and everything in it survive for manual cleanup
        # (`provision_organization.py destroy`) — the same reasoning
        # `delete-organization.tsx`'s own comment gives for why records
        # outlive the workspace.
        with r._control_pool.connection() as conn:
            conn.execute(
                "update organizations set status = 'deleted' where organization_id = %s",
                (ref.organization_id,),
            )
            conn.commit()
        r.invalidate_organization(ref)
        return {"status": "deleted", "organization_id": ref.organization_id}

    if event.type in _IGNORED_EVENTS:
        return {"status": "ignored", "reason": _IGNORED_REASON}

    projected = _projection(event)
    if projected is None:
        return {"status": "ignored", "reason": f"unhandled event type {event.type!r}"}
    if not projected["clerk_user_id"]:
        raise HTTPException(status_code=422, detail="event carries no clerk user id")

    organization_id = ref.organization_id
    user_id, created = upsert_user(
        r.read_model_for(organization_id), r.store_for(organization_id), projected
    )
    return {
        "status": "created" if created else "updated",
        "user_id": user_id,
        "organization_id": organization_id,
    }
