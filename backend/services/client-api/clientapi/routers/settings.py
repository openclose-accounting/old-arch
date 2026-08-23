"""settings.py — the one resource that spans both databases.

Mirrors `frontend/lib/api/settings.ts`.

`name` is read from the control plane (`organizations.name`, routing
metadata) but not written here — Clerk owns the organization's name, and
`webhooks.py`'s `organization.updated` handler is the only writer, so this
route can't put it out of sync. `entity_type` / `country` / `client_notes`
live in the tenant database (`organization_metadata`, which has no name
column by design) and this route is where they're written. Joining the two
for reads is this route's job — `table2.md`'s "one identity table, not two"
merged the two *records*, not the two *databases*, and the frontend must not
learn that a control plane exists.
"""

from __future__ import annotations

import datetime as _dt

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..deps import Tenant, TenantDep

router = APIRouter(tags=["settings"])


def _settings_payload(t: Tenant) -> dict:
    profile = t.read.organization_profile() or {}
    ref = t.ref
    return {
        "organization": {
            "organization_id": ref.organization_id,
            "name": ref.name,                       # control plane
            "entity_type": profile.get("entity_type"),
            "country": profile.get("country"),
            "client_notes": profile.get("client_notes") or [],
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


@router.get("/settings")
def get_settings(t: Tenant = TenantDep):
    return _settings_payload(t)


class UpdateOrganization(BaseModel):
    entity_type: str | None = Field(default=None, min_length=1)
    country: str | None = Field(default=None, min_length=1)
    client_notes: list[str] | None = None


@router.patch("/settings/organization")
def update_organization(body: UpdateOrganization, t: Tenant = TenantDep):
    """Writes the tenant-owned profile fields. The organization's name isn't
    here — see the module docstring — so every field below lands in the same
    database and this can be a single write."""
    now = _dt.datetime.now(_dt.timezone.utc)

    tenant_fields = {
        k: v for k, v in (
            ("entity_type", body.entity_type),
            ("country", body.country),
            ("client_notes", body.client_notes),
        ) if v is not None
    }

    if tenant_fields:
        current = t.read.organization_profile()
        if current is None:
            raise HTTPException(
                status_code=409,
                detail="organization_metadata is missing; finish onboarding first",
            )
        # Read-modify-write through the port rather than a partial UPDATE: the
        # table is a `only_row` singleton and `Store.write` is an upsert of the
        # whole row, so sending only the changed columns would null the rest.
        t.store.write(
            "organization_metadata",
            {**current, **tenant_fields, "only_row": True, "updated_at": now},
            case_id=None,
            by_entity="system",
        )

    return _settings_payload(t)
