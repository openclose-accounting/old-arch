"""legacy_session.py — the on-disk p3-recon session tree, layout v2.

MOVED from `client-api/clientapi/recon_session.py`, and renamed, because it had
stopped being what its old name said. No HTTP route calls it: step D retired
`/cases/{id}/recon/*` along with `recon_bridge.py`. Its only importers are in
this directory — `session_loop.py`, `recon_runtime.py`, `llm_client.py` — so it
was a harness module living in the client-api package, which made the harness
depend on the API rather than the other way round.

It is the LEGACY path and the last thing in the harness that keeps case data on
disk. The live orch path (`orch/run.py` -> `recon_adapter.run_task`) writes
everything through the Store and does not import this. When `session_loop.py`
and `orchestrator.py` are retired, this goes with them.

Original docstring follows.

---

platform-api routes for the p3-recon session, layout v2
(docs/p3-recon/p3-recon-spec.md §2): the conversation lives at
`cases/<id>/sessions/session-<n>/` (always present; active = highest n) and
the analysis at `cases/<id>/p3/session-<n>/` (created lazily by the
orchestrator when intent first routes an event to recon). Deliberately
separate from `recon.py` (the OLD p4-reconciliation reader, `/recon-legacy/*`)
so the two systems never collide on a route or an artifact path.

Contract (spec §6): this module's only *session-mutating* writes are
`create_new_session` ("New chat" — mints a blank sessions/session-<n+1>/) and
appends to `inbox.jsonl` (the one file platform-api owns; everything else is
orchestrator-written). `POST /actions` and `/chat` return 202 always;
validation is the orchestrator's job on its next drain.

v2 reading rules: `.jsonl` = append-only chrono; current state = last row
(`session.jsonl`); the chat rail is derived from `turns.jsonl` (handled turns,
intent + reply nested) plus trailing `inbox.jsonl` events that have no turn
row yet (pending). Pre-v2 `p3/session-0` trees are frozen v1 history — not
read here.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
from pathlib import Path
from typing import Optional

CASES_ROOT_ENV = "TAX_CASES_ROOT"


def find_cases_root(start: Path | None = None) -> Path:
    """The directory that CONTAINS a `cases/` directory.

    Its own copy rather than an import from `clientapi.resolve`: this module
    moved into the harness precisely so the harness would stop importing the API
    package, and reaching back for one helper would put that dependency straight
    back. It is a dozen lines, and the API's copy is on its way out with the
    rest of the disk layer.

    `TAX_CASES_ROOT` overrides the walk-up, and points at the PARENT of `cases/`
    — the test suite sets it rather than monkeypatching.
    """
    override = os.environ.get(CASES_ROOT_ENV)
    if override:
        root = Path(override).resolve()
        if not (root / "cases").is_dir():
            raise FileNotFoundError(
                f"{CASES_ROOT_ENV}={override} has no cases/ directory "
                f"(it should be the PARENT of cases/, not cases/ itself)"
            )
        return root
    here = (start or Path(__file__)).resolve()
    for candidate in (here, *here.parents):
        if (candidate / "cases").is_dir():
            return candidate
    raise FileNotFoundError(f"no cases/ directory found above {here}")


def _sessions_root(case_id: str, root: Optional[Path] = None) -> Path:
    root = root or find_cases_root()
    return root / "cases" / case_id / "sessions"


def _p3_root(case_id: str, root: Optional[Path] = None) -> Path:
    root = root or find_cases_root()
    return root / "cases" / case_id / "p3"


def _session_indices(case_id: str, root: Optional[Path] = None) -> list[int]:
    sessions = _sessions_root(case_id, root)
    if not sessions.is_dir():
        return []
    indices = []
    for d in sessions.iterdir():
        if d.is_dir() and d.name.startswith("session-"):
            try:
                indices.append(int(d.name.removeprefix("session-")))
            except ValueError:
                continue
    return sorted(indices)


def _session_dir(case_id: str, root: Optional[Path] = None) -> Path:
    """The active conversation dir — always the highest-numbered
    `sessions/session-<n>/`. Falls back to `session-0` (possibly nonexistent)
    when none exist yet, so callers still get a path to `.exists()` against."""
    root = root or find_cases_root()
    indices = _session_indices(case_id, root)
    n = indices[-1] if indices else 0
    return _sessions_root(case_id, root) / f"session-{n}"


def p3_session_dir(case_id: str, root: Optional[Path] = None) -> Path:
    """THE way to locate a session's analysis dir — for readers and writers
    alike (the orchestrator must import this, not derive its own).

    `p3/session-<n>` where n is copied from the active conversation dir's
    NAME: sessions/session-10 pairs with p3/session-10, always. Never
    numbered independently (no scanning p3/ for last-N+1) — stray or legacy
    dirs under p3/ (e.g. a frozen v1 session-0, or a dir left by a crashed
    run) must never shift where the current session's output lands.
    May not exist — p3 is created lazily by the orchestrator."""
    return _p3_root(case_id, root) / _session_dir(case_id, root).name


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()]


def _last_row(path: Path) -> Optional[dict]:
    rows = _read_jsonl(path)
    return rows[-1] if rows else None


def recon_session_exists(case_id: str) -> bool:
    return (_session_dir(case_id) / "session.jsonl").exists()


def freshness_token(case_id: str) -> Optional[int]:
    """mtime of session.jsonl — appended on every orchestrator state commit."""
    path = _session_dir(case_id) / "session.jsonl"
    return path.stat().st_mtime_ns if path.exists() else None


def get_session(case_id: str) -> dict:
    state = _last_row(_session_dir(case_id) / "session.jsonl")
    if state is None:
        raise FileNotFoundError(f"no recon session for {case_id!r}")
    return {**state, "token": freshness_token(case_id)}


def _read_plan(case_id: str) -> dict:
    path = p3_session_dir(case_id) / "plan.json"
    if not path.exists():
        raise FileNotFoundError(f"no plan for {case_id!r}")
    return json.loads(path.read_text())


def get_plan(case_id: str) -> dict:
    """The coverage plan (planned redesign, 2026-07-22: `plan.json` is just
    `{entries: [...]}` — one `CoveragePlan` per case, mutated in place;
    confirmation lives per entry (`status`), not on the document). 404s
    until the planner has run at all."""
    return _read_plan(case_id)


def _iter_attempts(case_id: str, proposal_id: str) -> list[tuple[dict, dict]]:
    """(wave_row, attempt_obj) pairs for one tie id, in chrono (wave) order."""
    out = []
    for wave in _read_jsonl(p3_session_dir(case_id) / "ties.jsonl"):
        for att in wave.get("attempts", []):
            if att.get("tie_id") == proposal_id:
                out.append((wave, att))
    return out


def get_tie(case_id: str, proposal_id: str) -> dict:
    """Latest attempt's outcome for a tie id, plus its dispatch (for
    cell_refs/day_grid) and the list of attempt labels. Same response shape
    as v1 (`attempt` = "a<n>")."""
    pairs = _iter_attempts(case_id, proposal_id)
    if not pairs:
        raise FileNotFoundError(f"no such proposal: {proposal_id!r}")
    _, latest = pairs[-1]
    return {
        "proposal_id": proposal_id,
        "attempt": f"a{latest.get('attempt', len(pairs))}",
        "outcome": latest.get("outcome") or {},
        "dispatch": latest.get("dispatch") or {},
        "attempts": [f"a{att.get('attempt', i + 1)}" for i, (_, att) in enumerate(pairs)],
    }


def get_findings(case_id: str, *, min_severity: Optional[str] = None) -> list[dict]:
    rows = _read_jsonl(p3_session_dir(case_id) / "findings.jsonl")
    if min_severity == "warning":
        rows = [r for r in rows if r.get("severity") in ("warning", "blocking")]
    elif min_severity == "blocking":
        rows = [r for r in rows if r.get("severity") == "blocking"]
    return rows


def get_followups(case_id: str) -> dict:
    """Derived (spec §6): escalations + variances + findings >= warning +
    missing docs. Computed at read time — nothing here is stored."""
    session = get_session(case_id)
    try:
        plan_entries = get_plan(case_id).get("entries", [])
    except FileNotFoundError:
        plan_entries = []
    findings = get_findings(case_id, min_severity="warning")

    escalations = [q for q in session.get("pending_questions", []) if q.get("status") == "open"]
    missing_docs = [e for e in plan_entries if e.get("status") == "missing_document"]
    open_exceptions = [{"plan_id": e["id"], **e} for e in plan_entries
                      if e.get("status") == "tied_with_open_exception"]
    return {
        "escalations": escalations, "missing_documents": missing_docs,
        "open_exceptions": open_exceptions, "findings": findings,
        "token": session.get("token"),
    }


def _chat_rows_from_turn(turn: dict) -> list[dict]:
    """Project one turns.jsonl row into chat-rail rows (v1 ChatRow shape)."""
    rows = []
    user = turn.get("user")
    if user:
        rows.append({"speaker": "user", "ts": turn.get("ts"),
                     "event_id": turn.get("event_id"), **user})
    reply = turn.get("reply")
    if reply:
        rows.append({"speaker": reply.get("speaker", "agent"),
                     "ts": reply.get("ts", turn.get("ts")),
                     "event_id": turn.get("event_id"),
                     "text": reply.get("text")})
    return rows


def get_chat(case_id: str, *, since: int = 0) -> list[dict]:
    """Chat rail = turns.jsonl projected to rows, plus trailing inbox events
    not yet handled (no turn row) rendered as pending user rows — so a stuck
    or in-flight message survives a page refresh instead of vanishing."""
    session_dir = _session_dir(case_id)
    turns = _read_jsonl(session_dir / "turns.jsonl")
    rows: list[dict] = []
    for turn in turns:
        rows.extend(_chat_rows_from_turn(turn))

    handled = {t.get("event_id") for t in turns}
    for ev in _read_jsonl(session_dir / "inbox.jsonl"):
        if ev.get("event_id") not in handled and ev.get("source") == "chat":
            rows.append({"speaker": "user", "ts": ev.get("ts"),
                         "event_id": ev.get("event_id"),
                         "text": ev.get("raw_text"), "pending": True})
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
    inbox_path = _session_dir(case_id) / "inbox.jsonl"
    inbox_path.parent.mkdir(parents=True, exist_ok=True)
    with inbox_path.open("a") as f:
        f.write(json.dumps(event) + "\n")


def _is_blank(session_dir: Path) -> bool:
    """No chat activity yet — neither side has said anything. Used to
    decide whether "New chat" needs a new number at all."""
    for name in ("turns.jsonl", "inbox.jsonl"):
        path = session_dir / name
        if path.exists() and path.read_text().strip():
            return False
    return True


def _initial_state(case_id: str) -> dict:
    now = _dt.datetime.now().astimezone().isoformat()
    return {
        "case_id": case_id, "revision": 0,
        "started_at": now, "closed_at": None,
        "applied_event_ids": [], "plan_status": {}, "pool": [],
        "confirmed": [], "rejected": [], "pending_questions": [],
        "budgets": {}, "findings_summary": {"warning": 0, "cosmetic": 0, "blocking": 0, "total": 0},
        "wake_count": 0,
    }


def _write_blank_session(session_dir: Path, case_id: str) -> None:
    """A genuinely empty conversation — no turns, no inbox, initial state
    row only. No p3/ dir: the analysis tree appears only when the
    orchestrator first routes an event to recon."""
    session_dir.mkdir(parents=True, exist_ok=True)
    (session_dir / "inbox.jsonl").write_text("")
    (session_dir / "turns.jsonl").write_text("")
    (session_dir / "audit.jsonl").write_text("")
    (session_dir / "session.jsonl").write_text(json.dumps(_initial_state(case_id)) + "\n")


def create_new_session(case_id: str) -> dict:
    """"New chat" (POST /cases/{id}/recon/new-session). Two rules:

    1. A new session starts completely blank — no plan, no ties, nothing
       carried over. "New chat" means no reconciliation has happened yet,
       not just a cleared conversation.
    2. If the *current* session is already blank (nobody's said anything in
       it — see _is_blank), stay on it rather than minting an unused
       number; session-<n+1> is only created once session-<n> has actually
       been used."""
    root = find_cases_root()
    indices = _session_indices(case_id, root)
    current = _session_dir(case_id, root)
    if not current.exists():
        raise FileNotFoundError(f"no recon session for {case_id!r}")

    if _is_blank(current):
        return {"session": current.name, "previous": current.name, "created": False}

    next_index = (indices[-1] + 1) if indices else 1
    new_dir = _sessions_root(case_id, root) / f"session-{next_index}"
    _write_blank_session(new_dir, case_id)

    return {"session": new_dir.name, "previous": current.name, "created": True}
