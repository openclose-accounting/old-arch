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
from store.routing import Router  # noqa: E402


def _load_env() -> None:
    path = REPO / ".env"
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--organization", default="organization-dev")
    ap.add_argument("--file", required=True, type=Path)
    args = ap.parse_args(argv)

    _load_env()
    sql = args.file.read_text()
    store = Router(control_dsn()).store_for(args.organization)
    # The file carries its own begin/commit; a failure anywhere rolls back the lot.
    with store._pool.connection() as conn:
        conn.execute(sql)
        conn.commit()
    print(f"applied {args.file.name} to {args.organization}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
