"""embedded_worker.py — runs `orch.worker`'s drain loop inside this process,
for as long as it lives.

`chat.py:post_turn` returns 202 and writes the row; nothing else was making the
other half of that contract true (`orch/worker.py`'s own docstring: "the chat
pane accepted messages and silently never answered them"). Until now the only
thing that closed the loop was a human remembering to run

    python3 backend/harness/orch/worker.py --organization <org>

in a spare terminal — which is not a step of THIS app, so it was routinely not
running, and a turn posted while it was down sat `handled_by IS NULL` forever
(the frontend's `ChatPane` poll never stops, because nothing was there to make
it stop). This module makes draining part of the app's own lifecycle instead
of a separate, easily-forgotten process: start `clientapi.api:app` and the
drain loop is running, full stop.

Every uvicorn WORKER PROCESS that serves this app runs its own copy of this
loop. That is safe, not merely tolerated: `pg_store.PgStore.claim_turn` is a
single conditional `UPDATE ... WHERE handled_by IS NULL`, so two loops racing
the same turn cost one wasted agent round at worst (`R-56`'s "one bad turn
must not stop the queue" reasoning, one level up) — never a double reply,
never corrupted state. `--reload`'s single child process is the only shape
this actually runs under today; `--workers N>1` would run N redundant loops,
which is wasteful but not incorrect.
"""

from __future__ import annotations

import logging
import os
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

from . import deps

logger = logging.getLogger("clientapi.embedded_worker")

#: Set to "0" to disable — for a deployment that deliberately runs draining
#: as its own independently-scaled service instead of piggybacking on every
#: API replica. Enabled by default: "part of the app" is the point.
DISABLE_ENV = "CLIENT_API_EMBEDDED_WORKER"

#: Seconds between polls. Same default `orch/worker.py --interval` uses.
INTERVAL_ENV = "WORKER_POLL_INTERVAL"
_DEFAULT_INTERVAL = 3.0


@dataclass
class Handle:
    thread: threading.Thread
    stop_event: threading.Event


def _embedded_worker_organizations() -> list[str] | None:
    """Return the organization scope the API-owned worker should drain.

    A multi-tenant deployment discovers active organizations from the control
    plane. Local single-database mode has no separate control-plane tenant
    registry to discover from, so it must use the configured development
    organization explicitly.
    """
    if os.environ.get("OPEN_CLOSE_SINGLE_DATABASE") == "1":
        return [os.environ.get("OPEN_CLOSE_DEV_ORGANIZATION_ID", "organization-dev")]
    return None


def _ensure_harness_importable() -> None:
    """`deps.ensure_store_importable()` puts `backend/` on `sys.path`, which is
    enough for `store.routing` but not for `orch.worker` — that lives under
    `backend/harness/`, the same second path entry `orch/worker.py` itself
    inserts when run as a script. Mirrored here rather than folded into
    `ensure_store_importable`, which other callers depend on meaning
    "`store` is importable" and nothing wider.
    """
    from . import resolve  # noqa: PLC0415 — deps.ensure_store_importable's own lazy-import style

    harness = str(resolve.find_repo_root() / "backend" / "harness")
    if harness not in sys.path:
        sys.path.insert(0, harness)


def start() -> Handle | None:
    """Begins the drain loop in a daemon thread. Returns `None` — a silent,
    logged skip rather than a startup failure — when either:

    - `CLIENT_API_EMBEDDED_WORKER=0` is set (the opt-out),
    - this process is running under pytest, or
    - no control-plane database is configured.

    The pytest check is the one that actually matters in THIS repo: `.env`
    carries real Neon credentials (dev tooling needs them), so "no control-
    plane configured" is never true here, and `deps.router()` would happily
    build a REAL connection pool against them. Discovered the expensive way —
    `test_routers.py`'s ~15 `TestClient(app)` instantiations went from 0.6s to
    21s, each one opening a real pool and spawning a real background thread,
    because `deps.router()` succeeded for real. `PYTEST_CURRENT_TEST` is set
    by pytest for the duration of every test regardless of what credentials
    happen to be sitting in `.env`, so this is the one check that is not
    hostage to the environment being otherwise well-behaved.

    The DSN check stays as defense in depth for a CI environment that runs
    this app WITHOUT pytest and WITHOUT a control-plane DSN either — that must
    still be a clean, logged skip, not a startup crash.
    """
    if os.environ.get(DISABLE_ENV, "1") == "0":
        logger.info("embedded worker disabled via %s=0", DISABLE_ENV)
        return None

    if "PYTEST_CURRENT_TEST" in os.environ:
        logger.info("embedded worker not started: running under pytest")
        return None

    try:
        router = deps.router()
    except Exception:
        logger.info("embedded worker not started: no control-plane database configured")
        return None

    _ensure_harness_importable()
    from orch.worker import run_loop  # noqa: PLC0415 — needs the path insert above first

    interval = float(os.environ.get(INTERVAL_ENV, _DEFAULT_INTERVAL))
    stop_event = threading.Event()

    def _run() -> None:
        organizations = _embedded_worker_organizations()
        if organizations is None:
            logger.info("embedded worker draining every active organization every %ss", interval)
        else:
            logger.info("embedded worker draining %s every %ss", organizations, interval)
        # Multi-tenant mode discovers organizations on every pass. Local
        # single-database mode uses its configured development organization;
        # that database intentionally has no control-plane tenant registry.
        run_loop(router, organizations=organizations, case=None, interval=interval,
                no_recon=False, stop_event=stop_event, verbose=True)

    thread = threading.Thread(target=_run, name="embedded-drain-loop", daemon=True)
    thread.start()
    return Handle(thread=thread, stop_event=stop_event)


def stop(handle: Handle | None, *, timeout: float = 5.0) -> None:
    """Signals the loop to stop at its next check (promptly — `run_loop`
    waits on `stop_event`, not a plain sleep, exactly so shutdown does not
    block for a stray `interval` seconds) and joins it. The thread is a
    daemon regardless, so a `join` that times out still cannot hang process
    exit — this is a clean-shutdown courtesy, not a safety requirement.
    """
    if handle is None:
        return
    handle.stop_event.set()
    handle.thread.join(timeout=timeout)
