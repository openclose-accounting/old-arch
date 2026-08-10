"""agent_chat.py — the conversational face (design.md §"agent_chat"). This
is the v1 slice only: a pure LLM reply, no tools, no state mutation, no
drill-down reads of recon artifacts (that's later work). It takes the new
event plus recent turn history and returns reply text; the caller
(session_loop.py) is the one that commits it into turns.jsonl.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import llm_client

_SYSTEM = (
    "You are the chat assistant embedded in a tax reconciliation tool. "
    "Answer the user's message directly and concisely. You have no tools "
    "and cannot take any reconciliation action yourself — reconciliation "
    "runs are handled by a separate agent; if the user asks you to run "
    "one, tell them to ask for the files to be reconciled and the recon "
    "agent will pick it up. A session-state digest may be appended below; "
    "use it to answer questions about the current reconciliation state, "
    "and never invent state that isn't in it."
)

_HISTORY_TURNS = 10


def _format_history(history: list[dict]) -> str:
    lines = []
    for turn in history[-_HISTORY_TURNS:]:
        user = turn.get("user")
        if user and user.get("text"):
            lines.append(f"User: {user['text']}")
        reply = turn.get("reply")
        if reply and reply.get("text"):
            lines.append(f"Assistant: {reply['text']}")
    return "\n".join(lines)


def reply(*, event: dict, history: list[dict], case_id: str,
          session_digest: dict | None = None) -> str:
    """One LLM call. Never raises — any LLM failure degrades to a plain
    error string, since a chat turn must always get some reply committed."""
    raw_text = event.get("raw_text") or ""
    context = _format_history(history)
    system = _SYSTEM
    if session_digest:
        import json as _json
        system += "\n\nSession state digest:\n" + _json.dumps(session_digest, indent=2)
    user_prompt = f"{context}\nUser: {raw_text}" if context else raw_text
    try:
        return llm_client.complete(system, user_prompt, case_id=case_id,
                                   actor="agent_chat", max_tokens=1024)
    except RuntimeError as e:
        return f"(chat agent error: {e})"
