"""Onboarding routes — what `/organizations`' waiting screen and every page
gate talk to.

Deliberately NOT case-scoped, unlike every other route in this app: onboarding
runs before the organization has a database, let alone a case. So nothing here
goes through `deps.tenant` — it talks to the control plane via
`backend/store/onboarding.py`.

Organizations are created through Clerk's own `CreateOrganization` popup, and
`routers/webhooks.py`'s `organization.created` handler is what normally claims
the organization and schedules `run_onboarding`. Both halves live here:

    GET  /onboarding/status   -> {status: absent|provisioning|ready|failed}
    POST /onboarding/start    -> same shape; claims and schedules provisioning

`start` is the same claim the webhook makes (`start_provisioning`, shared), for
the two cases the webhook cannot cover: it never arrived (misconfigured signing
secret, a tunnel that was down) or the run it started failed. The claim in the
store makes calling it twice, or racing the webhook, a no-op.
"""
from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks
from pydantic import BaseModel

from .deps import ensure_store_importable
from .deps import router as get_router

router = APIRouter(prefix="/onboarding", tags=["onboarding"])


@router.get("/status")
def get_status(clerk_organization_id: str):
    """`absent` is a normal answer.

    Every gated page calls this on every navigation, so a ready organization
    is answered from `Router`'s resolved-route cache — the same lookup every
    case route already pays for, usually free — instead of opening a fresh
    connection to the control plane. Anything the router refuses falls through
    to the full status, which is what tells `provisioning` from `failed`.
    """
    ensure_store_importable()
    from store import onboarding as onboarding_store
    from store import routing as R

    try:
        ref = get_router().resolve_organization(clerk_organization_id)
    except R.RoutingError:
        return onboarding_store.onboarding_status(clerk_organization_id)
    return {
        "status": "ready",
        "organization_id": ref.organization_id,
        "name": ref.name,
        "schema_version": ref.schema_version,
    }


class StartBody(BaseModel):
    clerk_organization_id: str
    organization_name: str
    clerk_user_id: str
    email: str | None = None
    first_name: str | None = None
    last_name: str | None = None


@router.post("/start")
def start(body: StartBody, background: BackgroundTasks):
    """The waiting room's "try again". The Next server action behind it takes
    the organization and user from the verified Clerk session, never from the
    browser."""
    return start_provisioning(
        background,
        clerk_organization_id=body.clerk_organization_id,
        organization_name=body.organization_name,
        clerk_user_id=body.clerk_user_id,
        email=body.email,
        first_name=body.first_name,
        last_name=body.last_name,
    )


def start_provisioning(
    background: BackgroundTasks,
    *,
    clerk_organization_id: str,
    organization_name: str,
    clerk_user_id: str,
    email: str | None,
    first_name: str | None,
    last_name: str | None,
) -> dict:
    """Claim, then schedule — or report where things already stand.

    `claim_provisioning` is the guard, not a status check here: `run_onboarding`
    mints a Neon project, so deciding "nobody is running this" and recording
    "I am" must be one transaction. A redelivered webhook, a double click, or
    the webhook racing a retry all get `None` and a plain status report.
    """
    ensure_store_importable()
    from store import onboarding as onboarding_store

    organization_id = onboarding_store.claim_provisioning(
        clerk_organization_id=clerk_organization_id,
        organization_name=organization_name,
    )
    if organization_id is None:
        return onboarding_store.onboarding_status(clerk_organization_id)

    background.add_task(
        onboarding_store.run_onboarding,
        organization_id=organization_id,
        organization_name=organization_name,
        clerk_organization_id=clerk_organization_id,
        clerk_user_id=clerk_user_id,
        email=email,
        first_name=first_name,
        last_name=last_name,
    )
    return {"status": "provisioning", "organization_id": organization_id}
