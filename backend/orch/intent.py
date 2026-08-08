"""intent.py — the `intent-classifier`, the router ABOVE the orchestrator.

Not a CLI flag, and **not the orch's job** (`reAct.md § 2.2`). Given a turn it
answers one question: *is this an answer to an open question, or a new ask?*

**Code decides first; the LLM is called only when code genuinely cannot.** The
deterministic cases are the majority and must not cost a call:

    explicit `answer <q-id>`            -> bind            no LLM
    zero open questions on the case     -> new query       no LLM
    exactly one open question           -> classify        LLM
    >1 open question, free text         -> classify + ask  LLM

**Ambiguity resolves to asking, never to guessing.** A misrouted answer
corrupts a thread's evidence and is invisible afterwards.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agents"))

import llm_client  # noqa: E402

CLASSIFY_TOOL = {
    "type": "function",
    "function": {
        "name": "classify",
        "description": "Say whether this message answers an open question or asks "
                       "something new.",
        "parameters": {
            "type": "object",
            "properties": {
                "intent": {"type": "string", "enum": ["answer", "new_query"]},
                "question_id": {"type": "string",
                                "description": "required when intent is answer"},
                "confidence": {"type": "string", "enum": ["high", "low"]},
            },
            "required": ["intent", "confidence"],
        },
    },
}

PROMPT = """\
You route messages from an accountant. Decide one thing: is this message an ANSWER \
to one of the open questions below, or a NEW request?

An answer responds to what was asked — a fact, a yes/no, a decision. A new request \
asks for something, even if it is related to the same books.

If it is an answer, say which question it answers. If you are not sure which, say \
low confidence — a misrouted answer is worse than an extra clarification.
"""


@dataclass(frozen=True)
class Routing:
    intent: str                  # "answer" | "new_query" | "ambiguous"
    question_id: str | None = None
    used_llm: bool = False
    reason: str = ""


def classify(store, case_id: str, *, text: str, explicit_question_id: str | None = None,
             session: str = "session-1") -> Routing:
    if explicit_question_id:
        return Routing("answer", explicit_question_id, False, "explicit --answer")

    open_qs = [
        store.read("questions", case_id=case_id, id=q)
        for q in store.list_ids("questions", case_id=case_id)
    ]
    open_qs = [q for q in open_qs if q.get("status") == "open"]

    if not open_qs:
        return Routing("new_query", None, False, "no open questions on the case")

    payload = {
        "message": text,
        "open_questions": [{"id": q["id"], "text": q.get("text", "")} for q in open_qs],
    }
    turn = llm_client.complete_with_tools(
        [{"role": "system", "content": PROMPT},
         {"role": "user", "content": json.dumps(payload, indent=2)}],
        [CLASSIFY_TOOL], case_id=case_id, actor="intent-classifier")

    for c in turn.get("tool_calls") or []:
        if c["function"]["name"] != "classify":
            continue
        args = json.loads(c["function"].get("arguments") or "{}")
        intent = args.get("intent")
        qid = args.get("question_id")
        if intent != "answer":
            return Routing("new_query", None, True, "classified as a new request")
        if args.get("confidence") == "low" or not qid:
            # Ambiguity resolves to ASKING. Two open questions and an unbound
            # "yes, it's a copy-paste bug" gets a clarification, not a guess.
            return Routing("ambiguous", None, True,
                           "an answer, but which question it answers is unclear")
        if qid not in {q["id"] for q in open_qs}:
            return Routing("ambiguous", None, True, f"{qid} is not open")
        return Routing("answer", qid, True, "bound to an open question")

    return Routing("new_query", None, True, "classifier returned no verdict")


def thread_for(store, case_id: str, routing: Routing, turn_id: str, *,
               session: str) -> str:
    """Which thread this turn belongs to.

    An answer RESUMES the thread that raised the question — `answers_turn`
    still points at the original query, so `orch_state.json` is found and the
    plan and evidence survive (M-03). A new query gets a NEW thread with its
    own state, even while another is blocked. Two threads over one case is the
    normal state of this system, not an edge case.
    """
    if routing.intent == "answer" and routing.question_id:
        q = store.read("questions", case_id=case_id, id=routing.question_id)
        origin = q.get("session_id")
        for t in _threads(store, case_id, session):
            st = store.read("orch_state", case_id=case_id, session=session, thread=t)
            blocked = [g for g in st.get("orch_plan", [])
                       if (g.get("blocked_on") or {}).get("ref_id") == routing.question_id]
            if blocked:
                return t
        if origin:
            return origin
    return turn_id


def _threads(store, case_id: str, session: str) -> list[str]:
    base = (store.root / "cases" / case_id / "b4-session" / session / "orch" / "threads")
    if not base.exists():
        return []
    return sorted(p.name for p in base.iterdir() if p.is_dir())
