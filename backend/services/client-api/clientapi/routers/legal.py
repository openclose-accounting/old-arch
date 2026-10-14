"""Legal document and acceptance routes.

The document route is non-tenant data and exposes only the current public
terms. Acceptance status and writes are tenant-scoped and require the same
member identity check as every other write route.
"""

from __future__ import annotations

from fastapi import APIRouter

from ..deps import ActorDep, Tenant, TenantDep
from ..legal_terms import TERMS_SHA256, TERMS_VERSION, terms_document

router = APIRouter(tags=["legal"])


@router.get("/legal/terms")
def get_terms_document():
    """Return the exact public document whose hash is recorded on acceptance."""
    return terms_document()


@router.get("/legal/terms/status")
def get_terms_status(t: Tenant = TenantDep, user_id: str = ActorDep):
    """Return whether this member accepted the current terms version and hash."""
    accepted = t.read.legal_terms_acceptance(
        user_id, terms_version=TERMS_VERSION, terms_sha256=TERMS_SHA256
    )
    return {
        "current_version": TERMS_VERSION,
        "current_sha256": TERMS_SHA256,
        "accepted": accepted is not None,
        "accepted_at": accepted["accepted_at"] if accepted else None,
        "accepted_version": accepted["terms_version"] if accepted else None,
    }


@router.post("/legal/terms/accept")
def accept_terms(t: Tenant = TenantDep, user_id: str = ActorDep):
    """Record this member's explicit acceptance of the current terms."""
    acceptance = t.store.record_legal_terms_acceptance(
        user_id,
        terms_version=TERMS_VERSION,
        terms_sha256=TERMS_SHA256,
        acceptance_method="explicit_checkbox",
    )
    return {
        "status": "accepted",
        "version": TERMS_VERSION,
        "sha256": TERMS_SHA256,
        "accepted_at": acceptance["accepted_at"],
    }
