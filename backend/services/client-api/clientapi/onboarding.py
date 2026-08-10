"""Onboarding routes — the wizard at `/onboarding` talks to these three.

Deliberately NOT case-scoped, unlike every other route in this app: onboarding
runs before the organization has a database, let alone a case. So nothing here
goes through `_case_dir` or `resolve.py` — it talks to the control plane via
`backend/store/onboarding.py`.

The shape is claim-then-poll, because provisioning a Neon project takes tens of
seconds and `routing.py` refuses to serve an organization until it is `ready`:

    POST /onboarding/organizations   -> 202, {organization_id, status: provisioning}
    GET  /onboarding/status          -> {status: absent|provisioning|ready|failed}

TRUST: the caller supplies `clerk_organization_id` and `clerk_user_id`. This app
has no auth (`agent-task.md` v1), so those are taken at face value — the Next
server actions that call these routes are where the Clerk session is verified.
Once `proxy.ts` gates routes, this module should verify the Clerk JWT itself
rather than trust the body.
"""
from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, HTTPException
from pydantic import BaseModel, Field

from .deps import ensure_store_importable

router = APIRouter(prefix="/onboarding", tags=["onboarding"])


def _store_module():
    """Import `backend/store/onboarding.py`.

    Uses the shared bootstrap rather than its own copy. The copy this replaces
    walked up to the CASES root and appended `/backend` — correct only while the
    two roots were the same directory, which stopped being true when the case
    tree moved to `tests/fixtures/`. `ensure_store_importable` walks to the REPO
    root, which is what "where does `backend/` live" actually asks.
    """
    ensure_store_importable()
    from store import onboarding as onboarding_store

    return onboarding_store


class OnboardingRequest(BaseModel):
    # Clerk's ids, both verified by the caller (see module docstring).
    clerk_organization_id: str
    clerk_user_id: str
    # step 2 of the wizard — everything `organization_metadata` needs. `entity_type`
    # and `country` are `not null` with no default in the schema, which is why the
    # wizard asks for them rather than defaulting.
    organization_name: str = Field(min_length=1, max_length=120)
    entity_type: str = Field(min_length=1)
    country: str = Field(min_length=1)
    client_notes: list[str] = []
    # step 1 — copied into `users`. All three are nullable there because Clerk
    # types them nullable; a user may genuinely have no surname on file.
    email: str | None = None
    first_name: str | None = None
    last_name: str | None = None


@router.post("/organizations", status_code=202)
def create_organization(body: OnboardingRequest, background: BackgroundTasks):
    """Claim the organization now, provision it in the background.

    202, not 201: the organization exists after this call but is not yet routable.
    The client polls `/onboarding/status` until `ready`.
    """
    store = _store_module()
    try:
        organization_id = store.start_onboarding(
            clerk_organization_id=body.clerk_organization_id,
            organization_name=body.organization_name,
        )
    except Exception as exc:
        # The claim itself failing means the control plane is unreachable — a 500,
        # not a stuck poll.
        raise HTTPException(status_code=500, detail=f"could not register organization: {exc}")

    background.add_task(
        store.run_onboarding,
        organization_id=organization_id,
        organization_name=body.organization_name,
        clerk_organization_id=body.clerk_organization_id,
        entity_type=body.entity_type,
        country=body.country,
        client_notes=body.client_notes,
        clerk_user_id=body.clerk_user_id,
        email=body.email,
        first_name=body.first_name,
        last_name=body.last_name,
    )
    return {"organization_id": organization_id, "status": "provisioning"}


@router.get("/status")
def get_status(clerk_organization_id: str):
    """What the wizard's last screen polls. `absent` is a normal answer."""
    return _store_module().onboarding_status(clerk_organization_id)
