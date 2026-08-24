"""onboarding.py — a signed-up human to a routable organization.

What `/onboarding` in the frontend calls. It sits on top of
`provision_organization.create_organization()` and adds the two things a wizard
needs that the CLI never did:

1. **An early marker.** `create_organization` writes nothing to the control plane
   until step 4, which is ~40s in — a poller watching for the organization would
   see "absent" for most of the run and could not tell "still working" from
   "never started". `start_onboarding()` therefore writes the `organizations` row
   and an `onboarding_started` event FIRST, and the long work follows.
   `organization_databases` cannot be pre-written for this: `neon_project_id` is
   `not null unique` and does not exist yet.

2. **Seeding the tenant database.** A provisioned project is empty. The first
   `users` row and the `organization_metadata` singleton are written here, in that
   order, because `organization_metadata.by_user_id` is an FK into `users`.

Status is read from `provisioning_events` rather than tracked in memory — the log
is the source and the `status` columns are its projection (`routing.md §
Control-plane schema`), so a restarted API still reports the truth.

WHAT THIS MODULE DOES NOT DECIDE: which Clerk field identifies an organization.
It takes `clerk_organization_id` from the caller and stores it in the column
`routing.py` already looks up (`T-04`).
"""

from __future__ import annotations

import os
import re
import threading
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row

from .provision_organization import (
    ProvisioningError,
    control_dsn,
    create_organization,
)
from .routing import Router

REPO_ROOT = Path(__file__).resolve().parents[2]

EVENT_STARTED = "onboarding_started"
EVENT_SEEDED = "onboarding_seeded"
EVENT_COMPLETE = "onboarding_complete"
EVENT_FAILED = "onboarding_failed"

# The first user of a new organization. `user_ref` is `usr-` + exactly 3 digits
# (`table2.md` id domains), so this is the format every later user follows.
FIRST_USER_ID = "usr-001"

_SLUG_STRIP = re.compile(r"[^a-z0-9]+")


# ---------------------------------------------------------------------------
# ids
# ---------------------------------------------------------------------------


def slug_organization_id(name: str) -> str:
    """"Wong & Partners Sdn Bhd" -> "organization-wong-partners-sdn-bhd".

    Must satisfy `provision_organization._ORGANIZATION_ID_RE`
    (`^organization-[a-z0-9][a-z0-9-]{0,40}$`), and it is also the Neon project
    name, so it stays lowercase and hyphenated.
    """
    slug = _SLUG_STRIP.sub("-", name.strip().lower()).strip("-")
    if not slug or not slug[0].isalnum():
        slug = f"org{slug}".strip("-")
    return f"organization-{slug[:40]}".rstrip("-")


def _unique_organization_id(conn, base: str) -> str:
    """`-2`, `-3`, … on collision. Two customers may legitimately share a name;
    the id is ours and only has to be unique, not meaningful."""
    candidate, n = base, 1
    while conn.execute(
        "SELECT 1 FROM organizations WHERE organization_id = %s", (candidate,)
    ).fetchone():
        n += 1
        suffix = f"-{n}"
        candidate = base[: 51 - len(suffix)] + suffix
    return candidate


# ---------------------------------------------------------------------------
# secrets
# ---------------------------------------------------------------------------


def write_secret(credential_ref: str, password: str) -> None:
    """Persist the new database's password under the name the control plane stores.

    DEV-GRADE ON PURPOSE, and the seam is the point: `routing.env_secret_resolver`
    reads secrets from the environment, so this sets the variable (for the running
    process, which needs it immediately to seed) and appends it to `.env` (so it
    survives a restart). Swapping in a real secret manager means replacing this one
    function and `Router(secret_resolver=…)` — nothing else knows where secrets live.

    The value is never printed, never logged, and never written to the control
    plane (`routing.md` T-03).
    """
    os.environ[credential_ref] = password

    env_path = REPO_ROOT / ".env"
    existing = env_path.read_text() if env_path.exists() else ""
    if any(line.startswith(f"{credential_ref}=") for line in existing.splitlines()):
        return
    prefix = "" if (not existing or existing.endswith("\n")) else "\n"
    with env_path.open("a") as fh:
        fh.write(f"{prefix}{credential_ref}={password}\n")


# ---------------------------------------------------------------------------
# the router, one per process
# ---------------------------------------------------------------------------

_router: Router | None = None
_router_lock = threading.Lock()


def router() -> Router:
    global _router
    with _router_lock:
        if _router is None:
            _router = Router(control_dsn())
        return _router


# ---------------------------------------------------------------------------
# step 1 — claim the organization, fast
# ---------------------------------------------------------------------------


def start_onboarding(*, clerk_organization_id: str, organization_name: str) -> str:
    """Register the organization and return its id. Returns in milliseconds.

    Idempotent on `clerk_organization_id`: a double-submit (or a retry after a
    failed provisioning run) resumes the same organization rather than minting a
    second one and stranding the first.
    """
    with psycopg.connect(control_dsn(), row_factory=dict_row) as conn:
        row = conn.execute(
            "SELECT organization_id FROM organizations WHERE clerk_organization_id = %s",
            (clerk_organization_id,),
        ).fetchone()
        if row:
            return row["organization_id"]

        organization_id = _unique_organization_id(conn, slug_organization_id(organization_name))
        conn.execute(
            "INSERT INTO organizations (organization_id, name, clerk_organization_id) "
            "VALUES (%s, %s, %s)",
            (organization_id, organization_name, clerk_organization_id),
        )
        conn.execute(
            "INSERT INTO provisioning_events (organization_id, event, detail) VALUES (%s,%s,%s)",
            (organization_id, EVENT_STARTED, psycopg.types.json.Jsonb(
                {"clerk_organization_id": clerk_organization_id})),
        )
        conn.commit()
        return organization_id


def _event(organization_id: str, event: str, detail: dict[str, Any]) -> None:
    with psycopg.connect(control_dsn()) as conn:
        conn.execute(
            "INSERT INTO provisioning_events (organization_id, event, detail) VALUES (%s,%s,%s)",
            (organization_id, event, psycopg.types.json.Jsonb(detail)),
        )
        conn.commit()


# ---------------------------------------------------------------------------
# step 2 — the long part
# ---------------------------------------------------------------------------


def run_onboarding(
    *,
    organization_id: str,
    organization_name: str,
    clerk_organization_id: str,
    clerk_user_id: str,
    email: str | None,
    first_name: str | None,
    last_name: str | None,
) -> None:
    """Provision the Neon project, then seed it. Tens of seconds — run it off the
    request thread.

    Every failure lands in `provisioning_events` as `onboarding_failed` before it
    is re-raised, so the wizard's poller can show the user something specific
    rather than spinning forever. `organization_databases.status` stays anything
    but `ready` on a failure, which is what keeps `routing.py` refusing to serve a
    half-built organization.
    """
    try:
        result = create_organization(
            organization_id=organization_id,
            name=organization_name,
            clerk_organization_id=clerk_organization_id,
            on_progress=lambda step, msg: _event(
                organization_id, "provisioning_progress", {"step": step, "message": msg}
            ),
        )

        if not result["ready"]:
            raise ProvisioningError(
                "migrations did not run — organization left 'pending' and unroutable"
            )

        write_secret(result["credential_ref"], result["password"])
        _seed(
            organization_id=organization_id,
            clerk_user_id=clerk_user_id,
            email=email,
            first_name=first_name,
            last_name=last_name,
        )
        _event(organization_id, EVENT_COMPLETE, {
            "neon_project_id": result["neon_project_id"],
            "schema_version": result["schema_version"],
        })
    except Exception as exc:
        # str(exc), not the traceback: a DSN or a psycopg error can carry the
        # password, and provisioning_events is a plain table anyone with control
        # plane access can read.
        _event(organization_id, EVENT_FAILED, {"error": type(exc).__name__,
                                               "message": str(exc)[:500]})
        raise


def _seed(
    *,
    organization_id: str,
    clerk_user_id: str,
    email: str | None,
    first_name: str | None,
    last_name: str | None,
) -> None:
    """The one row a new tenant database needs before anything else can be written:
    the human, so later `by_user_id` foreign keys (case creation among them) have
    something to point at.

    `organization_metadata` used to be seeded here too. It no longer exists —
    `entity_type` / `country` / `client_notes` moved to `case_metadata`
    (`notes/table2.md` § "One identity table, not two — resolved reversed"), and a
    case doesn't exist yet at onboarding time for those to attach to.
    """
    store = router().store_for(organization_id)

    # `users` is Bucket 1 — a projection of Clerk, and no entity may "write" it.
    # `ingest_raw` is the seam table2.md names for exactly this arrival.
    store.ingest_raw("users", {
        "clerk_user_id": clerk_user_id,
        "email": email,
        "first_name": first_name,
        "last_name": last_name,
    }, id=FIRST_USER_ID)

    _event(organization_id, EVENT_SEEDED, {"user_id": FIRST_USER_ID})


# ---------------------------------------------------------------------------
# status — what the wizard polls
# ---------------------------------------------------------------------------

_STATUS_SQL = """
    SELECT f.organization_id, f.name, f.status AS organization_status,
           d.status AS db_status, d.schema_version
      FROM organizations f
      LEFT JOIN organization_databases d USING (organization_id)
     WHERE f.clerk_organization_id = %s
"""

_LAST_EVENT_SQL = """
    SELECT event, detail FROM provisioning_events
     WHERE organization_id = %s ORDER BY seq DESC LIMIT 1
"""


def onboarding_status(clerk_organization_id: str) -> dict[str, Any]:
    """`absent` | `provisioning` | `ready` | `failed`, plus enough detail to show.

    `absent` is a real answer, not an error: it is what a user who has signed up
    but not finished the wizard looks like, and the frontend routes on it.
    """
    with psycopg.connect(control_dsn(), row_factory=dict_row) as conn:
        row = conn.execute(_STATUS_SQL, (clerk_organization_id,)).fetchone()
        if row is None:
            return {"status": "absent", "organization_id": None}
        last = conn.execute(_LAST_EVENT_SQL, (row["organization_id"],)).fetchone()

    if last and last["event"] == EVENT_FAILED:
        return {
            "status": "failed",
            "organization_id": row["organization_id"],
            "name": row["name"],
            "detail": (last["detail"] or {}).get("message"),
        }

    ready = row["organization_status"] == "active" and row["db_status"] == "ready"

    # `onboarding_complete` logged, yet not ready: `run_onboarding` doesn't
    # reach that event without `_seed()` having already resolved a ready
    # `organization_databases` row (it fails closed on `UnknownOrganization`
    # otherwise), so this state means the row existed and now doesn't —
    # something removed it after the fact, outside anything onboarding does.
    # Reporting "provisioning" here would poll forever for a run that already
    # finished; this is `failed` in every way that matters to a poller.
    if not ready and last and last["event"] == EVENT_COMPLETE:
        return {
            "status": "failed",
            "organization_id": row["organization_id"],
            "name": row["name"],
            "detail": (
                "Provisioning completed, but the organization's database is no "
                "longer registered. This isn't a step that can retry itself — "
                "the control plane's own record of it disappeared after the "
                "fact."
            ),
        }
    return {
        "status": "ready" if ready else "provisioning",
        "organization_id": row["organization_id"],
        "name": row["name"],
        "schema_version": row["schema_version"],
        "step": (last or {}).get("detail", {}).get("step") if last else None,
        "message": (last or {}).get("detail", {}).get("message") if last else None,
    }
