"""apply.py — run one ad-hoc SQL file against one organization's database.

`migrations/organization/` is globbed and auto-applied at provisioning, so it has to
stay the schema a NEW organization gets. This directory is the other case: a database
that already exists and has to be caught up to a regenerated `001_init.sql`. Nothing
globs here, so a file only runs when a human names it.

    python3 backend/store/migrations/adhoc/apply.py \\
      --organization organization-dev \\
      --file backend/store/migrations/adhoc/2026-08-11_session_user_id.sql

Routing goes through `Router`, not a DSN argument — an ad-hoc migration reaches exactly
the databases the application itself can reach, and no others.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "backend"))

from store.provision_organization import control_dsn  # noqa: E402
from store.routing import Router, single_database_ref_from_dsn  # noqa: E402
from contracts.config import load_repo_env  # noqa: E402


def main(argv=None) -> int:
    """Apply one supplied adhoc SQL migration to the selected organization."""
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--organization", default="organization-dev")
    ap.add_argument("--file", required=True, type=Path)
    args = ap.parse_args(argv)

    load_repo_env(REPO / ".env")
    sql = args.file.read_text()
    dsn = control_dsn()
    single_ref = None
    if os.environ.get("OPEN_CLOSE_SINGLE_DATABASE") == "1":
        single_ref = single_database_ref_from_dsn(
            dsn,
            organization_id=os.environ.get("OPEN_CLOSE_DEV_ORGANIZATION_ID", args.organization),
            clerk_organization_id=os.environ.get("OPEN_CLOSE_DEV_ORGANIZATION_ID", args.organization),
        )
    # The file carries its own begin/commit; a failure anywhere rolls back the lot.
    # Close both pools explicitly: this is a short-lived CLI, not a process-owned
    # application router, so leaving a pool for interpreter shutdown can emit a
    # destructor warning from its worker thread.
    with Router(dsn, single_database_ref=single_ref) as router:
        store = router.store_for(args.organization)
        with store._pool.connection() as conn:
            conn.execute(sql)
            conn.commit()
    print(f"applied {args.file.name} to {args.organization}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
