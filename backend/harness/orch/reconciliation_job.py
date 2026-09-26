"""Durable execution boundary for one reconciliation task.

The orchestrator and the background worker use the same functions.  The job
job record owns claiming and retry policy; `orch_state` owns the task and the
conversation.  Saving the dispatched task before calling the agent makes a
process crash recoverable without inventing a second reconciliation engine.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace

from store.port import NotFound

from . import state as state_module
from .jobs import ensure_job, fail_job, succeed_job, wait_for_user


@dataclass
class ExecutionResult:
    state: object
    task: object
    submission: object | None = None
    gate: dict | None = None
    failed: bool = False


def ensure_reconciliation_job(store, state, task) -> dict:
    """Create or reuse the idempotent job with enough context for recovery."""
    return ensure_job(
        store,
        case_id=state.case_id,
        kind="reconciliation",
        phase="queued",
        idempotency_key=f"reconciliation:{state.session}:{state.answers_turn}:{task.id}",
        parameters={
            "task_id": task.id,
            "gap_id": task.gap_id,
            "relationship_ids": [r["ref_id"] for r in task.relationship_ids],
            "session_id": state.session,
            "thread": state.answers_turn,
            "round": state.budget.get("rounds_used", 0),
            "dispatch": task.dispatch,
            "entity": task.entity,
        },
    )


def _stored_submission(store, *, case_id: str, session: str, task_id: str):
    """Return an earlier agent submission so retries never repeat model work."""
    try:
        row = store.read(
            "recon_agent_submitTo_orch",
            case_id=case_id,
            session=session,
            id=task_id,
        )
    except NotFound:
        return None
    return SimpleNamespace(
        task_id=task_id,
        produced=row.get("produced") or [],
        gate=row.get("gate") or {"passed": False, "checks": []},
    )


def execute_claimed_job(store, job: dict, state, *, owner: str) -> ExecutionResult:
    """Run an already-claimed reconciliation job exactly once when possible.

    The task snapshot is saved before the model/provider call.  If the process
    dies after that point, a replacement worker can load the same state and
    continue from the durable task.  If the agent already wrote its submission,
    the submission is reused instead of calling the model again.
    """
    params = job.get("parameters") or {}
    task_id = str(params["task_id"])
    task = state.task(task_id)
    task.status = "dispatched"
    try:
        state_module.save(store, state)
    except Exception as exc:  # noqa: BLE001
        task.status = "failed"
        task.gate_errors.append(f"reconciliation state persistence failed: {type(exc).__name__}")
        fail_job(
            store, case_id=state.case_id, job_id=job["job_id"], owner=owner,
            phase="reconciliation_state", error_code=type(exc).__name__,
        )
        return ExecutionResult(state=state, task=task, failed=True)

    submission = _stored_submission(
        store, case_id=state.case_id, session=state.session, task_id=task_id,
    )
    if submission is None:
        try:
            import agent_recon
            from store.recon_repo import repo_for

            submission = agent_recon.run_task(
                store,
                repo_for(store),
                state.case_id,
                task_id=task.id,
                gap_id=task.gap_id,
                dispatch=task.dispatch,
                relationship_ids=[r["ref_id"] for r in task.relationship_ids],
                entity=task.entity,
                session=state.session,
            )
        except Exception as exc:  # noqa: BLE001
            task.status = "failed"
            task.gate_errors.append(
                f"reconciliation execution failed: {type(exc).__name__}"
            )
            try:
                state_module.save(store, state)
            finally:
                fail_job(
                    store, case_id=state.case_id, job_id=job["job_id"], owner=owner,
                    phase="reconciliation", error_code=type(exc).__name__,
                )
            return ExecutionResult(state=state, task=task, failed=True)

    gate = submission.gate or {"passed": False, "checks": []}
    task.status = "returned" if gate.get("passed") else "failed"
    for check in gate.get("checks", []):
        task.gate_errors.extend(check.get("errors") or [])
    blocked_on = gate.get("blocked_on")
    if blocked_on:
        task.gate_errors.append(
            f"blocked on {blocked_on['ref_type']} {blocked_on['ref_id']}"
        )
    try:
        state_module.save(store, state)
    except Exception as exc:  # noqa: BLE001
        fail_job(
            store, case_id=state.case_id, job_id=job["job_id"], owner=owner,
            phase="reconciliation_state", error_code=type(exc).__name__,
        )
        return ExecutionResult(
            state=state, task=task, submission=submission, gate=gate, failed=True,
        )
    return ExecutionResult(
        state=state, task=task, submission=submission, gate=gate,
    )


def finish_claimed_job(store, job: dict, result: ExecutionResult, *, owner: str) -> None:
    """Commit the job outcome after the task state has been persisted."""
    if result.failed or result.gate is None:
        return
    gate = result.gate
    blocked_on = gate.get("blocked_on")
    if gate.get("passed") and blocked_on:
        wait_for_user(
            store,
            case_id=result.state.case_id,
            job_id=job["job_id"],
            owner=owner,
            phase="waiting_for_user",
            result_reference=f"{blocked_on['ref_type']}:{blocked_on['ref_id']}",
        )
        return
    succeed_job(
        store,
        case_id=result.state.case_id,
        job_id=job["job_id"],
        owner=owner,
        phase=(
            "reconciliation_complete"
            if gate.get("passed")
            else "reconciliation_gate_failed"
        ),
        result_reference=f"task:{result.task.id}",
    )
