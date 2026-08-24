"""webhooks.py — Clerk facts landing in our own storage.

Three things, not two:

1. `users` in the TENANT database (`table2.md` B1). Not an auth table — it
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
`CLERK_WEBHOOK_SIGNING_SECRET` — which is the trust boundary for this route, the
same posture `onboarding.py` documents for its two Clerk ids.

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

router = APIRouter(tags=["webhooks"])

#: Events that carry a full user payload we can project.
_USER_EVENTS = {"user.created", "user.updated"}
#: Events that carry `public_user_data` — the only ones Clerk sends WITH an
#: organization attached, and therefore the only ones the Next handler forwards.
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
    "organization.deleted",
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
    """Claim the organization and schedule provisioning — the webhook
    equivalent of what `/onboarding/organizations` used to do for the wizard.

    Guarded on `onboarding_status` rather than the plain `start_onboarding`
    idempotency, because `start_onboarding` alone isn't enough here: it
    resumes safely, but `run_onboarding` is NOT safe to schedule twice — a
    second call mints a second Neon project. `absent` is the one status that
    means provisioning has never been kicked off for this Clerk organization;
    anything else (a webhook redelivery after a timeout, most likely) is a
    no-op report of where things already stand.
    """
    from store import onboarding as onboarding_store

    status = onboarding_store.onboarding_status(event.clerk_organization_id)
    if status["status"] != "absent":
        return status

    name = event.data.get("name") or "Untitled organization"
    created_by = event.data.get("created_by")
    if not created_by:
        raise HTTPException(status_code=422, detail="organization.created carries no created_by")

    organization_id = onboarding_store.start_onboarding(
        clerk_organization_id=event.clerk_organization_id,
        organization_name=name,
    )
    background.add_task(
        onboarding_store.run_onboarding,
        organization_id=organization_id,
        organization_name=name,
        clerk_organization_id=event.clerk_organization_id,
        clerk_user_id=created_by,
        email=None,
        first_name=None,
        last_name=None,
    )
    return {"status": "provisioning", "organization_id": organization_id}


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

    if event.type in _IGNORED_EVENTS:
        return {"status": "ignored", "reason": _IGNORED_REASON}

    projected = _projection(event)
    if projected is None:
        return {"status": "ignored", "reason": f"unhandled event type {event.type!r}"}
    if not projected["clerk_user_id"]:
        raise HTTPException(status_code=422, detail="event carries no clerk user id")

    organization_id = ref.organization_id
    read = r.read_model_for(organization_id)
    store = r.store_for(organization_id)

    # Clerk's id is the natural key; ours is the primary key. Look up first so a
    # repeat event UPDATES the existing row rather than minting a second
    # `usr-NNN` for the same person — which would split one accountant's history
    # across two ids without violating a single constraint.
    existing = read.user_by_clerk_id(projected["clerk_user_id"])
    user_id = existing["user_id"] if existing else f"usr-{read.next_user_number():03d}"

    store.ingest_raw("users", projected, id=user_id)
    return {
        "status": "updated" if existing else "created",
        "user_id": user_id,
        "organization_id": organization_id,
    }
