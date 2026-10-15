"""settings.py — the organization's read-only profile.

Mirrors `frontend/lib/api/settings.ts`.

`name` is read from the control plane (`organizations.name`, routing
metadata) — Clerk owns it, and `webhooks.py`'s `organization.updated` handler
is the only writer, so nothing here needs to write it either. There is
nothing else to show at the organization level any more: `entity_type` /
`country` / `client_notes` moved to `case_metadata` (`backend/store/schema/organization.sql` §
"One identity table, not two — resolved reversed") — a case's own creation
flow is where those are collected and edited now, not this route.
"""

from __future__ import annotations

from fastapi import APIRouter

from ..deps import Tenant, TenantDep

router = APIRouter(tags=["settings"])


@router.get("/settings")
def get_settings(t: Tenant = TenantDep):
    ref = t.ref
    return {
        "organization": {
            "organization_id": ref.organization_id,
            "name": ref.name,
        },
        "members": t.read.list_members(),
        "health": {
            "schema_version": ref.schema_version,
            "db_status": ref.db_status,
            "region_id": ref.region_id,
            # Not in `OrganizationRef` — it is provisioning history, not routing
            # facts, and `routing.py` deliberately carries only what is needed to
            # reach the database. Null until something needs it enough to widen
            # that query.
            "provisioned_at": None,
        },
    }
