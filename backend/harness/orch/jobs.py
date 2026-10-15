"""Durable workflow-job primitives shared by import and orchestration workers.

This is deliberately small: the Store owns compare-and-set and persistence;
this module owns lifecycle policy, deterministic identity, retry backoff, and
the transitions the harness is allowed to request.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
from typing import Any

from contracts.evidence import WorkflowJob
from store.port import NotFound


MAX_ATTEMPTS = 3
LEASE_SECONDS = 300
RETRY_BASE_SECONDS = 5


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def job_id_for(case_id: str, kind: str, idempotency_key: str) -> str:
    """Return the stable job ID for this case, kind, and idempotency key."""
    digest = hashlib.sha256(f"{case_id}|{kind}|{idempotency_key}".encode()).hexdigest()
    return f"job-{digest[:24]}"


def ensure_job(store, *, case_id: str, kind: str, phase: str,
               idempotency_key: str, parameters: dict[str, Any] | None = None) -> dict:
    """Return the durable job for an idempotent request, creating it once."""
    job_id = job_id_for(case_id, kind, idempotency_key)
    try:
        return store.read("workflow_jobs", case_id=case_id, id=job_id)
    except NotFound:
        pass
    job = WorkflowJob(
        job_id=job_id,
        kind=kind,
        case_id=case_id,
        status="queued",
        phase=phase,
        idempotency_key=idempotency_key,
        parameters=parameters or {},
    ).to_dict()
    store.create_workflow_job(case_id=case_id, record=job, by_entity="system")
    return store.read("workflow_jobs", case_id=case_id, id=job_id)


def claim_job(store, *, case_id: str, job_id: str, owner: str,
              lease_seconds: int = LEASE_SECONDS) -> bool:
    """Claim a queued job and mark it running; false means another worker won."""
    claimed = store.claim_workflow_job(
        case_id=case_id, job_id=job_id, lease_owner=owner, lease_seconds=lease_seconds
    )
    if not claimed:
        return False
    return store.update_workflow_job(
        case_id=case_id, job_id=job_id,
        patch={"status": "running", "phase": "running"}, lease_owner=owner,
    )


def wait_for_user(store, *, case_id: str, job_id: str, owner: str,
                  phase: str, result_reference: str | None = None) -> bool:
    """Release the lease while preserving a job that awaits human input."""
    return store.update_workflow_job(
        case_id=case_id, job_id=job_id,
        patch={"status": "waiting_for_user", "phase": phase,
               "result_reference": result_reference,
               "lease_owner": None, "lease_expires_at": None},
        lease_owner=owner,
    )


def succeed_job(store, *, case_id: str, job_id: str, owner: str,
                phase: str, result_reference: str | None = None) -> bool:
    """Complete the job and clear retry and lease state for its current owner."""
    return store.update_workflow_job(
        case_id=case_id, job_id=job_id,
        patch={"status": "succeeded", "phase": phase,
               "result_reference": result_reference,
               "lease_owner": None, "lease_expires_at": None,
               "next_retry_at": None, "error_code": None},
        lease_owner=owner,
    )


def fail_job(store, *, case_id: str, job_id: str, owner: str,
             phase: str, error_code: str, retryable: bool = True) -> str:
    """Record failure and schedule bounded backoff or terminal failure."""
    job = store.read("workflow_jobs", case_id=case_id, id=job_id)
    attempts = int(job.get("attempt_count") or 0)
    will_retry = retryable and attempts < MAX_ATTEMPTS
    if will_retry:
        delay = RETRY_BASE_SECONDS * (2 ** max(0, attempts - 1))
        next_retry = (datetime.now(timezone.utc) + timedelta(seconds=delay)).isoformat()
        status = "retryable_failure"
    else:
        next_retry = None
        status = "terminal_failure"
    ok = store.update_workflow_job(
        case_id=case_id, job_id=job_id,
        patch={"status": status, "phase": phase, "error_code": error_code,
               "next_retry_at": next_retry,
               "lease_owner": None, "lease_expires_at": None},
        lease_owner=owner,
    )
    if not ok:
        return "lost_lease"
    return status


def cancel_job(store, *, case_id: str, job_id: str, owner: str | None = None) -> bool:
    """Cancel recoverable work; return false when its state cannot be canceled."""
    current = store.read("workflow_jobs", case_id=case_id, id=job_id)
    if current.get("status") not in {"queued", "claimed", "running", "retryable_failure"}:
        return False
    return store.update_workflow_job(
        case_id=case_id, job_id=job_id,
        patch={"status": "canceled", "phase": "canceled",
               "lease_owner": None, "lease_expires_at": None},
        lease_owner=owner,
    )
