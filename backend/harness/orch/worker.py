"""worker.py — drain user turns that `POST /turns` accepted but nothing answered.

`client-api` writes a `turns` row and returns 202: write-then-enqueue
The request is saved and the worker is queued separately, so the reply does not exist when the request returns. That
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
import datetime as _dt
import json
import os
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
sys.path.insert(0, str(REPO / "backend" / "services" / "client-api"))

from orch.run import _worker, drive, trigger  # noqa: E402
import llm_client  # noqa: E402
from clientapi import deps as client_api_deps  # noqa: E402
from orch.lease import TURN_LEASE_SECONDS, lease_expired  # noqa: E402
from orch.jobs import cancel_job, claim_job, fail_job, succeed_job  # noqa: E402


class _WorkerArgs:
    """The two attributes `run._worker` reads off an argparse namespace."""

    no_recon = False

    def __init__(self, case: str) -> None:
        self.case = case


def pending_turns(store, read, case_id: str, session: str) -> list[str]:
    """Unhandled `user` turns on this case's session, oldest first.

    An unclaimed turn is queued. A stale claim is queued again so a worker
    restart can recover it, unless the previous run is waiting for a human or
    already produced a reply for its orchestration thread. The final
    compare-and-set still happens inside `trigger`, so two workers cannot both
    enter model work.

    Only `type = 'user'`: the agent's own turns are output, and draining one would
    make the loop answer itself.
    """
    rows = store.read("turns", case_id=case_id, session=session)
    open_questions = read.list_questions(case_id, status="open")
    waiting_for_user = any(q.get("session_id") == session for q in open_questions)

    def completed_thread_reply(row: dict) -> bool:
        """Do not replay a resumed turn after its thread already replied.

        Replies point at the original thread turn, not necessarily the later
        user turn that resumed it. Matching only `answers_turn` to the user's turn
        therefore replays valid work after the five-minute turn lease expires.
        """
        thread_id = row.get("handled_by")
        handled_at = row.get("handled_at")
        if not thread_id or not handled_at:
            return False
        try:
            handled_time = _dt.datetime.fromisoformat(
                str(handled_at).replace("Z", "+00:00")
            )
        except (TypeError, ValueError):
            return False
        for candidate in rows:
            if candidate.get("type") != "assistant" or not candidate.get("reply_id"):
                continue
            try:
                reply = store.read(
                    "orch_submitTo_user", case_id=case_id,
                    id=candidate["reply_id"],
                )
            except Exception:  # noqa: BLE001 — a missing reply is not completion
                continue
            if reply.get("answers_turn") != thread_id:
                continue
            try:
                reply_time = _dt.datetime.fromisoformat(
                    str(reply.get("created_at")).replace("Z", "+00:00")
                )
            except (TypeError, ValueError):
                continue
            if reply_time >= handled_time:
                return True
        return False

    out = []
    for row in rows:
        if row.get("type") != "user":
            continue
        if not row.get("handled_by"):
            out.append(row["turn_id"])
            continue
        # A stopped turn can already have a durable reply while its normal
        # lease is still active. Retire the cancellation marker immediately;
        # waiting for lease expiry leaves stale stop state visible to the next
        # request and makes recovery look incomplete.
        completed = completed_thread_reply(row)
        if completed:
            store.clear_stop_request(
                case_id=case_id, session=session, turn_id=row["turn_id"])
            continue
        if lease_expired(row.get("handled_at"), TURN_LEASE_SECONDS):
            if waiting_for_user:
                continue
            out.append(row["turn_id"])
    return out


def pending_workflow_jobs(store, case_id: str) -> list[dict]:
    """Return durable jobs this worker can recover, oldest first."""
    out = []
    for job_id in store.list_ids("workflow_jobs", case_id=case_id):
        job = store.read("workflow_jobs", case_id=case_id, id=job_id)
        status = job.get("status")
        if status in {"queued", "retryable_failure"}:
            retry_at = job.get("next_retry_at")
            if retry_at:
                try:
                    if _dt.datetime.fromisoformat(str(retry_at).replace("Z", "+00:00")) > _dt.datetime.now(_dt.timezone.utc):
                        continue
                except ValueError:
                    pass
            out.append(job)
        elif status in {"claimed", "running"} and lease_expired(job.get("lease_expires_at"), 0):
            out.append(job)
    return sorted(out, key=lambda item: item.get("created_at") or "")


def drain_workflow_jobs(store, read, case_id: str, *, verbose: bool = True) -> int:
    """Run recoverable import jobs through the same durable ledger as HTTP."""
    handled = 0
    for job in pending_workflow_jobs(store, case_id):
        job_id = job["job_id"]
        kind = job.get("kind")
        if kind == "spreadsheet_extraction":
            try:
                from document_import.service import extract_spreadsheet  # noqa: PLC0415

                file_id = (job.get("parameters") or {}).get("file_id")
                if not file_id:
                    raise ValueError("spreadsheet job has no file_id")
                # The import service owns the job claim and spreadsheet/P2A2
                # work. The worker only discovers durable jobs and invokes it.
                extract_spreadsheet(store, read, case_id=case_id, file_id=file_id)
                handled += 1
            except Exception:  # noqa: BLE001
                if verbose:
                    print(f"[worker] {case_id}/{job_id} spreadsheet job failed", flush=True)
                    traceback.print_exc()
            continue
        if kind == "pdf_import":
            owner = f"workflow-worker:{threading.get_ident()}"
            if not claim_job(store, case_id=case_id, job_id=job_id, owner=owner):
                continue
            try:
                from document_import.service import import_pdf  # noqa: PLC0415
                from document_import.stackifier_adapter import PDFImportCancelled  # noqa: PLC0415

                params = job.get("parameters") or {}

                def cancellation_requested() -> bool:
                    current = store.read("workflow_jobs", case_id=case_id, id=job_id)
                    return current.get("status") == "canceled"

                result = import_pdf(
                    store, case_id=case_id,
                    document_id=str(params["document_id"]),
                    file_id=str(params["file_id"]),
                    profile=str(params.get("profile") or "bank_statement"),
                    processing_run_id=job_id,
                    engine=str(params.get("engine") or "deterministic"),
                    cancel_check=cancellation_requested,
                )
                succeed_job(
                    store, case_id=case_id, job_id=job_id, owner=owner,
                    phase="pdf_imported", result_reference=f"document:{params['document_id']}",
                )
                handled += 1
                if verbose:
                    print(f"[worker] {case_id}/{job_id} PDF imported: {json.dumps(result)[:300]}", flush=True)
            except PDFImportCancelled:
                handled += 1
            except Exception as exc:  # noqa: BLE001
                fail_job(
                    store, case_id=case_id, job_id=job_id, owner=owner,
                    phase="pdf_import", error_code=type(exc).__name__,
                )
                if verbose:
                    print(f"[worker] {case_id}/{job_id} PDF job failed", flush=True)
                    traceback.print_exc()
            continue
        if kind == "export":
            owner = f"workflow-worker:{threading.get_ident()}"
            if not claim_job(store, case_id=case_id, job_id=job_id, owner=owner):
                continue
            try:
                from signoff.report import build_signoff_report  # noqa: PLC0415
                payload = build_signoff_report(store, read, case_id=case_id)
                succeed_job(
                    store, case_id=case_id, job_id=job_id, owner=owner,
                    phase="signoff_ready", result_reference="signoff:signoff-current",
                )
                handled += 1
                if verbose:
                    print(f"[worker] {case_id}/{job_id} sign-off rebuilt: {json.dumps(payload)[:300]}", flush=True)
            except Exception as exc:  # noqa: BLE001
                fail_job(
                    store, case_id=case_id, job_id=job_id, owner=owner,
                    phase="export", error_code=type(exc).__name__,
                )
                if verbose:
                    print(f"[worker] {case_id}/{job_id} export job failed", flush=True)
                    traceback.print_exc()
            continue
        if kind == "review":
            owner = f"workflow-worker:{threading.get_ident()}"
            if not claim_job(store, case_id=case_id, job_id=job_id, owner=owner):
                continue
            try:
                from orch.run import write_turn  # noqa: PLC0415
                params = job.get("parameters") or {}
                session_id = str(params["session_id"])
                match_id = str(params["match_id"])
                action = str(params["action"])
                event = "recon_accept" if action == "accept" else "recon_reject"
                turns = store.read("turns", case_id=case_id, session=session_id)
                existing = next(
                    (turn for turn in turns
                     if turn.get("type") == "event"
                     and turn.get("event") == event
                     and (turn.get("payload") or {}).get("match_id") == match_id),
                    None,
                )
                if existing is None:
                    turn_id = write_turn(
                        store, case_id, session=session_id, type_="event",
                        by_entity="human", by_user_id=params.get("actor"),
                        extra={"event": event, "payload": {"match_id": match_id}},
                    )
                else:
                    turn_id = existing["turn_id"]
                if not existing or not existing.get("handled_by"):
                    trigger(store, case_id, turn_id, session=session_id)
                succeed_job(
                    store, case_id=case_id, job_id=job_id, owner=owner,
                    phase="review_applied", result_reference=f"turn:{turn_id}",
                )
                handled += 1
            except Exception as exc:  # noqa: BLE001
                fail_job(
                    store, case_id=case_id, job_id=job_id, owner=owner,
                    phase="review", error_code=type(exc).__name__,
                )
                if verbose:
                    print(f"[worker] {case_id}/{job_id} review job failed", flush=True)
                    traceback.print_exc()
            continue
        if kind == "reconciliation":
            owner = f"workflow-worker:{threading.get_ident()}:{job_id}"
            if not claim_job(store, case_id=case_id, job_id=job_id, owner=owner):
                continue
            token = None
            try:
                from orch import state as state_module
                from orch.reconciliation_job import (
                    execute_claimed_job,
                    finish_claimed_job,
                )

                params = job.get("parameters") or {}
                session_id = params.get("session_id") or params.get("session")
                thread_id = params.get("thread") or params.get("answers_turn")
                # Jobs created before the recovery context was added still have
                # the deterministic identity in their idempotency key. Recover
                # those records too; new jobs always persist the explicit fields.
                if not session_id or not thread_id:
                    parts = str(job.get("idempotency_key") or "").split(":")
                    if len(parts) == 4 and parts[0] == "reconciliation":
                        session_id, thread_id = parts[1], parts[2]
                session_id = str(session_id or "")
                thread_id = str(thread_id or "")
                if session_id in {"None", ""} or thread_id in {"None", ""}:
                    raise ValueError("reconciliation job has no session/thread context")
                state = state_module.load(
                    store, case_id, session_id, thread_id,
                )
                turn_id = params.get("turn_id") or thread_id
                token = llm_client.bind_turn(store, case_id=case_id, session=session_id, turn_id=turn_id)
                llm_client.check_stop()
                result = execute_claimed_job(store, job, state, owner=owner)
                llm_client.check_stop()
                if not result.failed:
                    # The original process may have died between task execution
                    # and the normal drive gate. The accrued round is still the
                    # next unfinished round, so drive resumes it without replaying
                    # the persisted returned task.
                    drive(
                        store,
                        result.state,
                        user_query=result.state.user_intent,
                        worker=_build_worker(store, case_id),
                    )
                finish_claimed_job(store, job, result, owner=owner)
                handled += 1
                if verbose:
                    print(f"[worker] {case_id}/{job_id} reconciliation recovered", flush=True)
            except llm_client.StopRequested:
                cancel_job(store, case_id=case_id, job_id=job_id, owner=owner)
                handled += 1
            except Exception as exc:  # noqa: BLE001
                fail_job(
                    store, case_id=case_id, job_id=job_id, owner=owner,
                    phase="reconciliation", error_code=type(exc).__name__,
                )
                if verbose:
                    print(f"[worker] {case_id}/{job_id} reconciliation job failed", flush=True)
                    traceback.print_exc()
            finally:
                if token is not None:
                    try:
                        store.clear_stop_request(case_id=case_id, session=session_id, turn_id=turn_id)
                    finally:
                        llm_client.unbind_turn(token)
            continue
    return handled


def _build_worker(store, case_id: str, *, no_recon: bool = False):
    """The recon worker for this case, or None to run plan-only.

    `_worker` wants the CLI's namespace — it reads `.case` (the check runs against
    THIS case's workbooks) and `.no_recon`. A shim rather than a refactor: one
    caller shape, and `run.py` is the one that defines it.

    None on a missing source set, deliberately — the normal state of a case
    someone just opened and has not finished uploading. Refusing to answer
    "what files are on this case?" because a reconciliation could not be
    prepared is the wrong trade: the loop runs plan-only, and the failure is
    printed rather than hidden. The source set includes both historical
    workbooks and imported PDF documents. The `try` stays even though the
    current checks do not normally raise `FileNotFoundError` — this call site
    does not own that guarantee, and failing loud here would turn a plan-only
    case into a crashed drain loop.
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
    handled = drain_workflow_jobs(store, read, case_id, verbose=verbose)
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


def run_loop(router, *, organizations: list[str] | None, case: str | None,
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
    """Drain recoverable workflow jobs and turns for the selected case scope."""
    ap = argparse.ArgumentParser(
        prog="worker.py",
        description="Drain unanswered chat turns. REAL LLM SPEND per turn.",
    )
    ap.add_argument("--organization", default=None,
                    help="tenant to drain; optional in explicit local single-database mode")
    ap.add_argument("--case", default=None,
                    help="only this case (default: every case in the organization)")
    ap.add_argument("--once", action="store_true",
                    help="drain what is pending, then exit")
    ap.add_argument("--interval", type=float, default=3.0,
                    help="seconds between polls (default 3)")
    ap.add_argument("--no-recon", action="store_true",
                    help="plan only; never dispatch recon work")
    args = ap.parse_args(argv)

    router = client_api_deps.router()
    if args.organization:
        organizations = [args.organization]
    elif os.environ.get("OPEN_CLOSE_SINGLE_DATABASE") == "1":
        organizations = [
            os.environ.get("OPEN_CLOSE_DEV_ORGANIZATION_ID", "organization-dev")
        ]
    else:
        ap.error("--organization is required outside local single-database mode")

    print(f"[worker] draining {organizations[0]}"
          f"{' case ' + args.case if args.case else ''}"
          f"{' once' if args.once else f' every {args.interval}s'}", flush=True)

    run_loop(router, organizations=organizations, case=args.case,
             interval=args.interval, no_recon=args.no_recon, once=args.once)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
