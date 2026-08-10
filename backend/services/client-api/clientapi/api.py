"""FastAPI app — the tenant database, and nothing else.

This service reads and writes no files. Every route resolves an organization
through `deps.tenant` and talks to Postgres through one of two ports —
`PgStore` for writes, `PgReadModel` for reads. There is no `cases/` root here,
no `find_cases_root`, and no filesystem path anywhere in a request's execution.

The routes live in `routers/`, one module per `frontend/lib/api/*.ts` module, so
the contract has exactly two files per resource and a reviewer can diff them side
by side.

What used to be here
--------------------
Everything disk-backed is in `archive/backend/client-api-disk/`: the pattern,
measure, status-split, case-summary, freshness, refresh, recon-legacy and bug
routes with the ten modules behind them, and `recon_bridge.py` — the pre-step-D
session surface that read the harness tree off disk. The frontend replaced that
last one with the workspace and chat routers, and nothing but this file imported
it.

`recon_session.py` is the one module left in this package that knows a path, and
this service does not use it: the HARNESS imports it (`agents/session_loop.py`,
`agents/recon_runtime.py`, `agents/llm_client.py`) for the legacy `p3/session-N/`
tree. It belongs under `backend/harness/`, and should move there when that tree
goes — it is left in place only because those three importers are the step-C
refactor's surface, not this one's.
"""
from __future__ import annotations

from fastapi import FastAPI

from . import routers as _routers
from .onboarding import router as onboarding_router

app = FastAPI(title="tax audit client-api")

# Onboarding is the one router that is not case-scoped — it runs before the
# organization has a database, so it reaches the control plane rather than a
# tenant. See `onboarding.py`.
app.include_router(onboarding_router)

# Cases, files, workspace, records, chat, settings, and the Clerk webhook.
for _r in _routers.ALL:
    app.include_router(_r)
