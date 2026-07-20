"""platform-api routes for the NEW p3-recon session (docs/p3-recon/p3-recon-spec.md
§6) — reads `cases/<id>/p3/session-<N>/` (the tree built by
`backend/agents/orchestrator.py`, one numbered dir per session; the active
session is always the highest N). Deliberately separate from `recon.py`
(the OLD p4-reconciliation reader, under the pre-flip vocabulary, whose
routes live at `/recon-legacy/*`) so the two systems never collide on a
route or an artifact path.

Contract (spec §6): this module's only *session-mutating* write is
`create_new_session` ("New chat" — mints a genuinely blank session-<N+1>/,
see below); everything else is either a read of orchestrator-written
snapshots or an append to `events_inbox.jsonl`. `POST /actions` and `/chat`
return 202 always; validation is the orchestrator's job, not this module's.
"""

from __future__ import annotations

import datetime as _dt
import json
from pathlib import Path
from typing import Optional

from .resolve import find_cases_root


def _p3_dir(case_id: str, root: Optional[Path] = None) -> Path:
    root = root or find_cases_root()
    return root / "cases" / case_id / "p3"


def _session_indices(case_id: str, root: Optional[Path] = None) -> list[int]:
    p3_dir = _p3_dir(case_id, root)
    if not p3_dir.is_dir():
        return []
    indices = []
    for d in p3_dir.iterdir():
        if d.is_dir() and d.name.startswith("session-"):
            try:
                indices.append(int(d.name.removeprefix("session-")))
            except ValueError:
                continue
    return sorted(indices)


def _session_dir(case_id: str, root: Optional[Path] = None) -> Path:
    """The active session — always the highest-numbered `session-<N>/`.
    Falls back to `session-0` (possibly nonexistent) when none exist yet, so
    callers still get a path to check `.exists()` against."""
    root = root or find_cases_root()
    indices = _session_indices(case_id, root)
    n = indices[-1] if indices else 0
    return _p3_dir(case_id, root) / f"session-{n}"


def recon_session_exists(case_id: str) -> bool:
    return (_session_dir(case_id) / "snapshot" / "session.json").exists()


def freshness_token(case_id: str) -> Optional[int]:
    """mtime of session.json — the single materialized-view file that
    changes on every orchestrator write."""
    path = _session_dir(case_id) / "snapshot" / "session.json"
    return path.stat().st_mtime_ns if path.exists() else None


def get_session(case_id: str) -> dict:
    path = _session_dir(case_id) / "snapshot" / "session.json"
    if not path.exists():
        raise FileNotFoundError(f"no recon session for {case_id!r}")
    return {**json.loads(path.read_text()), "token": freshness_token(case_id)}


def get_plan(case_id: str) -> dict:
    path = _session_dir(case_id) / "case-memory" / "coverage_plan.json"
    if not path.exists():
        raise FileNotFoundError(f"no coverage plan for {case_id!r}")
    return json.loads(path.read_text())


def get_tie(case_id: str, proposal_id: str) -> dict:
    """Latest attempt's outcome for a tie/proposal id, plus its dispatch
    (for cell_refs/day_grid) and gate result."""
    tie_dir = _session_dir(case_id) / "work" / "tie" / proposal_id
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
    path = _session_dir(case_id) / "log" / "findings_log.jsonl"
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
    path = _session_dir(case_id) / "log" / "chat.jsonl"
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
    inbox_path = _session_dir(case_id) / "log" / "events_inbox.jsonl"
    inbox_path.parent.mkdir(parents=True, exist_ok=True)
    with inbox_path.open("a") as f:
        f.write(json.dumps(event) + "\n")


def _is_blank(session_dir: Path) -> bool:
    """No chat activity yet — neither side has said anything. Used to
    decide whether "New chat" needs a new number at all."""
    for name in ("chat.jsonl", "events_inbox.jsonl"):
        path = session_dir / "log" / name
        if path.exists() and path.read_text().strip():
            return False
    return True


def _write_blank_session(session_dir: Path, case_id: str) -> None:
    """A genuinely empty session — no plan, no ties, no case-memory, no
    findings. Not a clone of anything: "new chat" means no reconciliation
    has been done at all yet, same as a case that's never been run."""
    for sub in ("log", "snapshot", "case-memory", "work/tie", "work/recon", "work/plan"):
        (session_dir / sub).mkdir(parents=True, exist_ok=True)

    for name in ("chat.jsonl", "events_inbox.jsonl", "findings_log.jsonl", "audit_log.jsonl",
                 "notes_history.jsonl", "hypotheses_history.jsonl", "session_history.jsonl"):
        (session_dir / "log" / name).write_text("")

    (session_dir / "snapshot" / "notes.md").write_text("")
    (session_dir / "snapshot" / "hypotheses.json").write_text(json.dumps({"hypotheses": [], "hints": []}))

    now = _dt.datetime.now().astimezone().isoformat()
    session_json = {
        "case_id": case_id, "revision": 0, "phase": "profiling",
        "started_at": now, "closed_at": None,
        "applied_event_ids": [], "plan_status": {}, "pool": [],
        "confirmed": [], "rejected": [], "pending_questions": [],
        "budgets": {}, "findings_summary": {"warning": 0, "cosmetic": 0, "blocking": 0, "total": 0},
        "wake_count": 0,
    }
    (session_dir / "snapshot" / "session.json").write_text(json.dumps(session_json, indent=2))
    (session_dir / "case-memory" / "coverage_plan.json").write_text(
        json.dumps({"revision": 0, "approved_at": None, "approved_by": None, "entries": []})
    )


def create_new_session(case_id: str) -> dict:
    """"New chat" (POST /cases/{id}/recon/new-session). Two rules:

    1. A new session starts completely blank — no plan, no ties, no
       case-memory carried over from the previous one. "New chat" means no
       reconciliation has happened yet, not just a cleared conversation.
    2. If the *current* session is already blank (nobody's said anything in
       it — see _is_blank), stay on it rather than minting an unused
       number; session-<N+1> is only created once session-<N> has actually
       been used."""
    root = find_cases_root()
    indices = _session_indices(case_id, root)
    current = _session_dir(case_id, root)
    if not current.exists():
        raise FileNotFoundError(f"no recon session for {case_id!r}")

    if _is_blank(current):
        return {"session": current.name, "previous": current.name, "created": False}

    next_index = (indices[-1] + 1) if indices else 1
    new_dir = _p3_dir(case_id, root) / f"session-{next_index}"
    _write_blank_session(new_dir, case_id)

    return {"session": new_dir.name, "previous": current.name, "created": True}
