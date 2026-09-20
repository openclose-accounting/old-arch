"""Deterministic, read-only case status for simple chat questions.

Status is a product read, not reconciliation work. Keeping it out of the agent
loop prevents a question such as "what is done?" from spending model rounds or
asking the critic to validate a code-owned summary.
"""

from __future__ import annotations

from typing import Any

from store.port import NotFound, UnknownArtifact


_ACTIVE_JOB_STATES = frozenset({"queued", "claimed", "running", "retryable_failure"})


def _records(store, artifact: str, case_id: str) -> list[dict[str, Any]]:
    try:
        ids = store.list_ids(artifact, case_id=case_id)
    except (NotFound, UnknownArtifact):
        return []
    records: list[dict[str, Any]] = []
    for record_id in ids:
        try:
            value = store.read(artifact, case_id=case_id, id=record_id)
        except NotFound:
            continue
        if isinstance(value, dict):
            records.append(value)
    return records


def _status_line(label: str, state: str, detail: str,
                 references: list[dict[str, str]] | None = None) -> dict[str, Any]:
    return {
        "label": label,
        "state": state,
        "detail": detail,
        "references": references or [],
    }


def build_case_status(store, case_id: str) -> dict[str, Any]:
    """Build a safe status snapshot from persisted, non-model state only."""
    files = _records(store, "file_profiles", case_id)
    file_refs = [{"ref_type": "file", "ref_id": str(item["file_id"])}
                 for item in files if item.get("file_id")]
    imported = [item for item in files if item.get("prepped") or
                item.get("processing_status") == "imported" or
                item.get("p1_3_result_id")]
    failed_files = [item for item in files if item.get("processing_status") == "failed"]
    if not files:
        file_state, file_detail = "not_started", "no files have been imported"
    elif failed_files:
        file_state = "needs_attention"
        file_detail = f"{len(failed_files)} file(s) failed; {len(imported)} of {len(files)} imported"
    elif len(imported) == len(files):
        file_state, file_detail = "done", f"{len(files)} file(s) imported"
    else:
        file_state, file_detail = "in_progress", f"{len(imported)} of {len(files)} file(s) imported"

    documents = _records(store, "evidence_documents", case_id)
    rows = _records(store, "canonical_rows", case_id)
    evidence_state = "done" if documents and file_state == "done" else (
        "in_progress" if documents or files else "not_started")
    evidence_detail = f"{len(documents)} evidence document(s), {len(rows)} canonical row(s)"

    plans = _records(store, "recon_plan", case_id)
    relationships = _records(store, "file_relationship", case_id)
    if not relationships:
        if plans:
            recon_state = "waiting_for_user"
            recon_detail = "a reconciliation proposal is waiting for approval"
        else:
            recon_state, recon_detail = "not_started", "no approved reconciliation relationship"
    else:
        recon_state, recon_detail = "done", f"{len(relationships)} approved relationship(s)"

    questions = [item for item in _records(store, "questions", case_id)
                 if item.get("status") == "open"]
    question_refs = [{"ref_type": "question", "ref_id": str(item["id"])}
                     for item in questions if item.get("id")]
    review_state = "waiting_for_user" if questions else ("done" if relationships else "not_started")
    review_detail = (f"{len(questions)} question(s) need your input" if questions
                     else "no open questions")

    jobs = _records(store, "workflow_jobs", case_id)
    active_jobs = [job for job in jobs if job.get("status") in _ACTIVE_JOB_STATES]
    job_state = "in_progress" if active_jobs else "done"
    job_detail = (f"{len(active_jobs)} job(s) still running or retryable"
                  if active_jobs else "no active workflow jobs")

    signoff = None
    try:
        signoff = store.read("signoff_reports", case_id=case_id, id="signoff-current")
    except NotFound:
        pass
    signoff_payload = (signoff or {}).get("payload") or {}
    signoff_status = signoff_payload.get("status") or (signoff or {}).get("status")
    if signoff_status in {"ready", "signed"}:
        signoff_state, signoff_detail = "done", f"sign-off is {signoff_status}"
    elif signoff_status:
        signoff_state, signoff_detail = "needs_attention", f"sign-off is {signoff_status}"
    else:
        signoff_state, signoff_detail = "not_started", "no sign-off report has been generated"

    stages = [
        _status_line("Files", file_state, file_detail, file_refs),
        _status_line("Evidence", evidence_state, evidence_detail, file_refs),
        _status_line("Reconciliation", recon_state, recon_detail,
                     [{"ref_type": "file-relationship", "ref_id": str(item["id"])}
                      for item in relationships if item.get("id")]),
        _status_line("Human review", review_state, review_detail, question_refs),
        _status_line("Workflow jobs", job_state, job_detail),
        _status_line("Sign-off", signoff_state, signoff_detail),
    ]
    blocking = [item for item in stages
                if item["state"] in {"not_started", "in_progress", "waiting_for_user", "needs_attention"}]
    overall = "ready" if not blocking else "not_ready"
    if not files:
        next_step = "Upload the source files to begin."
    elif file_state != "done":
        next_step = "Finish or retry the file import(s)."
    elif questions:
        next_step = "Answer the open review question(s)."
    elif active_jobs:
        next_step = "Wait for the active import or workflow job(s) to finish."
    elif not relationships:
        next_step = "Approve or create a reconciliation relationship."
    elif signoff_state != "done":
        next_step = "Review the reconciliation and generate sign-off."
    else:
        next_step = "No further action is currently required."
    return {"case_id": case_id, "overall": overall, "stages": stages,
            "next_step": next_step}


def render_case_status(snapshot: dict[str, Any]) -> tuple[str, list[dict[str, str]]]:
    """Render the snapshot for chat without exposing internal IDs in prose."""
    lines = [f"Case status: {'ready' if snapshot['overall'] == 'ready' else 'not ready'}." ]
    references: list[dict[str, str]] = []
    for stage in snapshot["stages"]:
        prefix = {
            "done": "Done",
            "in_progress": "In progress",
            "waiting_for_user": "Waiting for you",
            "needs_attention": "Needs attention",
            "not_started": "Not started",
        }.get(stage["state"], "Not verified")
        lines.append(f"{prefix} — {stage['label']}: {stage['detail']}.")
        references.extend(stage.get("references") or [])
    lines.append(f"Next step: {snapshot['next_step']}")
    unique = {(item["ref_type"], item["ref_id"]): item for item in references}
    return "\n".join(lines), list(unique.values())
