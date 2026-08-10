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
  sandbox/" (`b1-raw/case_manifest.json` present) — a case-readiness check,
  not a conversation-started check. The two coincide in practice because
  there is no user-visible way to open a chat before that.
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

from .resolve import find_cases_root

SESSION = "session-1"  # matches backend.orch.run.SESSION — one thread-set per case

_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()
_PATH_READY = False


def _sandbox_root(root: Optional[Path] = None) -> Path:
    return (root or find_cases_root()) / "sandbox"


def _ensure_backend_on_path() -> None:
    global _PATH_READY
    if _PATH_READY:
        return
    repo = find_cases_root()
    for p in (repo / "backend", repo / "backend" / "harness" / "agents"):
        sp = str(p)
        if sp not in sys.path:
            sys.path.insert(0, sp)
    _PATH_READY = True


def _store():
    _ensure_backend_on_path()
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
    return (_sandbox_root() / "cases" / case_id / "b1-raw" / "case_manifest.json").exists()


def freshness_token(case_id: str) -> Optional[int]:
    path = _sandbox_root() / "cases" / case_id / "b4-session" / SESSION / "turns.jsonl"
    return path.stat().st_mtime_ns if path.exists() else None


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
    raw = record.get("created_at")
    if not raw:
        return True  # no timestamp to compare — err toward showing it
    try:
        return _dt.datetime.fromisoformat(raw) >= epoch
    except ValueError:
        return True


def _chat_epoch_path(store, case_id: str) -> Path:
    return store.root / "cases" / case_id / "b4-session" / SESSION / "chat_started_at.json"


def _chat_started_at(store, case_id: str):
    """The timestamp of the last "New chat" (bridge-private marker, not a
    harness artifact — see create_new_session). None if the session has
    never been reset, in which case nothing gets filtered."""
    import json as _json

    path = _chat_epoch_path(store, case_id)
    if not path.exists():
        return None
    try:
        return _dt.datetime.fromisoformat(_json.loads(path.read_text())["started_at"])
    except (ValueError, KeyError, _json.JSONDecodeError):
        return None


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

    manifest = store.root / "cases" / case_id / "b1-raw" / "case_manifest.json"
    started_at = None
    if manifest.exists():
        import json as _json

        started_at = _json.loads(manifest.read_text()).get("created_at")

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
    root = store.root / "cases" / case_id / "b4-session" / SESSION / "orch" / "threads"
    if not root.is_dir():
        return 0
    total = 0
    for thread_dir in root.iterdir():
        f = thread_dir / "orch_state_accrued.jsonl"
        if f.exists():
            total += sum(1 for line in f.read_text().splitlines() if line.strip())
    return total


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


def get_chat(case_id: str, *, since: int = 0) -> list[dict]:
    store = _store()
    turns = store.read("turns", case_id=case_id, session=SESSION)
    rows = []
    for t in turns:
        rows.append({
            "speaker": "user" if t.get("by_entity") == "human" else "agent",
            "text": t.get("text"), "ts": t.get("created_at"),
            "event_id": t.get("event_id") or t.get("turn_id"),
            "pending": not t.get("handled", True),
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

    Also stamps chat_started_at.json — a bridge-private marker (not a
    harness artifact) that get_session() uses to stop re-surfacing
    already-open questions as fresh cards the instant this new chat opens."""
    import json as _json
    import shutil

    store = _store()
    root = Path(store.root)
    case_dir = root / "cases" / case_id

    for name in ("b4-session", "b5-audit"):
        shutil.rmtree(case_dir / name, ignore_errors=True)
    shutil.rmtree(root / "runs", ignore_errors=True)

    epoch_path = _chat_epoch_path(store, case_id)
    epoch_path.parent.mkdir(parents=True, exist_ok=True)
    epoch_path.write_text(_json.dumps(
        {"started_at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="milliseconds")}))

    return {"session": SESSION, "previous": SESSION, "created": True}
