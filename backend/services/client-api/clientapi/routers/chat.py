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
    """Return one session's turns and current conversation state."""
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
    """User message plus an optional answer to a queued question."""

    text: str = Field(min_length=1)
    #: Set when this turn answers a queued question. That is how an answer is
    #: recorded — `questions` is never mutated to hold it.
    answers_question: str | None = None
    #: Only meaningful alongside `answers_question` on a `plan_approval` card
    #: This is recorded explicitly, never inferred from the mere presence of an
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
    (save the request, then queue the worker), so no reply exists when this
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


@router.post("/cases/{case_id}/sessions/{session_id}/stop", status_code=200)
def stop_session(
    case_id: str,
    session_id: str,
    t: Tenant = TenantDep,
    _actor: str = ActorDep,
):
    """Stop = conclude. Every open turn on the session is concluded by THIS
    call (`orch.run.stop_session`): claimed, with a "Stopped." reply. When it
    returns, the spinner is gone, the worker will never pick those turns up
    again, and any work still in flight for them unwinds before its next
    model call (`llm_client.check_stop`) — not "at its next checkpoint, if it
    reaches one".

    Idempotent: nothing open is a normal answer (`stopped: []`) — the turn
    finished a moment before this landed, or a second click.
    """
    require_case(t, case_id)
    if t.read.get_chat(case_id, session_id) is None:
        raise HTTPException(status_code=404, detail=f"no such session: {session_id!r}")

    from orch import run as orch_run  # noqa: PLC0415 — heavy import, deferred like elsewhere here

    return {"ok": True, "stopped": orch_run.stop_session(t.store, case_id, session=session_id)}


class MatchReviewAction(BaseModel):
    action: Literal["accept", "reject"]


@router.post("/cases/{case_id}/sessions/{session_id}/matches/{match_id}/review")
def review_match(
    case_id: str,
    session_id: str,
    match_id: str,
    body: MatchReviewAction,
    t: Tenant = TenantDep,
    actor: str = ActorDep,
):
    """Accept or reject one reconciliation match from the review card.

    200, not 202: unlike `post_turn`, there is no model call behind this —
    `run.trigger()`'s event branch (`_handle_event_turn`) is a database
    update and, once nothing on the relationship is left pending, closing
    the review question. Fast enough, and card-click-shaped enough, that
    the response IS the new state rather than something the client polls
    `chat/streaming` for.
    """
    require_case(t, case_id)
    if t.read.get_chat(case_id, session_id) is None:
        raise HTTPException(status_code=404, detail=f"no such session: {session_id!r}")

    from orch import run as orch_run  # noqa: PLC0415 — heavy import, deferred like elsewhere here

    event = "recon_accept" if body.action == "accept" else "recon_reject"
    from orch.jobs import claim_job, ensure_job, fail_job, succeed_job  # noqa: PLC0415
    review_key = f"review:{session_id}:{match_id}:{body.action}"
    job = ensure_job(
        t.store, case_id=case_id, kind="review", phase="queued",
        idempotency_key=review_key,
        parameters={"session_id": session_id, "match_id": match_id, "action": body.action,
                    "actor": actor},
    )
    owner = f"review:{actor}:{match_id}"
    if not claim_job(t.store, case_id=case_id, job_id=job["job_id"], owner=owner):
        raise HTTPException(status_code=409, detail="review action is already being processed")
    turn_id = orch_run.write_turn(
        t.store, case_id, session=session_id, type_="event", by_entity="human",
        by_user_id=actor, extra={"event": event, "payload": {"match_id": match_id}})
    try:
        result = orch_run.trigger(t.store, case_id, turn_id, session=session_id)
        succeed_job(
            t.store, case_id=case_id, job_id=job["job_id"], owner=owner,
            phase="review_applied", result_reference=f"turn:{turn_id}",
        )
        return result
    except Exception as exc:  # noqa: BLE001
        fail_job(
            t.store, case_id=case_id, job_id=job["job_id"], owner=owner,
            phase="review", error_code=type(exc).__name__,
        )
        raise


@router.post("/cases/{case_id}/relationships/{relationship_id}/flags/{flag_id}/resolve")
def resolve_ambiguous_flag(
    case_id: str,
    relationship_id: str,
    flag_id: str,
    t: Tenant = TenantDep,
    _actor: str = ActorDep,
):
    """Resolve one flag (a `case_state_working_notes` entry, `note_type: flag` — item 4; the retired `ambiguous_flags` table folded into it).

    Not a `turns` event: `turn_event` has no member for this (only
    `plan_accept` / `user_answer` / `recon_accept` / `recon_reject`) because
    resolving a flag has no downstream effect on a question or a plan phase
    to trigger — it is a direct `recon_repo` write, same shape as any other
    plain case-data mutation in this service.
    """
    require_case(t, case_id)
    from store.recon_repo import repo_for  # noqa: PLC0415 — see `post_turn`'s own comment

    repo_for(t.store).resolve_flag(case_id, relationship_id, flag_id)
    return {"ok": True}
