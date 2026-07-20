"""FastAPI app — thin routes over joins.py. No endpoint hand-codes a
pipeline path; every path goes through resolve.py via joins.py."""
from __future__ import annotations

import sys
from pathlib import Path

from fastapi import FastAPI, HTTPException

from . import bugs as bugs_module
from . import files as files_module
from . import journey as journey_module
from . import joins, recon
from . import recon_session
from .findings import read_or_regenerate_findings, write_findings
from .resolve import find_cases_root, freshness_token, list_cases
from .status_split import read_or_regenerate_status_split, write_status_split

# session_loop.py (backend/agents) is the minimal drain step that actually
# answers a queued chat message — see docs/p3-recon/p3-recon-design.md's
# orchestrator loop for the full (unbuilt) version this stands in for.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "agents"))
import session_loop  # noqa: E402

app = FastAPI(title="tax audit client-api")


def _case_dir(case_id: str) -> Path:
    root = find_cases_root()
    case_dir = root / "cases" / case_id
    if not case_dir.is_dir():
        raise HTTPException(status_code=404, detail=f"no such case: {case_id!r}")
    return case_dir


@app.get("/cases")
def get_cases():
    return {"cases": list_cases()}


@app.get("/cases/{case_id}/freshness")
def get_freshness(case_id: str):
    case_dir = _case_dir(case_id)
    return {"token": freshness_token(case_dir)}


@app.get("/cases/{case_id}/patterns")
def get_patterns(
    case_id: str,
    file: str | None = None,
    status: str | None = None,
    hinted: bool | None = None,
    has_suggestion: bool | None = None,
    measure: str | None = None,
    q: str | None = None,
):
    case_dir = _case_dir(case_id)
    rows = joins.build_join1(case_dir)

    if file is not None:
        rows = [r for r in rows if r["source_file_name"] == file]
    if status is not None:
        rows = [r for r in rows if r["bucket"] == status]
    if hinted is not None:
        rows = [r for r in rows if r["hinted"] == hinted]
    if has_suggestion is not None:
        rows = [r for r in rows if r["has_suggestion"] == has_suggestion]
    if measure is not None:
        rows = [r for r in rows if r["measure"] and measure.lower() in r["measure"].lower()]
    if q is not None:
        needle = q.lower()
        rows = [
            r for r in rows
            if needle in r["template"].lower() or needle in r["pattern_id"].lower()
        ]

    return {"patterns": rows, "token": freshness_token(case_dir)}


@app.get("/cases/{case_id}/patterns/{pattern_id}")
def get_pattern_detail(case_id: str, pattern_id: str):
    case_dir = _case_dir(case_id)
    detail = joins.build_pattern_detail(case_dir, pattern_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"no such pattern: {pattern_id!r}")
    return {**detail, "token": freshness_token(case_dir)}


@app.get("/cases/{case_id}/measures")
def get_measures(case_id: str):
    case_dir = _case_dir(case_id)
    result = joins.build_measures(case_dir)
    return {**result, "token": freshness_token(case_dir)}


@app.get("/cases/{case_id}/status-split")
def get_status_split(case_id: str):
    case_dir = _case_dir(case_id)
    return read_or_regenerate_status_split(case_dir)


@app.get("/cases/{case_id}/case-summary")
def get_case_summary(case_id: str):
    case_dir = _case_dir(case_id)
    result = joins.build_case_summary(case_dir)
    return {**result, "token": freshness_token(case_dir)}


@app.post("/cases/{case_id}/refresh")
def post_refresh(case_id: str):
    """Regenerates client/status/* AND client/audit/* unconditionally (unlike
    the GET endpoints' stale-check)."""
    case_dir = _case_dir(case_id)
    split = write_status_split(case_dir)
    findings = write_findings(case_dir)
    return {**split, "findings_summary": findings["summary"], "token": freshness_token(case_dir)}


@app.get("/cases/{case_id}/findings")
def get_findings(case_id: str):
    """Auto-regenerates when the recorded freshness token is stale, else
    serves straight off disk — same safety net as GET /status-split."""
    case_dir = _case_dir(case_id)
    result = read_or_regenerate_findings(case_dir)
    return {**result, "token": freshness_token(case_dir)}


# ---------------------------------------------------------------------------
# OLD p4-reconciliation reader routes (pre-flip naming: this data comes from
# the archived batch pipeline, not the p3-recon session). Moved off
# `/cases/{id}/recon/*` — per task.md precondition (0), that path belongs to
# the new session now — onto `/cases/{id}/recon-legacy/*` so both can coexist
# without either numbering claiming the canonical path. Only Overview's
# ReconSummary widget still reads this; nothing here writes.
# ---------------------------------------------------------------------------

@app.get("/cases/{case_id}/recon-legacy/summary")
def get_recon_summary(case_id: str):
    case_dir = _case_dir(case_id)
    result = recon.build_recon_summary(case_dir)
    return {**result, "token": freshness_token(case_dir)}


@app.get("/cases/{case_id}/recon-legacy/ties")
def get_recon_ties(case_id: str):
    case_dir = _case_dir(case_id)
    result = recon.build_tie_join(case_dir)
    return {**result, "token": freshness_token(case_dir)}


@app.get("/cases/{case_id}/recon-legacy/ties/{tie_id}")
def get_recon_tie_detail(case_id: str, tie_id: str):
    case_dir = _case_dir(case_id)
    detail = recon.build_tie_detail(case_dir, tie_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"no such tie: {tie_id!r}")
    return {**detail, "token": freshness_token(case_dir)}


@app.get("/cases/{case_id}/recon-legacy/exceptions")
def get_recon_exceptions(case_id: str):
    case_dir = _case_dir(case_id)
    result = recon.build_exception_join(case_dir)
    return {**result, "token": freshness_token(case_dir)}


@app.get("/cases/{case_id}/recon-legacy/coverage")
def get_recon_coverage(case_id: str):
    case_dir = _case_dir(case_id)
    result = recon.build_coverage(case_dir)
    return {**result, "token": freshness_token(case_dir)}


@app.get("/cases/{case_id}/recon-legacy/sessions/{r_id}")
def get_recon_session(case_id: str, r_id: str):
    case_dir = _case_dir(case_id)
    detail = recon.session_detail(case_dir, r_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"no such session: {r_id!r}")
    return detail


@app.get("/cases/{case_id}/recon-legacy/planner-session")
def get_recon_planner_session(case_id: str):
    case_dir = _case_dir(case_id)
    detail = recon.planner_session(case_dir)
    if detail is None:
        raise HTTPException(status_code=404, detail="no planner session recorded for this case")
    return detail


@app.get("/cases/{case_id}/bugs")
def get_bugs(case_id: str):
    case_dir = _case_dir(case_id)
    return {**bugs_module.read_bugs(case_dir), "categories": list(bugs_module.CATEGORIES)}


@app.post("/cases/{case_id}/bugs", status_code=201)
def post_bug(case_id: str, payload: dict):
    case_dir = _case_dir(case_id)
    try:
        bug = bugs_module.create_bug(
            case_dir,
            refs=payload.get("refs") or {},
            category=payload.get("category", ""),
            title=payload.get("title", ""),
            description=payload.get("description", ""),
            created_by=payload.get("created_by", "local"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return bug


@app.patch("/cases/{case_id}/bugs/{bug_id}")
def patch_bug(case_id: str, bug_id: str, payload: dict):
    case_dir = _case_dir(case_id)
    try:
        bug = bugs_module.update_bug(case_dir, bug_id, payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    if bug is None:
        raise HTTPException(status_code=404, detail=f"no such bug: {bug_id!r}")
    return bug


@app.post("/cases/{case_id}/bugs/export")
def post_bugs_export(case_id: str, payload: dict | None = None):
    case_dir = _case_dir(case_id)
    try:
        return bugs_module.export_markdown(case_dir, (payload or {}).get("bug_ids"))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@app.get("/cases/{case_id}/files")
def get_case_files(case_id: str):
    case_dir = _case_dir(case_id)
    return {"files": files_module.list_case_files(case_dir), "token": freshness_token(case_dir)}


@app.get("/cases/{case_id}/files/{file_name}/demo")
def get_case_file_demo(case_id: str, file_name: str):
    case_dir = _case_dir(case_id)
    demo = files_module.build_file_demo(case_dir, file_name)
    if demo is None:
        raise HTTPException(status_code=404, detail=f"file not prepped or not found: {file_name!r}")
    return {**demo, "token": freshness_token(case_dir)}


@app.get("/cases/{case_id}/transactions/{txn_id}")
def get_transaction_journey(case_id: str, txn_id: str):
    case_dir = _case_dir(case_id)
    result = journey_module.build_journey(case_dir, txn_id)
    if result is None:
        raise HTTPException(status_code=404, detail=f"no such transaction: {txn_id!r}")
    return {**result, "token": freshness_token(case_dir)}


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

@app.get("/cases/{case_id}/recon/session")
def get_recon_session_state(case_id: str):
    _case_dir(case_id)  # 404 if the case itself doesn't exist
    if not recon_session.recon_session_exists(case_id):
        raise HTTPException(status_code=404, detail=f"no recon session for {case_id!r}")
    return recon_session.get_session(case_id)


@app.get("/cases/{case_id}/recon/plan")
def get_recon_plan(case_id: str):
    _case_dir(case_id)
    try:
        return recon_session.get_plan(case_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get("/cases/{case_id}/recon/ties/{proposal_id}")
def get_recon_session_tie(case_id: str, proposal_id: str):
    _case_dir(case_id)
    try:
        return recon_session.get_tie(case_id, proposal_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get("/cases/{case_id}/recon/followups")
def get_recon_followups(case_id: str):
    _case_dir(case_id)
    if not recon_session.recon_session_exists(case_id):
        raise HTTPException(status_code=404, detail=f"no recon session for {case_id!r}")
    return recon_session.get_followups(case_id)


@app.get("/cases/{case_id}/recon/chat")
def get_recon_chat(case_id: str, since: int = 0):
    """Read the rail — but first drain any stuck inbox events (self-healing:
    if a POST's synchronous drain died mid-way, the frontend's 5s poll
    retries it here instead of leaving the message queued forever)."""
    _case_dir(case_id)
    try:
        session_loop.drain_session(case_id)
    except Exception:
        pass  # reads must never 500 because a drain failed; the row stays pending
    return {"rows": recon_session.get_chat(case_id, since=since)}


@app.post("/cases/{case_id}/recon/actions", status_code=202)
def post_recon_action(case_id: str, payload: dict):
    _case_dir(case_id)
    recon_session.append_action_event(case_id, payload)
    session_loop.drain_session(case_id)
    return {"accepted": True}


@app.post("/cases/{case_id}/recon/chat", status_code=202)
def post_recon_chat(case_id: str, payload: dict):
    """Still 202-always at the HTTP layer (§6 contract unchanged), but drains
    the session synchronously before returning — there is no live background
    orchestrator loop yet, so this is the only thing that gets a reply
    committed for now."""
    _case_dir(case_id)
    recon_session.append_chat_event(case_id, payload)
    session_loop.drain_session(case_id)
    return {"accepted": True}


@app.post("/cases/{case_id}/recon/new-session", status_code=201)
def post_recon_new_session(case_id: str):
    """"New chat" — mints a genuinely blank cases/{id}/sessions/session-<n+1>/
    (no plan/ties carried over — no reconciliation done at all yet; the p3/
    dir appears only when intent routes there), unless the current session
    is already blank, in which case it stays on that number. See
    recon_session.create_new_session."""
    _case_dir(case_id)
    try:
        return recon_session.create_new_session(case_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
