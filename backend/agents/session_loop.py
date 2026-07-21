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
import json
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "client-api"))

import agent_chat
import agent_intent
import recon_runtime
from clientapi.recon_session import _read_jsonl, _session_dir


def _now_iso() -> str:
    return (
        _dt.datetime.now(_dt.timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


# Serializes drains within this process: the frontend's 5s poll and a POST
# can land together, and without this two threads could both see an event as
# unhandled and reply to it twice (uvicorn runs sync endpoints in a threadpool).
_DRAIN_LOCK = threading.Lock()


def drain_session(case_id: str) -> list[dict]:
    """Processes every inbox event with no turns.jsonl row yet, in order.
    Returns the list of newly-appended turn rows (empty if nothing pending)."""
    with _DRAIN_LOCK:
        return _drain_locked(case_id)


def _drain_locked(case_id: str) -> list[dict]:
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
            reply = recon_runtime.handle(case_id, event, route)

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
                f.write(json.dumps(turn) + "\n")

    return new_turns
