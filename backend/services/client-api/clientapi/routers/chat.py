"""chat.py — the conversation. `turns` in, `orch_submitTo_user` out.

Mirrors `frontend/lib/api/chat.ts`.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..deps import ActorDep, Tenant, TenantDep, require_case

router = APIRouter(tags=["chat"])


@router.get("/cases/{case_id}/sessions/{session_id}/chat")
def get_chat(case_id: str, session_id: str, t: Tenant = TenantDep):
    require_case(t, case_id)
    chat = t.read.get_chat(case_id, session_id)
    if chat is None:
        raise HTTPException(status_code=404, detail=f"no such session: {session_id!r}")
    return chat


@router.get("/cases/{case_id}/sessions/{session_id}/chat/streaming")
def get_streaming(case_id: str, session_id: str, since: int = 0, t: Tenant = TenantDep):
    """Just the open reply's chunks — what the client polls while a reply streams.

    Deliberately does NOT re-send the turn list: this runs roughly every 700ms
    against ~200 chunks for one reply, and the turn list is the expensive half of
    `get_chat`. `since` is the chunk seq the client already holds.

    `null` is a normal answer and means nothing is streaming.
    """
    require_case(t, case_id)
    return t.read.get_streaming(case_id, session_id, since)


class Reference(BaseModel):
    ref_type: str
    ref_id: str


class NewTurn(BaseModel):
    text: str = Field(min_length=1)
    #: Set when this turn answers a queued question. That is how an answer is
    #: recorded — `questions` is never mutated to hold it.
    answers_question: str | None = None
    #: Only meaningful alongside `answers_question` on a `plan_approval` card
    #: (D4, R-66 — recorded, never inferred from the mere presence of an
    #: answer). `run.py`'s answer branch reads it back off the turn and acts
    #: on `"approved"`; `"amended"` is just the text the proposing model reads
    #: on its next turn.
    verdict: Literal["approved", "amended"] | None = None
    references: list[Reference] = []


@router.post("/cases/{case_id}/sessions/{session_id}/turns", status_code=202)
def post_turn(
    case_id: str,
    session_id: str,
    body: NewTurn,
    t: Tenant = TenantDep,
    _actor: str = ActorDep,
):
    """Write a `turns` row of type 'user'.

    202, not 201: the row lands and the worker is told about it separately
    (`routing.md` T-05, write-then-enqueue), so no reply exists when this
    returns. The client polls `chat/streaming` for that.

    Attribution is not optional, and it is the SESSION that carries it:
    `session_metadata.user_id` names the human, stamped once when the session
    is created (`cases.create_session`). `turns` has no `by_user_id` of its own
    — the table is keyed by `session_id`, so a column here would be that same
    fact copied onto every row.

    `ActorDep` stays on this route even though nothing it returns is written:
    it is what refuses a caller who is not a member of this organization, and
    that check belongs on a write whether or not the id lands in a column.
    """
    require_case(t, case_id)

    if t.read.get_chat(case_id, session_id) is None:
        raise HTTPException(status_code=404, detail=f"no such session: {session_id!r}")

    # Count + 1, matching `closeout._next_turn_no` and `orch/run.write_turn`
    # exactly. One allocation scheme in the codebase, not two — and the race it
    # carries (two simultaneous posts computing the same number) is the harness's
    # existing one, resolved by the primary key rejecting the loser rather than
    # by either turn being silently lost.
    existing = t.store.read("turns", case_id=case_id, session=session_id)
    turn_id = f"turn-{len(existing) + 1:03d}"

    row: dict = {
        "turn_id": turn_id,
        "type": "user",
        "text": body.text,
    }
    if body.answers_question:
        row["answers_question"] = body.answers_question
    payload = {}
    if body.references:
        payload["references"] = [r.model_dump() for r in body.references]
    if body.verdict:
        payload["verdict"] = body.verdict
    if payload:
        row["payload"] = payload

    # No `handled` field: handled-ness is `handled_by`, written by `claim_turn`.
    # An absent claim IS an unhandled turn, which is what the schema says too.
    t.store.append("turns", row, case_id=case_id, by_entity="human", session=session_id)
    return {"turn_id": turn_id}
