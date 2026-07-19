"""platform-api routes for the NEW p3-recon session (docs/p3-recon/p3-recon-spec.md
§6) — reads `cases/<id>/recon/` (the tree built by
`backend/agents/orchestrator.py`). Deliberately separate from `recon.py`
(the OLD p4-reconciliation reader, under the pre-flip vocabulary) so the two
systems never collide on a route or an artifact path while the pN vocabulary
flip (task.md precondition ⓪) is still pending.

Contract (spec §6): this module never writes session state except
appending to `events_inbox.jsonl` — every other route is a read of
orchestrator-written snapshots. `POST /actions` and `/chat` return 202
always; validation is the orchestrator's job, not this module's.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from .resolve import find_cases_root


def _recon_dir(case_id: str, root: Optional[Path] = None) -> Path:
    root = root or find_cases_root()
    return root / "cases" / case_id / "recon"


def recon_session_exists(case_id: str) -> bool:
    return (_recon_dir(case_id) / "snapshot" / "session.json").exists()


def freshness_token(case_id: str) -> Optional[int]:
    """mtime of session.json — the single materialized-view file that
    changes on every orchestrator write."""
    path = _recon_dir(case_id) / "snapshot" / "session.json"
    return path.stat().st_mtime_ns if path.exists() else None


def get_session(case_id: str) -> dict:
    path = _recon_dir(case_id) / "snapshot" / "session.json"
    if not path.exists():
        raise FileNotFoundError(f"no recon session for {case_id!r}")
    return {**json.loads(path.read_text()), "token": freshness_token(case_id)}


def get_plan(case_id: str) -> dict:
    path = _recon_dir(case_id) / "case-memory" / "coverage_plan.json"
    if not path.exists():
        raise FileNotFoundError(f"no coverage plan for {case_id!r}")
    return json.loads(path.read_text())


def get_tie(case_id: str, proposal_id: str) -> dict:
    """Latest attempt's outcome for a tie/proposal id, plus its dispatch
    (for cell_refs/day_grid) and gate result."""
    tie_dir = _recon_dir(case_id) / "work" / "tie" / proposal_id
    if not tie_dir.exists():
        raise FileNotFoundError(f"no such proposal: {proposal_id!r}")
    attempts = sorted((p.name for p in tie_dir.iterdir() if p.is_dir()),
                      key=lambda n: int(n.lstrip("a")))
    if not attempts:
        raise FileNotFoundError(f"no attempts for proposal: {proposal_id!r}")
    latest = tie_dir / attempts[-1]
    outcome = json.loads((latest / "3_outcome.json").read_text()) if (latest / "3_outcome.json").exists() else {}
    dispatch_path = latest / "1_dispatch.json"
    dispatch = json.loads(dispatch_path.read_text()) if dispatch_path.exists() else {}
    return {"proposal_id": proposal_id, "attempt": attempts[-1], "outcome": outcome,
           "dispatch": dispatch, "attempts": attempts}


def get_findings(case_id: str, *, min_severity: Optional[str] = None) -> list[dict]:
    path = _recon_dir(case_id) / "log" / "findings_log.jsonl"
    if not path.exists():
        return []
    rows = [json.loads(l) for l in path.read_text().splitlines() if l.strip()]
    if min_severity == "warning":
        rows = [r for r in rows if r.get("severity") in ("warning", "blocking")]
    elif min_severity == "blocking":
        rows = [r for r in rows if r.get("severity") == "blocking"]
    return rows


def get_followups(case_id: str) -> dict:
    """Derived (spec §6): escalations + variances + findings >= warning +
    missing docs. Computed at read time from session + findings — nothing
    here is stored, it's a view."""
    session = get_session(case_id)
    plan = get_plan(case_id)
    findings = get_findings(case_id, min_severity="warning")

    escalations = [q for q in session.get("pending_questions", []) if q.get("status") == "open"]
    missing_docs = [e for e in plan.get("entries", []) if e.get("status") == "missing_document"]
    open_exceptions = [{"plan_id": k, **v} for k, v in session.get("plan_status", {}).items()
                      if v.get("status") == "tied_with_open_exception"]
    return {
        "escalations": escalations, "missing_documents": missing_docs,
        "open_exceptions": open_exceptions, "findings": findings,
        "token": session.get("token"),
    }


def get_chat(case_id: str, *, since: int = 0) -> list[dict]:
    path = _recon_dir(case_id) / "log" / "chat.jsonl"
    if not path.exists():
        return []
    rows = [json.loads(l) for l in path.read_text().splitlines() if l.strip()]
    return rows[since:]


def append_action_event(case_id: str, event: dict) -> None:
    """POST /cases/{id}/recon/actions — appends a `source: button` event.
    202 always; the orchestrator validates (pending check, options,
    idempotency, revision) on its own next drain."""
    _append_inbox(case_id, {**event, "source": "button"})


def append_chat_event(case_id: str, event: dict) -> None:
    """POST /cases/{id}/recon/chat — appends a `source: chat` event."""
    _append_inbox(case_id, {**event, "source": "chat"})


def _append_inbox(case_id: str, event: dict) -> None:
    inbox_path = _recon_dir(case_id) / "log" / "events_inbox.jsonl"
    inbox_path.parent.mkdir(parents=True, exist_ok=True)
    with inbox_path.open("a") as f:
        f.write(json.dumps(event) + "\n")
