"""session_loop.py — the live drain step (the smallest real slice of the
orchestrator loop in docs/p3-recon/p3-recon-design.md "Orchestrator loop").
Reads inbox.jsonl rows that have no turns.jsonl row yet, classifies each
with agent_intent (using a session digest so pending questions fast-path),
and routes:

  chat   → agent_chat (LLM reply, grounded with the session digest)
  recon  → recon_runtime.handle (start recon / plan approval / status)
  answer → recon_runtime.handle (question_id events — plan card, q-01, q-02)

then commits the turn row {event_id, ts, user, intent, reply} to turns.jsonl.
Runs synchronously from platform-api's POST /recon/chat and /recon/actions —
no 2s polling loop yet; the drain happens on every inbound event, which for
a chat-driven session is every time it matters.

Single-writer preserved: this module (and recon_runtime, which it calls) is
the only writer of turns/session/audit + the p3 tree; platform-api only
appends inbox.jsonl.
"""

from __future__ import annotations

import datetime as _dt
import fcntl
import json
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "services" / "client-api"))

import agent_chat
import agent_intent
import recon_runtime
from legacy_session import _read_jsonl, _session_dir


def _now_iso() -> str:
    return (
        _dt.datetime.now(_dt.timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


# Two layers, because two different kinds of concurrency threaten this:
# (1) _DRAIN_LOCK — an in-process thread lock; uvicorn runs sync endpoints in
#     a threadpool, so the frontend's 5s poll and a POST can land on two
#     threads of the SAME process at once.
# (2) the flock on .drain.lock — a cross-process file lock. The threading
#     lock does nothing to stop a SEPARATE process (a standalone script, a
#     second server instance) from draining the same session concurrently.
#     This was invisible while the battery was heuristic and finished in
#     under a second — the race window was too narrow to hit. Once dispatch
#     started making real, multi-second LLM calls, a live server's 5s poll
#     reliably landed mid-battery and re-drained the same unhandled event,
#     running the whole thing twice and corrupting confirmed/pending_questions.
_DRAIN_LOCK = threading.Lock()


def drain_session(case_id: str, store=None) -> list[dict]:
    """Processes every inbox event with no turns.jsonl row yet, in order.
    Returns the list of newly-appended turn rows (empty if nothing pending)."""
    with _DRAIN_LOCK:
        session_dir = _session_dir(case_id)
        session_dir.mkdir(parents=True, exist_ok=True)
        with (session_dir / ".drain.lock").open("w") as lock_file:
            fcntl.flock(lock_file, fcntl.LOCK_EX)
            try:
                return _drain_locked(case_id, store)
            finally:
                fcntl.flock(lock_file, fcntl.LOCK_UN)


def _drain_locked(case_id: str, store=None) -> list[dict]:
    session_dir = _session_dir(case_id)
    inbox = _read_jsonl(session_dir / "inbox.jsonl")
    turns = _read_jsonl(session_dir / "turns.jsonl")
    handled = {t.get("event_id") for t in turns}

    new_turns: list[dict] = []
    for event in inbox:
        if event.get("event_id") in handled:
            continue

        digest = recon_runtime.session_digest(case_id)
        route = agent_intent.classify_intent(event=event, case_id=case_id, session_digest=digest)
        if route == "chat":
            reply = {"text": agent_chat.reply(event=event, history=turns + new_turns,
                                              case_id=case_id, session_digest=digest),
                     "speaker": "agent"}
        else:
            reply = recon_runtime.handle(case_id, event, route, store=store)

        new_turns.append({
            "event_id": event.get("event_id"),
            "ts": event.get("ts"),
            "user": {"text": event.get("raw_text")} if event.get("raw_text") else None,
            "intent": {"route": route},
            "reply": {"ts": _now_iso(), "text": reply["text"],
                      "speaker": reply.get("speaker", "agent")},
        })

    if new_turns:
        with (session_dir / "turns.jsonl").open("a") as f:
            for turn in new_turns:
                f.write(json.dumps(turn, default=str) + "\n")

    return new_turns
