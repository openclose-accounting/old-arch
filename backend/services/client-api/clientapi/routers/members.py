"""members.py — making sure the signed-in human has a `users` row.

Mirrors `frontend/lib/api/members.ts`.

The Clerk webhook is the primary way `users` is kept in step with Clerk, but
a webhook can be lost — a signing secret missing in dev, a tunnel that was
down, a retry schedule that gave up. Before this route, a member whose
`organizationMembership.created` never landed got a 403 from `deps.actor` on
every write, forever, with nothing that could ever write their row.

The frontend's page gate calls this once per member (cached on its side), so
the row exists before any write needs it. It is as trustworthy as the webhook:
the organization and user both come from a verified Clerk session — Clerk
itself saying "this user is a member of this organization" — relayed by the
only caller `require_internal_caller` admits.

Insert-if-missing only. Keeping an existing row current is `user.updated`'s job
(`webhooks.py`), so this costs one indexed read on the common path.
"""

from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

from ..deps import Tenant, TenantDep

router = APIRouter(tags=["members"])


class MemberProfile(BaseModel):
    email: str | None = None
    first_name: str | None = None
    last_name: str | None = None


def upsert_user(read, store, projected: dict) -> tuple[str, bool]:
    """Write one `users` row keyed on Clerk's id. Returns `(user_id, created)`.

    Clerk's id is the natural key; ours is the primary key. Look up first so a
    repeat UPDATES the existing row rather than minting a second `usr-NNN` for
    the same person — which would split one accountant's history across two ids
    without violating a single constraint.

    `users` is Bucket 1 — a projection of Clerk, and no entity may "write" it.
    `ingest_raw` is the seam a loader uses instead.
    """
    existing = read.user_by_clerk_id(projected["clerk_user_id"])
    user_id = existing["user_id"] if existing else f"usr-{read.next_user_number():03d}"
    store.ingest_raw("users", projected, id=user_id)
    return user_id, existing is None


@router.post("/members/me")
def ensure_me(
    body: MemberProfile,
    t: Tenant = TenantDep,
    x_clerk_user_id: str | None = Header(default=None, alias="X-Clerk-User-Id"),
):
    if not x_clerk_user_id:
        raise HTTPException(status_code=401, detail="no user in session")

    existing = t.read.user_by_clerk_id(x_clerk_user_id)
    if existing:
        return {"status": "exists", "user_id": existing["user_id"]}

    user_id, _ = upsert_user(t.read, t.store, {
        "clerk_user_id": x_clerk_user_id,
        "email": body.email,
        "first_name": body.first_name,
        "last_name": body.last_name,
    })
    return {"status": "created", "user_id": user_id}
