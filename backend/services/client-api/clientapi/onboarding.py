"""Onboarding status route — what `/organizations`' waiting screen polls.

Deliberately NOT case-scoped, unlike every other route in this app: onboarding
runs before the organization has a database, let alone a case. So nothing here
goes through `_case_dir` or `resolve.py` — it talks to the control plane via
`backend/store/onboarding.py`.

Provisioning itself is no longer triggered from here. Organizations are
created through Clerk's own `CreateOrganization` popup now, and
`routers/webhooks.py`'s `organization.created` handler is what claims the
organization and schedules `run_onboarding` — the same
claim-then-poll shape this endpoint's docstring used to describe, just
triggered by Clerk instead of a form submit. This route is left with exactly
the poll half:

    GET /onboarding/status          -> {status: absent|provisioning|ready|failed}
"""
from __future__ import annotations

from fastapi import APIRouter

from .deps import ensure_store_importable

router = APIRouter(prefix="/onboarding", tags=["onboarding"])


@router.get("/status")
def get_status(clerk_organization_id: str):
    """What `/organizations`' waiting screen polls. `absent` is a normal answer."""
    ensure_store_importable()
    from store import onboarding as onboarding_store

    return onboarding_store.onboarding_status(clerk_organization_id)
