"""FastAPI app — thin routes over the tenant database.

Step D moved every route the frontend calls onto Postgres; they live in
`routers/`, one module per `frontend/lib/api/*.ts` module, and each resolves its
organization through `deps.tenant`. This file is now the assembly point plus the
one route family that has not moved yet.

What is left here, and why
--------------------------
`/cases/{id}/recon/*` — the pre-step-D session surface, served by
`recon_bridge.py` off the on-disk harness tree. The frontend does not call it
(the new workspace and chat routers replaced it), but the harness refactor in
step C is actively rewriting `recon_bridge`, so retiring it is that step's call
to make, not this one's.

Everything else that read from disk — patterns, measures, status-split,
case-summary, freshness, refresh, recon-legacy, bugs, and the modules behind
them — is in `archive/backend/client-api-disk/`.
"""
from __future__ import annotations

from fastapi import FastAPI, HTTPException

from . import recon_bridge
from . import routers as _routers
from .onboarding import router as onboarding_router
from .resolve import find_cases_root

app = FastAPI(title="tax audit client-api")

# Onboarding is the one router here that is not case-scoped — it runs before the
# organization has a database. See `onboarding.py`.
app.include_router(onboarding_router)

# The database-backed routes: cases, files, workspace, records, chat, settings,
# and the Clerk webhook.
for _r in _routers.ALL:
    app.include_router(_r)


def _case_dir(case_id: str):
    """Disk lookup, for the `/recon/*` family only.

    Every other route asks the DATABASE whether a case exists (`deps.require_case`).
    This one still asks the filesystem because `recon_bridge` reads the harness
    tree, and the two must agree about what "case exists" means or the bridge
    404s on cases it can actually serve.
    """
    root = find_cases_root()
    case_dir = root / "cases" / case_id
    if not case_dir.is_dir():
        raise HTTPException(status_code=404, detail=f"no such case: {case_id!r}")
    return case_dir


# ---------------------------------------------------------------------------
# p3-recon session routes (docs/p3-recon/p3-recon-spec.md §6) — the NEW
# session tree under cases/{id}/recon/. Now at the spec's literal canonical
# path (`/cases/{id}/recon/*`) — task.md precondition (0) is satisfied: the
# old p4-reconciliation reader routes that used to sit here moved to
# `/cases/{id}/recon-legacy/*` above, so the two numberings no longer
# collide on a path.
#
# platform-api never writes session state here except appending to
# inbox.jsonl; POST /actions and /chat return 202 always —
# validation is the orchestrator's job on its next drain.
# ---------------------------------------------------------------------------

# NOTE (rewire): these routes now read/write the NEW agent harness
# (notes/agent-task.md, sandbox/) via recon_bridge.py instead of the old
# orchestrator.py / cases/{id}/p3/session-<n>/ tree — see recon_bridge.py's
# module docstring for the mapping decisions. The HTTP contract below is
# UNCHANGED so the frontend needed no edits.

@app.get("/cases/{case_id}/recon/session")
def get_recon_session_state(case_id: str):
    _case_dir(case_id)  # 404 if the case itself doesn't exist
    if not recon_bridge.recon_session_exists(case_id):
        raise HTTPException(status_code=404, detail=f"no recon session for {case_id!r}")
    return recon_bridge.get_session(case_id)


@app.get("/cases/{case_id}/recon/plan")
def get_recon_plan(case_id: str):
    _case_dir(case_id)
    try:
        return recon_bridge.get_plan(case_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get("/cases/{case_id}/recon/ties/{proposal_id}")
def get_recon_session_tie(case_id: str, proposal_id: str):
    _case_dir(case_id)
    try:
        return recon_bridge.get_tie(case_id, proposal_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get("/cases/{case_id}/recon/followups")
def get_recon_followups(case_id: str):
    _case_dir(case_id)
    if not recon_bridge.recon_session_exists(case_id):
        raise HTTPException(status_code=404, detail=f"no recon session for {case_id!r}")
    return recon_bridge.get_followups(case_id)


@app.get("/cases/{case_id}/recon/chat")
def get_recon_chat(case_id: str, since: int = 0):
    _case_dir(case_id)
    return {"rows": recon_bridge.get_chat(case_id, since=since)}


@app.post("/cases/{case_id}/recon/actions", status_code=202)
def post_recon_action(case_id: str, payload: dict):
    _case_dir(case_id)
    recon_bridge.append_action_event(case_id, payload)
    return {"accepted": True}


@app.post("/cases/{case_id}/recon/chat", status_code=202)
def post_recon_chat(case_id: str, payload: dict):
    """Still 202-always at the HTTP layer (§6 contract unchanged), but drives
    the harness synchronously before returning (recon_bridge._drive_turn) —
    same trade-off the old session_loop.py made, now against the new orch
    loop instead of recon_runtime.py."""
    _case_dir(case_id)
    recon_bridge.append_chat_event(case_id, payload)
    return {"accepted": True}


@app.post("/cases/{case_id}/recon/new-session", status_code=201)
def post_recon_new_session(case_id: str):
    """"New chat" — resets the conversation only; case-level recon truth is
    kept. See recon_bridge.create_new_session."""
    _case_dir(case_id)
    try:
        return recon_bridge.create_new_session(case_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
