"""Run the actual API against a disposable local database with providers disabled."""

import argparse
import os
from pathlib import Path
import socket
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "backend/services/client-api")]


def main():
    """Run Uvicorn against loopback Postgres with model work and egress blocked."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--database-port", type=int, required=True)
    parser.add_argument("--api-port", type=int, default=8021)
    args = parser.parse_args()
    dsn = f"postgresql://postgres:synthetic-local-test@127.0.0.1:{args.database_port}/migration_browser"
    os.environ.update({"CONTROL_PLANE_DATABASE_URL": dsn,
                       "CONTROL_PLANE_DB_PASSWORD": "synthetic-local-test",
                       "CLIENT_API_SECRET": "synthetic-ui-test-token",
                       "OPEN_CLOSE_SINGLE_DATABASE": "1",
                       "OPEN_CLOSE_LOCAL_MODE": "1",
                       "OPEN_CLOSE_DEV_ORGANIZATION_ID": "organization-dev",
                       "CLIENT_API_EMBEDDED_WORKER": "0", "OPENAI_API_KEY": ""})
    connect = socket.socket.connect

    def local_connect(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6) and address[0] not in {"127.0.0.1", "::1"}:
            raise RuntimeError("external networking is disabled for UI verification")
        return connect(sock, address)

    socket.socket.connect = local_connect
    from clientapi import deps
    from clientapi.api import app
    from store.routing import Router, single_database_ref_from_dsn
    import uvicorn

    ref = single_database_ref_from_dsn(dsn, organization_id="organization-dev", clerk_organization_id="organization-dev")
    deps._ROUTER = Router(dsn, single_database_ref=ref, sslmode="disable", channel_binding="disable")
    uvicorn.run(app, host="127.0.0.1", port=args.api_port)


if __name__ == "__main__":
    main()
