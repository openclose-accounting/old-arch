"""User-facing status projections for durable OpenClose work."""

from __future__ import annotations

from fastapi import APIRouter

from ..deps import Tenant, TenantDep, require_case

router = APIRouter(tags=["workflow"])


@router.get("/cases/{case_id}/workflow-jobs")
def list_workflow_jobs(case_id: str, t: Tenant = TenantDep):
    """List this case's durable jobs in creation order."""
    require_case(t, case_id)
    jobs = [t.store.read("workflow_jobs", case_id=case_id, id=job_id)
            for job_id in t.store.list_ids("workflow_jobs", case_id=case_id)]
    return {"jobs": sorted(jobs, key=lambda item: item.get("created_at") or "")}


@router.get("/cases/{case_id}/documents")
def list_documents(case_id: str, t: Tenant = TenantDep):
    """List stored source documents with their current evidence status."""
    require_case(t, case_id)
    documents = []
    for document_id in t.store.list_ids("case_documents", case_id=case_id):
        source = t.store.read("case_documents", case_id=case_id, id=document_id)
        evidence = None
        try:
            evidence = t.store.read("evidence_documents", case_id=case_id, id=document_id)
        except Exception:
            pass
        documents.append({
            "document_id": document_id,
            "filename": source.get("filename"),
            "source_type": source.get("source_type"),
            "content_hash": source.get("content_hash"),
            "byte_size": source.get("byte_size"),
            "evidence": evidence,
        })
    return {"documents": documents}
