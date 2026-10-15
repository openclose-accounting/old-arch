"""Explicit, single-operator mode restricted to a loopback database."""

import os

from psycopg.conninfo import conninfo_to_dict

LOCAL_USER_ID = "local-operator"


def local_mode() -> bool:
    """Validate the explicit local single-database switches and loopback DSN."""
    if os.environ.get("OPEN_CLOSE_LOCAL_MODE") != "1":
        return False
    if os.environ.get("OPEN_CLOSE_SINGLE_DATABASE") != "1":
        raise ValueError("OPEN_CLOSE_LOCAL_MODE requires OPEN_CLOSE_SINGLE_DATABASE=1")
    try:
        connection = conninfo_to_dict(os.environ.get("CONTROL_PLANE_DATABASE_URL", ""))
    except Exception:
        raise ValueError("Local mode requires a valid loopback PostgreSQL URL") from None
    if connection.get("host") not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("Local mode requires a loopback PostgreSQL host")
    if connection.get("hostaddr") and connection["hostaddr"] not in {"127.0.0.1", "::1"}:
        raise ValueError("Local mode rejects a non-loopback PostgreSQL hostaddr")
    return True
