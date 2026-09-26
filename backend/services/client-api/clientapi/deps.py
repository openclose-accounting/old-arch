"""deps.py — how a request finds its organization's database.

This is the backend half of the frontend's `scopedFetch`, and it enforces the
same rule from the other side: **no resolved organization, no query.**

    X-Clerk-Organization-Id  ──▶  Router.resolve_organization  ──▶  (Store, ReadModel)

Why a header and not a path segment
-----------------------------------
The store is tenant-blind by construction: no artifact carries an
organization identifier, because by the time a `Store` method runs the connection
already points at exactly one organization. Putting the
organization in the URL would invite exactly the thing that design prevents — a
case query that names its own tenant, and therefore a case query that can name
someone else's.

Fail closed, and say which failure it was
-----------------------------------------
Organization routing and the no-fallback rule both land here, because
the failure mode this guards is serving one organization another organization's
data. Every refusal is a distinct status rather than a blanket 500, so the client
can tell "finish onboarding" from "come back in a minute" from "you are not in an
organization":

    no header               -> 401  the session has no organization
    UnknownOrganization     -> 404  signed in, but this organization was never provisioned
    OrganizationNotReady    -> 409  exists, not servable yet (provisioning, or suspended)
    SchemaBehind            -> 503  migration fan-out is mid-flight; serving would be wrong
    SecretMissing           -> 500  ours, not the caller's

Production has no default organization and no fallback connection. Local
single-database mode is an explicit development switch, so its synthetic route
is deliberate and never inferred from a missing header in production.

Why any of these headers can be believed
----------------------------------------
Every `X-Clerk-*` header is set by the Next server from a verified Clerk
session, and FastAPI takes them on trust. That is only sound if nothing BUT the
Next server can reach this service — so `require_internal_caller` makes it
true rather than hoping the network does: every route requires
`X-Internal-Token` to equal `CLIENT_API_SECRET`, a secret only the two servers
hold. A caller without it cannot forge an organization, a user, or `org:admin`.
"""

from __future__ import annotations

import hmac
import os
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

from fastapi import Depends, Header, HTTPException, Request

from .resolve import find_repo_root

# `store` lives in `backend/`, which is not on the path when uvicorn is started
# from the service directory. Done once here rather than repeated per module —
# `onboarding.py` and `recon_bridge.py` each grew their own copy of this dance,
# which is how they ended up disagreeing about which root they meant.
_PATH_LOCK = threading.Lock()
_PATH_READY = False


def load_env() -> None:
    """Load the repo-root .env through the shared configuration helper."""
    ensure_store_importable()
    from contracts.config import load_repo_env

    load_repo_env(find_repo_root() / ".env")


def ensure_store_importable() -> None:
    global _PATH_READY
    if _PATH_READY:
        return
    with _PATH_LOCK:
        if _PATH_READY:
            return
        backend = str(find_repo_root() / "backend")
        if backend not in sys.path:
            sys.path.insert(0, backend)
        _PATH_READY = True


load_env()


# ---------------------------------------------------------------------------
# the process-wide router
# ---------------------------------------------------------------------------

_ROUTER: Any = None
_ROUTER_LOCK = threading.Lock()


def _control_plane_dsn() -> str:
    dsn = os.environ.get("CONTROL_PLANE_DATABASE_URL")
    if not dsn:
        raise HTTPException(
            status_code=500,
            detail="CONTROL_PLANE_DATABASE_URL is not set; the API cannot route requests",
        )
    return dsn


def _single_database_enabled() -> bool:
    """Return whether this local process intentionally uses one Postgres database.

    This is an explicit development switch, not an implicit fallback. Production
    keeps the control-plane organization lookup and fails closed when routing is
    missing.
    """
    return os.environ.get("OPEN_CLOSE_SINGLE_DATABASE") == "1"


def _single_database_ref() -> Any:
    ensure_store_importable()
    from store.routing import single_database_ref_from_dsn

    organization_id = os.environ.get(
        "OPEN_CLOSE_DEV_ORGANIZATION_ID", "organization-dev"
    )
    return single_database_ref_from_dsn(
        _control_plane_dsn(),
        organization_id=organization_id,
        clerk_organization_id=organization_id,
    )


def router() -> Any:
    """One `Router` per process, created on first use.

    One, not one-per-request: it owns the control-plane pool and the per-organization
    pool registry, and rebuilding those per request would open a connection storm
    against every organization database the process has touched.
    """
    global _ROUTER
    if _ROUTER is not None:
        return _ROUTER
    with _ROUTER_LOCK:
        if _ROUTER is None:
            ensure_store_importable()
            from store.routing import Router

            route = _single_database_ref() if _single_database_enabled() else None
            _ROUTER = Router(_control_plane_dsn(), single_database_ref=route)
    return _ROUTER


def reset_router() -> None:
    """Drop the cached router. Tests only — production has exactly one lifetime."""
    global _ROUTER
    with _ROUTER_LOCK:
        if _ROUTER is not None:
            _ROUTER.close()
        _ROUTER = None


# ---------------------------------------------------------------------------
# who may call at all
# ---------------------------------------------------------------------------


def require_internal_caller(
    request: Request,
    x_internal_token: str | None = Header(
        default=None,
        alias="X-Internal-Token",
        description="Shared secret proving the caller is the Next server "
                    "(`CLIENT_API_SECRET`). Never sent to a browser.",
    ),
) -> None:
    """401 unless the request carries the shared secret. Installed app-wide in
    `api.py`, so no route can be added without it.

    Fails closed when the secret is unset — a 500 naming the variable, the same
    posture as `CONTROL_PLANE_DATABASE_URL` — rather than quietly accepting
    everyone, which is exactly the hole this closes.

    The liveness endpoint is the one deliberate exception: it reports only that
    this process can answer HTTP and must remain usable by a load balancer before
    the internal caller secret is configured. It does not read tenant data or
    claim database readiness.
    """
    if request.url.path == "/health":
        return

    expected = os.environ.get("CLIENT_API_SECRET")
    if not expected:
        raise HTTPException(
            status_code=500,
            detail="CLIENT_API_SECRET is not set; the API refuses every request "
                   "rather than trust unauthenticated identity headers",
        )
    if not x_internal_token or not hmac.compare_digest(x_internal_token, expected):
        raise HTTPException(status_code=401, detail="not an internal caller")


InternalCallerDep = Depends(require_internal_caller)


# ---------------------------------------------------------------------------
# the dependency
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Tenant:
    """One resolved organization, and the two ports bound to its database.

    Frozen, and carrying the ports rather than the ids to build them with: once a
    request has this, there is nothing left to decide about where its data lives.
    """

    organization_id: str
    ref: Any        # store.routing.OrganizationRef
    store: Any      # store.port.Store
    read: Any       # store.read_model.ReadModel


def tenant(
    x_clerk_organization_id: str | None = Header(
        default=None,
        alias="X-Clerk-Organization-Id",
        description="Clerk organization id. Set by the frontend's scopedFetch; "
                    "verified there against the Clerk session.",
    ),
) -> Iterator[Tenant]:
    """Resolve the caller's organization, or refuse.

    TRUST BOUNDARY, stated plainly: this header is believed. The frontend reads
    `orgId` from a verified Clerk session and attaches it in `scopedFetch`, so the
    verification happens there. What makes that safe is `require_internal_caller`:
    only the Next server holds the secret every request must carry.
    """
    if not x_clerk_organization_id and not _single_database_enabled():
        raise HTTPException(
            status_code=401,
            detail="no organization in session (X-Clerk-Organization-Id is required)",
        )

    ensure_store_importable()
    from store import routing as R

    r = router()
    try:
        lookup_id = x_clerk_organization_id or os.environ.get(
            "OPEN_CLOSE_DEV_ORGANIZATION_ID", "organization-dev"
        )
        ref = r.resolve_organization(lookup_id)
    except R.UnknownOrganization:
        raise HTTPException(
            status_code=404,
            detail=f"no organization for clerk organization {x_clerk_organization_id!r}",
        )
    except R.OrganizationNotReady as exc:
        # 409, not 503: the organization is a real thing in a state that will
        # change, and the wizard's poll is the intended response.
        raise HTTPException(
            status_code=409,
            detail={"error": "organization not ready", "status": exc.status, "where": exc.where},
        )
    except R.SchemaBehind as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except R.SecretMissing as exc:
        # This is a server configuration error. The response names the missing
        # secret without exposing its value.
        raise HTTPException(status_code=500, detail=str(exc))

    pool = r.pool_for(ref)
    from store.pg_store import pg_store_factory
    from store.read_model import pg_read_model_factory

    yield Tenant(
        organization_id=ref.organization_id,
        ref=ref,
        store=pg_store_factory(pool, ref),
        read=pg_read_model_factory(pool, ref),
    )


#: The annotation every case-scoped route uses. Named so a route reads
#: `t: Tenant = TenantDep` — short enough that adding it is never the
#: inconvenient option.
TenantDep = Depends(tenant)


# ---------------------------------------------------------------------------
# who is acting
# ---------------------------------------------------------------------------


def actor(
    t: Tenant = TenantDep,
    x_clerk_user_id: str | None = Header(
        default=None,
        alias="X-Clerk-User-Id",
        description="Clerk user id of the human making this request.",
    ),
) -> str:
    """The tenant `users.user_id` for the calling human.

    Required on writes, and only on writes. It lands in one of two places,
    depending on whether the row being written has a session:

      * session-scoped — `session_metadata.user_id`, stamped once when the
        session is created. `turns`, `questions` and the rest carry a
        `session_id` and no user column of their own, so the session is what
        attributes every row in the conversation.
      * everything else — `by_user_id` beside `by_entity`, under
        `check ((by_entity = 'human') = (by_user_id is not null))`, because
        there is no session to resolve through.

    Resolving here rather than at each call site means a new write endpoint
    cannot forget and discover it at insert time. It is still required on routes
    that write nothing with it — an unknown caller is a 403 whether or not their
    id ends up in a column.

    A Clerk user who is not in this organization's `users` table is a 403, not an
    auto-created row: `users` is populated by the Clerk webhook and by onboarding,
    and minting a row here would let any organization's session manufacture a
    member of this one.
    """
    if not x_clerk_user_id:
        raise HTTPException(
            status_code=401,
            detail="no user in session (X-Clerk-User-Id is required for writes)",
        )

    row = t.read.user_by_clerk_id(x_clerk_user_id)
    if row is None:
        raise HTTPException(
            status_code=403,
            detail=f"clerk user {x_clerk_user_id!r} is not a member of this organization",
        )
    return row["user_id"]


ActorDep = Depends(actor)


#: Cases known to exist, `(organization_id, case_id) -> expires_at`.
#:
#: `require_case` runs on nearly every route and costs a full round trip to the
#: tenant database — ~70ms against Neon — before the route's own query has run,
#: which on a page firing seven requests is most of a second spent asking a
#: question whose answer almost never changes.
#:
#: It cannot be folded into the routes' own queries, which is the obvious fix
#: and does not work here: a case with no files and a case that does not exist
#: both come back as `[]` from `list_files`, so the emptiness of a result is
#: exactly what cannot distinguish them. That is *why* this check exists as a
#: separate query, and the only way to remove it outright would be to rewrite
#: every `ReadModel` method to carry an existence marker.
#:
#: Two properties keep this cache from weakening what the check is for:
#:
#:  * KEYED BY ORGANIZATION. The failure this guards is one tenant learning
#:    another's case is real, so a cached "yes" is scoped to the organization it
#:    was proven in and can never answer for a different one.
#:  * POSITIVES ONLY. A miss is never cached, so a case created a moment ago is
#:    visible immediately, and every 404 path still hits the database.
#:
#: What it does cost: a case deleted elsewhere keeps answering 200-with-empty
#: instead of 404 for up to the TTL. Short, and the same tradeoff (with the same
#: reasoning) as `Router`'s route cache in `routing.py`.
CASE_TTL_SECONDS = 30.0

_CASE_CACHE: dict[tuple[str, str], float] = {}
_CASE_CACHE_LOCK = threading.Lock()


def forget_case(organization_id: str, case_id: str) -> None:
    """Drop a cached existence proof. Call after deleting a case, so the 404
    comes back at once rather than after `CASE_TTL_SECONDS`."""
    with _CASE_CACHE_LOCK:
        _CASE_CACHE.pop((organization_id, case_id), None)


def require_case(t: Tenant, case_id: str) -> None:
    """404 unless this case exists in THIS organization's database.

    The check is not redundant with the queries that follow. Without it, a case id
    belonging to another organization returns an empty list rather than a 404 —
    indistinguishable, from the client, from a case that exists and has no rows,
    and the closest this design comes to leaking that another tenant's case is
    real.
    """
    key = (t.organization_id, case_id)
    if CASE_TTL_SECONDS > 0:
        with _CASE_CACHE_LOCK:
            expires = _CASE_CACHE.get(key)
        if expires is not None and expires > time.monotonic():
            return

    if not t.store.exists("case_metadata", case_id=case_id):
        raise HTTPException(status_code=404, detail=f"no such case: {case_id!r}")

    if CASE_TTL_SECONDS > 0:
        with _CASE_CACHE_LOCK:
            _CASE_CACHE[key] = time.monotonic() + CASE_TTL_SECONDS


def require_admin(
    x_clerk_org_role: str | None = Header(
        default=None,
        alias="X-Clerk-Org-Role",
        description="Clerk role of the human making this request, in their active "
                    "organization — 'org:admin' or 'org:member'.",
    ),
) -> None:
    """403 unless the caller is `org:admin` in Clerk.

    TRUST BOUNDARY, same posture as `X-Clerk-Organization-Id` and
    `X-Clerk-User-Id` above: this header is believed because
    `app/case/[id]/actions.ts`'s `deleteCase` reads `auth().orgRole` from a
    verified Clerk session before ever attaching it. Clerk itself is the
    source of the role — nothing in this database stores or derives it — so
    there is no independent check to run here beyond trusting the one place
    that already checked. `require_internal_caller` is what guarantees that
    place is the only caller; see the module docstring.

    Gate routes with this, not a manual `if` in the route body: a check that
    is easy to forget on the next admin-only route is a check that will be.
    """
    if x_clerk_org_role != "org:admin":
        raise HTTPException(status_code=403, detail="organization admin required")


RequireAdminDep = Depends(require_admin)
