"""onboarding.py — a signed-up human to a routable organization.

What `/onboarding` in the frontend calls. It sits on top of
`provision_organization.create_organization()` and adds the two things a wizard
needs that the CLI never did:

1. **An early marker.** `create_organization` writes nothing to the control plane
   until step 4, which is ~40s in — a poller watching for the organization would
   see "absent" for most of the run and could not tell "still working" from
   "never started". `claim_provisioning()` therefore writes the `organizations`
   row and an `onboarding_started` event FIRST, and the long work follows. It is
   also the only door to a retry, so a Neon project is never minted twice.
   `organization_databases` cannot be pre-written for this: `neon_project_id` is
   `not null unique` and does not exist yet.

2. **Seeding the tenant database.** A provisioned project is empty. The first
   `users` row and the `organization_metadata` singleton are written here, in that
   order, because `organization_metadata.by_user_id` is an FK into `users`.

Status is read from `provisioning_events` rather than tracked in memory. The
The event log is the source of truth, and the `status` columns are its projection,
so a restarted API still reports the current state.

WHAT THIS MODULE DOES NOT DECIDE: which Clerk field identifies an organization.
It takes `clerk_organization_id` from the caller and stores it in the column
`routing.py` already looks up the `clerk_organization_id` column.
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
EVENT_RETRY = "onboarding_retry"
EVENT_SEEDED = "onboarding_seeded"
EVENT_COMPLETE = "onboarding_complete"
EVENT_FAILED = "onboarding_failed"

# A run that has logged nothing for this long is dead, not slow. `run_onboarding`
# runs as a FastAPI background task, so it dies with its process — and
# `make client-api` reloads on every edit under `store/`, `harness/`, … — which
# leaves the log ending on a progress event that nothing will ever follow. Every
# step reports progress, and the slowest (neonctl creating a project) takes well
# under a minute, so ten minutes of silence is unambiguous.
STALE_AFTER_SECONDS = 600

# The first user of a new organization. `user_ref` is `usr-` + exactly 3 digits
# (`organization.sql` id domains), so this is the format every later user follows.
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
    control plane.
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


def claim_provisioning(*, clerk_organization_id: str, organization_name: str) -> str | None:
    """Take the right to run `run_onboarding` for this organization, or refuse.

    Returns the organization id when the caller now owns a run, `None` when
    one is already underway or finished. Milliseconds either way.

    This is a CLAIM, not a lookup, because `run_onboarding` is not safe to
    schedule twice: every run mints a Neon project. Two callers can legitimately
    race here — Clerk's `organization.created` webhook and the waiting room's
    "try again" — so the decision and its record happen in one transaction:

      * never seen      -> insert the organization + `onboarding_started`.
                           A concurrent insert loses on the UNIQUE
                           `clerk_organization_id` and gets `None`.
      * last run failed  -> `onboarding_retry`, under `FOR UPDATE` on the
        or went stale      organization row, so a second retry blocks until
                           this one has committed and then sees a live run.
      * anything else   -> `None`.
    """
    with psycopg.connect(control_dsn(), row_factory=dict_row) as conn:
        row = conn.execute(
            "SELECT organization_id FROM organizations WHERE clerk_organization_id = %s "
            "FOR UPDATE",
            (clerk_organization_id,),
        ).fetchone()

        if row is None:
            organization_id = _unique_organization_id(conn, slug_organization_id(organization_name))
            try:
                conn.execute(
                    "INSERT INTO organizations (organization_id, name, clerk_organization_id) "
                    "VALUES (%s, %s, %s)",
                    (organization_id, organization_name, clerk_organization_id),
                )
            except psycopg.errors.UniqueViolation:
                conn.rollback()
                claimed = conn.execute(
                    "SELECT 1 FROM organizations WHERE clerk_organization_id = %s",
                    (clerk_organization_id,),
                ).fetchone()
                if claimed:
                    return None     # the other caller won; its run is the run
                raise               # a slug collision, not a race — ours to see
            conn.execute(
                "INSERT INTO provisioning_events (organization_id, event, detail) VALUES (%s,%s,%s)",
                (organization_id, EVENT_STARTED, psycopg.types.json.Jsonb(
                    {"clerk_organization_id": clerk_organization_id})),
            )
            conn.commit()
            return organization_id

        organization_id = row["organization_id"]
        status = _status_row(conn, clerk_organization_id)
        if status["status"] != "failed" or not status.get("retryable"):
            conn.rollback()
            return None

        # A failed run that got as far as creating a Neon project, but not as
        # far as `ready`, leaves that project behind: the retry creates another
        # (`run_onboarding` only skips creation once the database is ready).
        # Recorded on the event so it can be found and deleted rather than
        # billed forever.
        orphan = None if status["_db_status"] == "ready" else conn.execute(
            "SELECT detail->>'neon_project_id' AS id FROM provisioning_events "
            "WHERE organization_id = %s AND event = 'project_created' "
            "ORDER BY seq DESC LIMIT 1",
            (organization_id,),
        ).fetchone()
        conn.execute(
            "INSERT INTO provisioning_events (organization_id, event, detail) VALUES (%s,%s,%s)",
            (organization_id, EVENT_RETRY, psycopg.types.json.Jsonb({
                "previous_error": status.get("detail"),
                "previous_neon_project_id": orphan["id"] if orphan else None,
            })),
        )
        conn.commit()
        return organization_id


def _database_ready(organization_id: str) -> bool:
    with psycopg.connect(control_dsn()) as conn:
        row = conn.execute(
            "SELECT status FROM organization_databases WHERE organization_id = %s",
            (organization_id,),
        ).fetchone()
    return bool(row and row[0] == "ready")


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
        # A retry whose earlier run already reached `ready` failed after the
        # expensive part — in seeding, most likely. Creating the project again
        # would orphan a working database and mint a new password for nothing;
        # only the seed needs redoing.
        if _database_ready(organization_id):
            _event(organization_id, "provisioning_progress",
                   {"step": 5, "message": "database already provisioned — seeding"})
            done: dict[str, Any] = {"resumed": True}
        else:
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
            done = {
                "neon_project_id": result["neon_project_id"],
                "schema_version": result["schema_version"],
            }

        _seed(
            organization_id=organization_id,
            clerk_user_id=clerk_user_id,
            email=email,
            first_name=first_name,
            last_name=last_name,
        )
        _event(organization_id, EVENT_COMPLETE, done)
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
    (`backend/store/schema/organization.sql` § "One identity table, not two — resolved reversed"), and a
    case doesn't exist yet at onboarding time for those to attach to.
    """
    store = router().store_for(organization_id)
    read = router().read_model_for(organization_id)

    # Keyed on Clerk's id, not hard-coded to `FIRST_USER_ID`: on a retry the
    # database can already hold users — this same person from the failed run,
    # or a member whose row the frontend's `ensureMember` wrote in the meantime.
    # Writing `usr-001` blind would re-point that member's row at this person.
    # On a fresh database the allocator yields `FIRST_USER_ID` anyway.
    existing = read.user_by_clerk_id(clerk_user_id)
    user_id = existing["user_id"] if existing else f"usr-{read.next_user_number():03d}"

    # `users` is Bucket 1 — a projection of Clerk, and no entity may "write" it.
    # `ingest_raw` is the seam organization.sql names for exactly this arrival.
    store.ingest_raw("users", {
        "clerk_user_id": clerk_user_id,
        "email": email,
        "first_name": first_name,
        "last_name": last_name,
    }, id=user_id)

    _event(organization_id, EVENT_SEEDED, {"user_id": user_id})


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
    SELECT event, detail,
           now() - created_at > make_interval(secs => %s) AS stale
      FROM provisioning_events
     WHERE organization_id = %s ORDER BY seq DESC LIMIT 1
"""

# The progress bar's step comes from the latest PROGRESS event, not the latest
# event: `marked_ready` / `onboarding_seeded` carry no step, and reading one of
# those as "step 0" sent the bar back to empty just before it finished.
_LAST_PROGRESS_SQL = """
    SELECT detail FROM provisioning_events
     WHERE organization_id = %s AND event = 'provisioning_progress'
     ORDER BY seq DESC LIMIT 1
"""


def onboarding_status(clerk_organization_id: str) -> dict[str, Any]:
    """`absent` | `provisioning` | `ready` | `failed`, plus enough detail to show.

    `absent` is a real answer, not an error: it is what a user who has signed up
    but not finished the wizard looks like, and the frontend routes on it.

    `failed` carries `retryable`: whether `claim_provisioning` would accept a
    retry. The waiting room offers "try again" only when it would work.
    """
    with psycopg.connect(control_dsn(), row_factory=dict_row) as conn:
        status = _status_row(conn, clerk_organization_id)
    status.pop("_db_status", None)
    return status


def _status_row(conn, clerk_organization_id: str) -> dict[str, Any]:
    """The status, read on the caller's connection — so `claim_provisioning`
    decides on exactly what it has locked, not on a second read that could
    have moved. Carries `_db_status` for the claim; the public shape drops it."""
    row = conn.execute(_STATUS_SQL, (clerk_organization_id,)).fetchone()
    # A soft-deleted organization (`organizations.status = 'deleted'` —
    # `webhooks.py`'s `organization.deleted` handler) reads exactly like one
    # that never existed: the tenant database and its control-plane row stay
    # on disk for manual cleanup (`provision_organization.py destroy`), but
    # nothing about it should surface to a poller ever again.
    if row is None or row["organization_status"] == "deleted":
        return {"status": "absent", "organization_id": None, "_db_status": None}
    last = conn.execute(
        _LAST_EVENT_SQL, (STALE_AFTER_SECONDS, row["organization_id"])
    ).fetchone()

    base = {
        "organization_id": row["organization_id"],
        "name": row["name"],
        "_db_status": row["db_status"],
    }

    if last and last["event"] == EVENT_FAILED:
        return {**base, "status": "failed", "retryable": True,
                "detail": (last["detail"] or {}).get("message")}

    ready = row["organization_status"] == "active" and row["db_status"] == "ready"

    # Not ready, not finished, and silent for longer than any step takes: the
    # run died with its process (see `STALE_AFTER_SECONDS`). Nothing will ever
    # log `onboarding_failed` for it, so without this the waiting room polls
    # "provisioning" forever.
    if (not ready and last and last["stale"]
            and last["event"] not in (EVENT_COMPLETE, EVENT_FAILED)):
        return {**base, "status": "failed", "retryable": True,
                "detail": "Setup was interrupted before it finished."}

    # `onboarding_complete` logged, yet not ready: `run_onboarding` doesn't
    # reach that event without `_seed()` having already resolved a ready
    # `organization_databases` row (it fails closed on `UnknownOrganization`
    # otherwise), so this state means the row existed and now doesn't —
    # something removed it after the fact, outside anything onboarding does.
    # Reporting "provisioning" here would poll forever for a run that already
    # finished; this is `failed` in every way that matters to a poller.
    #
    # Not retryable: a retry would provision a fresh, empty database and quietly
    # stand it in for whatever this organization had. That is a human decision.
    if not ready and last and last["event"] == EVENT_COMPLETE:
        return {
            **base,
            "status": "failed",
            "retryable": False,
            "detail": (
                "Provisioning completed, but the organization's database is no "
                "longer registered. This isn't a step that can retry itself — "
                "the control plane's own record of it disappeared after the "
                "fact."
            ),
        }

    progress = None if ready else conn.execute(
        _LAST_PROGRESS_SQL, (row["organization_id"],)
    ).fetchone()
    detail = (progress or {}).get("detail") or {}
    return {
        **base,
        "status": "ready" if ready else "provisioning",
        "schema_version": row["schema_version"],
        "step": detail.get("step"),
        "message": detail.get("message"),
    }
