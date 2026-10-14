"""Code-owned sign-off and export projections."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

from ..deps import ActorDep, Tenant, TenantDep, require_case

router = APIRouter(tags=["signoff"])


@router.post("/cases/{case_id}/signoff")
def create_signoff(case_id: str, t: Tenant = TenantDep):
    """Build or return the idempotent code-owned sign-off report for a case."""
    require_case(t, case_id)
    from signoff.report import build_signoff_report  # noqa: PLC0415
    from orch.jobs import claim_job, ensure_job, fail_job, succeed_job  # noqa: PLC0415

    job = ensure_job(
        t.store, case_id=case_id, kind="export", phase="queued",
        idempotency_key=f"signoff:{case_id}:current",
        parameters={"report_id": "signoff-current"},
    )
    owner = f"signoff:{case_id}"
    if not claim_job(t.store, case_id=case_id, job_id=job["job_id"], owner=owner):
        from store.port import NotFound
        try:
            return t.store.read("signoff_reports", case_id=case_id,
                                id="signoff-current")["payload"]
        except NotFound:
            return JSONResponse(status_code=202, content={
                "status": "processing",
                "job_id": job["job_id"],
                "report_id": "signoff-current",
            })
    try:
        payload = build_signoff_report(t.store, t.read, case_id=case_id)
        succeed_job(
            t.store, case_id=case_id, job_id=job["job_id"], owner=owner,
            phase="signoff_ready", result_reference="signoff:signoff-current",
        )
        return payload
    except Exception as exc:  # noqa: BLE001
        fail_job(t.store, case_id=case_id, job_id=job["job_id"], owner=owner,
                 phase="signoff", error_code=type(exc).__name__)
        raise


@router.get("/cases/{case_id}/signoff/{report_id}")
def get_signoff(case_id: str, report_id: str, t: Tenant = TenantDep):
    """Return a stored report or 404 when the report does not exist."""
    require_case(t, case_id)
    try:
        return t.store.read("signoff_reports", case_id=case_id, id=report_id)["payload"]
    except Exception as exc:  # translate store absence without leaking internals
        from store.port import NotFound  # noqa: PLC0415
        if isinstance(exc, NotFound):
            raise HTTPException(status_code=404, detail="sign-off report not found") from exc
        raise


@router.post("/cases/{case_id}/signoff/{report_id}/sign")
def sign_report(case_id: str, report_id: str, t: Tenant = TenantDep,
                reviewer_id: str = ActorDep):
    """Record the current member's signature after every report gate passes."""
    require_case(t, case_id)
    try:
        record = t.store.read("signoff_reports", case_id=case_id, id=report_id)
    except Exception as exc:
        from store.port import NotFound  # noqa: PLC0415
        if isinstance(exc, NotFound):
            raise HTTPException(status_code=404, detail="sign-off report not found") from exc
        raise
    payload = dict(record["payload"])
    if payload.get("status") == "signed":
        return payload
    if payload.get("status") != "ready":
        raise HTTPException(status_code=409, detail="sign-off is not ready; resolve its gates first")
    payload["status"] = "signed"
    payload["reviewer_id"] = reviewer_id
    payload["signed_at"] = datetime.now(timezone.utc).isoformat()
    t.store.write(
        "signoff_reports", {"report_id": report_id, "status": "signed", "payload": payload},
        case_id=case_id, id=report_id, by_entity="human",
    )
    return payload
