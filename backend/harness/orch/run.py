"""CLI entry point, turn routing, and reconciliation loop.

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
import time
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


def _load_env() -> None:
    """The repo's `.env` — the organization DB passwords live there. Same stdlib
    loader `worker.py` and `migrations/adhoc/apply.py` carry (no python-dotenv);
    without it every `--organization` command failed with `SecretMissing`.
    `setdefault`, so a variable already exported in the shell wins."""
    import os  # noqa: PLC0415

    path = REPO / ".env"
    if not path.exists():
        return
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="milliseconds")


# ------------------------------------------------------------------- audit --

def _wire_audit_sink(store, case_id: str, *, session: str = SESSION,
                     thread: str, round_of=None) -> None:
    """Every LLM call is saved through the open Store — files under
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


# Outcomes a turn can conclude with. Every one of them means "the user has been
# answered (or asked) — never run this turn again". A turn that has NOT concluded
# has, by definition, produced nothing the user can see, so re-triggering it is a
# resume and never a duplicate.
TURN_OUTCOMES = ("replied", "failed", "asked", "awaiting", "event", "stopped")

_CLAIM_ATTEMPTS = 3


def _conclude_turn(store, case_id: str, turn_id: str, *, thread: str, outcome: str,
                   session: str = SESSION, reply_id: str | None = None,
                   round: int | None = None) -> None:
    """THE terminal point of a turn — the only place `handled_by` is set (R-37).
    The rule it enforces: **a turn is done the moment the user has something to
    read, and not a moment later.** It is called immediately after the reply (or
    question) is written, before any other bookkeeping, so nothing that runs
    after an emit can leave a turn that already answered the user looking
    unhandled. That gap is what made one turn re-close-out every ~40s forever:
    the claim used to happen only once `drive()` had returned all the way up to
    `trigger()`, and a failure anywhere after the emit skipped it.

    Claimed AFTER the answer lands, never on pick-up — a crash BEFORE any reply
    leaves the turn claimable, so the next trigger resumes it (R-37).

    The claim is retried a few times: it is the one write whose failure would
    turn a finished turn back into a pending one, and the control-plane DB
    waking from scale-to-zero is a real, transient failure mode here. A False
    return from `claim_turn` means another thread claimed it first, which is
    fine — the turn is done either way.
    """
    if outcome not in TURN_OUTCOMES:
        raise ValueError(f"unknown turn outcome: {outcome}")
    _claim_turn(store, case_id, turn_id, thread=thread, session=session)
    # Concluded by its own hand: nothing after this is spent on the turn, and a
    # later `check_stop` must not read this conclusion as someone pressing Stop.
    llm_client.unbind_turn()
    _trace_concluded(store, case_id, turn_id, thread=thread, session=session,
                     outcome=outcome, reply_id=reply_id, round=round)
def _claim_turn(store, case_id: str, turn_id: str, *, thread: str, session: str) -> bool:
    """`claim_turn`, retried on a transient failure. True if THIS call claimed it."""
    for attempt in range(1, _CLAIM_ATTEMPTS + 1):
        try:
            return store.claim_turn(case_id=case_id, session=session, turn_id=turn_id,
                                    by_thread=thread)
        except NotFound:
            raise
        except Exception:  # noqa: BLE001
            if attempt == _CLAIM_ATTEMPTS:
                raise
            time.sleep(attempt)
    raise AssertionError("unreachable")  # pragma: no cover


def _trace_concluded(store, case_id: str, turn_id: str, *, thread: str, session: str,
                     outcome: str, reply_id: str | None, round: int | None = None) -> None:
    trace.log_event(store, case_id=case_id, session=session, thread=thread,
                    round=round, phase="emit", entity="system", event="turn.concluded",
                    input={"turn_id": turn_id},
                    output={"outcome": outcome, "reply_id": reply_id})


STOPPED_REPLY = "Stopped."


def stop_session(store, case_id: str, *, session: str = SESSION) -> list[str]:
    """The Stop button. Concludes every open user turn on the session, NOW.

    Stop is not a request some loop may or may not get around to reading — it
    is the same terminal write every other ending uses (`handled_by`), made by
    the button itself. The moment it lands:

      * the chat pane's spinner stops (it reads `handled_by is null`);
      * the worker never picks the turn up again (it queues on the same column);
      * work already in flight for the turn finds it concluded before its next
        model call or user-visible write (`llm_client.check_stop`, run inside
        every model call) and unwinds without spending anything more.

    The model call already on the wire when Stop lands finishes — it is
    synchronous — and whatever it wrote stays written; nothing after it runs.

    A turn that concluded on its own a moment before this landed is left alone
    (the claim is a compare-and-set, and losing it means it was already
    answered). Returns the turn ids this call stopped — empty is a normal
    answer: nothing was running.
    """
    from orch.jobs import cancel_job

    stopped = []
    turns = store.read("turns", case_id=case_id, session=session)
    answered = set()
    session_reply_ids = [turn["reply_id"] for turn in turns
                         if turn.get("type") == "assistant" and turn.get("reply_id")]
    for reply_id in session_reply_ids:
        reply = store.read("orch_submitTo_user", case_id=case_id, id=reply_id)
        if reply.get("answers_turn"):
            answered.add(reply["answers_turn"])
    for t in turns:
        if t.get("type") != "user" or t["turn_id"] in answered:
            continue
        turn_id = t["turn_id"]
        if not t.get("handled_by") and not _claim_turn(
                store, case_id, turn_id, thread=turn_id, session=session):
            continue
        current_turns = store.read("turns", case_id=case_id, session=session)
        current_reply_ids = [turn["reply_id"] for turn in current_turns
                             if turn.get("type") == "assistant" and turn.get("reply_id")]
        if any(store.read("orch_submitTo_user", case_id=case_id, id=reply_id).get("answers_turn") == turn_id
               for reply_id in current_reply_ids):
            continue
        reply_id = _emit_bare_reply(store, case_id, turn_id, STOPPED_REPLY, session=session)
        _trace_concluded(store, case_id, turn_id, thread=turn_id, session=session,
                         outcome="stopped", reply_id=reply_id)
        stopped.append(turn_id)
    stopped_set = set(stopped)
    if stopped_set:
        for job_id in store.list_ids("workflow_jobs", case_id=case_id):
            job = store.read("workflow_jobs", case_id=case_id, id=job_id)
            parameters = job.get("parameters") or {}
            if (job.get("kind") == "reconciliation"
                    and parameters.get("session_id") == session
                    and (parameters.get("turn_id") or parameters.get("thread")) in stopped_set):
                cancel_job(store, case_id=case_id, job_id=job_id)
    return stopped


def _is_handled(store, case_id: str, turn_id: str, *, session: str = SESSION) -> bool:
    for t in store.read("turns", case_id=case_id, session=session):
        if t.get("turn_id") == turn_id:
            return t.get("handled_by") is not None
    return False


# --------------------------------------------------------------- match review --

def _handle_event_turn(store, case_id: str, turn: dict, turn_id: str, *,
                       session: str = SESSION) -> dict:
    """`type: 'event'` turns — `recon_accept` / `recon_reject` from the match
    review card. No orchestration round runs: this is a database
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

    _conclude_turn(store, case_id, turn_id, thread=turn_id, outcome="event",
                   session=session)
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

def trigger(store, case_id: str, turn_id: str, *, session: str = SESSION,
            explicit_question_id: str | None = None,
            worker=None, max_rounds: int = S.MAX_ROUNDS,
            debug_dir: Path | None = None) -> dict:
    """The whole database-first rule: triggered with an ID, never with text.

    Binds `turn_id` as the turn every model call below is spent on, so that
    `stop_session` concluding it halts everything — the classifier, the rounds,
    a dispatched recon task, its batches — before the next call
    (`llm_client.check_stop`). This is the ONE place `StopRequested` is caught:
    by then the turn is already concluded (Stop did that), so there is nothing
    to write — only to stop.
    """
    token = llm_client.bind_turn(store, case_id, session, turn_id)
    try:
        return _route_turn(store, case_id, turn_id, session=session,
                           explicit_question_id=explicit_question_id, worker=worker,
                           max_rounds=max_rounds, debug_dir=debug_dir)
    except llm_client.StopRequested:
        trace.log_event(store, case_id=case_id, session=session, thread=turn_id,
                        phase="emit", entity="system", event="turn.stopped_in_flight",
                        input={"turn_id": turn_id})
        return {"routing": "stopped"}
    finally:
        llm_client.unbind_turn(token)


def _route_turn(store, case_id: str, turn_id: str, *, session: str,
                explicit_question_id: str | None, worker, max_rounds: int,
                debug_dir: Path | None) -> dict:
    # Wired against the TURN first: intent classification runs before a thread is
    # chosen, and those calls are still worth logging. `thread_for` names a new
    # thread after its originating turn, so this is usually already the final
    # answer; the re-wire below covers the resumed-thread case where it is not.
    _wire_audit_sink(store, case_id, session=session, thread=turn_id)

    turn = next(t for t in store.read("turns", case_id=case_id, session=session)
                if t["turn_id"] == turn_id)

    if turn.get("handled_by"):
        # Concluded already — the user has their answer. A second trigger (a
        # retried HTTP call, a CLI re-run, a worker that read the queue just
        # before the claim landed) must be a no-op, never a second close-out.
        return {"routing": "already_handled", "handled_by": turn["handled_by"]}

    if turn.get("type") == "event":
        # A review-card click, not a message — no text to classify, and no
        # There is no message to classify; this handler completes the event.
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
        # claim about the books, so it cites nothing. The turn concludes against
        # itself, the same way the ambiguous branch does.
        reply_id = _emit_bare_reply(store, case_id, turn_id,
                                    "Hello — ask me anything about this case.",
                                    session=session)
        _conclude_turn(store, case_id, turn_id, thread=turn_id, outcome="replied",
                       session=session, reply_id=reply_id)
        return {"routing": routing.intent, "reply": reply_id, "rounds": 0}

    if routing.intent == "status":
        snapshot = status.build_case_status(store, case_id)
        reply_text, references = status.render_case_status(snapshot)
        reply_id = _emit_bare_reply(
            store, case_id, turn_id, reply_text, session=session,
            references=references,
        )
        _conclude_turn(store, case_id, turn_id, thread=turn_id, outcome="replied",
                       session=session, reply_id=reply_id)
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
        _conclude_turn(store, case_id, turn_id, thread=turn_id, outcome="asked",
                       session=session)
        return {"routing": routing.intent, "asked": qid}

    if routing.intent == "answer" and routing.question_id:
        q = store.read("questions", case_id=case_id, id=routing.question_id)
        # `answered_at` and `by_entity` are REQUIRED by `questions_j_answer`; without
        # them this write was a CheckViolation, so answering a question — the whole
        # point of the `answer` intent — could never have worked against Postgres.
        #
        # The verdict comes from the turn, not from the mere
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

        # An approved plan review writes the relationship or relationships it named.
        if q.get("kind") == "plan_approval" and verdict == "approved":
            from store.recon_repo import repo_for  # noqa: PLC0415 — see `open_store`'s
            from value_recon import phase0  # noqa: PLC0415 — own comment on lazy psycopg

            session_row = store.read("session_metadata", case_id=case_id, session=session)
            phase0.approve(store, repo_for(store), case_id, routing.question_id,
                           session_row.get("user_id"))

        # — the hand-back barrier. An assembled SET goes back to the raising
        # task whole, not one answer at a time, so an answer that leaves siblings
        # open records itself and exits without running a round. Another answer is
        # coming, and it is that one that wakes the orch.
        #
        # A COUNT, not a timer: no TTL, no clock, the same shape as.3's wake
        # guard. `withdrawn` closes a question as surely as `answered` does, which
        # is what stops a lightning round the human never finished from wedging the
        # thread.
        if _set_still_open(store, case_id, q):
            _conclude_turn(store, case_id, turn_id, thread=turn_id, outcome="awaiting",
                           session=session)
            return {"routing": routing.intent, "answered": routing.question_id,
                    "awaiting": "the rest of the question set", "rounds": 0}

    thread = intent.thread_for(store, case_id, routing, turn_id, session=session)
    state = _load_or_create(store, case_id, thread, text, turn_id, session=session)
    # Re-wired now that the thread is known: a RESUMED thread is named after the
    # turn that opened it, not this one, and every call from here on belongs to it.
    _wire_audit_sink(store, case_id, session=session, thread=thread,
                     round_of=lambda: state.budget.get("rounds_used") or None)

    # `drive` concludes the turn itself, at the moment its reply lands — every
    # return path out of it has already done so (see `_attempt_close_out` and
    # `_finish_early`). There is deliberately no claim after it here: "drive
    # returned" is NOT the signal that the user was answered, and treating it as
    # one is what let a turn with a reply on disk stay pending forever.
    result = drive(store, state, turn_id=turn_id,
                   user_query=_thread_query(store, case_id, state, text),
                   worker=worker, max_rounds=max_rounds, debug_dir=debug_dir)
    return {"routing": routing.intent, "thread": thread, **result}


def _set_still_open(store, case_id: str, answered_q: dict) -> bool:
    """Does the question just answered have other open questions from the same task?

    The set is every question sharing a `raised_by` — that shared value IS the
    set, with no separate set id, because the raise is the only honest name for
    the group. A question with no `raised_by` is not part of a set at all: the
    orch asked it on its own account, there is no task to hand back to, and the
    the existing unblock-and-continue path is unchanged.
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


def drive(store, state, *, turn_id: str, user_query: str, worker=None,
          max_rounds: int = S.MAX_ROUNDS, debug_dir: Path | None = None) -> dict:
    """The five-phase driver. Rounds until the gate routes to close-out.

    Exactly two ways out, and both CONCLUDE `turn_id` (`_conclude_turn`) before
    returning:

      * success — a close-out whose critic passes emits a reply; the turn is
        concluded `replied` right there, and the loop returns immediately. No
        further round, gate or close-out runs after a reply exists.
      * failure — the round budget runs out, or the user presses Stop. One last
        close-out is attempted (`_finish_early`); if its critic also rejects, an
        honest "could not verify an answer" reply is emitted instead and the
        turn concludes `failed`. A turn never ends in silence and never ends
        pending.

    Anything else is an exception, which propagates with the turn still
    unconcluded — correct, because nothing reached the user, so the next
    trigger resumes from the durable round log.
    """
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

    try:
        while rounds < max_rounds:
            rounds += 1
            state.budget["rounds_used"] = rounds
            # Checked before doing any more LLM spend this round — not after
            # `run_round`, which would mean paying for a round already stopped.
            # Everything before this point in a resumed thread is durably
            # committed (`S.save` below, once a round finishes), so there is
            # nothing to roll back by stopping here instead of mid-round.
            trace.log_event(
                store, case_id=state.case_id, session=state.session,
                thread=state.answers_turn, round=rounds,
                phase="observe", entity="orchestrator", event="round_started",
                input={"round": rounds},
            )

            L.run_round(store, state, round_no=rounds, user_query=user_query,
                        messages=messages, reads_tools=reads, action_tools=actions,
                        activity_feed=feed, gate_result=gate_result, rundir=rundir)

            # A stop raised from inside a dispatched recon task (`agent_recon.run`'s
            # turn loop, or either of `value_recon.batches`' loops) unwinds straight
            # through this call — nothing here catches it, on purpose.
            _run_dispatched_tasks(store, state, actions, worker=worker)
            observe_mod.advance_cursor(store, state)

            state._stalled = S.is_stalled(store, state)
            gate_result = gate(state, defects=_defects(store, state),
                               notes=_run_notes(store, state),
                               resolver=_resolver(store, state))
            trace.log_event(store, case_id=state.case_id, session=state.session,
                            thread=state.answers_turn, round=rounds, phase="gate",
                            entity="system", event="gate_computed",
                            input={"orch_plan": [{"id": g.id, "status": g.status}
                                                 for g in state.orch_plan],
                                   "objectives": [{"id": o.id, "status": state.objective_status(o.id)}
                                                  for o in state.objectives],
                                   "budget": dict(state.budget), "stalled": state._stalled},
                            output={"verdict": gate_result.verdict,
                                   "should_close": gate_result.should_close,
                                   "manifest": gate_result.manifest.as_dict(),
                                   "reasons": gate_result.reasons,
                                   "errors": gate_result.errors})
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
                reply_id = _attempt_close_out(store, state, gate_result, turn_id=turn_id,
                                              user_query=user_query, reads=reads,
                                              actions=actions, messages=messages)
                if reply_id is not None:
                    # SUCCESS — already concluded inside `_attempt_close_out`.
                    return {"rounds": rounds, "verdict": gate_result.verdict, "reply": reply_id,
                            "manifest": gate_result.manifest.as_dict()}
                actions.gate_fired = False
    except llm_client.StopRequested:
        # The turn was concluded by Stop (`stop_session`). Spend nothing more —
        # no close-out, no draft, no critic: Stop means the operation ends, not
        # "wrap up". Only leave the thread's state resumable: a task
        # `_run_dispatched_tasks` had just marked "dispatched" never got its
        # `run_task` call back, so it goes back to "queued" rather than stuck
        # between "queued" (would retry) and "returned"/"failed" (would report
        # an outcome it never reached). Then unwind to `trigger`.
        for task in state.tasks:
            if task.status == "dispatched":
                task.status = "queued"
        S.save(store, state)
        raise

    # -- no silent exit: every terminating path emits an orch_submitTo_user.
    #    The loop ran out of rounds (or the last attempt's critic rejection
    #    used up the final round), so the verdict is budget_hit — reporting
    #    None here would say "still going" about a run that has stopped.
    return _finish_early(store, state, turn_id=turn_id, fallback_verdict="budget_hit",
                         rounds=rounds, event="gate.compute.exhausted", user_query=user_query,
                         reads=reads, actions=actions, messages=messages)


def _finish_early(store, state, *, turn_id: str, fallback_verdict: str, event: str,
                  rounds: int, user_query: str, reads, actions, messages) -> dict:
    """`drive()`'s tail once the rounds run out (`budget_hit`). It needs a gate re-computed against whatever state exists right now
    (never trust the LAST round's `gate_result` — one more round's worth of
    reads or tasks may have landed since), and closed out through the ordinary
    drafting/critic path so the reply looks like any other, not a stub.

    `fallback_verdict` only overrides a gate that came back with no opinion of
    its own (`replace(computed, verdict=computed.verdict or fallback_verdict)`,
    unchanged from the original budget_hit-only code) — if the gate, computed
    fresh against everything committed up to the moment of the stop, already
    resolved to a real verdict (every gap genuinely closed just as the stop
    landed), that stands rather than being overwritten.

    `_attempt_close_out` also runs `S.save` — `state.budget`,
    and `state.last_verdict` still need to land.

    This is the LAST chance, so a critic rejection here is terminal, not
    "back to phase 1": there are no rounds left to reopen gaps into. It used to
    return `reply: None`, which either concluded the turn silently or — when
    anything threw on the way back up — left it pending, so the next trigger
    found an exhausted thread, skipped the loop, and re-ran this same close-out
    forever. It now emits a plain failure reply and concludes the turn
    `failed`."""
    # The main loop keeps this in step itself; this tail is reached with zero
    # loop iterations on a resumed, already-exhausted thread, where it would
    # otherwise carry whatever the last saved snapshot said.
    state.budget["rounds_used"] = rounds
    state._stalled = True
    computed = gate(state, defects=_defects(store, state),
                    notes=_run_notes(store, state), resolver=_resolver(store, state))
    from dataclasses import replace
    gate_result = replace(computed, verdict=computed.verdict or fallback_verdict)
    trace.log_event(store, case_id=state.case_id, session=state.session,
                    thread=state.answers_turn, round=rounds, phase="gate",
                    entity="system", event=event,
                    input={"budget": dict(state.budget)},
                    output={"verdict": gate_result.verdict,
                           "manifest": gate_result.manifest.as_dict(),
                           "reasons": gate_result.reasons})
    reply_id = _attempt_close_out(store, state, gate_result, turn_id=turn_id,
                                  user_query=user_query, reads=reads,
                                  actions=actions, messages=messages)
    if reply_id is None:
        # FAILURE — terminal. See the docstring. Checked first like any other
        # user-visible write: a turn stopped meanwhile gets nothing more.
        llm_client.check_stop()
        reply_id = _emit_bare_reply(store, state.case_id, state.answers_turn,
                                    _failure_reply_text(state),
                                    session=state.session)
        _conclude_turn(store, state.case_id, turn_id, thread=state.answers_turn,
                       outcome="failed", session=state.session, reply_id=reply_id,
                       round=rounds)
    return {"rounds": rounds, "verdict": gate_result.verdict, "reply": reply_id,
            "manifest": gate_result.manifest.as_dict()}


def _failure_reply_text(state) -> str:
    """What the user reads when no draft passed the critic. Plain and specific:
    why it stopped, and which gaps were still open — never a guess at the
    answer, because every guess was exactly what the critic just refused."""
    lines = ["I couldn't reach an answer I could verify before I ran out of rounds "
             "for this question."]
    still_open = [g for g in state.orch_plan if g.status not in ("resolved", "abandoned")]
    if still_open:
        lines.append("Still open:")
        lines += [f"- {g.id}: {g.description or '(no description)'}" for g in still_open]
    lines.append("Send another message to pick this back up.")
    return "\n".join(lines)


def _attempt_close_out(store, state, gate_result, *, turn_id, user_query, reads,
                       actions, messages):
    """One draft → critic → emit attempt. Returns the reply_id, or None if the
    critic rejected (gaps reopened; the caller decides whether that is "another
    round" or terminal).

    On a reply, the turn is concluded IMMEDIATELY — before `S.save` or anything
    else — because the reply is what the user sees, and a turn the user has
    already been answered on must never be re-run. Post-reply bookkeeping that
    fails is logged and does not propagate: raising it would only report a
    finished turn as crashed.
    """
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
    if reply_id is None:
        # Rejected: the reopened gaps must be durable before the next round, and
        # a failure here is a genuine crash — nothing was sent, so the turn stays
        # pending and the next trigger resumes it.
        S.save(store, state)
        return None

    _conclude_turn(store, state.case_id, turn_id, thread=state.answers_turn,
                   outcome="replied", session=state.session, reply_id=reply_id,
                   round=state.budget.get("rounds_used"))
    try:
        S.save(store, state)
    except Exception as e:  # noqa: BLE001
        print(f"[run] {state.case_id}/{state.session} {state.answers_turn} — state save "
              f"failed AFTER {reply_id} was sent (turn already concluded): "
              f"{type(e).__name__}: {e}", flush=True)
        trace.log_event(store, case_id=state.case_id, session=state.session,
                        thread=state.answers_turn, round=state.budget.get("rounds_used"),
                        phase="emit", entity="system", event="state.save_failed_after_reply",
                        output={"reply_id": reply_id, "error": f"{type(e).__name__}: {e}"})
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
    # The worker only handles the plan-only gate here. The reconciliation agent
    # reads and writes matches through `recon_repo`.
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
    """Return correction notes as data-quality flags.

    A defect does not block reconciliation, but the result must report it.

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
    """Persist a user turn, trigger its workflow, and print the result."""
    store = open_store(args)
    # DATABASE FIRST: write, then trigger with the id — never the text.
    turn_id = write_turn(store, args.case, text=args.text)
    out = trigger(store, args.case, turn_id, worker=_worker(store, args),
                  debug_dir=args.debug_dir)
    print(json.dumps(out, indent=2, default=str))
    return 0


def cmd_answer(args) -> int:
    """Persist an answer to one open question and trigger its workflow."""
    store = open_store(args)
    turn_id = write_turn(store, args.case, text=args.text)
    out = trigger(store, args.case, turn_id, explicit_question_id=args.question_id,
                  worker=_worker(store, args), debug_dir=args.debug_dir)
    print(json.dumps(out, indent=2, default=str))
    return 0


def cmd_show(args) -> int:
    """Print one thread's plan, gate, and latest user-facing reply."""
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
    """Reset case-derived state to an explicit level while preserving raw sources."""
    store = open_store(args)
    store.reset(case_id=args.case, level=args.level)
    # The debug directory is not the store's, so the store does not clear it.
    if getattr(args, "debug_dir", None):
        shutil.rmtree(args.debug_dir, ignore_errors=True)
    print(f"reset {args.case} to level {args.level}: "
          f"cleared buckets {sorted(buckets_for_level(args.level))}")
    return 0


def _worker(store, args):
    """Return whether this case has a source available for reconciliation work.

    Both historical workbooks and imported PDFs count as source material. A
    source-free case still runs plan-only so the assistant can discuss the case.
    """
    if getattr(args, "no_recon", False):
        return None
    from pipeline.db_runner import list_workbooks  # noqa: PLC0415
    if list_workbooks(store, case_id=args.case):
        return True
    return True if store.list_ids("case_documents", case_id=args.case) else None


def main(argv=None) -> int:
    """Parse the orchestration CLI and dispatch one selected command."""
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

    au = sub.add_parser("audit", help="print the bounded orchestration trace")
    au.add_argument("--session", required=True)
    au.add_argument("--thread", default=None,
                    help="one turn (e.g. turn-003); omit to print the whole session, every thread")
    au.add_argument("--full", action="store_true", help="do not truncate input/output JSON")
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
