"""provision_user.py — onboard an accounting user: its own Postgres project.

Implements `notes/routing.md § Onboarding a user` (T-13). Ordering is the whole
point, so it is enforced rather than documented:

    1. create the Neon project
    2. apply the per-user migrations   -> records schema_version
    3. password to the secret store    -> only its NAME reaches the database
    4. insert users + user_databases   -> status='pending'
    5. flip to 'ready'                 -> LAST, and only after 2 succeeded

`ready` is last because `routing.py` refuses to serve anything else. A crash at
any earlier step leaves a user that is registered and unroutable, which is the
safe direction to fail: a half-provisioned user never receives a query.

Usage
-----
    python3 backend/store/provision_user.py create  --user-id user-alpha \\
        --name "Alpha & Co" --clerk-org org_2abc [--region aws-us-east-1]

    python3 backend/store/provision_user.py mark-ready --user-id user-alpha \\
        --schema-version 001_init

    python3 backend/store/provision_user.py list
    python3 backend/store/provision_user.py destroy --user-id user-alpha --yes
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REGION = "aws-us-east-1"          # routing.md T-07 — worker is co-located
_USER_ID_RE = re.compile(r"^user-[a-z0-9][a-z0-9-]{0,40}$")


# ---------------------------------------------------------------------------
# env / helpers
# ---------------------------------------------------------------------------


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
        sys.exit("CONTROL_PLANE_DATABASE_URL is not set (.env or environment)")
    return dsn


def _neonctl(*args: str) -> dict:
    """Run neonctl and parse JSON. Inherits the CLI's existing auth."""
    proc = subprocess.run(
        ["neonctl", *args, "--output", "json"],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        sys.exit(f"neonctl {' '.join(args)} failed:\n{proc.stderr.strip()}")
    return json.loads(proc.stdout or "{}")


def credential_ref_for(user_id: str) -> str:
    """user-alpha -> USER_ALPHA_DB_PASSWORD. The NAME of the secret; the value
    never reaches the control plane (routing.md T-03)."""
    return user_id.replace("-", "_").upper() + "_DB_PASSWORD"


# ---------------------------------------------------------------------------
# commands
# ---------------------------------------------------------------------------


def cmd_create(args: argparse.Namespace) -> None:
    if not _USER_ID_RE.match(args.user_id):
        sys.exit(f"user_id must match {_USER_ID_RE.pattern} (got {args.user_id!r})")

    env = _load_env()
    org_id = args.org_id or env.get("NEON_ORG_ID")
    if not org_id:
        sys.exit("--org-id or NEON_ORG_ID required")

    # 1 — create the project -------------------------------------------------
    print(f"[1/5] creating Neon project for {args.user_id} in {args.region} ...")
    created = _neonctl(
        "projects", "create", "--name", args.user_id,
        "--region-id", args.region, "--org-id", org_id,
    )
    project = created["project"]
    conn_uris = created.get("connection_uris") or []
    if not conn_uris:
        sys.exit("project created but no connection URI returned; inspect it in the console")

    uri = conn_uris[0]["connection_uri"]
    parsed = psycopg.conninfo.conninfo_to_dict(uri)
    project_id = project["id"]
    print(f"      project_id={project_id}")

    # 2 — per-user migrations ------------------------------------------------
    mig_dir = Path(__file__).parent / "migrations" / "user"
    sql_files = sorted(mig_dir.glob("*.sql")) if mig_dir.exists() else []
    if sql_files:
        print(f"[2/5] applying {len(sql_files)} migration(s) ...")
        with psycopg.connect(uri) as conn:
            for f in sql_files:
                conn.execute(f.read_text())
            conn.commit()
        schema_version = sql_files[-1].stem
    else:
        schema_version = None
        print(f"[2/5] no migrations in {mig_dir} — skipping; user stays 'pending'")

    # 3 — the secret ---------------------------------------------------------
    ref = credential_ref_for(args.user_id)
    print(f"[3/5] secret name: {ref}  (store the password yourself — see below)")

    # 4 — register, still unroutable ----------------------------------------
    print("[4/5] registering in the control plane (status='pending') ...")
    with psycopg.connect(_control_dsn(env), row_factory=dict_row) as conn:
        conn.execute(
            "INSERT INTO users (user_id, name, clerk_organization_id) VALUES (%s,%s,%s) "
            "ON CONFLICT (user_id) DO UPDATE SET name = EXCLUDED.name, "
            "clerk_organization_id = EXCLUDED.clerk_organization_id",
            (args.user_id, args.name, args.clerk_org),
        )
        conn.execute(
            """INSERT INTO user_databases
                 (user_id, neon_project_id, neon_org_id, region_id, host,
                  database_name, role_name, credential_ref, schema_version,
                  status, provisioned_at)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'pending', now())
               ON CONFLICT (user_id) DO UPDATE SET
                 neon_project_id = EXCLUDED.neon_project_id,
                 host            = EXCLUDED.host,
                 schema_version  = EXCLUDED.schema_version""",
            (args.user_id, project_id, org_id, args.region, parsed.get("host"),
             parsed.get("dbname", "neondb"), parsed.get("user", "neondb_owner"),
             ref, schema_version),
        )
        conn.execute(
            "INSERT INTO provisioning_events (user_id, event, detail) VALUES (%s,%s,%s)",
            (args.user_id, "project_created",
             json.dumps({"neon_project_id": project_id, "region": args.region,
                         "schema_version": schema_version})),
        )
        conn.commit()

    # 5 — ready, only if step 2 actually ran ---------------------------------
    if schema_version:
        _mark_ready(env, args.user_id, schema_version)
        print(f"[5/5] status='ready' — {args.user_id} is routable")
    else:
        print("[5/5] left 'pending' — routing.py will refuse this user until "
              "migrations exist and `mark-ready` is run")

    print("\nAdd this to your secret store (NOT the control plane):")
    print(f"  {ref}={parsed.get('password')}")


def _mark_ready(env: dict[str, str], user_id: str, schema_version: str) -> None:
    with psycopg.connect(_control_dsn(env)) as conn:
        conn.execute(
            "UPDATE user_databases SET status='ready', schema_version=%s WHERE user_id=%s",
            (schema_version, user_id),
        )
        conn.execute(
            "INSERT INTO provisioning_events (user_id, event, detail) VALUES (%s,%s,%s)",
            (user_id, "marked_ready", json.dumps({"schema_version": schema_version})),
        )
        conn.commit()


def cmd_mark_ready(args: argparse.Namespace) -> None:
    _mark_ready(_load_env(), args.user_id, args.schema_version)
    print(f"{args.user_id} -> ready (schema {args.schema_version})")


def cmd_list(args: argparse.Namespace) -> None:
    with psycopg.connect(_control_dsn(_load_env()), row_factory=dict_row) as conn:
        rows = conn.execute(
            """SELECT f.user_id, f.name, f.status AS user_status, f.clerk_organization_id,
                      d.neon_project_id, d.region_id, d.schema_version,
                      d.status AS db_status
                 FROM users f LEFT JOIN user_databases d USING (user_id)
                ORDER BY f.created_at"""
        ).fetchall()
    if not rows:
        print("no users registered")
        return
    for r in rows:
        print(f"{r['user_id']:<16} {r['user_status']:<10} db={r['db_status'] or '-':<9} "
              f"schema={r['schema_version'] or '-':<10} {r['neon_project_id'] or '-'}")


def cmd_destroy(args: argparse.Namespace) -> None:
    """Delete the Neon project and the control-plane rows. Test cleanup."""
    if not args.yes:
        sys.exit("refusing without --yes")
    env = _load_env()
    with psycopg.connect(_control_dsn(env), row_factory=dict_row) as conn:
        row = conn.execute(
            "SELECT neon_project_id, neon_org_id FROM user_databases WHERE user_id=%s",
            (args.user_id,),
        ).fetchone()
        if row:
            _neonctl("projects", "delete", row["neon_project_id"],
                     "--org-id", row["neon_org_id"])
            print(f"deleted Neon project {row['neon_project_id']}")
        conn.execute("DELETE FROM provisioning_events WHERE user_id=%s", (args.user_id,))
        conn.execute("DELETE FROM user_databases WHERE user_id=%s", (args.user_id,))
        conn.execute("DELETE FROM users WHERE user_id=%s", (args.user_id,))
        conn.commit()
    print(f"removed {args.user_id} from the control plane")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("create")
    c.add_argument("--user-id", required=True)
    c.add_argument("--name", required=True)
    c.add_argument("--clerk-org", default=None)
    c.add_argument("--region", default=DEFAULT_REGION)
    c.add_argument("--org-id", default=None)
    c.set_defaults(func=cmd_create)

    m = sub.add_parser("mark-ready")
    m.add_argument("--user-id", required=True)
    m.add_argument("--schema-version", required=True)
    m.set_defaults(func=cmd_mark_ready)

    sub.add_parser("list").set_defaults(func=cmd_list)

    d = sub.add_parser("destroy")
    d.add_argument("--user-id", required=True)
    d.add_argument("--yes", action="store_true")
    d.set_defaults(func=cmd_destroy)

    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
