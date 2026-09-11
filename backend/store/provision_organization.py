"""provision_organization.py — onboard an accounting organization: its own Postgres project.

Implements `notes/routing.md § Onboarding an organization` (T-13). Ordering is the whole
point, so it is enforced rather than documented:

    1. create the Neon project
    2. apply the per-organization migrations   -> records schema_version
    3. password to the secret store    -> only its NAME reaches the database
    4. insert organizations + organization_databases   -> status='pending'
    5. flip to 'ready'                 -> LAST, and only after 2 succeeded

`ready` is last because `routing.py` refuses to serve anything else. A crash at
any earlier step leaves an organization that is registered and unroutable, which is the
safe direction to fail: a half-provisioned organization never receives a query.

Usage
-----
    python3 backend/store/provision_organization.py create  --organization-id organization-alpha \\
        --name "Alpha & Co" --clerk-org org_2abc [--region aws-us-east-1]

    python3 backend/store/provision_organization.py mark-ready --organization-id organization-alpha \\
        --schema-version 001_init

    python3 backend/store/provision_organization.py list
    python3 backend/store/provision_organization.py destroy --organization-id organization-alpha --yes
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REGION = "aws-us-east-1"          # routing.md T-07 — worker is co-located
_ORGANIZATION_ID_RE = re.compile(r"^organization-[a-z0-9][a-z0-9-]{0,40}$")


# ---------------------------------------------------------------------------
# env / helpers
# ---------------------------------------------------------------------------


class ProvisioningError(Exception):
    """A provisioning step failed.

    Raised rather than `sys.exit()` because this module is no longer only a CLI:
    `onboarding.py` calls `create_organization()` from a background thread, where
    `sys.exit` raises `SystemExit` past every `except Exception` in the path and
    the onboarding row is left mid-flight with nothing recording why.
    """


def _load_env() -> dict[str, str]:
    """Read .env without a dependency. Values may contain '=' (DSNs do)."""
    env: dict[str, str] = {}
    path = REPO_ROOT / ".env"
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    return {**env, **os.environ}


def _control_dsn(env: dict[str, str]) -> str:
    dsn = env.get("CONTROL_PLANE_DATABASE_URL")
    if not dsn:
        raise ProvisioningError("CONTROL_PLANE_DATABASE_URL is not set (.env or environment)")
    return dsn


def control_dsn() -> str:
    """The control-plane DSN, for callers outside this module (`onboarding.py`)."""
    return _control_dsn(_load_env())


def _neonctl(*args: str) -> dict:
    """Run neonctl and parse JSON. Inherits the CLI's existing auth."""
    proc = subprocess.run(
        ["neonctl", *args, "--output", "json"],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        raise ProvisioningError(f"neonctl {' '.join(args)} failed:\n{proc.stderr.strip()}")
    return json.loads(proc.stdout or "{}")


def credential_ref_for(organization_id: str) -> str:
    """organization-alpha -> ORGANIZATION_ALPHA_DB_PASSWORD. The NAME of the secret; the value
    never reaches the control plane (routing.md T-03)."""
    return organization_id.replace("-", "_").upper() + "_DB_PASSWORD"


# ---------------------------------------------------------------------------
# commands
# ---------------------------------------------------------------------------


def create_organization(
    *,
    organization_id: str,
    name: str,
    clerk_organization_id: str | None = None,
    region: str = DEFAULT_REGION,
    neon_org_id: str | None = None,
    on_progress: Callable[[int, str], None] | None = None,
) -> dict:
    """The five ordered steps of `routing.md § Onboarding an organization`.

    Extracted from what was `cmd_create`'s body so the same code path serves both
    the CLI and the `/onboarding` route — one implementation of an ordering whose
    correctness is the entire point, rather than a second one drifting behind the
    HTTP layer.

    Returns the provisioning facts **including the password**, because deciding
    where a secret goes is not this function's call: the CLI prints it for a human
    to file, `onboarding.py` hands it to a secret writer. Neither puts it in the
    control plane (T-03), and this function never logs it.
    """
    def progress(step: int, msg: str) -> None:
        if on_progress:
            on_progress(step, msg)

    if not _ORGANIZATION_ID_RE.match(organization_id):
        raise ProvisioningError(
            f"organization_id must match {_ORGANIZATION_ID_RE.pattern} (got {organization_id!r})"
        )

    env = _load_env()
    org_id = neon_org_id or env.get("NEON_ORG_ID")
    if not org_id:
        raise ProvisioningError("neon_org_id or NEON_ORG_ID required")

    # 1 — create the project -------------------------------------------------
    progress(1, f"creating Neon project for {organization_id} in {region}")
    created = _neonctl(
        "projects", "create", "--name", organization_id,
        "--region-id", region, "--org-id", org_id,
    )
    project = created["project"]
    conn_uris = created.get("connection_uris") or []
    if not conn_uris:
        raise ProvisioningError(
            "project created but no connection URI returned; inspect it in the console"
        )

    uri = conn_uris[0]["connection_uri"]
    parsed = psycopg.conninfo.conninfo_to_dict(uri)
    project_id = project["id"]

    progress(1, f"created Neon project {project_id}")

    # Steps 2-4 run against a project that exists in Neon but nowhere in our
    # control plane yet. If any of them fails, nothing else will ever find that
    # project again — a retry creates a fresh one — so it is deleted here, and
    # named in the error if even that fails, so it can be removed by hand
    # rather than billed forever.
    try:
        # 2 — per-organization migrations ------------------------------------------------
        mig_dir = Path(__file__).parent / "migrations" / "organization"
        sql_files = sorted(mig_dir.glob("*.sql")) if mig_dir.exists() else []
        if sql_files:
            progress(2, f"applying {len(sql_files)} migration(s)")
            with psycopg.connect(uri) as conn:
                for f in sql_files:
                    conn.execute(f.read_text())
                conn.commit()
            schema_version = sql_files[-1].stem
        else:
            schema_version = None
            progress(2, f"no migrations in {mig_dir} — organization stays 'pending'")

        # 3 — the secret ---------------------------------------------------------
        ref = credential_ref_for(organization_id)
        progress(3, f"secret name: {ref}")

        # 4 — register, still unroutable ----------------------------------------
        progress(4, "registering in the control plane (status='pending')")
        with psycopg.connect(_control_dsn(env), row_factory=dict_row) as conn:
            conn.execute(
                "INSERT INTO organizations (organization_id, name, clerk_organization_id) VALUES (%s,%s,%s) "
                "ON CONFLICT (organization_id) DO UPDATE SET name = EXCLUDED.name, "
                "clerk_organization_id = EXCLUDED.clerk_organization_id",
                (organization_id, name, clerk_organization_id),
            )
            conn.execute(
                """INSERT INTO organization_databases
                     (organization_id, neon_project_id, neon_org_id, region_id, host,
                      database_name, role_name, credential_ref, schema_version,
                      status, provisioned_at)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'pending', now())
                   ON CONFLICT (organization_id) DO UPDATE SET
                     neon_project_id = EXCLUDED.neon_project_id,
                     host            = EXCLUDED.host,
                     schema_version  = EXCLUDED.schema_version""",
                (organization_id, project_id, org_id, region, parsed.get("host"),
                 parsed.get("dbname", "neondb"), parsed.get("user", "neondb_owner"),
                 ref, schema_version),
            )
            conn.execute(
                "INSERT INTO provisioning_events (organization_id, event, detail) VALUES (%s,%s,%s)",
                (organization_id, "project_created",
                 json.dumps({"neon_project_id": project_id, "region": region,
                             "schema_version": schema_version})),
            )
            conn.commit()
    except Exception as exc:
        try:
            _neonctl("projects", "delete", project_id)
        except Exception:
            raise ProvisioningError(
                f"{exc} — and deleting the half-built Neon project {project_id} "
                f"also failed; delete it by hand"
            ) from exc
        raise

    # 5 — ready, only if step 2 actually ran ---------------------------------
    if schema_version:
        _mark_ready(env, organization_id, schema_version)
        progress(5, f"status='ready' — {organization_id} is routable")
    else:
        progress(5, "left 'pending' — routing.py refuses this organization until "
                    "migrations exist and `mark-ready` is run")

    return {
        "organization_id": organization_id,
        "neon_project_id": project_id,
        "region_id": region,
        "host": parsed.get("host"),
        "database_name": parsed.get("dbname", "neondb"),
        "role_name": parsed.get("user", "neondb_owner"),
        "credential_ref": ref,
        "password": parsed.get("password"),
        "connection_uri": uri,
        "schema_version": schema_version,
        "ready": bool(schema_version),
    }


def cmd_create(args: argparse.Namespace) -> None:
    result = create_organization(
        organization_id=args.organization_id,
        name=args.name,
        clerk_organization_id=args.clerk_org,
        region=args.region,
        neon_org_id=args.org_id,
        on_progress=lambda step, msg: print(f"[{step}/5] {msg}"),
    )
    print("\nAdd this to your secret store (NOT the control plane):")
    print(f"  {result['credential_ref']}={result['password']}")


def _mark_ready(env: dict[str, str], organization_id: str, schema_version: str) -> None:
    with psycopg.connect(_control_dsn(env)) as conn:
        conn.execute(
            "UPDATE organization_databases SET status='ready', schema_version=%s WHERE organization_id=%s",
            (schema_version, organization_id),
        )
        conn.execute(
            "INSERT INTO provisioning_events (organization_id, event, detail) VALUES (%s,%s,%s)",
            (organization_id, "marked_ready", json.dumps({"schema_version": schema_version})),
        )
        conn.commit()


def cmd_mark_ready(args: argparse.Namespace) -> None:
    _mark_ready(_load_env(), args.organization_id, args.schema_version)
    print(f"{args.organization_id} -> ready (schema {args.schema_version})")


def cmd_list(args: argparse.Namespace) -> None:
    with psycopg.connect(_control_dsn(_load_env()), row_factory=dict_row) as conn:
        rows = conn.execute(
            """SELECT f.organization_id, f.name, f.status AS organization_status, f.clerk_organization_id,
                      d.neon_project_id, d.region_id, d.schema_version,
                      d.status AS db_status
                 FROM organizations f LEFT JOIN organization_databases d USING (organization_id)
                ORDER BY f.created_at"""
        ).fetchall()
    if not rows:
        print("no organizations registered")
        return
    for r in rows:
        print(f"{r['organization_id']:<16} {r['organization_status']:<10} db={r['db_status'] or '-':<9} "
              f"schema={r['schema_version'] or '-':<10} {r['neon_project_id'] or '-'}")


def cmd_destroy(args: argparse.Namespace) -> None:
    """Delete the Neon project and the control-plane rows. Test cleanup."""
    if not args.yes:
        sys.exit("refusing without --yes")
    env = _load_env()
    with psycopg.connect(_control_dsn(env), row_factory=dict_row) as conn:
        row = conn.execute(
            "SELECT neon_project_id, neon_org_id FROM organization_databases WHERE organization_id=%s",
            (args.organization_id,),
        ).fetchone()
        if row:
            _neonctl("projects", "delete", row["neon_project_id"],
                     "--org-id", row["neon_org_id"])
            print(f"deleted Neon project {row['neon_project_id']}")
        conn.execute("DELETE FROM provisioning_events WHERE organization_id=%s", (args.organization_id,))
        conn.execute("DELETE FROM organization_databases WHERE organization_id=%s", (args.organization_id,))
        conn.execute("DELETE FROM organizations WHERE organization_id=%s", (args.organization_id,))
        conn.commit()
    print(f"removed {args.organization_id} from the control plane")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("create")
    c.add_argument("--organization-id", required=True)
    c.add_argument("--name", required=True)
    c.add_argument("--clerk-org", default=None)
    c.add_argument("--region", default=DEFAULT_REGION)
    c.add_argument("--org-id", default=None)
    c.set_defaults(func=cmd_create)

    m = sub.add_parser("mark-ready")
    m.add_argument("--organization-id", required=True)
    m.add_argument("--schema-version", required=True)
    m.set_defaults(func=cmd_mark_ready)

    sub.add_parser("list").set_defaults(func=cmd_list)

    d = sub.add_parser("destroy")
    d.add_argument("--organization-id", required=True)
    d.add_argument("--yes", action="store_true")
    d.set_defaults(func=cmd_destroy)

    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
