"""recon_bridge.py — backs the `/cases/{id}/recon/*` contract
(docs/p3-recon/p3-recon-spec.md §6, "Runtime status" + "Frontend contract"
sections) with the NEW agent harness (notes/agent-task.md) instead of the old
orchestrator.py / cases/<id>/p3/session-<n>/ tree.

Scope note: agent-task.md explicitly puts frontend/client-api out of scope for
that build. This module is the separate, hand-designed bridge that connects
the two — the HTTP routes and JSON shapes in api.py / the frontend
(components/p3recon/*) are UNCHANGED; only what backs them (recon_session.py
+ session_loop.py + recon_runtime.py, all reading/writing the legacy p3 tree)
is swapped out for calls into `backend.orch.run` against the sandbox/ Store.

Design decisions made here that the source docs don't cover (both specs
predate each other and were never reconciled):

- **"recon session exists"** now means "this case has been projected into
  sandbox/" (`case_metadata` present) — a case-readiness check, not a
  conversation-started check. The two coincide in practice because there is
  no user-visible way to open a chat before that. It reads `case_metadata`
  and not the manifest because `case_manifest` deliberately has no table
  (`table2.md` B1 keeps it an on-disk ingest input), so a manifest check is
  one the database could never answer.
- **`started_at`** likewise comes from `case_metadata.created_at` rather than
  the manifest's, for the same reason. On a projected case that value is the
  plan's `approved_at` anchor rather than the manifest's own timestamp — a
  different instant, both meaning "when this case's data came into being".
- **plan_status** (old: one entry per coverage-plan family, human-confirmed)
  is derived per-recon from the latest recon_data result: a verdict/residual
  reading, not a human accept/decline. There is no plan-confirmation gate in
  the new design, so every recon that has a definition gets an entry.
- **confirmed** is every recon id with at least one result (i.e. dispatched),
  not "human-confirmed" — CasePage fetches `GET /recon/ties/{id}` for exactly
  the ids in this list, so it has to include in-progress/unresolved ties too
  or they silently vanish from the workspace.
- **"new chat"** maps to the harness's own `reset --level session` (wipes
  b4-session + b5-audit; keeps b2-derived/b3-state) rather than a truly blank
  case — re-running real recon work on every "New chat" click would be
  wasteful and the new architecture treats recon results as case-level truth,
  not conversation-level state, which is arguably the more correct behaviour.
- **client-supplied `event_id`** (the frontend's optimistic-echo key) is
  stashed as an extra field on the harness's own `turns` record (JsonStore is
  schemaless past its required fields) so the settled chat row can carry the
  same id the browser already rendered.
- A **per-case-id threading.Lock** serializes chat/action POSTs into the
  harness the same way the old session_loop.py's drain lock did — two
  concurrent triggers on one thread's `orch_state` would race the same
  read-modify-write it was built to prevent.
"""

from __future__ import annotations

import datetime as _dt
import sys
import threading
from pathlib import Path
from typing import Optional

from .resolve import find_repo_root

SESSION = "session-1"  # matches backend.orch.run.SESSION — one thread-set per case

_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()
_PATH_READY = False


def _sandbox_root(root: Optional[Path] = None) -> Path:
    """The orchestrator's scratch JsonStore root.

    Off the REPO root, not the cases root: those are different directories now
    that the case tree is a detached fixture under `tests/fixtures/cases/`, and
    `sandbox/` is generated scratch that belongs beside the code."""
    return (root or find_repo_root()) / "sandbox"


def _ensure_backend_on_path() -> None:
    global _PATH_READY
    if _PATH_READY:
        return
    repo = find_repo_root()   # backend/ lives at the repo root, not beside cases/
    for p in (repo / "backend", repo / "backend" / "harness" / "agents"):
        sp = str(p)
        if sp not in sys.path:
            sys.path.insert(0, sp)
    _PATH_READY = True


def _store(organization_id: Optional[str] = None):
    """The bridge's Store — the ONE place the adapter is chosen.

    `organization_id=None` is the file sandbox: the v1 single-tenant path the
    routes still take, because client-api has no auth yet (see onboarding.py's
    TRUST note) and so has no organization on the request to route by. Passing
    one routes to that organization's database instead, through the same
    `Router.store_for` every other caller uses.

    Every reader below goes through here, so wiring Clerk into the routes is a
    change to this function's CALLERS and to nothing else in this module.
    """
    _ensure_backend_on_path()
    if organization_id:
        from store.onboarding import router

        return router().store_for(organization_id)

    from store.json_store import JsonStore

    return JsonStore(_sandbox_root())


def _orch_run():
    _ensure_backend_on_path()
    from orch import run as orch_run

    return orch_run


def _case_lock(case_id: str) -> threading.Lock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(case_id, threading.Lock())


# --------------------------------------------------------------- existence --

def recon_session_exists(case_id: str) -> bool:
    return _store().exists("case_metadata", case_id=case_id)


def _turns_token(turns: list[dict]) -> Optional[int]:
    """A change counter over the conversation, replacing `turns.jsonl`'s mtime.

    The frontend only ever compares it to the last one it saw, so it has to
    move on every change and nothing more. Two things change the log — a turn
    is appended, or a turn gets claimed — so each contributes 1, which makes
    the token strictly increasing without a clock the database does not have.
    """
    if not turns:
        return None
    return sum(2 if t.get("handled_by") else 1 for t in turns)


def freshness_token(case_id: str) -> Optional[int]:
    return _turns_token(_store().read("turns", case_id=case_id, session=SESSION))


# ------------------------------------------------------------------ reads --

_VERDICT_TERMINAL_GOOD = {
    "MATCHED", "LABEL_MISMATCH_RESOLVED", "STRUCTURAL_MISPARSE_RESOLVED",
}
_VERDICT_NEEDS_HUMAN = {"GENUINE_VARIANCE", "TAXONOMY_GAP", "BUDGET_EXHAUSTED", "INVALID_OUTCOME"}


def _recon_ids(store, case_id: str) -> list[str]:
    return sorted(store.list_ids("recon_data_definition", case_id=case_id))


def _open_question_for(questions: list[dict], recon_id: str) -> Optional[str]:
    for q in questions:
        if q.get("status") != "open":
            continue
        if any(b.get("ref_type") == "recon" and b.get("ref_id") == recon_id for b in q.get("blocks", [])):
            return q["id"]
    return None


def _plan_status_for(defn: dict, results: list[dict], questions: list[dict]) -> dict:
    """One PlanStatusEntry (frontend shape) per recon. No confirmation gate in
    the new design, so every recon with a definition gets an entry — status
    is a reading of the latest result, not a human accept/decline."""
    recon_id = defn["id"]
    entry = {
        "family": defn.get("about", recon_id),
        "note": None,
    }
    if not results:
        entry["status"] = "proposed"
        return entry

    latest = results[-1]
    verdict = latest.get("verdict")
    residuals = latest.get("residuals") or []
    entry["proposal"] = recon_id
    entry["confirmed_at"] = latest.get("created_at")

    qid = _open_question_for(questions, recon_id)
    if verdict in _VERDICT_TERMINAL_GOOD:
        entry["status"] = "tied"
    elif verdict == "MATCHED_WITH_EXPLANATIONS":
        if residuals and qid:
            entry["status"] = "tied_with_open_exception"
            entry["exception"] = {
                "days": [r.get("day") for r in residuals], "question_id": qid,
                "client_followup_pending": True,
            }
            entry["note"] = f"residual on {', '.join(r.get('day', '?') for r in residuals)} — see {qid}"
        elif residuals:
            entry["status"] = "open_exception"
            entry["note"] = f"residual on {', '.join(r.get('day', '?') for r in residuals)}, unassigned"
        else:
            entry["status"] = "tied"
    elif verdict in _VERDICT_NEEDS_HUMAN:
        entry["status"] = "open_exception"
        entry["note"] = verdict.replace("_", " ").lower()
    elif verdict == "PARKED":
        entry["status"] = "open_exception" if qid else "proposed"
        entry["note"] = "parked" + (f" — see {qid}" if qid else "")
    else:
        entry["status"] = "proposed"
    return entry


def _created_after(record: dict, epoch: _dt.datetime) -> bool:
    ts = _as_datetime(record.get("created_at"))
    if ts is None:
        return True  # no timestamp to compare — err toward showing it
    return ts >= epoch


def _as_datetime(raw):
    if isinstance(raw, _dt.datetime):
        return raw
    if not raw:
        return None
    try:
        return _dt.datetime.fromisoformat(raw)
    except (TypeError, ValueError):
        return None


def _chat_started_at(store, case_id: str):
    """When the current conversation began — `session_metadata.created_at`.

    This used to be `chat_started_at.json`, a bridge-private file that was not
    a harness artifact at all: no spec, no table, no bucket. It did not need to
    be one. `session_metadata` is already session-scoped and already carries a
    `created_at`, and "when this session was created" is precisely the
    question, so the marker was a second copy of a fact the schema had.

    None when the session row does not exist — a case that has never had a
    "New chat" — in which case nothing gets filtered, exactly as before.
    """
    _ensure_backend_on_path()
    from store.port import NotFound

    try:
        row = store.read("session_metadata", case_id=case_id, session=SESSION)
    except NotFound:
        return None
    return _as_datetime(row.get("created_at"))


def get_session(case_id: str) -> dict:
    store = _store()
    recon_ids = _recon_ids(store, case_id)
    questions = [store.read("questions", case_id=case_id, id=q)
                 for q in store.list_ids("questions", case_id=case_id)]

    plan_status: dict[str, dict] = {}
    confirmed: list[str] = []
    for rid in recon_ids:
        defn = store.read("recon_data_definition", case_id=case_id, id=rid)
        results = store.read("recon_data_results", case_id=case_id, id=rid)
        plan_status[rid] = _plan_status_for(defn, results, questions)
        if results:
            confirmed.append(rid)

    # A "New chat" resets the CONVERSATION, not the case's open questions —
    # those are case-level truth (Bucket 3) and stay fully visible in
    # plan_status/Workspace/Followups regardless. But re-surfacing every
    # still-open question as a fresh card the instant a brand new chat opens
    # makes "New chat" look like a no-op when any exist. Chat-facing
    # pending_questions is the one view narrowed to "raised since this
    # conversation started" — everything else above still sees all of them.
    epoch = _chat_started_at(store, case_id)
    chat_questions = questions
    if epoch is not None:
        chat_questions = [q for q in questions if _created_after(q, epoch)]
    pending_questions = [_question_row(q) for q in chat_questions]

    _ensure_backend_on_path()
    from store.port import NotFound

    try:
        started_at = store.read("case_metadata", case_id=case_id).get("created_at")
    except NotFound:
        started_at = None

    severities = {"warning": 0, "cosmetic": 0, "blocking": 0}
    for n in store.read("append_note_accrued", case_id=case_id):
        sev = n.get("severity")
        if sev in severities:
            severities[sev] += 1
    findings_summary = {**severities, "total": sum(severities.values())}

    return {
        "case_id": case_id,
        "revision": len(store.read("turns", case_id=case_id, session=SESSION)),
        "started_at": started_at,
        "closed_at": None,
        "plan_status": plan_status,
        "confirmed": confirmed,
        "rejected": [],
        "pending_questions": pending_questions,
        "findings_summary": findings_summary,
        "wake_count": _round_count(store, case_id),
        "token": freshness_token(case_id),
    }


def _round_count(store, case_id: str) -> int:
    """Rounds across every thread of this session — the same walk, through the
    port instead of the threads directory."""
    return sum(
        len(store.read("orch_state_accrued", case_id=case_id, session=SESSION, thread=t))
        for t in store.list_threads(case_id=case_id, session=SESSION)
    )


def _question_row(q: dict) -> dict:
    status_map = {"open": "open", "answered": "answered", "withdrawn": "stale"}
    origin = None
    for b in q.get("blocks", []):
        if b.get("ref_type") == "recon":
            origin = b["ref_id"]
            break
    return {
        "question_id": q["id"], "text": q["text"],
        "status": status_map.get(q.get("status"), q.get("status")),
        "origin": origin,
    }


def get_plan(case_id: str) -> dict:
    if not recon_session_exists(case_id):
        raise FileNotFoundError(f"no recon session for {case_id!r}")
    store = _store()
    questions = [store.read("questions", case_id=case_id, id=q)
                 for q in store.list_ids("questions", case_id=case_id)]
    entries = []
    for rid in _recon_ids(store, case_id):
        defn = store.read("recon_data_definition", case_id=case_id, id=rid)
        results = store.read("recon_data_results", case_id=case_id, id=rid)
        status_entry = _plan_status_for(defn, results, questions)
        side_a, side_b = defn.get("side_a") or {}, defn.get("side_b") or {}
        entries.append({
            "id": rid,
            "family": defn.get("about", rid),
            "source": f"{side_a.get('file', '?')}!{side_a.get('sheet', '?')}",
            "counterpart": f"{side_b.get('file')}!{side_b.get('sheet')}" if side_b.get("file") else None,
            "status": status_entry["status"],
            "note": status_entry.get("note"),
            "rationale": None,
        })
    return {"entries": entries}


def get_tie(case_id: str, proposal_id: str) -> dict:
    store = _store()
    try:
        defn = store.read("recon_data_definition", case_id=case_id, id=proposal_id)
    except Exception as exc:
        raise FileNotFoundError(f"no such proposal: {proposal_id!r}") from exc
    results = store.read("recon_data_results", case_id=case_id, id=proposal_id)
    if not results:
        raise FileNotFoundError(f"no such proposal: {proposal_id!r}")

    latest = results[-1]
    outcome = {k: v for k, v in latest.items() if k not in ("matched",)}
    outcome["match"] = latest.get("matched")
    outcome["proposal_id"] = proposal_id
    outcome["attempt"] = latest.get("attempt", len(results))

    return {
        "proposal_id": proposal_id,
        "attempt": f"a{latest.get('attempt', len(results))}",
        "outcome": outcome,
        "dispatch": {"sheets": defn.get("sheets", []), "objective": defn.get("recon_type")},
        "attempts": [f"a{r.get('attempt', i + 1)}" for i, r in enumerate(results)],
    }


def get_findings(case_id: str, *, min_severity: Optional[str] = None) -> list[dict]:
    store = _store()
    rows = store.read("append_note_accrued", case_id=case_id)
    if min_severity == "warning":
        rows = [r for r in rows if r.get("severity") in ("warning", "blocking")]
    elif min_severity == "blocking":
        rows = [r for r in rows if r.get("severity") == "blocking"]

    out = []
    for r in rows:
        pointed = r.get("pointed_at") or {}
        ref_id = pointed.get("ref_id", "") if pointed.get("ref_type") == "cell" else ""
        file_id, cell = (ref_id.split("!", 1) + [None])[:2] if "!" in ref_id else (None, None)
        out.append({
            "seq": r.get("seq"), "ts": r.get("created_at"), "type": "append_note",
            "source": r.get("by_entity"), "file": file_id, "cell": cell,
            "defect_class": r.get("defect_class"), "severity": r.get("severity"),
            "status": "open", "detail_text": r.get("note_content"),
            "dedup_key": [file_id, cell, r.get("defect_class")],
        })
    return out


def get_followups(case_id: str) -> dict:
    if not recon_session_exists(case_id):
        raise FileNotFoundError(f"no recon session for {case_id!r}")
    session = get_session(case_id)
    plan_entries = get_plan(case_id).get("entries", [])
    findings = get_findings(case_id, min_severity="warning")

    escalations = [q for q in session["pending_questions"] if q["status"] == "open"]
    missing_docs = [e for e in plan_entries if e["status"] == "missing_document"]
    open_exceptions = [{"plan_id": e["id"], **e} for e in plan_entries
                       if e["status"] in ("open_exception", "tied_with_open_exception")]
    return {
        "escalations": escalations, "missing_documents": missing_docs,
        "open_exceptions": open_exceptions, "findings": findings,
        "token": session["token"],
    }


def _turn_text(store, case_id: str, turn: dict) -> Optional[str]:
    """The prose for one chat row.

    An assistant turn carries a reply REFERENCE and no text — `turns_shape`
    requires it, because the reply is assembled and re-assembled in
    `orch_submitTo_user` and a copy on the turn is a second version that goes
    stale. So the rail resolves it. A turn that does carry text (a user turn,
    or an assistant turn written before this changed) is returned as-is.
    """
    if turn.get("text") is not None:
        return turn["text"]
    reply_id = turn.get("reply_id")
    if not reply_id:
        return None

    _ensure_backend_on_path()
    from store.port import NotFound

    try:
        return store.read("orch_submitTo_user", case_id=case_id, id=reply_id).get("reply")
    except NotFound:
        return None


def get_chat(case_id: str, *, since: int = 0) -> list[dict]:
    store = _store()
    turns = store.read("turns", case_id=case_id, session=SESSION)
    rows = []
    for t in turns:
        rows.append({
            "speaker": "user" if t.get("by_entity") == "human" else "agent",
            "text": _turn_text(store, case_id, t), "ts": t.get("created_at"),
            "event_id": t.get("event_id") or t.get("turn_id"),
            # Only a USER turn can be pending: an assistant turn is output, not
            # an input waiting to be picked up, so it has no claim to be
            # missing. (Was `not handled`, on a flag both kinds carried.)
            "pending": t.get("type") == "user" and t.get("handled_by") is None,
        })
    return rows[since:]


# ----------------------------------------------------------------- writes --

def append_chat_event(case_id: str, event: dict) -> None:
    """POST /recon/chat — {event_id, ts, raw_text, question_id?}. Synchronous:
    writes the turn, then drives the orch to close-out before returning, same
    trade-off the old session_loop.py made (§ Runtime status note 1) — a
    detached queue is real follow-up work, not a silent regression here."""
    _drive_turn(case_id, text=event.get("raw_text", ""),
               client_event_id=event.get("event_id"),
               explicit_question_id=event.get("question_id"))


def append_action_event(case_id: str, event: dict) -> None:
    """POST /recon/actions — {event_id, ts, action, ...}. No button-driven
    action in the new tool catalogue maps onto a canned accept/decline outside
    a question (there is no whole-plan gate to accept — see module docstring),
    so this is routed the same way as chat: whatever text describes the
    action becomes the turn's text."""
    text = event.get("raw_text") or event.get("action") or ""
    _drive_turn(case_id, text=text, client_event_id=event.get("event_id"),
               explicit_question_id=event.get("question_id"))


def _drive_turn(case_id: str, *, text: str, client_event_id: Optional[str],
                explicit_question_id: Optional[str]) -> dict:
    orch_run = _orch_run()
    _ensure_backend_on_path()
    import recon_adapter

    store = _store()
    with _case_lock(case_id):
        turn_id = orch_run.write_turn(store, case_id, text=text,
                                      extra={"event_id": client_event_id} if client_event_id else None)
        worker = recon_adapter.live_worker(case_id)
        return orch_run.trigger(store, case_id, turn_id,
                                explicit_question_id=explicit_question_id, worker=worker)


def create_new_session(case_id: str) -> dict:
    """"New chat": resets the conversation (b4-session + b5-audit) via the
    harness's own `reset --level session`. Case-level recon truth (b2/b3)
    is deliberately kept — see module docstring.

    Writes the new `session_metadata` row immediately rather than letting the
    first turn create it. Its `created_at` IS the epoch get_session() uses to
    stop re-surfacing already-open questions as fresh cards — and between the
    click and the first message there would otherwise be no row, no epoch, and
    a window in which every old question re-announces itself.
    """
    store = _store()
    # `level="session"` is the same reset the CLI exposes: b4 + b5, never b2/b3.
    store.reset(case_id=case_id, level="session")
    store.write("session_metadata", {
        "session_id": SESSION,
        "title": "new chat",
        "phase": "active-last-24-hr",
    }, case_id=case_id, by_entity="system", session=SESSION)
    return {"session": SESSION, "previous": SESSION, "created": True}
