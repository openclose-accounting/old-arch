"""run.py — the CLI entry point, turn routing, and the five-phase driver.

There is no user and no UI, so turns are injected here — but **everything
downstream of the write is the real harness**, including the router above the
orch. The CLI is an input device, not a simulation: it writes a record and
triggers on an id, exactly as a frontend would.

    run.py turn   --root sandbox --case <id> "<text>"
    run.py answer --root sandbox --case <id> <q-id> "<text>"
    run.py show   --root sandbox --case <id> [--thread <turn-id>]
    run.py reset  --root sandbox --case <id> --level <session|state|derived>
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import shutil
import sys
from pathlib import Path

_HERE = Path(__file__).resolve()
REPO = _HERE.parents[3]
sys.path.insert(0, str(REPO / "backend"))
sys.path.insert(0, str(REPO / "backend" / "harness"))
sys.path.insert(0, str(REPO / "backend" / "harness" / "agents"))

import llm_client  # noqa: E402

from orch import closeout, intent, loop as L, observe as observe_mod, state as S  # noqa: E402
from orch.gate import gate  # noqa: E402
from orch.tools_action import ActionTools  # noqa: E402
from orch.tools_read import ReadTools  # noqa: E402
from store.json_store import JsonStore  # noqa: E402
from store.refs import Reference, UnresolvableReference, resolve  # noqa: E402

SESSION = "session-1"


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="milliseconds")


# ------------------------------------------------------------------- audit --

def _wire_audit_sink(store, case_id: str) -> None:
    """Every LLM call also lands in Bucket 5 under the sandbox root. Uses the
    one wrapper's sink hook — not a second client."""
    def sink(row):
        store.append("llm_calls", row, case_id=case_id, by_entity="system",
                     session=SESSION)
    llm_client.set_audit_sink(sink)


# -------------------------------------------------------------------- turns --

def write_turn(store, case_id: str, *, text: str, type_: str = "user",
               by_entity: str = "human", extra: dict | None = None) -> str:
    turns = store.read("turns", case_id=case_id, session=SESSION)
    turn_id = f"turn-{len(turns) + 1:03d}"
    store.append("turns", {"turn_id": turn_id, "type": type_, "text": text,
                           "handled": False, **(extra or {})},
                 case_id=case_id, by_entity=by_entity, session=SESSION)
    return turn_id


def _mark_handled(store, case_id: str, turn_id: str) -> None:
    """Set AFTER the round completes, not before it starts — that is what makes
    a re-trigger a resume rather than a no-op over unfinished work (R-37)."""
    path = (store.root / "cases" / case_id / "b4-session" / SESSION / "turns.jsonl")
    rows = [json.loads(l) for l in path.read_text().splitlines() if l.strip()]
    for r in rows:
        if r.get("turn_id") == turn_id:
            r["handled"] = True
    path.write_text("\n".join(json.dumps(r, default=str) for r in rows) + "\n")


def _is_handled(store, case_id: str, turn_id: str) -> bool:
    for t in store.read("turns", case_id=case_id, session=SESSION):
        if t.get("turn_id") == turn_id:
            return bool(t.get("handled"))
    return False


# ------------------------------------------------------------------ driver --

def trigger(store, case_id: str, turn_id: str, *, explicit_question_id: str | None = None,
            worker=None, max_rounds: int = S.MAX_ROUNDS) -> dict:
    """The whole database-first rule: triggered with an ID, never with text."""
    _wire_audit_sink(store, case_id)

    turn = next(t for t in store.read("turns", case_id=case_id, session=SESSION)
                if t["turn_id"] == turn_id)
    text = turn.get("text", "")

    routing = intent.classify(store, case_id, text=text,
                              explicit_question_id=explicit_question_id, session=SESSION)

    if routing.intent == "ambiguous":
        # Ask which, rather than guessing. A misrouted answer corrupts a
        # thread's evidence and is invisible afterwards.
        qid = f"q-{len(store.list_ids('questions', case_id=case_id)) + 1:02d}"
        store.write("questions", {
            "id": qid, "text": f"Which question does this answer? — {text!r}",
            "status": "open", "kind": "decision", "session_id": SESSION,
            "asked_at": _now(), "answer": {}, "blocks": [],
        }, case_id=case_id, by_entity="intent-classifier", id=qid)
        _mark_handled(store, case_id, turn_id)
        return {"routing": routing.intent, "asked": qid}

    if routing.intent == "answer" and routing.question_id:
        q = store.read("questions", case_id=case_id, id=routing.question_id)
        store.write("questions", {**q, "status": "answered",
                                  "answer": {"text": text, "turn_id": turn_id}},
                    case_id=case_id, by_entity="human", id=routing.question_id)

    thread = intent.thread_for(store, case_id, routing, turn_id, session=SESSION)
    state = _load_or_create(store, case_id, thread, text, turn_id)

    result = drive(store, state, user_query=_thread_query(store, case_id, state, text),
                   worker=worker, max_rounds=max_rounds)
    _mark_handled(store, case_id, turn_id)
    return {"routing": routing.intent, "thread": thread, **result}


def _thread_query(store, case_id: str, state, text: str) -> str:
    """A resumed thread keeps answering its ORIGINAL question; the new turn is
    an answer that unblocks it, not a new ask."""
    return state.user_intent or text


def _load_or_create(store, case_id: str, thread: str, text: str, turn_id: str):
    if S.exists(store, case_id, SESSION, thread):
        state = S.load(store, case_id, SESSION, thread)
        state.resumed_by.append({"ref_type": "turn", "ref_id": turn_id})
        # An answer unblocks whatever was waiting on it.
        for g in state.orch_plan:
            if g.status == "blocked_on_user" and g.blocked_on:
                q = store.read("questions", case_id=case_id, id=g.blocked_on["ref_id"])
                if q.get("status") == "answered":
                    g.status = "queued"
        return state
    return S.OrchState(case_id=case_id, session=SESSION, answers_turn=thread,
                       user_intent=text)


def drive(store, state, *, user_query: str, worker=None,
          max_rounds: int = S.MAX_ROUNDS) -> dict:
    """The five-phase driver. Rounds until the gate routes to close-out."""
    rundir = L.RunDir(store.root, f"{state.answers_turn}-{state.session}")
    reads = ReadTools(store, state.case_id, session=state.session,
                      thread=state.answers_turn, state=state)
    actions = ActionTools(store, state, session=state.session)
    messages: list[dict] = []
    gate_result = None
    rounds = 0

    while rounds < max_rounds:
        rounds += 1
        state.budget["rounds_used"] = rounds

        L.run_round(store, state, round_no=rounds, user_query=user_query,
                    messages=messages, reads_tools=reads, action_tools=actions,
                    gate_result=gate_result, rundir=rundir)

        _run_dispatched_tasks(store, state, actions, worker=worker)
        observe_mod.advance_cursor(store, state)

        state._stalled = S.is_stalled(store, state)
        gate_result = gate(state, defects=_defects(store, state),
                           notes=_run_notes(store, state),
                           resolver=_resolver(store, state))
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
    reply_id = _attempt_close_out(store, state, gate_result, user_query=user_query,
                                  reads=reads, actions=actions, messages=messages)
    return {"rounds": rounds, "verdict": gate_result.verdict, "reply": reply_id,
            "manifest": gate_result.manifest.as_dict()}


def _attempt_close_out(store, state, gate_result, *, user_query, reads, actions, messages):
    actions.gate_fired = True
    reply_id = closeout.close_out(store, state, manifest=gate_result.manifest,
                                  user_query=user_query, reads_tools=reads,
                                  action_tools=actions, messages=messages)
    S.save(store, state)
    return reply_id


def _run_dispatched_tasks(store, state, actions, *, worker) -> None:
    """Queued tasks are executed through the adapter, and the SUBMISSION WRITE
    is what marks them returned — the write is the trigger."""
    if worker is None:
        return
    import recon_adapter

    for task in state.tasks:
        if task.status != "queued":
            continue
        task.status = "dispatched"
        sub = recon_adapter.run_task(store, state.case_id, task,
                                     session=state.session, worker=worker)
        task.status = "returned" if sub.verdict == "returned" else "failed"
        task.gate_errors.extend(sub.gate_errors)


def _defects(store, state) -> list[dict]:
    return [store.read("defects", case_id=state.case_id, id=d)
            for d in store.list_ids("defects", case_id=state.case_id)]


def _run_notes(store, state) -> list[dict]:
    """Flags come from append-notes of type `correction` — a data-quality
    defect blocks nothing but must be reported (R-15)."""
    return [n for n in store.read("append_note_accrued", case_id=state.case_id)
            if n.get("note_type") == "correction"]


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
    store = JsonStore(args.root)
    # DATABASE FIRST: write, then trigger with the id — never the text.
    turn_id = write_turn(store, args.case, text=args.text)
    out = trigger(store, args.case, turn_id, worker=_worker(args))
    print(json.dumps(out, indent=2, default=str))
    return 0


def cmd_answer(args) -> int:
    store = JsonStore(args.root)
    turn_id = write_turn(store, args.case, text=args.text)
    out = trigger(store, args.case, turn_id, explicit_question_id=args.question_id,
                  worker=_worker(args))
    print(json.dumps(out, indent=2, default=str))
    return 0


def cmd_show(args) -> int:
    store = JsonStore(args.root)
    threads = intent._threads(store, args.case, SESSION)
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


_LEVELS = {
    "session": ["b4-session", "b5-audit"],
    "state": ["b4-session", "b5-audit", "b3-state"],
    "derived": ["b4-session", "b5-audit", "b3-state", "b2-derived"],
}


def cmd_reset(args) -> int:
    """Three levels, each strictly wider than the last, and NONE of them
    touches b1-raw/ or input/."""
    root = Path(args.root)
    case = root / "cases" / args.case
    for name in _LEVELS[args.level]:
        shutil.rmtree(case / name, ignore_errors=True)
    shutil.rmtree(root / "runs", ignore_errors=True)
    assert (case / "b1-raw").exists() or not case.exists(), "reset must never touch b1-raw"
    print(f"reset {args.case} to level {args.level}: removed {_LEVELS[args.level]}")
    return 0


def _worker(args):
    if getattr(args, "no_recon", False):
        return None
    import recon_adapter
    return recon_adapter.live_worker(args.case)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="run.py")
    ap.add_argument("--root", default="sandbox")
    ap.add_argument("--case", default="chua-a-2026-02")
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

    r = sub.add_parser("reset")
    # Refuse to run without an explicit level; a bare reset that guesses is how
    # a case gets wiped.
    r.add_argument("--level", required=True, choices=sorted(_LEVELS))
    r.set_defaults(fn=cmd_reset)

    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
