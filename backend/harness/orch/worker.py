"""worker.py — drain user turns that `POST /turns` accepted but nothing answered.

`client-api` writes a `turns` row and returns 202: write-then-enqueue
(`routing.md` T-05), so the reply does not exist when the request returns. That
contract has always had a missing half — *something* has to pick the turn up. Until
now the only thing that did was a human typing `run.py turn`, which means the chat
pane accepted messages and silently never answered them.

This is that half: poll each case for `turns` rows with `handled_by is null`, and
hand each one to `loop.trigger` — the same function `cmd_turn` calls, with the same
`store` and the same claim semantics. No new orchestration lives here. This module
finds work; `trigger` does it.

    python3 backend/harness/orch/worker.py --organization organization-demo

REAL LLM SPEND: every turn drained is a full agent round. `--once` drains what is
pending and exits, which is what a test or a careful demo wants; the default loops.

Polling rather than `LISTEN/NOTIFY`: `PgStore._notify` exists, but a poll survives a
dropped connection and a worker started after the turn landed, and at one query per
case per interval the cost is not the thing worth optimising first.
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import traceback
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]

# The same three entries, in the same order, that `run.py` sets up — and imported as
# `orch.run`, NOT `harness.orch.run`. The distinction is load-bearing: `agents/` has a
# module literally named `harness.py` (`BudgetExhausted`, `ParkRequested`), so importing
# anything through the `harness` PACKAGE binds that name to the directory and the
# agents' own `from harness import ...` then resolves to a namespace package with
# nothing in it.
sys.path.insert(0, str(REPO / "backend"))
sys.path.insert(0, str(REPO / "backend" / "harness"))
sys.path.insert(0, str(REPO / "backend" / "harness" / "agents"))

from orch.run import _worker, trigger  # noqa: E402
from store.provision_organization import control_dsn  # noqa: E402
from store.routing import Router  # noqa: E402


def _load_env() -> None:
    """Same stdlib loader the rest of the repo carries — no python-dotenv here."""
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


class _WorkerArgs:
    """The two attributes `run._worker` reads off an argparse namespace."""

    no_recon = False

    def __init__(self, case: str) -> None:
        self.case = case


def pending_turns(store, read, case_id: str, session: str) -> list[str]:
    """Unhandled `user` turns on this case's session, oldest first.

    `handled_by is null` is the queue — the same column `claim_turn` compare-and-sets,
    so a turn cannot be drained twice and a worker that dies mid-round leaves the turn
    claimable rather than lost (`run._conclude_turn` claims the moment a reply or
    question lands — never on pick-up — so only a turn that never answered is re-run).

    Only `type = 'user'`: the agent's own turns are output, and draining one would
    make the loop answer itself.
    """
    rows = store.read("turns", case_id=case_id, session=session)
    return [
        r["turn_id"] for r in rows
        if r.get("type") == "user" and not r.get("handled_by")
    ]


def _build_worker(store, case_id: str, *, no_recon: bool = False):
    """The recon worker for this case, or None to run plan-only.

    `_worker` wants the CLI's namespace — it reads `.case` (the check runs against
    THIS case's workbooks) and `.no_recon`. A shim rather than a refactor: one
    caller shape, and `run.py` is the one that defines it.

    None on a missing workbook set, deliberately — the normal state of a case
    someone just opened and has not finished uploading. Refusing to answer
    "what files are on this case?" because a reconciliation could not be
    prepared is the wrong trade: the loop runs plan-only, and the failure is
    printed rather than hidden. The `try` stays even though `_worker`'s current
    check (`list_workbooks`) does not itself raise `FileNotFoundError` — this
    call site does not own that guarantee, and failing loud here would turn a
    plan-only case into a crashed drain loop.
    """
    if no_recon:
        return None
    try:
        return _worker(store, _WorkerArgs(case_id))
    except FileNotFoundError as exc:
        print(f"[worker] {case_id} — recon unavailable, running plan-only: {exc}",
              flush=True)
        return None


def drain_case(store, read, case_id: str, *, verbose: bool = True,
               no_recon: bool = False) -> int:
    """Run every pending turn on every session of one case. Returns how many
    were handled.

    Every session, not just the case's first: `cases.create_session` mints a
    new `session_id` (`session-2`, `session-3`, ...) each time a user starts a
    fresh conversation on a case, and each is an independent queue of `turns`
    rows — draining only one session would leave every later conversation on
    the case permanently unanswered.
    """
    handled = 0
    for sess in read.list_sessions(case_id):
        session_id = sess["session_id"]
        for turn_id in pending_turns(store, read, case_id, session_id):
            if verbose:
                print(f"[worker] {case_id}/{session_id} {turn_id} — triggering", flush=True)
            try:
                out = trigger(store, case_id, turn_id, session=session_id,
                              worker=_build_worker(store, case_id, no_recon=no_recon))
            except Exception:  # noqa: BLE001
                # One bad turn must not stop the queue, and it must not vanish either.
                # The turn stays unclaimed, so a fixed worker retries it — which is why
                # the traceback goes to the log rather than being swallowed.
                print(f"[worker] {case_id}/{session_id} {turn_id} — FAILED", flush=True)
                traceback.print_exc()
                continue
            handled += 1
            if verbose:
                print(f"[worker] {case_id}/{session_id} {turn_id} — "
                      f"{json.dumps(out, default=str)[:400]}", flush=True)
    return handled


def run_loop(router: Router, *, organizations: list[str] | None, case: str | None,
             interval: float, no_recon: bool, once: bool = False,
             stop_event: threading.Event | None = None, verbose: bool = True) -> None:
    """The poll loop itself, factored out of `main()` so an embedded caller can
    run the IDENTICAL loop in a background thread rather than a separate
    process (`clientapi.api`'s lifespan is that caller — see its module for
    why this needed to stop being CLI-only).

    `organizations=None` means "every active organization, rediscovered each
    pass" (`Router.list_active_organizations`) — the embedded case, where
    nothing hands the loop a tenant the way a request's Clerk header does. An
    explicit list is the CLI's case: one operator-named tenant, so a typo in
    `--organization` cannot silently drain nothing while looking like it
    started fine.

    `stop_event`, when given, is what makes this interruptible: checked
    before each pass and waited on instead of `time.sleep`, so a caller that
    owns a thread (and needs its process to shut down promptly, not after a
    stray `interval` seconds) can ask this to stop rather than killing the
    thread outright.
    """
    stop_event = stop_event or threading.Event()
    while not stop_event.is_set():
        try:
            # Re-listed each pass rather than once at startup: an organization
            # or a case created while this loop is running should be served
            # without a restart — the same reasoning `list_cases()` below
            # already had, now one level up too.
            org_ids = organizations if organizations is not None else router.list_active_organizations()
            for org_id in org_ids:
                store = router.store_for(org_id)
                read = router.read_model_for(org_id)
                cases = [case] if case else [c["case_id"] for c in read.list_cases()]
                for case_id in cases:
                    drain_case(store, read, case_id, verbose=verbose, no_recon=no_recon)
        except Exception:  # noqa: BLE001
            # `drain_case` already isolates one bad TURN so it cannot stop the queue
            # (R-37's own reasoning). This is the same guarantee one level up: a
            # transient DB hiccup here — a Neon idle-connection timeout, a dropped
            # socket on `list_cases()` itself — must not kill the whole polling
            # loop. The alternative is a worker that silently stops draining every
            # case's turns until a human notices it died and restarts it by hand,
            # which is worse than one noisy skipped poll.
            if verbose:
                print("[worker] poll failed, retrying next interval", flush=True)
                traceback.print_exc()
        if once:
            return
        stop_event.wait(interval)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="worker.py",
        description="Drain unanswered chat turns. REAL LLM SPEND per turn.",
    )
    ap.add_argument("--organization", required=True,
                    help="the tenant database to drain (no default: a guess here "
                         "writes agent output into the wrong tenant)")
    ap.add_argument("--case", default=None,
                    help="only this case (default: every case in the organization)")
    ap.add_argument("--once", action="store_true",
                    help="drain what is pending, then exit")
    ap.add_argument("--interval", type=float, default=3.0,
                    help="seconds between polls (default 3)")
    ap.add_argument("--no-recon", action="store_true",
                    help="plan only; never dispatch recon work")
    args = ap.parse_args(argv)

    _load_env()
    router = Router(control_dsn())

    print(f"[worker] draining {args.organization}"
          f"{' case ' + args.case if args.case else ''}"
          f"{' once' if args.once else f' every {args.interval}s'}", flush=True)

    run_loop(router, organizations=[args.organization], case=args.case,
             interval=args.interval, no_recon=args.no_recon, once=args.once)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
