"""run.py — the CLI entry point, turn routing, and the five-phase driver.

There is no user and no UI, so turns are injected here — but **everything
downstream of the write is the real harness**, including the router above the
orch. The CLI is an input device, not a simulation: it writes a record and
triggers on an id, exactly as a frontend would.

    run.py turn   --root sandbox --case <id> "<text>"
    run.py answer --root sandbox --case <id> <q-id> "<text>"
    run.py show   --root sandbox --case <id> [--thread <turn-id>]
    run.py reset  --root sandbox --case <id> --level <session|state|derived>

`--root` and `--organization` select the STORE, and are the only difference
between running on files and running on Postgres:

    run.py turn --root sandbox        --case <id> "<text>"   # JsonStore
    run.py turn --organization org-01 --case <id> "<text>"   # PgStore

Both stay reachable on purpose. The disk path needs no database and no
credentials, which is what keeps the tests hermetic and keeps a developer able
to run the harness on a laptop with nothing provisioned.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import shutil
import sys
from pathlib import Path

_HERE = Path(__file__).resolve()
REPO = _HERE.parents[3]
sys.path.insert(0, str(REPO / "backend"))
sys.path.insert(0, str(REPO / "backend" / "harness"))
sys.path.insert(0, str(REPO / "backend" / "harness" / "agents"))

import llm_client  # noqa: E402

from orch import closeout, intent, loop as L, observe as observe_mod, state as S, status, trace  # noqa: E402
from orch.activity import ActivityFeed  # noqa: E402
from orch.gate import gate  # noqa: E402
from orch.tools_action import ActionTools  # noqa: E402
from orch.tools_read import ReadTools  # noqa: E402
from store.json_store import JsonStore  # noqa: E402
from store.layout import RESET_LEVELS, buckets_for_level  # noqa: E402
from store.port import NotFound  # noqa: E402
from store.recon_repo import repo_for  # noqa: E402
from store.refs import Reference, UnresolvableReference, resolve  # noqa: E402

SESSION = "session-1"
DEFAULT_ROOT = "sandbox"
_CLI_ROUTER = None


def open_store(args):
    """The one place the CLI decides which adapter it is talking to.

    `router()` is imported lazily so that the `--root` path never needs
    psycopg, a control-plane DSN, or a network — a harness you cannot run
    without provisioning first is a harness nobody runs.
    """
    if args.organization and args.root:
        raise SystemExit(
            "--root and --organization are mutually exclusive: --root runs on "
            "files, --organization runs on that organization's database")
    global _CLI_ROUTER
    if args.organization:
        # Local development intentionally uses one database for the control
        # and tenant data. Keep the CLI aligned with the API's explicit
        # single-database mode instead of forcing a developer to provision a
        # second control-plane organization just to inspect a trace.
        from contracts.config import load_repo_env  # noqa: PLC0415
        load_repo_env(REPO / ".env")
        # The single-database shortcut is a CLI deployment option, not a
        # second routing implementation.  Keep `open_store`'s organization
        # contract observable for callers that provide a store-shaped args
        # object (including tests and embeddings); only argparse-created CLI
        # namespaces have `cmd`.
        if (
            getattr(args, "cmd", None) is not None
            and os.environ.get("OPEN_CLOSE_SINGLE_DATABASE") == "1"
        ):
            from store.provision_organization import control_dsn  # noqa: PLC0415
            from store.routing import Router, single_database_ref_from_dsn  # noqa: PLC0415

            dsn = control_dsn()
            ref = single_database_ref_from_dsn(
                dsn, organization_id=args.organization,
                clerk_organization_id=args.organization,
            )
            _CLI_ROUTER = Router(dsn, single_database_ref=ref)
            return _CLI_ROUTER.store_for(args.organization)
        from store.onboarding import router  # noqa: PLC0415 — see docstring

        _CLI_ROUTER = router()
        return _CLI_ROUTER.store_for(args.organization)
    return JsonStore(args.root or DEFAULT_ROOT)


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="milliseconds")


# ------------------------------------------------------------------- audit --

def _wire_audit_sink(store, case_id: str, *, session: str = SESSION,
                     thread: str, round_of=None) -> None:
    """Every LLM call lands in Bucket 5 of whichever Store is open — files under
    the sandbox root, or the `llm_calls` table on Postgres. Uses the one
    wrapper's sink hook, not a second client. This is now the ONLY destination:
    llm_client used to also append to the legacy `cases/` tree unconditionally,
    so wiring this was previously additive and is now load-bearing — an unwired
    sink means the calls are not logged at all.

    `thread` is stamped HERE rather than in `llm_client`, because it is the one
    field the caller cannot know: a sub-agent calling `complete_with_tools` has no
    idea which orch thread it is serving. `llm_calls.thread` is the correlation key
    the whole debugging job runs on (the column's own comment says so), and it is
    NOT NULL, so a sink that omitted it wrote nothing at all.

    `round_of` is an optional zero-argument callable returning the round now in
    flight. A callable, not a number: the sink is wired once and outlives every
    round, so a captured int would freeze at whatever it was when wiring happened.
    """
    def sink(row):
        row.setdefault("thread", thread)
        if round_of is not None:
            try:
                row.setdefault("round", round_of())
            except Exception:  # noqa: BLE001
                pass  # a missing round is a nullable column, not a reason to lose the row
        store.append("llm_calls", row, case_id=case_id, by_entity="system",
                     session=session)
    llm_client.set_audit_sink(sink)


# -------------------------------------------------------------------- turns --

def ensure_session(store, case_id: str, *, session: str = SESSION,
                   user_id: str | None = None) -> None:
    """Create this case's session row if it does not exist yet.

    On disk, writing a turn just creates a file and nothing has to exist
    first. In Postgres `turns` is FK'd to `session_metadata`, which is FK'd to
    `case_metadata` — so the very first turn fails on the foreign key unless
    the session row is there. The harness creates it rather than the seed
    because a session is created by USING the app, not by seeding one.

    `created_at` is taken from the case, not from the clock, and that is
    load-bearing rather than tidy: `recon_bridge` reads this column as the
    epoch for "questions raised since this conversation started". Stamping it
    `now()` here would make a case's own projected questions look older than
    its first message and silently drop them from the chat rail. An explicit
    "New chat" DOES stamp `now()` (see `recon_bridge.create_new_session`) —
    that is the event this epoch is meant to track, and the only one.

    `user_id` is WHOSE conversation this is, and it is set here because the
    session is the only place that holds it — `turns` and everything else
    session-scoped resolve through this row rather than carrying a copy. None
    is the honest value for a harness run with nobody at the keyboard, which
    is why the column is nullable.
    """
    if store.exists("session_metadata", case_id=case_id, session=session):
        return
    row = {"session_id": session, "title": "case conversation",
           "phase": "active-last-24-hr"}
    if user_id:
        row["user_id"] = user_id
    try:
        row["created_at"] = store.read("case_metadata", case_id=case_id)["created_at"]
    except NotFound:
        pass  # unprojected case — let the store stamp it
    store.write("session_metadata", row, case_id=case_id, by_entity="system",
                session=session)


def write_turn(store, case_id: str, *, text: str | None = None, session: str = SESSION,
               type_: str = "user", by_entity: str = "human",
               by_user_id: str | None = None, extra: dict | None = None) -> str:
    """`by_user_id` names the human this turn belongs to — and it is recorded on
    the SESSION, not on the turn.

    `turns` dropped its own `by_user_id`: the table is keyed by `session_id`,
    and one conversation has one human, so a column here would be
    `session_metadata.user_id` copied onto every row with nothing keeping the
    two in step. The argument is kept and forwarded to `ensure_session`, which
    stamps it once when the session is created. Callers get the id from Clerk.

    `text` defaults to `None` and is left OUT of the row entirely in that
    case — `turns_shape` requires `text is null` on an `event` turn
    (T14's `recon_accept`/`recon_reject`, carried in `extra={"event":
    ..., "payload": ...}` instead), and a JSON store still accepted an
    explicit `None` where Postgres would reject the column outright.
    """
    ensure_session(store, case_id, session=session, user_id=by_user_id)
    turns = store.read("turns", case_id=case_id, session=session)
    turn_id = f"turn-{len(turns) + 1:03d}"
    # No `handled` field: handled-ness is `handled_by`, written by claim_turn.
    # An absent claim is an unhandled turn, which is also what the schema says.
    row = {"turn_id": turn_id, "type": type_, **(extra or {})}
    if text is not None:
        row["text"] = text
    store.append("turns", row, case_id=case_id, by_entity=by_entity, session=session)
    return turn_id


def _emit_bare_reply(store, case_id: str, turn_id: str, text: str, *,
                     session: str = SESSION,
                     references: list[dict] | None = None) -> str:
    """An `orch_submitTo_user` plus its assistant turn, with no claims or state.

    Deliberately NOT `closeout.emit`: that one wants an OrchState and an assembler
    pass over references, and a turn with no work behind it has neither. Same two
    records the chat rail reads, so the reply renders identically.
    """
    n = len(store.list_ids("orch_submitTo_user", case_id=case_id))
    reply_id = f"reply-{n + 1:03d}"
    store.write("orch_submitTo_user", {
        "reply_id": reply_id,
        "answers_turn": turn_id,
        "reply": text,
        # An empty list is honest for a pleasantry; a deterministic status reply
        # may supply typed file/question references.
        "references": references or [],
    }, case_id=case_id, by_entity="orchestrator", id=reply_id)

    turns = store.read("turns", case_id=case_id, session=session)
    store.append("turns", {
        "turn_id": f"turn-{len(turns) + 1:03d}",
        "type": "assistant",
        # `turns_shape` requires `text is null` on an assistant turn — the prose lives
        # in `orch_submitTo_user` and is resolved from there.
        "reply_id": reply_id,
    }, case_id=case_id, by_entity="orchestrator", session=session)
    return reply_id


def _reply_for_turn(store, case_id: str, turn_id: str) -> str | None:
    for reply_id in store.list_ids("orch_submitTo_user", case_id=case_id):
        reply = store.read("orch_submitTo_user", case_id=case_id, id=reply_id)
        if reply.get("answers_turn") == turn_id:
            return reply_id
    return None


def _emit_stopped_reply(store, case_id: str, turn_id: str, *,
                        session: str) -> str:
    """Make cancellation visible immediately and idempotently."""
    existing = _reply_for_turn(store, case_id, turn_id)
    if existing:
        return existing
    return _emit_bare_reply(
        store, case_id, turn_id,
        "Stopped. No further work was completed for this request.",
        session=session,
    )


def stop_session(store, case_id: str, *, session: str, requested_by: str) -> dict:
    """Request and durably acknowledge cancellation of the active user turn.

    The assistant reply is written immediately so the UI is recoverable even
    if the worker is between model calls or is restarted. The worker still
    observes the turn-scoped request and exits at its next safe boundary.
    """
    turns = store.read("turns", case_id=case_id, session=session)
    answered = {
        r.get("answers_turn")
        for rid in store.list_ids("orch_submitTo_user", case_id=case_id)
        for r in [store.read("orch_submitTo_user", case_id=case_id, id=rid)]
    }
    active = [t for t in turns if t.get("type") == "user"
              and t.get("turn_id") not in answered]
    if not active:
        return {"ok": True, "stopped": []}
    target = active[-1]["turn_id"]
    store.request_stop(case_id=case_id, session=session, turn_id=target,
                       requested_by=requested_by)
    reply_id = _emit_stopped_reply(store, case_id, target, session=session)
    trace.log_event(store, case_id=case_id, session=session, thread=target,
                    phase="control", entity="system", event="stop_requested",
                    input={"turn_id": target}, output={"reply_id": reply_id})
    return {"ok": True, "stopped": [target], "reply": reply_id}


def _handle_stop_requested(fn):
    """Wrap one claimed turn with cancellation and cleanup semantics."""
    import functools

    @functools.wraps(fn)
    def wrapped(store, case_id: str, turn_id: str, *, session: str = SESSION, **kwargs):
        token = llm_client.bind_turn(store, case_id=case_id, session=session,
                                     turn_id=turn_id)
        try:
            return fn(store, case_id, turn_id, session=session, **kwargs)
        except llm_client.StopRequested:
            reply_id = _emit_stopped_reply(store, case_id, turn_id, session=session)
            trace.log_event(store, case_id=case_id, session=session, thread=turn_id,
                            phase="control", entity="system", event="turn_stopped",
                            input={"turn_id": turn_id}, output={"reply_id": reply_id})
            return {"routing": "stopped", "turn_id": turn_id, "reply": reply_id}
        finally:
            store.clear_stop_request(case_id=case_id, session=session, turn_id=turn_id)
            llm_client.unbind_turn(token)
    return wrapped


def _mark_handled(store, case_id: str, turn_id: str, thread: str, *,
                  session: str = SESSION) -> None:
    """Retain the completed-turn marker for compatibility with old callers.
    The lease is acquired before work and a stale lease can be recovered.
    This final call retains the existing durable handled-by marker for older
    stores and callers. It is normally a no-op for the current lease owner.
    """
    store.claim_turn(case_id=case_id, session=session, turn_id=turn_id,
                     by_thread=thread)


def _is_handled(store, case_id: str, turn_id: str, *, session: str = SESSION) -> bool:
    for t in store.read("turns", case_id=case_id, session=session):
        if t.get("turn_id") == turn_id:
            return t.get("handled_by") is not None
    return False


# --------------------------------------------------------------- match review --

def _handle_event_turn(store, case_id: str, turn: dict, turn_id: str, *,
                       session: str = SESSION) -> dict:
    """`type: 'event'` turns — `recon_accept` / `recon_reject` from the match
    review card (T14, `reAct.md` R-119). No orch round: this is a database
    update and its one side effect (closing the review once nothing on the
    relationship is left pending), never a model decision.
    """
    from store.recon_repo import repo_for  # noqa: PLC0415 — see `open_store`'s own comment
    import recon_adapter  # noqa: PLC0415 — bare, same reason `run.py` bare-imports llm_client

    event = turn.get("event")
    match_id = (turn.get("payload") or {}).get("match_id")
    repo = repo_for(store)
    session_row = store.read("session_metadata", case_id=case_id, session=session)
    user_id = session_row.get("user_id")

    match = repo.get_match(case_id, match_id)
    rel_id = match["file_relationship_id"]

    if event == "recon_accept":
        repo.accept_match(case_id, match_id, user_id)
    elif event == "recon_reject":
        repo.reject_match(case_id, match_id, user_id)

    still_pending = any(m.get("review") == "pending"
                       for m in repo.live_matches(case_id, rel_id))
    if not still_pending:
        q = recon_adapter._open_match_review_for(store, case_id, rel_id)
        if q is not None:
            store.write("questions", {
                **q, "status": "answered",
                "answer": {"text": "reviewed", "answered_at": _now(),
                          "by_entity": "human", "by_user_id": user_id},
            }, case_id=case_id, by_entity="human", id=q["id"])
        recon_adapter.advance_plan_phases(store, repo, case_id, [rel_id])

    _mark_handled(store, case_id, turn_id, turn_id, session=session)
    return {"routing": "event", "event": event, "match_id": match_id}


# ------------------------------------------------------------------- title --

# The two untouched-default titles a session can carry: the frontend always
# sends "New conversation" (`nav-sheet.tsx`'s `onNewChat`), `ensure_session`
# above stamps "case conversation" for a harness-created session with nobody
# at the keyboard. Either one means "nobody has named this yet" — a title
# outside this set was set on purpose, by a person or by this function
# itself, and must never be overwritten again.
_DEFAULT_TITLES = {"New conversation", "case conversation"}

_TITLE_PROMPT = (
    "Write a short title for a chat conversation, summarizing the user's "
    "message below. 2-6 words, title case, no quotes, no trailing "
    "punctuation. Output ONLY the title, nothing else."
)


def _maybe_title_session(store, case_id: str, session: str, text: str) -> None:
    """Auto-name a session off its first substantive message, the same
    "first real turn earns a title" pattern common chat products use.

    Gated at the call site on `routing.intent != "pleasantry"`: a "hi" has
    nothing to summarize, and spending a model call (or a rename) on it is
    exactly the "hung product" failure `is_pleasantry` already exists to
    avoid for the reply itself.

    Fires at most once per session — the title check IS the "once" guard,
    not a separate flag: once it moves off `_DEFAULT_TITLES` (by this
    function or by an explicit user rename), every later call is a no-op.
    That also means a title call failing here is never fatal to the turn —
    the title just stays default, and the next non-pleasantry turn gets
    another chance at it.
    """
    session_row = store.read("session_metadata", case_id=case_id, session=session)
    if session_row.get("title") not in _DEFAULT_TITLES:
        return
    try:
        title = llm_client.complete(_TITLE_PROMPT, text, case_id=case_id,
                                    actor="title-generator", max_tokens=20)
    except Exception:
        return
    title = title.strip().strip('"').strip()
    if not title:
        return
    store.write("session_metadata", {**session_row, "title": title[:200]},
               case_id=case_id, by_entity="system", session=session)


# ------------------------------------------------------------------ driver --

@_handle_stop_requested
def trigger(store, case_id: str, turn_id: str, *, session: str = SESSION,
            explicit_question_id: str | None = None,
            worker=None, max_rounds: int = S.MAX_ROUNDS,
            debug_dir: Path | None = None) -> dict:
    """The whole database-first rule: triggered with an ID, never with text."""
    turn = next(t for t in store.read("turns", case_id=case_id, session=session)
                if t["turn_id"] == turn_id)
    # Claim before intent classification, title generation, or any model call.
    # A second worker returns immediately; an abandoned claim becomes eligible
    # again after the store's lease. This is the durable boundary, not a
    # process-local lock.
    if not store.claim_turn(case_id=case_id, session=session, turn_id=turn_id,
                            by_thread=turn_id):
        return {"routing": "already_claimed", "turn_id": turn_id}

    llm_client.check_stop()
    trace.log_event(store, case_id=case_id, session=session, thread=turn_id,
                    phase="control", entity="orchestrator", event="turn_claimed",
                    input={"turn_id": turn_id})

    # Wired against the TURN first: intent classification runs before a thread is
    # chosen, and those calls are still worth logging. `thread_for` names a new
    # thread after its originating turn, so this is usually already the final
    # answer; the re-wire below covers the resumed-thread case where it is not.
    _wire_audit_sink(store, case_id, session=session, thread=turn_id)

    if turn.get("type") == "event":
        # A review-card click, not a message — no text to classify, and no
        # orch round: `_handle_event_turn` is the whole answer (T14).
        return _handle_event_turn(store, case_id, turn, turn_id, session=session)

    text = turn.get("text", "")

    routing = intent.classify(store, case_id, text=text,
                              explicit_question_id=explicit_question_id or turn.get("answers_question"),
                              session=session)
    trace.log_event(
        store, case_id=case_id, session=session, thread=turn_id,
        # Intent classification is a read-only observation. Keep it in the
        # persisted trace vocabulary rather than inventing a route phase.
        phase="observe", entity="orchestrator", event="intent_classified",
        input={"turn_id": turn_id},
        output={"intent": routing.intent, "question_id": routing.question_id},
    )

    if routing.intent not in {"pleasantry", "status"}:
        _maybe_title_session(store, case_id, session, text)

    if routing.intent == "pleasantry":
        # No thread, no gate, no recon, no critic. There is nothing to evidence, which
        # is precisely why the normal path could not answer this: it drafted a reply
        # about the case and the critic rejected it as unprompted invention — correctly.
        #
        # The reply carries NO references, and that is the honest encoding: it makes no
        # claim about the books, so it cites nothing. `_mark_handled` claims the turn
        # against itself, the same way the ambiguous branch does.
        reply_id = _emit_bare_reply(store, case_id, turn_id,
                                    "Hello — ask me anything about this case.",
                                    session=session)
        _mark_handled(store, case_id, turn_id, turn_id, session=session)
        return {"routing": routing.intent, "reply": reply_id, "rounds": 0}

    if routing.intent == "status":
        snapshot = status.build_case_status(store, case_id)
        reply_text, references = status.render_case_status(snapshot)
        reply_id = _emit_bare_reply(
            store, case_id, turn_id, reply_text, session=session,
            references=references,
        )
        _mark_handled(store, case_id, turn_id, turn_id, session=session)
        return {"routing": routing.intent, "reply": reply_id, "rounds": 0,
                "status": snapshot}

    if routing.intent == "ambiguous":
        # Ask which, rather than guessing. A misrouted answer corrupts a
        # thread's evidence and is invisible afterwards.
        qid = f"q-{len(store.list_ids('questions', case_id=case_id)) + 1:02d}"
        store.write("questions", {
            "id": qid, "question": f"Which question does this answer? — {text!r}",
            "status": "open", "kind": "decision", "session_id": session,
            # `answer: None`, not `{}` — see `questions_answer_status`. `{}` fails the domain, which is what
            # made the disambiguation branch a CheckViolation every time it fired.
            "asked_at": _now(), "answer": None, "blocks": [],
        }, case_id=case_id, by_entity="intent-classifier", id=qid)
        # No thread was opened — the turn was answered with a question, so it
        # claims itself. Threads are named after their originating turn, which
        # is why a turn id is a valid claimant here.
        _mark_handled(store, case_id, turn_id, turn_id, session=session)
        return {"routing": routing.intent, "asked": qid}

    if routing.intent == "answer" and routing.question_id:
        q = store.read("questions", case_id=case_id, id=routing.question_id)
        # `answered_at` and `by_entity` are REQUIRED by `questions_j_answer`; without
        # them this write was a CheckViolation, so answering a question — the whole
        # point of the `answer` intent — could never have worked against Postgres.
        #
        # `verdict` (D4, R-66) comes off the TURN, never inferred from the mere
        # presence of an answer — `chat.py`'s `post_turn` puts it in `payload`
        # alongside `references` (an existing, already-used slot on a `type:
        # 'user'` row; `turns_shape`'s check leaves `payload` unconstrained for
        # every type, so this needs no schema change). "database-first: triggered
        # with an id, never with text" is why it has to live there at all — this
        # function re-reads `turn` by `turn_id` and never sees the original
        # request.
        verdict = (turn.get("payload") or {}).get("verdict")
        answer = {"text": text, "turn_id": turn_id, "answered_at": _now(),
                  "by_entity": "human"}
        if verdict:
            answer["verdict"] = verdict
        store.write("questions", {**q, "status": "answered", "answer": answer},
                    case_id=case_id, by_entity="human", id=routing.question_id)

        # T5: an `approved` plan_approval writes the relationship(s) it named.
        if q.get("kind") == "plan_approval" and verdict == "approved":
            from store.recon_repo import repo_for  # noqa: PLC0415 — see `open_store`'s
            from value_recon import phase0  # noqa: PLC0415 — own comment on lazy psycopg

            session_row = store.read("session_metadata", case_id=case_id, session=session)
            phase0.approve(store, repo_for(store), case_id, routing.question_id,
                           session_row.get("user_id"))

        # R-135 — the hand-back barrier. An assembled SET goes back to the raising
        # task whole, not one answer at a time, so an answer that leaves siblings
        # open records itself and exits without running a round. Another answer is
        # coming, and it is that one that wakes the orch.
        #
        # A COUNT, not a timer: no TTL, no clock, the same shape as § 2.3's wake
        # guard. `withdrawn` closes a question as surely as `answered` does, which
        # is what stops a lightning round the human never finished from wedging the
        # thread.
        if _set_still_open(store, case_id, q):
            _mark_handled(store, case_id, turn_id, turn_id, session=session)
            return {"routing": routing.intent, "answered": routing.question_id,
                    "awaiting": "the rest of the question set", "rounds": 0}

    thread = intent.thread_for(store, case_id, routing, turn_id, session=session)
    state = _load_or_create(store, case_id, thread, text, turn_id, session=session)
    # Re-wired now that the thread is known: a RESUMED thread is named after the
    # turn that opened it, not this one, and every call from here on belongs to it.
    _wire_audit_sink(store, case_id, session=session, thread=thread,
                     round_of=lambda: state.budget.get("rounds_used") or None)

    result = drive(store, state, user_query=_thread_query(store, case_id, state, text),
                   worker=worker, max_rounds=max_rounds, debug_dir=debug_dir)
    _mark_handled(store, case_id, turn_id, thread, session=session)
    return {"routing": routing.intent, "thread": thread, **result}


def _set_still_open(store, case_id: str, answered_q: dict) -> bool:
    """Does the question just answered have siblings still waiting (`R-135`)?

    The set is every question sharing a `raised_by` — that shared value IS the
    set, with no separate set id, because the raise is the only honest name for
    the group. A question with no `raised_by` is not part of a set at all: the
    orch asked it on its own account, there is no task to hand back to, and the
    existing unblock-and-continue path (`R-17`) is unchanged.
    """
    raised = {r.get("ref_id") for r in (answered_q.get("raised_by") or [])
              if r.get("ref_type") == "working-note"}
    if not raised:
        return False
    for qid in store.list_ids("questions", case_id=case_id):
        if qid == answered_q.get("id"):
            continue
        q = store.read("questions", case_id=case_id, id=qid)
        siblings = {r.get("ref_id") for r in (q.get("raised_by") or [])
                    if r.get("ref_type") == "working-note"}
        if siblings & raised and q.get("status") == "open":
            return True
    return False


def _thread_query(store, case_id: str, state, text: str) -> str:
    """A resumed thread keeps answering its ORIGINAL question; the new turn is
    an answer that unblocks it, not a new ask."""
    return state.user_intent or text


def _load_or_create(store, case_id: str, thread: str, text: str, turn_id: str, *,
                    session: str = SESSION):
    if S.exists(store, case_id, session, thread):
        state = S.load(store, case_id, session, thread)
        state.resumed_by.append({"ref_type": "turn", "ref_id": turn_id})
        # An answer unblocks whatever was waiting on it.
        for g in state.orch_plan:
            if g.status == "blocked_on_user" and g.blocked_on:
                q = store.read("questions", case_id=case_id, id=g.blocked_on["ref_id"])
                if q.get("status") == "answered":
                    g.status = "queued"
        return state
    return S.OrchState(case_id=case_id, session=session, answers_turn=thread,
                       user_intent=text)


def drive(store, state, *, user_query: str, worker=None,
          max_rounds: int = S.MAX_ROUNDS, debug_dir: Path | None = None) -> dict:
    """The five-phase driver. Rounds until the gate routes to close-out."""
    rundir = L.RunDir(debug_dir, f"{state.answers_turn}-{state.session}")
    reads = ReadTools(store, state.case_id, session=state.session,
                      thread=state.answers_turn, state=state)
    actions = ActionTools(store, state, session=state.session)
    # Loaded, not constructed empty: a resumed thread's feed continues where the
    # last attempt left off, same as `orch_state` itself resuming mid-plan.
    feed = ActivityFeed.load(store, state.case_id, state.session, state.answers_turn)
    messages: list[dict] = []
    gate_result = None
    # A resumed state already has completed rounds durably appended to
    # `orch_state_accrued`. Starting back at 0 here would redo the last-logged
    # round and hit its primary key. Read the log itself rather than
    # `state.budget["rounds_used"]` — that snapshot is written by a separate,
    # later call (`S.save`) than the log append, so a crash between the two
    # leaves the snapshot one round behind the log (`S.rounds_completed`'s
    # docstring has the detail); resuming from the log is correct regardless of
    # where a prior attempt was interrupted.
    rounds = S.rounds_completed(store, state.case_id, state.session, state.answers_turn)

    while rounds < max_rounds:
        llm_client.check_stop()
        rounds += 1
        state.budget["rounds_used"] = rounds
        trace.log_event(
            store, case_id=state.case_id, session=state.session,
            thread=state.answers_turn, round=rounds,
            phase="observe", entity="orchestrator", event="round_started",
            input={"round": rounds},
        )

        L.run_round(store, state, round_no=rounds, user_query=user_query,
                    messages=messages, reads_tools=reads, action_tools=actions,
                    activity_feed=feed, gate_result=gate_result, rundir=rundir)

        _run_dispatched_tasks(store, state, actions, worker=worker)
        observe_mod.advance_cursor(store, state)

        state._stalled = S.is_stalled(store, state)
        gate_result = gate(state, defects=_defects(store, state),
                           notes=_run_notes(store, state),
                           resolver=_resolver(store, state))
        trace.log_event(
            store, case_id=state.case_id, session=state.session,
            thread=state.answers_turn, round=rounds,
            phase="gate", entity="system", event="gate_computed",
            input={"round": rounds},
            output={"verdict": gate_result.verdict,
                    "should_close": gate_result.should_close},
        )
        if rundir:
            rundir.write(rounds, "gate.json", {
                "verdict": gate_result.verdict,
                "manifest": gate_result.manifest.as_dict(),
                "reasons": gate_result.reasons,
                "errors": gate_result.errors,
            })

        S.append_round(store, state, round_no=rounds,
                       verdict=gate_result.verdict or "continue",
                       manifest=gate_result.manifest.as_dict(),
                       tasks_dispatched=actions.dispatched_this_round,
                       notes_added=len(state.orch_working_notes))
        actions.dispatched_this_round = []
        state.last_verdict = {"round": rounds, "verdict": gate_result.verdict}
        S.save(store, state)

        if gate_result.should_close:
            # A critic rejection (R-13) reopens a gap and returns None — it
            # is NOT a silent exit, it is "back to phase 1": the fuse is
            # max_rounds, not a critic-local counter, so a rejected attempt
            # costs a round like any other and the loop continues rather
            # than returning with no reply. Attempting close-out INSIDE the
            # round loop (not once, after it) is what makes that possible.
            llm_client.check_stop()
            reply_id = _attempt_close_out(store, state, gate_result, user_query=user_query,
                                          reads=reads, actions=actions, messages=messages)
            if reply_id is not None:
                return {"rounds": rounds, "verdict": gate_result.verdict, "reply": reply_id,
                        "manifest": gate_result.manifest.as_dict()}
            actions.gate_fired = False

    # -- no silent exit: every terminating path emits an orch_submitTo_user.
    #    The loop ran out of rounds (or the last attempt's critic rejection
    #    used up the final round), so the verdict is budget_hit — reporting
    #    None here would say "still going" about a run that has stopped.
    state._stalled = True
    exhausted = gate(state, defects=_defects(store, state),
                     notes=_run_notes(store, state), resolver=_resolver(store, state))
    from dataclasses import replace
    gate_result = replace(exhausted, verdict=exhausted.verdict or "budget_hit")
    llm_client.check_stop()
    reply_id = _attempt_close_out(store, state, gate_result, user_query=user_query,
                                  reads=reads, actions=actions, messages=messages)
    if reply_id is None:
        # The model critic may reject every draft in the final round. That is
        # not permission to return `reply: null`: the gate manifest is already
        # code-derived and can produce a safe, evidence-linked fallback.
        reply_id = closeout.emit_fallback(store, state, gate_result.manifest)
    return {"rounds": rounds, "verdict": gate_result.verdict, "reply": reply_id,
            "manifest": gate_result.manifest.as_dict()}


def _attempt_close_out(store, state, gate_result, *, user_query, reads, actions, messages):
    actions.gate_fired = True
    reply_id = closeout.close_out(store, state, manifest=gate_result.manifest,
                                  user_query=user_query, reads_tools=reads,
                                  action_tools=actions, messages=messages)
    trace.log_event(
        store, case_id=state.case_id, session=state.session,
        thread=state.answers_turn, round=state.budget.get("rounds_used"),
        phase="emit", entity="orchestrator", event="closeout_attempted",
        output={"reply_id": reply_id, "status": "emitted" if reply_id else "rejected"},
    )
    S.save(store, state)
    return reply_id


def _run_dispatched_tasks(store, state, actions, *, worker) -> None:
    """Queued tasks are executed through the adapter, and the SUBMISSION WRITE
    is what marks them returned — the write is the trigger."""
    if worker is None:
        # PLAN-ONLY, and it must be SAID. `worker.py::_build_worker` returns None
        # when the case has no uploaded workbooks yet, and `--no-recon` does the
        # same on purpose — both printed a line to stdout and told the orch
        # nothing. A task then sat `queued` forever and
        # its gap came back unresolved, which is INDISTINGUISHABLE from a task that
        # ran and found nothing. The orch read that ambiguity exactly as written:
        # it concluded its own dispatch had been rejected, and went off to plan
        # recons itself — the altitude break this branch exists to prevent.
        #
        # Failing the task is not pessimism, it is the truth: nothing will ever
        # run it. `gate_errors` is the channel the gate and close-out already
        # read, so the reply says "recon worker unavailable" instead of silently
        # reporting three gaps nobody attempted.
        for task in state.tasks:
            if task.status == "queued":
                task.status = "failed"
                task.gate_errors.append(
                    "recon worker unavailable — this run is plan-only, so the task "
                    "was never executed. Do not re-plan around this: the dispatch "
                    "was correct and nothing below it ran.")
                trace.log_event(
                    store, case_id=state.case_id, session=state.session,
                    thread=state.answers_turn,
                    round=state.budget.get("rounds_used"),
                    phase="dispatch", entity="system", event="task_failed",
                    input={"task_id": task.id, "gap_id": task.gap_id},
                    output={"reason": "worker_unavailable", "task_status": task.status},
                )
        return
    # `repo` needs no CellStore — `worker`'s only remaining job here is the
    # plan-only gate above (`--no-recon`, or no workbooks yet); agent-recon
    # reads and writes Bucket 2 directly through `recon_repo`.
    from orch.reconciliation_job import (
        ensure_reconciliation_job,
        execute_claimed_job,
        finish_claimed_job,
    )
    from orch.jobs import claim_job

    for task in state.tasks:
        if task.status != "queued":
            continue
        job = ensure_reconciliation_job(store, state, task)
        owner = f"recon:{state.session}:{task.id}"
        if not claim_job(store, case_id=state.case_id, job_id=job["job_id"], owner=owner):
            task.status = "failed"
            task.gate_errors.append("reconciliation workflow job is already owned or complete")
            trace.log_event(
                store, case_id=state.case_id, session=state.session,
                thread=state.answers_turn,
                round=state.budget.get("rounds_used"),
                phase="dispatch", entity="system", event="job_claim_failed",
                input={"job_id": job["job_id"], "task_id": task.id,
                       "gap_id": task.gap_id},
                output={"task_status": task.status},
            )
            continue
        trace.log_event(
            store, case_id=state.case_id, session=state.session,
            thread=state.answers_turn,
            round=state.budget.get("rounds_used"),
            phase="dispatch", entity="system", event="job_claimed",
            input={"job_id": job["job_id"], "task_id": task.id,
                   "gap_id": task.gap_id},
        )
        result = execute_claimed_job(store, job, state, owner=owner)
        finish_claimed_job(store, job, result, owner=owner)
        trace.log_event(
            store, case_id=state.case_id, session=state.session,
            thread=state.answers_turn,
            round=state.budget.get("rounds_used"),
            phase="dispatch", entity="agent-recon", event="job_finished",
            input={"job_id": job["job_id"], "task_id": task.id},
            output={"task_status": result.task.status,
                    "job_status": store.read(
                        "workflow_jobs", case_id=state.case_id, id=job["job_id"]
                    ).get("status")},
        )


def _defects(store, state) -> list[dict]:
    return [store.read("defects", case_id=state.case_id, id=d)
            for d in store.list_ids("defects", case_id=state.case_id)]


def _run_notes(store, state) -> list[dict]:
    """Flags come from append-notes of type `correction` — a data-quality
    defect blocks nothing but must be reported (R-15).

    `type`, the `append_note_accrued` column. This read `note_type` — the
    legacy projection's key, and the WORKING-note column — which no live
    append-note carries, so on a real case it returned nothing, the orch-gate's
    `flags` was always empty, and the reply's "Worth flagging" section never
    reported a data-quality finding.
    """
    return [n for n in store.read("append_note_accrued", case_id=state.case_id)
            if n.get("type") == "correction"]


def _resolver(store, state):
    ctx = {"case_id": state.case_id, "session": state.session,
           "thread": state.answers_turn, "state": state}

    def _r(ref: dict):
        try:
            return resolve(Reference(ref["ref_type"], ref["ref_id"]), store=store, ctx=ctx)
        except (UnresolvableReference, ValueError, KeyError):
            return None

    return _r


# --------------------------------------------------------------- commands --

def cmd_turn(args) -> int:
    store = open_store(args)
    # DATABASE FIRST: write, then trigger with the id — never the text.
    turn_id = write_turn(store, args.case, text=args.text)
    out = trigger(store, args.case, turn_id, worker=_worker(store, args),
                  debug_dir=args.debug_dir)
    print(json.dumps(out, indent=2, default=str))
    return 0


def cmd_answer(args) -> int:
    store = open_store(args)
    turn_id = write_turn(store, args.case, text=args.text)
    out = trigger(store, args.case, turn_id, explicit_question_id=args.question_id,
                  worker=_worker(store, args), debug_dir=args.debug_dir)
    print(json.dumps(out, indent=2, default=str))
    return 0


def cmd_show(args) -> int:
    store = open_store(args)
    threads = store.list_threads(case_id=args.case, session=SESSION)
    thread = args.thread or (threads[-1] if threads else None)
    if not thread:
        print("no threads on this case yet")
        return 1
    st = S.load(store, args.case, SESSION, thread)
    g = gate(st, defects=_defects(store, st), notes=_run_notes(store, st),
             resolver=_resolver(store, st))
    print(f"thread {thread}\n")
    print(st.render_plan())
    print("\n--- gate ---")
    print(g.render())
    replies = store.list_ids("orch_submitTo_user", case_id=args.case)
    if replies:
        r = store.read("orch_submitTo_user", case_id=args.case, id=replies[-1])
        print("\n--- last reply ---")
        print(r["reply"])
        print("\nreferences: " + ", ".join(
            f"{x['ref_type']}:{x['ref_id']}" for x in r["references"]))
    return 0


def cmd_audit(args) -> int:
    """Print the bounded orchestration trace for a session or one turn."""
    store = open_store(args)
    rows = store.read("orch_trace", case_id=args.case, session=args.session) or []
    if args.thread:
        rows = [row for row in rows if row.get("thread") == args.thread]
    if not rows:
        scope = f"case={args.case} session={args.session}"
        if args.thread:
            scope += f" thread={args.thread}"
        print(f"no orch_trace rows for {scope}")
        return 1

    def format_payload(value) -> str:
        rendered = json.dumps(value, default=str)
        if args.full or len(rendered) <= 500:
            return rendered
        return rendered[:500] + " …"

    current_round = object()
    for row in rows:
        row_round = row.get("round")
        if row_round != current_round:
            current_round = row_round
            label = f"round {row_round}" if row_round is not None else "(no round)"
            print(f"\n=== {label} ===")
        print(
            f"[{row.get('phase', '?'):<8}] {row.get('by_entity', '?'):<13} "
            f"{row.get('event', '?')}  (thread={row.get('thread')})"
        )
        for label, key in (("in", "input"), ("out", "output"), ("meta", "meta")):
            value = row.get(key)
            if value:
                print(f"    {label + ':':<6}{format_payload(value)}")
    return 0


def cmd_reset(args) -> int:
    """Three levels, each strictly wider than the last, and NONE of them
    touches b1-raw/ or input/. The levels themselves live in `layout.py`, in
    buckets — a directory list here would be a second definition that only one
    of the two stores could honour."""
    store = open_store(args)
    store.reset(case_id=args.case, level=args.level)
    # The debug directory is not the store's, so the store does not clear it.
    if getattr(args, "debug_dir", None):
        shutil.rmtree(args.debug_dir, ignore_errors=True)
    print(f"reset {args.case} to level {args.level}: "
          f"cleared buckets {sorted(buckets_for_level(args.level))}")
    return 0


def _worker(store, args):
    """Whether this case can be dispatched to agent-recon at all — the return
    value is a truthiness sentinel, nothing more. `_run_dispatched_tasks` only
    ever tests it `is None`; the real dispatch always goes through
    `agent_recon.run_task` regardless of what this returns.

    Used to build a whole CellStore-backed worker here (`recon_adapter.
    live_worker`, generation 2, archived at `archive/backend/agents-legacy-v2/`)
    just to throw it away as a bool. `store` is threaded in for the same reason
    that worker was: the check has to run against whichever store this run
    opened, not a second guess at where the workbook bytes live.

    None on a missing workbook set, deliberately (`worker.py::_build_worker`'s
    own docstring) — a case someone just opened and has not finished uploading
    should still run plan-only, not fail."""
    if getattr(args, "no_recon", False):
        return None
    from pipeline.db_runner import list_workbooks  # noqa: PLC0415
    return True if list_workbooks(store, case_id=args.case) else None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="run.py")
    # Neither has a default: which store to use must be a choice, and a
    # silent fallback to "sandbox" is how a --organization typo ends up
    # writing to a local directory instead of failing.
    ap.add_argument("--root", default=None,
                    help=f"run on files under this root (default {DEFAULT_ROOT!r})")
    ap.add_argument("--organization", default=None,
                    help="run on this organization's database instead of --root")
    ap.add_argument("--case", default="chua-a-2026-02")
    # Off by default. Nothing reads these transcripts back, and making them a
    # side effect of the store's root is what tied the driver to a filesystem.
    ap.add_argument("--debug-dir", default=None, type=Path,
                    help="write per-round rendered context here (debugging only)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    t = sub.add_parser("turn")
    t.add_argument("text")
    t.add_argument("--no-recon", action="store_true",
                   help="plan only; do not dispatch recon work")
    t.set_defaults(fn=cmd_turn)

    a = sub.add_parser("answer")
    a.add_argument("question_id")
    a.add_argument("text")
    a.add_argument("--no-recon", action="store_true")
    a.set_defaults(fn=cmd_answer)

    s = sub.add_parser("show")
    s.add_argument("--thread")
    s.set_defaults(fn=cmd_show)

    au = sub.add_parser("audit")
    au.add_argument("--session", required=True)
    au.add_argument("--thread")
    au.add_argument("--full", action="store_true")
    au.set_defaults(fn=cmd_audit)

    r = sub.add_parser("reset")
    # Refuse to run without an explicit level; a bare reset that guesses is how
    # a case gets wiped.
    r.add_argument("--level", required=True, choices=sorted(RESET_LEVELS))
    r.set_defaults(fn=cmd_reset)

    args = ap.parse_args(argv)
    try:
        return args.fn(args)
    finally:
        if _CLI_ROUTER is not None:
            _CLI_ROUTER.close()


if __name__ == "__main__":
    raise SystemExit(main())
