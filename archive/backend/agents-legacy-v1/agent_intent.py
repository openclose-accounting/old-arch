"""agent_intent.py — routing (design.md §"agent_intent — routing"). Owned by
the orchestrator's drain step, never a standalone process: it takes one
inbox event and returns a route, nothing else.

Collapsed for this pass to a binary route (`recon` | `chat`) rather than the
full five-way taxonomy the design spec's (recon_action / state_question /
file_question / plan_response / out_of_scope) — a narrowing, not a
deviation. The design's own invariant is "classification failure degrades
toward answering, never acting," so anything not clearly recon-related
falls through to chat.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import llm_client

# Button-sourced events always carry a recognized action; anything typed here
# is deterministic (stage 1), never needs the LLM (stage 2).
_FAST_PATH_ACTIONS = {"plan_accept", "plan_reject", "confirm", "reject"}

_SYSTEM = (
    "You are the intent router for a tax reconciliation assistant. Given one "
    "user chat message, decide whether it is asking to DO reconciliation "
    "work (run/start reconciliation, approve/reject a plan, confirm/dispute "
    "a match, request a specific tie be run or redone) or anything else "
    "(greetings, general questions, requests to explain something, small "
    "talk).\n\n"
    "Reply with exactly one word: `recon` or `chat`. If you are unsure, "
    "reply `chat` — an uncertain classification should default to "
    "answering, never to acting."
)


_ANSWER_HINT_WORDS = {"accept", "approve", "approved", "yes", "ok", "okay", "lgtm",
                      "decline", "reject", "rejected", "no"}


def classify_intent(*, event: dict, case_id: str, session_digest: dict | None = None) -> str:
    """Returns "recon", "answer", or "chat". Stage 1 (deterministic, no LLM)
    covers every case the fast-path can already tell apart — including the
    design's "question_id matching a pending question → immediate wake" rule,
    which is how the frontend QuestionCard's replies route; stage 2 is one
    LLM call, reached only for free-text chat events."""
    if event.get("question_id"):
        return "answer"
    if event.get("source") == "button":
        return "recon"
    if event.get("action") in _FAST_PATH_ACTIONS:
        return "recon"

    raw_text = (event.get("raw_text") or "").strip()
    if not raw_text:
        return "chat"

    # A bare accept/decline while a question card is open is an answer to
    # it, not chat — the one-word-verb fast path.
    digest = session_digest or {}
    if digest.get("open_questions") and raw_text.lower().rstrip(".!") in _ANSWER_HINT_WORDS:
        return "answer"

    try:
        verdict = llm_client.complete(_SYSTEM, raw_text, case_id=case_id,
                                      actor="agent_intent", max_tokens=8)
    except RuntimeError:
        return "chat"

    return "recon" if verdict.strip().lower().startswith("recon") else "chat"
