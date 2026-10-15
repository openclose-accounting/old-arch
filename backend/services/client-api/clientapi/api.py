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
The earlier API read files from disk and exposed several reconciliation and
case-summary routes. The current API uses the workspace and chat routes and
stores records through the tenant database. The old file-backed session route
is no longer part of this service.
"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from pydantic import BaseModel

from . import deps, embedded_worker, routers as _routers
from .onboarding import router as onboarding_router


class HealthResponse(BaseModel):
    """Process liveness, intentionally independent of tenant readiness."""

    status: str


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Validate local routing and start the API-owned workflow worker."""
    embedded_worker._ensure_harness_importable()
    deps.local_mode()
    handle = embedded_worker.start()
    try:
        yield
    finally:
        embedded_worker.stop(handle)


# `InternalCallerDep` app-wide: every route — onboarding and the webhook
# included — answers only the Next server. See `deps.require_internal_caller`.
app = FastAPI(
    title="OpenClose client-api",
    lifespan=lifespan,
    dependencies=[deps.InternalCallerDep],
)


@app.get("/health", response_model=HealthResponse, tags=["system"])
def health() -> HealthResponse:
    """Return process liveness without touching Postgres or tenant routing."""

    return HealthResponse(status="ok")


@app.get("/", tags=["system"])
def root():
    """Service landing page indicating backend readiness."""
    return {
        "status": "ok",
        "service": "OpenClose client-api",
        "message": "Backend API is online on port 8001. Frontend Web UI runs on http://localhost:3000",
        "endpoints": {
            "health": "/health",
            "docs": "/docs",
            "cases": "/cases",
        },
    }

# Onboarding is the one router that is not case-scoped — it runs before the
# organization has a database, so it reaches the control plane rather than a
# tenant. See `onboarding.py`.
app.include_router(onboarding_router)

# Cases, files, workspace, records, chat, settings, and the Clerk webhook.
for _r in _routers.ALL:
    app.include_router(_r)
