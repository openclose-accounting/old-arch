"""conftest.py — the throwaway Postgres every DB-backed store test runs on.

`dsn` and `pool` live here rather than in test_pg_store.py because
test_parity.py needs the same database: two files each spinning up their own
container would double the suite's slowest step to prove the same thing.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

psycopg = pytest.importorskip("psycopg")
from psycopg_pool import ConnectionPool  # noqa: E402

MIGRATIONS = ROOT / "backend" / "store" / "migrations" / "organization"
CONTAINER = "pgstore_test"
PORT = 55440


def _docker_ok() -> bool:
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=15).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


@pytest.fixture(scope="session")
def dsn() -> str:
    if os.environ.get("PGSTORE_TEST_DSN"):
        yield os.environ["PGSTORE_TEST_DSN"]
        return
    if not _docker_ok():
        pytest.skip("docker unavailable and PGSTORE_TEST_DSN unset")

    subprocess.run(["docker", "rm", "-f", CONTAINER], capture_output=True)
    subprocess.run(
        ["docker", "run", "-d", "--name", CONTAINER, "-e", "POSTGRES_PASSWORD=test",
         "-p", f"{PORT}:5432", "postgres:16"],
        check=True, capture_output=True,
    )
    url = f"postgresql://postgres:test@127.0.0.1:{PORT}/postgres"
    for _ in range(60):
        try:
            with psycopg.connect(url, connect_timeout=2) as c:
                c.execute("select 1")
            break
        except psycopg.Error:
            time.sleep(1)
    else:  # pragma: no cover
        pytest.fail("postgres container never became ready")

    # pg_jsonschema is not in the stock image. The domains only need the
    # function to EXIST at parse time; validation itself is covered against
    # real Neon, not here.
    with psycopg.connect(url, autocommit=True) as c:
        c.execute("create or replace function jsonb_matches_schema(schema json, instance jsonb) "
                  "returns boolean language sql immutable as $$ select true $$")
    yield url
    subprocess.run(["docker", "rm", "-f", CONTAINER], capture_output=True)


@pytest.fixture()
def pool(dsn):
    """A fresh schema per test — isolation without a container per test."""
    schema = f"t{uuid.uuid4().hex[:12]}"
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute(f"create schema {schema}")
    p = ConnectionPool(dsn, min_size=1, max_size=3, open=True,
                       kwargs={"options": f"-csearch_path={schema},public"})
    files = sorted(MIGRATIONS.glob("*.sql"))
    with p.connection() as conn:
        for f in files:
            body = f.read_text()
            if "create extension" in body:
                continue  # stubbed above, in `public`
            conn.execute(body)
        conn.commit()
    yield p
    p.close()
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute(f"drop schema {schema} cascade")
