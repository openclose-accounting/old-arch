"""FastAPI app — the tenant database, and nothing else.

This service reads and writes no files. Every route resolves an organization
through `deps.tenant` and talks to Postgres through one of two ports —
`PgStore` for writes, `PgReadModel` for reads. There is no `cases/` root here,
no `find_cases_root`, and no filesystem path anywhere in a request's execution.

The routes live in `routers/`, one module per `frontend/lib/api/*.ts` module, so
the contract has exactly two files per resource and a reviewer can diff them side
by side.

The one thing here that is not a route: `lifespan` starts `embedded_worker`'s
drain loop for as long as this process runs, closing the write-then-enqueue
contract `chat.py:post_turn` opens (202, then "the worker is told about it
separately") without a human remembering to run `orch/worker.py` by hand in a
spare terminal. See `embedded_worker.py` for what that does and does not do.

What used to be here
--------------------
Everything disk-backed is in `archive/backend/client-api-disk/`: the pattern,
measure, status-split, case-summary, freshness, refresh, recon-legacy and bug
routes with the ten modules behind them, and `recon_bridge.py` — the pre-step-D
session surface that read the harness tree off disk. The frontend replaced that
last one with the workspace and chat routers, and nothing but this file imported
it.

`recon_session.py` has since moved to `backend/harness/agents/legacy_session.py`,
so no module in this package knows a path any more. Of its three former importers
only `agents/recon_runtime.py` is left, and only in that module's unreachable
half: `agents/session_loop.py` is archived, and `agents/llm_client.py` now logs
through the Store instead of the `p3/session-N/` tree.
"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI

from . import deps, embedded_worker, routers as _routers
from .onboarding import router as onboarding_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    handle = embedded_worker.start()
    try:
        yield
    finally:
        embedded_worker.stop(handle)


# `InternalCallerDep` app-wide: every route — onboarding and the webhook
# included — answers only the Next server. See `deps.require_internal_caller`.
app = FastAPI(
    title="tax audit client-api",
    lifespan=lifespan,
    dependencies=[deps.InternalCallerDep],
)

# Onboarding is the one router that is not case-scoped — it runs before the
# organization has a database, so it reaches the control plane rather than a
# tenant. See `onboarding.py`.
app.include_router(onboarding_router)

# Cases, files, workspace, records, chat, settings, and the Clerk webhook.
for _r in _routers.ALL:
    app.include_router(_r)
