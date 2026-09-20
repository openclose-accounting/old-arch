"""routing.py — the contract `notes/routing.md` specifies, enforced.

Run: `python3 -m pytest backend/store/tests/test_routing.py -q`

**These tests use a real Postgres, in Docker, deliberately.** Everything worth
testing here is a behaviour of SQL plus psycopg — the fail-closed gates read
two status columns, the credential boundary is about what a row does *not*
contain, and the isolation test only means something if two organizations genuinely
resolve to two different databases. A mocked control plane would assert that
the mock was written correctly.

Skipped, loudly, when Docker is absent. That is a missing precondition, not a
reason to run a weaker version of the suite.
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

from store.routing import (  # noqa: E402
    OrganizationNotReady,
    OrganizationRef,
    Router,
    SchemaBehind,
    SecretMissing,
    UnknownOrganization,
)

MIGRATION = ROOT / "backend" / "store" / "migrations" / "control_plane" / "001_init.sql"
CONTAINER = "tax-routing-tests"
PORT = 55433

# The container speaks plain TCP. Neon requires SSL and `Router` defaults to it,
# so the override is explicit here rather than inferred from the host — the
# secure value stays what you get by saying nothing.
LOCAL = {"sslmode": "disable", "channel_binding": "disable"}


def _docker_available() -> bool:
    try:
        # Docker Desktop can be installed while its engine is stopped.  This
        # check runs at module import time, so an unbounded `docker info` would
        # freeze pytest collection rather than turn the real-Postgres suite
        # into the intended explicit skip.
        return subprocess.run(
            ["docker", "info"], capture_output=True, timeout=5
        ).returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return False


pytestmark = pytest.mark.skipif(
    not _docker_available(), reason="Docker required — the control plane is a real Postgres"
)


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def pg() -> str:
    """A throwaway Postgres with the control-plane schema applied, plus two
    extra databases standing in for two organizations' projects."""
    import psycopg

    subprocess.run(["docker", "rm", "-f", CONTAINER], capture_output=True)
    subprocess.run(
        ["docker", "run", "-d", "--name", CONTAINER, "-e", "POSTGRES_PASSWORD=test",
         "-p", f"{PORT}:5432", "postgres:16"],
        capture_output=True, check=True,
    )
    dsn = f"postgresql://postgres:test@127.0.0.1:{PORT}/postgres"

    for _ in range(40):
        try:
            with psycopg.connect(dsn, connect_timeout=2) as c:
                c.execute("SELECT 1")
            break
        except Exception:
            time.sleep(0.5)
    else:  # pragma: no cover
        subprocess.run(["docker", "rm", "-f", CONTAINER], capture_output=True)
        pytest.fail("Postgres container never became ready")

    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute(MIGRATION.read_text())
        # two stand-in "organization projects" — separate databases on the same server,
        # which is all the isolation test needs to be meaningful
        conn.execute("CREATE DATABASE organization_alpha_db")
        conn.execute("CREATE DATABASE organization_beta_db")

    yield dsn
    subprocess.run(["docker", "rm", "-f", CONTAINER], capture_output=True)


@pytest.fixture()
def seeded(pg: str):
    """Reset the control plane and register the organizations each test relies on."""
    import psycopg

    with psycopg.connect(pg, autocommit=True) as conn:
        conn.execute("TRUNCATE provisioning_events, organization_databases, organizations CASCADE")

        def register(organization_id, org, dbname, *, organization_status="active",
                     db_status="ready", schema="001_init"):
            conn.execute(
                "INSERT INTO organizations (organization_id, name, clerk_organization_id, status)"
                " VALUES (%s,%s,%s,%s)",
                (organization_id, organization_id.title(), org, organization_status),
            )
            conn.execute(
                """INSERT INTO organization_databases
                     (organization_id, neon_project_id, neon_org_id, region_id, host,
                      database_name, role_name, credential_ref, schema_version, status)
                   VALUES (%s,%s,'org-test','aws-us-east-1',%s,%s,'postgres',%s,%s,%s)""",
                (organization_id, f"proj-{organization_id}", f"127.0.0.1:{PORT}", dbname,
                 f"{organization_id.replace('-', '_').upper()}_DB_PASSWORD", schema, db_status),
            )
            os.environ[f"{organization_id.replace('-', '_').upper()}_DB_PASSWORD"] = "test"

        register("organization-alpha", "org_alpha", "organization_alpha_db")
        register("organization-beta", "org_beta", "organization_beta_db")
        register("organization-gamma", "org_gamma", "postgres")      # third routable, for eviction
        register("organization-pending", "org_pending", "postgres", db_status="pending")
        register("organization-suspended", "org_suspended", "postgres", organization_status="suspended")
    return pg


@pytest.fixture()
def router(seeded: str):
    r = Router(seeded, **LOCAL)
    yield r
    r.close()


# ---------------------------------------------------------------------------
# fail closed — T-09. Every one of these is a refusal, never a degraded mode.
# ---------------------------------------------------------------------------


def test_unknown_org_raises(router: Router):
    """Not `None`: an absent organization and an organization with null fields must not be
    confusable at a call site (the same reasoning as `port.NotFound`)."""
    with pytest.raises(UnknownOrganization):
        router.resolve_organization("org_does_not_exist")


def test_unknown_organization_id_raises(router: Router):
    with pytest.raises(UnknownOrganization):
        router.resolve_organization_by_id("organization-nope")


def test_suspended_organization_refused(router: Router):
    """A suspended organization is a lifecycle fact and must be reported as one —
    `where` distinguishes it from a provisioning failure, so "cancelled" and
    "half-built" never look alike."""
    with pytest.raises(OrganizationNotReady) as e:
        router.resolve_organization("org_suspended")
    assert e.value.where == "organizations.status"
    assert e.value.status == "suspended"


def test_pending_database_refused(router: Router):
    """`provision_organization.py` flips `ready` last, so a crash mid-provision leaves a
    organization registered and unroutable. This is the gate that makes that safe."""
    with pytest.raises(OrganizationNotReady) as e:
        router.resolve_organization("org_pending")
    assert e.value.where == "organization_databases.status"


def test_schema_behind_refused(seeded: str):
    """T-11: a fan-out migration can partially fail. Serving an organization whose schema
    is behind the code produces wrong answers rather than errors, so refusing is
    the only safe reading."""
    r = Router(seeded, **LOCAL, required_schema_version="002_later")
    try:
        with pytest.raises(SchemaBehind):
            r.resolve_organization_by_id("organization-alpha")
    finally:
        r.close()


def test_matching_schema_version_is_served(seeded: str):
    """The guard must not be so eager it refuses a correctly-migrated organization."""
    r = Router(seeded, **LOCAL, required_schema_version="001_init")
    try:
        assert r.resolve_organization_by_id("organization-alpha").organization_id == "organization-alpha"
    finally:
        r.close()


# ---------------------------------------------------------------------------
# the credential boundary — T-03
# ---------------------------------------------------------------------------


def test_organization_ref_never_carries_a_password(router: Router):
    """A dump of the control plane must not be enough to connect. `OrganizationRef`
    names the secret; it never holds its value."""
    ref = router.resolve_organization("org_alpha")
    assert ref.credential_ref == "ORGANIZATION_ALPHA_DB_PASSWORD"
    assert not any("password" in f.lower() for f in OrganizationRef.__dataclass_fields__)
    assert "test" not in {v for v in vars(ref).values() if isinstance(v, str)}


def test_missing_secret_refuses_without_leaking_the_name_s_value(seeded: str):
    """No passwordless fallback: that would either fail obscurely or succeed
    against something unintended."""
    os.environ.pop("ORGANIZATION_ALPHA_DB_PASSWORD", None)
    r = Router(seeded, **LOCAL)
    try:
        with pytest.raises(SecretMissing) as e:
            r.connection_for("organization-alpha")
        assert "ORGANIZATION_ALPHA_DB_PASSWORD" in str(e.value)   # names it
        assert "test" not in str(e.value)                  # never the value
    finally:
        os.environ["ORGANIZATION_ALPHA_DB_PASSWORD"] = "test"
        r.close()


def test_secret_resolver_is_pluggable(seeded: str):
    """The indirection is the point — routing never learns a password from
    anything it queries, so a real secret manager drops in here."""
    seen: list[str] = []

    def resolver(ref: str) -> str:
        seen.append(ref)
        return "test"

    r = Router(seeded, **LOCAL, secret_resolver=resolver)
    try:
        with r.connection_for("organization-alpha") as conn:
            conn.execute("SELECT 1")
        assert seen == ["ORGANIZATION_ALPHA_DB_PASSWORD"]
    finally:
        r.close()


# ---------------------------------------------------------------------------
# the thing the whole module exists for
# ---------------------------------------------------------------------------


def test_two_organizations_land_in_two_databases(router: Router):
    """The isolation claim, tested rather than asserted: organization-alpha's connection
    can only see organization_alpha_db, and organization-beta's only organization_beta_db."""
    with router.connection_for("organization-alpha") as conn:
        assert conn.execute("SELECT current_database() d").fetchone()["d"] == "organization_alpha_db"
    with router.connection_for("organization-beta") as conn:
        assert conn.execute("SELECT current_database() d").fetchone()["d"] == "organization_beta_db"


def test_a_write_is_invisible_to_the_other_organization(router: Router):
    """Separate databases, so a table in one is not merely filtered out of the
    other — it does not exist there. That is the difference T-01 buys over a
    shared database with row-level security."""
    import psycopg

    table = f"probe_{uuid.uuid4().hex[:8]}"
    with router.connection_for("organization-alpha") as conn:
        conn.execute(f"CREATE TABLE {table} (x int)")
        conn.execute(f"INSERT INTO {table} VALUES (1)")
        conn.commit()

    with router.connection_for("organization-beta") as conn:
        with pytest.raises(psycopg.errors.UndefinedTable):
            conn.execute(f"SELECT * FROM {table}")


def test_clerk_org_is_the_routing_key(router: Router):
    """T-04: the Clerk organization is the entire integration surface. Swapping
    auth providers means repointing this one column."""
    assert router.resolve_organization("org_alpha").organization_id == "organization-alpha"
    assert router.resolve_organization("org_beta").organization_id == "organization-beta"


# ---------------------------------------------------------------------------
# pools — T-08, T-12
# ---------------------------------------------------------------------------


def test_pool_is_reused_for_the_same_organization(router: Router):
    a = router.pool_for(router.resolve_organization_by_id("organization-alpha"))
    b = router.pool_for(router.resolve_organization_by_id("organization-alpha"))
    assert a is b, "a second lookup must not open a second pool"


def test_pools_are_lru_evicted_at_the_ceiling(seeded: str):
    """T-08: N pools sized for one project will exhaust that project's
    connection limit. The working set is organizations active right now, not organizations that
    exist — so the registry is bounded."""
    r = Router(seeded, **LOCAL, max_pools=2)
    try:
        for organization in ("organization-alpha", "organization-beta"):
            r.pool_for(r.resolve_organization_by_id(organization))
        assert set(r._pools) == {"organization-alpha", "organization-beta"}

        # touch alpha so beta becomes least-recently-used, then admit a third
        r.pool_for(r.resolve_organization_by_id("organization-alpha"))
        r.pool_for(r.resolve_organization_by_id("organization-gamma"))

        assert len(r._pools) == 2, "the ceiling must hold"
        assert set(r._pools) == {"organization-alpha", "organization-gamma"}, "LRU evicts beta, not alpha"
    finally:
        r.close()


# ---------------------------------------------------------------------------
# the seam — no silent engine switch
# ---------------------------------------------------------------------------


def test_store_for_defaults_to_postgres_never_to_files(router: Router):
    """`agent-task.md § How to execute` rule 2: no fallback. Quietly returning a
    JsonStore because the Postgres adapter is missing is exactly the silent
    degradation an audit product cannot afford.

    The adapter now exists, so the default is `PgStore` — but the property the
    original test guarded is unchanged and is what is asserted here: the
    default is never a file-backed store.
    """
    from store.json_store import JsonStore
    from store.pg_store import PgStore

    store = router.store_for("organization-alpha")
    assert isinstance(store, PgStore)
    assert not isinstance(store, JsonStore)


def test_store_factory_is_used_when_supplied(seeded: str):
    sentinel = object()
    r = Router(seeded, **LOCAL, store_factory=lambda pool, ref: sentinel)
    try:
        assert r.store_for("organization-alpha") is sentinel
    finally:
        r.close()


def test_store_for_still_gates_on_status(seeded: str):
    """A configured factory must not bypass the fail-closed checks."""
    r = Router(seeded, **LOCAL, store_factory=lambda pool, ref: object())
    try:
        with pytest.raises(OrganizationNotReady):
            r.store_for("organization-pending")
    finally:
        r.close()
