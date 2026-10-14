"""routing.py — which organization's database a request lands in.

This module routes each request to the database for its organization.

The one sentence that explains the whole module:

    **Neon does not route. This does.**

Neon is N independent Postgres projects that do not know about each other. Every
routing decision is made here, against the control plane, *before* any bucket
code runs. By the time a
`Store` method is called, the connection it holds already points at exactly one
organization, so stored artifacts do not need to carry an organization identifier.

Three rules that must survive any rewrite:

1. **Fail closed.** In the production path, an unknown organization,
   suspended organization, or database not yet `ready` raises. The only exception is
   the explicit local `single_database_ref` used by the one-operator development
   setup; it is never inferred from a missing route.
2. **Credentials never come from the control plane.** It stores
   `credential_ref` — the *name* of a secret. The password is resolved
   separately and assembled into a DSN at connect time. A dump of the control
   plane must not be enough to connect to anything.
3. **Use `store_for()` in application code.** `resolve_organization` and
   `connection_for` are for provisioning and health checks. Application code
   reaching past the port has skipped the seam that makes the storage engine
   swappable.
"""

from __future__ import annotations

import os
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Callable, Protocol
from urllib.parse import quote

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

# ---------------------------------------------------------------------------
# errors — every one of these is a refusal, never a degraded mode
# ---------------------------------------------------------------------------


class RoutingError(Exception):
    """Base for every routing failure."""


class UnknownOrganization(RoutingError):
    """No organization matches. Deliberately not `None` — same reasoning as
    `port.NotFound`: an absent organization and an organization with null fields must not be
    confusable at a call site."""


class OrganizationNotReady(RoutingError):
    """The organization exists but must not be served: suspended, deleted, or its
    database is `pending` / `migrating` / `failed`.

    Carries `status` so a caller can distinguish "come back later" from
    "this organization is gone" without re-querying.
    """

    def __init__(self, organization_id: str, status: str, where: str) -> None:
        super().__init__(f"organization {organization_id!r} not servable: {where} status={status!r}")
        self.organization_id = organization_id
        self.status = status
        self.where = where


class SecretMissing(RoutingError):
    """`credential_ref` names a secret the secret store does not have. Raised
    rather than falling back to a passwordless DSN, which would either fail
    obscurely or — worse — succeed against something unintended."""


class SchemaBehind(RoutingError):
    """The organization's database is on an older migration than the code requires.

    A migration across organization databases can partially fail. Serving a
    organization whose schema is behind the code produces wrong answers rather than
    errors. Refusing is the only safe reading.
    """


# ---------------------------------------------------------------------------
# what the control plane hands back
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class OrganizationRef:
    """One organization's routing facts. Frozen — a resolved route is a value, and
    nothing downstream may edit where a request is going.

    Note what is absent: no password, and no DSN. Both are assembled at connect
    time from a secret this object only names.
    """

    organization_id: str
    name: str
    clerk_organization_id: str | None
    neon_project_id: str
    region_id: str
    host: str
    database_name: str
    role_name: str
    credential_ref: str
    schema_version: str | None
    organization_status: str
    db_status: str


def single_database_ref_from_dsn(
    dsn: str,
    *,
    organization_id: str = "organization-dev",
    clerk_organization_id: str = "organization-dev",
) -> OrganizationRef:
    """Build the local-development route when control and tenant data share one DB.

    Production still resolves routes from the control-plane tables. This explicit
    development-only route exists for the small, single-operator setup where a
    second Neon project and a provisioning row add ceremony without adding
    isolation. It reuses the configured database DSN directly, so local mode
    needs one database credential rather than a second organization password.
    """
    values = psycopg.conninfo.conninfo_to_dict(dsn)
    host = str(values.get("host") or "").split(",", 1)[0]
    database_name = str(values.get("dbname") or "")
    role_name = str(values.get("user") or "")
    if not host or not database_name or not role_name:
        raise ValueError("single-database mode requires host, dbname, and user in CONTROL_PLANE_DATABASE_URL")
    return OrganizationRef(
        organization_id=organization_id,
        name="OpenClose local development",
        clerk_organization_id=clerk_organization_id,
        neon_project_id="single-database-development",
        region_id="local",
        host=host,
        database_name=database_name,
        role_name=role_name,
        credential_ref="single-database-dsn",
        schema_version=None,
        organization_status="active",
        db_status="ready",
    )


class SecretResolver(Protocol):
    def __call__(self, credential_ref: str) -> str | None: ...


def env_secret_resolver(credential_ref: str) -> str | None:
    """Default: secrets are environment variables named by `credential_ref`.

    Swap for a real secret manager by passing `secret_resolver=` to `Router`.
    The indirection is the point — this module never learns a password's value
    from anything it queries.
    """
    val = os.environ.get(credential_ref)
    if val or credential_ref != "CONTROL_PLANE_DB_PASSWORD":
        return val
    dsn = os.environ.get("CONTROL_PLANE_DATABASE_URL")
    return psycopg.conninfo.conninfo_to_dict(dsn).get("password") if dsn else None


# ---------------------------------------------------------------------------
# the router
# ---------------------------------------------------------------------------

_LOOKUP_BY_ORG = """
    SELECT f.organization_id, f.name, f.clerk_organization_id, f.status AS organization_status,
           d.neon_project_id, d.region_id, d.host, d.database_name,
           d.role_name, d.credential_ref, d.schema_version, d.status AS db_status
      FROM organizations f
      JOIN organization_databases d USING (organization_id)
     WHERE f.clerk_organization_id = %s
"""

_LOOKUP_BY_ORGANIZATION = _LOOKUP_BY_ORG.replace(
    "WHERE f.clerk_organization_id = %s", "WHERE f.organization_id = %s"
)


# ---------------------------------------------------------------------------
# checkout validation — the same guarantee, only when it can have lapsed
# ---------------------------------------------------------------------------

#: How long a pooled connection may sit unused before the next checkout
#: re-validates it. Well under Neon's own idle cutoff (~5 min), so a
#: connection killed by a scale-to-zero is always caught, and far longer than
#: the gap between two requests in the same page load, so a busy pool stops
#: paying for the check at all.
CHECK_AFTER_IDLE_SECONDS = 20.0

_LAST_USED = "_router_last_used"

# TCP keepalives — a DIFFERENT failure mode than `_check_if_idle` above covers,
# and needed alongside it rather than instead of it.
#
# `_check_if_idle`/`AdminShutdown` catches the case where Neon tears a
# connection down cleanly: the socket is closed, and the next query on it
# raises immediately. What it does NOT catch is the socket that dies without a
# close — dropped by an intermediate proxy or NAT, or the compute vanishing
# hard enough that no termination message ever reaches this process. Postgres
# and psycopg have no opinion about that: to the OS the socket still looks
# open, so a query sent on it just waits for a reply that will never come, and
# nothing in libpq bounds that wait. It surfaces eventually as `SSL SYSCALL
# error: Operation timed out` — but "eventually" is the OS's own TCP
# retransmission timeout, which defaults to minutes, not seconds. That is what
# made ONE dead connection look like the whole process had hung.
#
# Keepalives fix this at the transport layer, unconditionally, on every
# connection: after `keepalives_idle` seconds of silence, the OS itself probes
# the peer; if `keepalives_count` probes in a row go unanswered
# (`keepalives_interval` apart), the OS declares the socket dead and any
# pending read on it fails right away instead of waiting on a retransmission
# timeout. Worst case to detect a silently-dropped peer: ~10 + 5*3 = 25s,
# not minutes — and a live connection pays nothing extra, since keepalive
# probes only fire on an otherwise-silent socket.
_KEEPALIVE_KWARGS: dict[str, int] = {
    "keepalives": 1,
    "keepalives_idle": 10,
    "keepalives_interval": 5,
    "keepalives_count": 3,
}


def _stamp(conn) -> None:
    """`reset`/`configure` hook. Runs NO SQL — it only records when this
    connection was last known good, which is what makes `_check_if_idle`
    able to skip a round trip without guessing."""
    setattr(conn, _LAST_USED, time.monotonic())


def _check_if_idle(conn) -> None:
    """`check` hook: validate on checkout, but only when the connection has
    been sitting long enough to plausibly have died.

    The unconditional `ConnectionPool.check_connection` this replaces is a
    real round trip on EVERY checkout — it measured ~70ms against Neon, on
    top of the ~70ms for the query itself, so validation was doubling the
    cost of every read in the app to guard a failure that can only happen
    after minutes of idleness.

    The guarantee is unchanged where it matters. Neon scales a compute to
    zero when idle and terminates its connections on the way down; the pool
    cannot tell, hands out a socket that looks open, and the first query on
    it raises `AdminShutdown`. That only happens to a connection that has
    been idle — so checking exactly those, and trusting one used seconds
    ago, catches the same failures for a fraction of the cost.
    """
    last = getattr(conn, _LAST_USED, None)
    if last is None or (time.monotonic() - last) >= CHECK_AFTER_IDLE_SECONDS:
        ConnectionPool.check_connection(conn)
    _stamp(conn)


class Router:
    """Resolves a Clerk organization to an organization, and an organization to a connection.

    One instance per process. Thread-safe: the pool registry is guarded, and
    each `ConnectionPool` is itself thread-safe.
    """

    def __init__(
        self,
        control_plane_dsn: str,
        *,
        secret_resolver: SecretResolver = env_secret_resolver,
        store_factory: Callable[[Any, OrganizationRef], Any] | None = None,
        pool_max: int = 5,
        max_pools: int = 20,
        required_schema_version: str | None = None,
        sslmode: str = "require",
        channel_binding: str = "require",
        organization_ttl: float = 30.0,
        single_database_ref: OrganizationRef | None = None,
    ) -> None:
        # sslmode/channel_binding are parameters, not constants, because they
        # are a property of the TARGET rather than of routing. Neon requires
        # both and they default accordingly — the secure value is what you get
        # by saying nothing. A local test container speaking plain TCP is the
        # only reason to override, and doing so must be explicit at the call
        # site rather than inferred from the host.
        #: each Neon project has its own connection limit, so N pools
        # sized for one project will exhaust it. Small per organization, and the
        # registry is bounded — the working set is *organizations active right now*,
        # not organizations that exist.
        self._control_plane_dsn = control_plane_dsn
        self._secret_resolver = secret_resolver
        self._store_factory = store_factory
        self._pool_max = pool_max
        self._max_pools = max_pools
        self._required_schema_version = required_schema_version
        self._sslmode = sslmode
        self._channel_binding = channel_binding
        if single_database_ref is None and os.environ.get("OPEN_CLOSE_SINGLE_DATABASE") == "1":
            dev_org = os.environ.get("OPEN_CLOSE_DEV_ORGANIZATION_ID", "organization-dev")
            single_database_ref = single_database_ref_from_dsn(
                control_plane_dsn,
                organization_id=dev_org,
                clerk_organization_id=dev_org,
            )
        self._single_database_ref = single_database_ref

        # Resolved routes, `cache_key -> (expires_at, OrganizationRef)`.
        #
        # WHY: `deps.tenant` resolves the caller's organization on EVERY
        # request, and that lookup is a query against the control plane —
        # a different Neon project from the tenant's own, so it is a full
        # network round trip before the request has touched its own data.
        # It measured ~70ms even after the pool fixes above, on a join over
        # two tiny tables whose contents change when an organization is
        # provisioned, suspended or migrated: essentially never, relative to
        # request rate.
        #
        # This module fails closed: a cached route is a
        # route that WAS servable up to `organization_ttl` seconds ago. For
        # that window, an organization suspended or taken mid-migration
        # keeps being served. Keep the TTL short enough that the window is
        # an inconvenience rather than an incident, and call
        # `invalidate_organization()` from anything that changes an
        # organization's status so the common case is corrected at once
        # rather than waited out.
        #
        # ONLY SUCCESSES ARE CACHED. A refusal — unknown, not ready, schema
        # behind — is never stored, so a organization that has just finished
        # provisioning becomes servable on its very next request instead of
        # after a TTL, and the fail-closed paths keep hitting the database
        # every time.
        self._organization_ttl = organization_ttl
        self._ref_cache: dict[str, tuple[float, OrganizationRef]] = {}
        self._cache_lock = threading.Lock()

        self._pools: OrderedDict[str, ConnectionPool] = OrderedDict()
        self._lock = threading.Lock()
        self._control_pool = ConnectionPool(
            control_plane_dsn, min_size=1, max_size=pool_max, open=True,
            # `autocommit=True` — see the long note on the per-organization pool in
            # `pool_for` below. Same reasoning, and this pool only ever runs the
            # two single-statement `_LOOKUP_*` selects, so there is not even a
            # multi-statement caller here to think about.
            #
            # `**_KEEPALIVE_KWARGS` matters MORE here than on a per-organization
            # pool: `min_size=1` means this pool always holds a connection open,
            # so there is always one sitting idle, ready to go silently dead —
            # and every case request resolves through it first, so one hung
            # connection here stalls every route at once, not just one tenant's.
            kwargs={"row_factory": dict_row, "autocommit": True, **_KEEPALIVE_KWARGS},
            # The SAME checkout validation the per-organization pools get, and needed
            # more here rather than less: the control plane is a Neon compute too, it
            # scales to zero when idle, and EVERY case request resolves through it
            # before it reaches a tenant. A stale connection here fails the lookup, so
            # a dead socket in this one pool takes down every route at once —
            # `OperationalError: server closed the connection unexpectedly` out of
            # `_lookup`, which is what the first request after an idle spell hit.
            #
            # `min_size=1` makes it strictly worse without this: the pool always holds
            # a connection open, so there is always one to go stale.
            check=_check_if_idle,
            configure=_stamp,
            reset=_stamp,
            timeout=15.0,
            max_idle=300.0,
        )

    # -- lookup -------------------------------------------------------------

    def resolve_organization(self, clerk_organization_id: str) -> OrganizationRef:
        """Clerk org -> OrganizationRef. Raises `UnknownOrganization` / `OrganizationNotReady`."""
        if self._single_database_ref is not None:
            return self._single_database_ref
        return self._lookup(_LOOKUP_BY_ORG, clerk_organization_id,
                            what=f"clerk_organization_id={clerk_organization_id!r}",
                            cache_key=f"clerk:{clerk_organization_id}")

    def resolve_organization_by_id(self, organization_id: str) -> OrganizationRef:
        """Same, keyed by `organization_id`. For provisioning and health checks."""
        if self._single_database_ref is not None:
            return self._single_database_ref
        return self._lookup(_LOOKUP_BY_ORGANIZATION, organization_id,
                            what=f"organization_id={organization_id!r}",
                            cache_key=f"organization:{organization_id}")

    def list_active_organizations(self) -> list[str]:
        """Every organization whose database is provisioned and ready to serve.

        Nothing hands a background loop a tenant the way a request's Clerk
        header does — `orch/worker.py`'s embedded drain loop needs to
        enumerate its own work, and this is the one place that already knows
        how to ask the control plane. Filters on both gates `_lookup` checks
        per-request (`organizations.status = 'active'`, `organization_databases.
        status = 'ready'`), for the same reason: a suspended or still-
        provisioning organization is not something a background loop should
        be opening connections against.
        """
        if self._single_database_ref is not None:
            return [self._single_database_ref.organization_id]

        with self._control_pool.connection() as conn:
            rows = conn.execute(
                "SELECT o.organization_id"
                "  FROM organizations o"
                "  JOIN organization_databases d USING (organization_id)"
                " WHERE o.status = 'active' AND d.status = 'ready'"
                " ORDER BY o.organization_id"
            ).fetchall()
        return [r["organization_id"] for r in rows]

    def invalidate_organization(self, ref_or_id: Any = None) -> None:
        """Forget cached routes — for one organization, or all of them.

        Call this from anything that changes an organization's routing facts
        (provisioning, suspension, a migration fan-out). Without it a status
        change is invisible for up to `organization_ttl`; with it the cache
        is a latency optimisation rather than a correctness window.

        Takes an `OrganizationRef`, an `organization_id`, a
        `clerk_organization_id`, or nothing (meaning all). Over-invalidating
        costs one lookup, so the vague forms are deliberately accepted.
        """
        with self._cache_lock:
            if ref_or_id is None:
                self._ref_cache.clear()
                return
            ref = ref_or_id if isinstance(ref_or_id, OrganizationRef) else None
            if ref is not None:
                self._ref_cache.pop(f"organization:{ref.organization_id}", None)
                if ref.clerk_organization_id:
                    self._ref_cache.pop(f"clerk:{ref.clerk_organization_id}", None)
                return
            # A bare string could be either id. Drop both spellings rather
            # than make the caller know which one it is holding.
            self._ref_cache.pop(f"organization:{ref_or_id}", None)
            self._ref_cache.pop(f"clerk:{ref_or_id}", None)

    def _lookup(self, sql: str, key: str, *, what: str,
                cache_key: str | None = None) -> OrganizationRef:
        if cache_key is not None and self._organization_ttl > 0:
            with self._cache_lock:
                hit = self._ref_cache.get(cache_key)
                if hit is not None and hit[0] > time.monotonic():
                    return hit[1]

        with self._control_pool.connection() as conn:
            row = conn.execute(sql, (key,)).fetchone()

        if row is None:
            raise UnknownOrganization(f"no organization for {what}")

        ref = OrganizationRef(**row)

        # Two separate gates, reported separately: a suspended *organization* is a
        # billing/lifecycle fact, a non-ready *database* is a provisioning
        # fact. Collapsing them would make a half-provisioned organization look
        # indistinguishable from a cancelled one.
        if ref.organization_status != "active":
            raise OrganizationNotReady(ref.organization_id, ref.organization_status, where="organizations.status")
        if ref.db_status != "ready":
            raise OrganizationNotReady(ref.organization_id, ref.db_status, where="organization_databases.status")
        if (self._required_schema_version is not None
                and ref.schema_version != self._required_schema_version):
            raise SchemaBehind(
                f"organization {ref.organization_id!r} is on schema {ref.schema_version!r}, "
                f"code requires {self._required_schema_version!r}"
            )

        # Cached only here, past every gate — so the cache holds servable
        # routes and nothing else, and each refusal above keeps costing a
        # lookup rather than being remembered as a verdict.
        if cache_key is not None and self._organization_ttl > 0:
            with self._cache_lock:
                self._ref_cache[cache_key] = (
                    time.monotonic() + self._organization_ttl, ref)
        return ref

    # -- connect ------------------------------------------------------------

    def _dsn_for(self, ref: OrganizationRef) -> str:
        if self._single_database_ref is not None:
            return self._control_plane_dsn
        password = self._secret_resolver(ref.credential_ref)
        if not password:
            # Named, never printed. An error carrying the value would put the
            # password in logs, which is the one place exists to keep it out of.
            raise SecretMissing(
                f"secret {ref.credential_ref!r} (organization {ref.organization_id!r}) is not set"
            )
        return (
            f"postgresql://{quote(ref.role_name)}:{quote(password)}"
            f"@{ref.host}/{quote(ref.database_name)}"
            f"?sslmode={self._sslmode}&channel_binding={self._channel_binding}"
        )

    def pool_for(self, ref: OrganizationRef) -> ConnectionPool:
        """The organization's pool, created on first use and LRU-evicted past
        `max_pools` ( — LRU with a ceiling, written down rather than
        assumed)."""
        with self._lock:
            pool = self._pools.get(ref.organization_id)
            if pool is not None:
                self._pools.move_to_end(ref.organization_id)
                return pool

            pool = ConnectionPool(
                self._dsn_for(ref), min_size=0, max_size=self._pool_max,
                open=True,
                # AUTOCOMMIT, and this is a latency decision with a correctness
                # precondition — read both halves before changing it.
                #
                # psycopg3 defaults to `autocommit=False`, which means every
                # checkout that runs a plain `conn.execute` pays THREE round
                # trips instead of one: an implicit `BEGIN` before the
                # statement, the statement, and a `ROLLBACK` when the pool
                # takes the connection back. On a Neon compute one region away
                # that measured 210ms per checkout against a 71ms network
                # floor — i.e. two thirds of the cost of every read in this
                # app was transaction bookkeeping for statements that do not
                # need a transaction. Reads are the overwhelming majority of
                # what goes through here.
                #
                # THE PRECONDITION: with autocommit on, a multi-statement write
                # is only atomic if it says so. Every one in `pg_store.py`
                # already does — `write()`'s delete+insert, `reset()`,
                # `delete_file()` and the explode-key path all wrap themselves
                # in an explicit `with conn.transaction():`, which behaves
                # identically under autocommit. The one multi-statement block
                # that does not is `claim_turn`, and it does not need to: its
                # atomicity is a single conditional `update ... where
                # handled_by is null`, and the `select` after it is a
                # diagnostic that only runs when that update matched nothing.
                #
                # So: a NEW multi-statement write added to `pg_store.py` must
                # open its own `conn.transaction()`. Under the old default it
                # would have been atomic by accident; now it is atomic only on
                # purpose, which is the tradeoff being made here deliberately.
                #
                # `**_KEEPALIVE_KWARGS` — see its own docstring: a clean Neon
                # shutdown is already caught below by `_check_if_idle`; this is
                # for the socket that dies WITHOUT a clean close, which
                # otherwise hangs a checkout on the OS's own multi-minute
                # retransmission timeout instead of failing fast.
                kwargs={"row_factory": dict_row, "autocommit": True, **_KEEPALIVE_KWARGS},
                # Validate on CHECKOUT, and this is not belt-and-braces: every
                # tenant database is a Neon compute that scales to zero when
                # idle, and it terminates its connections on the way down. The
                # pool has no way to know — it hands out a socket that looks
                # open, and the first query on it raises `AdminShutdown:
                # terminating connection due to administrator command`. To the
                # user that is a 500 on whatever page they happened to load
                # first after a quiet spell, which is the shape of a bug that
                # never reproduces when you go looking for it.
                #
                # `_check_if_idle` runs that trivial round trip only for a
                # connection idle long enough to have died (see its docstring)
                # and, on failure, discards it and tries the next — so the
                # failure mode is still a reconnect rather than an error,
                # without charging every checkout for the privilege.
                check=_check_if_idle,
                configure=_stamp,
                reset=_stamp,
                # Bounded so a scaled-to-zero compute surfaces as a timeout with
                # a name on it rather than a request that hangs until the
                # frontend gives up. A cold Neon start is a few seconds.
                timeout=15.0,
                # Recycle before Neon's own idle cutoff can strand a connection
                # that was checked out and then held. Cheap: `min_size=0`, so an
                # idle pool holds nothing to recycle in the first place.
                max_idle=300.0,
            )
            self._pools[ref.organization_id] = pool

            while len(self._pools) > self._max_pools:
                _, evicted = self._pools.popitem(last=False)
                evicted.close()
            return pool

    def connection_for(self, organization_id: str):
        """Context manager yielding a connection to that organization's database.

        Provisioning and health checks only — application code wants
        `store_for()`.
        """
        return self.pool_for(self.resolve_organization_by_id(organization_id)).connection()

    # -- the entry point everything else should use -------------------------

    def store_for(self, organization_id: str):
        """The `Store` port (`port.py`), bound to that organization's database."""
        factory = self._store_factory
        if factory is None:
            # Defaults to Postgres, and still never falls back to JsonStore —
            # a silent switch of storage engine is exactly the "silent
            # degradation in an audit product" that ` § How to
            # execute` rule 2 forbids. Imported here rather than at module
            # scope so `routing.py` stays importable without the adapter.
            from .pg_store import pg_store_factory

            factory = pg_store_factory
        ref = self.resolve_organization_by_id(organization_id)
        return factory(self.pool_for(ref), ref)

    def read_model_for(self, organization_id: str):
        """The `ReadModel` port (`read_model.py`), bound to that organization's database.

        Beside `store_for` and sharing its pool, which is the whole reason it
        lives on `Router` rather than being constructed at the call site: T-08
        caps how many connections a Neon project will give us, so a second pool
        per organization would halve the organizations one process can serve.

        Same fail-closed lookup as `store_for` — a read model is not a weaker
        thing than a store, and an unresolvable organization must not become a
        readable one.
        """
        from .read_model import pg_read_model_factory

        ref = self.resolve_organization_by_id(organization_id)
        return pg_read_model_factory(self.pool_for(ref), ref)

    # -- lifecycle ----------------------------------------------------------

    def close(self) -> None:
        with self._lock:
            for pool in self._pools.values():
                pool.close()
            self._pools.clear()
        self._control_pool.close()

    def __enter__(self) -> "Router":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
