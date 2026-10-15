from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "harness"))

from orch.jobs import cancel_job, claim_job, ensure_job, fail_job, succeed_job  # noqa: E402
from orch import state as state_module  # noqa: E402
from orch.reconciliation_job import (  # noqa: E402
    ensure_reconciliation_job,
    execute_claimed_job,
    finish_claimed_job,
)
from store.json_store import JsonStore


def test_jobs_are_idempotent_and_restart_safe(tmp_path):
    store = JsonStore(tmp_path)
    first = ensure_job(
        store, case_id="case-1", kind="spreadsheet_extraction", phase="queued",
        idempotency_key="file:file-1:v1", parameters={"file_id": "file-1"},
    )
    second = ensure_job(
        store, case_id="case-1", kind="spreadsheet_extraction", phase="queued",
        idempotency_key="file:file-1:v1", parameters={"file_id": "file-1"},
    )
    assert first["job_id"] == second["job_id"]
    assert first["status"] == "queued"

    assert claim_job(store, case_id="case-1", job_id=first["job_id"], owner="worker-a")
    assert not claim_job(store, case_id="case-1", job_id=first["job_id"], owner="worker-b")

    # A fresh Store instance represents a process restart; the lease remains
    # durable and a later worker can recover it once it expires.
    restarted = JsonStore(tmp_path)
    old = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
    assert restarted.update_workflow_job(
        case_id="case-1", job_id=first["job_id"],
        patch={"lease_expires_at": old}, lease_owner="worker-a",
    )
    assert claim_job(restarted, case_id="case-1", job_id=first["job_id"], owner="worker-b")


def test_retries_are_bounded_and_success_clears_lease(tmp_path):
    store = JsonStore(tmp_path)
    job = ensure_job(
        store, case_id="case-1", kind="pdf_import", phase="queued",
        idempotency_key="doc:doc-1:v1", parameters={"document_id": "doc-1"},
    )
    assert claim_job(store, case_id="case-1", job_id=job["job_id"], owner="worker")
    assert fail_job(
        store, case_id="case-1", job_id=job["job_id"], owner="worker",
        phase="extract", error_code="provider_timeout",
    ) == "retryable_failure"
    current = store.read("workflow_jobs", case_id="case-1", id=job["job_id"])
    assert current["attempt_count"] == 1
    assert current["next_retry_at"]

    # Force the retry window open and exhaust the bounded policy.
    store.update_workflow_job(
        case_id="case-1", job_id=job["job_id"],
        patch={"next_retry_at": None},
    )
    assert claim_job(store, case_id="case-1", job_id=job["job_id"], owner="worker")
    assert succeed_job(
        store, case_id="case-1", job_id=job["job_id"], owner="worker",
        phase="complete", result_reference="evidence:doc-1",
    )
    done = store.read("workflow_jobs", case_id="case-1", id=job["job_id"])
    assert done["status"] == "succeeded"
    assert done["lease_owner"] is None


def test_job_recovery_crosses_a_real_process_boundary(tmp_path):
    """A second interpreter can recover a lease left by a dead worker."""
    backend = str(ROOT / "backend")
    harness = str(ROOT / "backend" / "harness")
    first = r'''
import sys
sys.path[:0] = [sys.argv[2], sys.argv[3]]
from orch.jobs import claim_job, ensure_job
from store.json_store import JsonStore
store = JsonStore(sys.argv[1])
job = ensure_job(store, case_id="case-process", kind="pdf_import", phase="queued",
                 idempotency_key="doc:restart", parameters={"document_id": "doc-1"})
assert claim_job(store, case_id="case-process", job_id=job["job_id"],
                 owner="dead-worker", lease_seconds=1)
print(job["job_id"])
'''
    created = subprocess.run(
        [sys.executable, "-c", first, str(tmp_path), backend, harness],
        check=True, capture_output=True, text=True,
    )
    job_id = created.stdout.strip()
    time.sleep(1.1)
    second = r'''
import sys
sys.path[:0] = [sys.argv[2], sys.argv[3]]
from orch.jobs import claim_job
from store.json_store import JsonStore
store = JsonStore(sys.argv[1])
assert claim_job(store, case_id="case-process", job_id=sys.argv[4],
                 owner="replacement-worker")
'''
    subprocess.run(
        [sys.executable, "-c", second, str(tmp_path), backend, harness, job_id],
        check=True,
    )


def test_terminal_failure_stops_retrying(tmp_path):
    store = JsonStore(tmp_path)
    job = ensure_job(
        store, case_id="case-1", kind="export", phase="queued",
        idempotency_key="export:terminal", parameters={},
    )
    for attempt in range(3):
        assert claim_job(store, case_id="case-1", job_id=job["job_id"], owner=f"w-{attempt}")
        status = fail_job(
            store, case_id="case-1", job_id=job["job_id"], owner=f"w-{attempt}",
            phase="export", error_code="broken_report",
            retryable=True,
        )
        assert status == ("terminal_failure" if attempt == 2 else "retryable_failure")
        if attempt < 2:
            store.update_workflow_job(
                case_id="case-1", job_id=job["job_id"],
                patch={"next_retry_at": None},
            )
    assert not claim_job(store, case_id="case-1", job_id=job["job_id"], owner="late-worker")


def test_cancel_is_durable_but_cannot_rewrite_a_terminal_job(tmp_path):
    store = JsonStore(tmp_path)
    job = ensure_job(
        store, case_id="case-1", kind="spreadsheet_extraction", phase="queued",
        idempotency_key="spreadsheet:file-1:v1", parameters={"file_id": "file-1"},
    )
    assert cancel_job(store, case_id="case-1", job_id=job["job_id"])
    assert store.read("workflow_jobs", case_id="case-1", id=job["job_id"])["status"] == "canceled"
    assert not cancel_job(store, case_id="case-1", job_id=job["job_id"])

    done = ensure_job(
        store, case_id="case-1", kind="export", phase="queued",
        idempotency_key="export:done", parameters={},
    )
    assert claim_job(store, case_id="case-1", job_id=done["job_id"], owner="worker")
    assert succeed_job(store, case_id="case-1", job_id=done["job_id"], owner="worker",
                       phase="complete")
    assert not cancel_job(store, case_id="case-1", job_id=done["job_id"])


def test_pdf_job_reaches_canonical_and_reconciliation_boundaries(tmp_path):
    """The durable worker path, not just the adapter, completes a PDF import."""
    fitz = pytest.importorskip("fitz")
    from harness.orch.worker import drain_workflow_jobs
    from document_import.service import stackifier_root

    # Same reason as `test_document_service`: the worker runs the real
    # processor. Resolved via the production helper so the guard matches.
    if not (stackifier_root() / "stackifier").is_dir():
        pytest.skip("Stackifier checkout is not available")

    pdf_path = tmp_path / "statement.pdf"
    pdf = fitz.open()
    page = pdf.new_page()
    page.insert_text((72, 72), "2026-02-01 CARD SETTLEMENT RM 100.10 RM 100.10")
    pdf.save(pdf_path)
    pdf.close()
    content = pdf_path.read_bytes()
    store = JsonStore(tmp_path / "case-store")
    store.ingest_raw("case_documents", {
        "document_id": "doc-001", "filename": pdf_path.name,
        "source_type": "pdf", "content_hash": hashlib.sha256(content).hexdigest(),
        "byte_size": len(content), "uploaded_at": "2026-09-19T00:00:00+00:00",
        "content": content,
    }, case_id="case-1", id="doc-001")
    job = ensure_job(
        store, case_id="case-1", kind="pdf_import", phase="queued",
        idempotency_key="document:doc-001:v1",
        parameters={"document_id": "doc-001", "file_id": "file-001",
                    "profile": "bank_statement"},
    )

    assert drain_workflow_jobs(store, SimpleNamespace(), "case-1", verbose=False) == 1
    done = store.read("workflow_jobs", case_id="case-1", id=job["job_id"])
    assert done["status"] == "succeeded"
    assert store.read("evidence_documents", case_id="case-1", id="doc-001")["status"] == "accepted"
    assert store.list_ids("evidence_items", case_id="case-1")
    assert store.list_ids("canonical_rows", case_id="case-1")
    transactions = store.read("case_all_transactions", case_id="case-1")["records"]
    assert transactions and transactions[0]["file_id"] == "file-001"


def test_worker_keeps_canceled_pdf_job_terminal(monkeypatch, tmp_path):
    from document_import.stackifier_adapter import PDFImportCancelled
    from harness.orch.worker import drain_workflow_jobs

    store = JsonStore(tmp_path / "case-store")
    job = ensure_job(
        store, case_id="case-cancel", kind="pdf_import", phase="queued",
        idempotency_key="document:doc-cancel:v1",
        parameters={"document_id": "doc-cancel", "file_id": "file-cancel",
                    "profile": "bank_statement"},
    )

    def cancel_during_provider_call(*_args, cancel_check, **_kwargs):
        store.update_workflow_job(
            case_id="case-cancel", job_id=job["job_id"],
            patch={"status": "canceled", "phase": "canceled"},
        )
        assert cancel_check()
        raise PDFImportCancelled("canceled between provider stages")

    monkeypatch.setattr(
        "document_import.service.import_pdf", cancel_during_provider_call,
    )

    assert drain_workflow_jobs(store, SimpleNamespace(), "case-cancel", verbose=False) == 1
    saved = store.read("workflow_jobs", case_id="case-cancel", id=job["job_id"])
    assert saved["status"] == "canceled"
    assert saved["error_code"] is None


def _reconciliation_state(store, case_id="case-recovery"):
    state = state_module.OrchState(
        case_id=case_id, session="session-1", answers_turn="turn-001",
        user_intent="prepare a reconciliation proposal",
    )
    state.objectives = [state_module.Objective("obj-01", "prepare proposal")]
    state.orch_plan = [state_module.Gap(
        "gap-01", "obj-01", "prepare proposal", status="assigned",
    )]
    state.tasks = [state_module.Task(
        "task-001", "gap-01", round=1, dispatch="prepare proposal",
    )]
    state_module.save(store, state)
    return state


def test_reconciliation_job_persists_restart_context_and_reuses_submission(tmp_path):
    store = JsonStore(tmp_path)
    state = _reconciliation_state(store)
    job = ensure_reconciliation_job(store, state, state.tasks[0])
    assert job["parameters"]["session_id"] == "session-1"
    assert job["parameters"]["thread"] == "turn-001"
    assert job["parameters"]["task_id"] == "task-001"

    assert claim_job(store, case_id=state.case_id, job_id=job["job_id"], owner="dead-worker")
    store.write("recon_agent_submitTo_orch", {
        "task_id": "task-001",
        "produced": [],
        "gate": {
            "passed": True,
            "checks": [{"check": "question", "result": "blocked", "errors": []}],
            "blocked_on": {"ref_type": "working-note", "ref_id": "wn-001"},
        },
    }, case_id=state.case_id, session="session-1", id="task-001",
       by_entity="agent-recon")
    store.update_workflow_job(
        case_id=state.case_id, job_id=job["job_id"],
        patch={"lease_expires_at": "2020-01-01T00:00:00+00:00"},
        lease_owner="dead-worker",
    )
    replacement = JsonStore(tmp_path)
    assert claim_job(
        replacement, case_id=state.case_id, job_id=job["job_id"], owner="replacement",
    )

    loaded = state_module.load(replacement, state.case_id, "session-1", "turn-001")
    current_job = replacement.read("workflow_jobs", case_id=state.case_id, id=job["job_id"])
    result = execute_claimed_job(replacement, current_job, loaded, owner="replacement")
    assert not result.failed
    assert result.task.status == "returned"
    finish_claimed_job(replacement, current_job, result, owner="replacement")
    assert replacement.read(
        "workflow_jobs", case_id=state.case_id, id=job["job_id"]
    )["status"] == "waiting_for_user"


def test_stopped_reconciliation_job_is_not_recovered_automatically(tmp_path, monkeypatch):
    from orch.worker import pending_workflow_jobs
    import agent_recon

    store = JsonStore(tmp_path)
    state = _reconciliation_state(store)
    job = ensure_reconciliation_job(store, state, state.tasks[0])
    assert claim_job(store, case_id=state.case_id, job_id=job["job_id"], owner="worker")

    def stopped_task(*args, **kwargs):
        store.request_stop(case_id=state.case_id, session=state.session,
                           turn_id=state.answers_turn, requested_by="usr-001")
        agent_recon.llm_client.check_stop()

    monkeypatch.setattr(agent_recon, "run_task", stopped_task)
    token = agent_recon.llm_client.bind_turn(store, case_id=state.case_id,
                                           session=state.session, turn_id=state.answers_turn)
    try:
        with pytest.raises(agent_recon.llm_client.StopRequested):
            execute_claimed_job(store, job, state, owner="worker")
    finally:
        agent_recon.llm_client.unbind_turn(token)

    saved = store.read("workflow_jobs", case_id=state.case_id, id=job["job_id"])
    assert saved["status"] == "canceled"
    assert saved["lease_owner"] is None
    assert state_module.load(store, state.case_id, state.session,
                             state.answers_turn).tasks[0].status == "queued"
    assert pending_workflow_jobs(store, state.case_id) == []

    resumed_state = state_module.load(store, state.case_id, state.session, state.answers_turn)
    resumed_state.resumed_by.append({"ref_type": "turn", "ref_id": "turn-003"})
    resumed_job = ensure_reconciliation_job(store, resumed_state, resumed_state.tasks[0])
    assert resumed_job["job_id"] != job["job_id"]
    assert resumed_job["parameters"]["turn_id"] == "turn-003"
    assert resumed_job["parameters"]["thread"] == state.answers_turn
    assert claim_job(store, case_id=state.case_id, job_id=resumed_job["job_id"], owner="resumed-worker")
    assert store.read("workflow_jobs", case_id=state.case_id, id=job["job_id"])["status"] == "canceled"

    calls = []

    def resumed_task(*args, **kwargs):
        calls.append(kwargs["task_id"])
        return SimpleNamespace(gate={"passed": True, "checks": []}, produced=[])

    monkeypatch.setattr(agent_recon, "run_task", resumed_task)
    result = execute_claimed_job(store, resumed_job, resumed_state, owner="resumed-worker")
    finish_claimed_job(store, resumed_job, result, owner="resumed-worker")
    assert calls == ["task-001"]
    assert result.task.status == "returned"
    assert store.read("workflow_jobs", case_id=state.case_id, id=resumed_job["job_id"])["status"] == "succeeded"


def test_stop_cancels_only_reconciliation_jobs_for_the_active_turn(tmp_path):
    from orch import run
    from orch.worker import pending_workflow_jobs

    store = JsonStore(tmp_path)
    state = _reconciliation_state(store)
    store.append("turns", {"turn_id": "turn-001", "type": "user", "text": "reconcile"},
                 case_id=state.case_id, session=state.session, by_entity="human")
    stopped_job = ensure_reconciliation_job(store, state, state.tasks[0])
    other_job = ensure_job(store, case_id=state.case_id, kind="reconciliation", phase="queued",
                           idempotency_key="other-session", parameters={"session_id": "session-2", "turn_id": "turn-001"})
    import_job = ensure_job(store, case_id=state.case_id, kind="spreadsheet_extraction", phase="queued",
                            idempotency_key="import", parameters={"file_id": "file-001"})
    assert claim_job(store, case_id=state.case_id, job_id=stopped_job["job_id"], owner="dead-worker")

    result = run.stop_session(store, state.case_id, session=state.session)

    assert result == ["turn-001"]
    assert store.read("workflow_jobs", case_id=state.case_id, id=stopped_job["job_id"])["status"] == "canceled"
    assert {job["job_id"] for job in pending_workflow_jobs(store, state.case_id)} == {other_job["job_id"], import_job["job_id"]}


def test_worker_recovery_branch_resumes_the_thread_after_task_execution(tmp_path, monkeypatch):
    from harness.orch import worker as worker_module

    store = JsonStore(tmp_path)
    state = _reconciliation_state(store, case_id="case-worker-recovery")
    job = ensure_reconciliation_job(store, state, state.tasks[0])
    store.write("recon_agent_submitTo_orch", {
        "task_id": "task-001", "produced": [],
        "gate": {"passed": True, "checks": [],
                  "blocked_on": {"ref_type": "working-note", "ref_id": "wn-001"}},
    }, case_id=state.case_id, session="session-1", id="task-001",
       by_entity="agent-recon")
    resumed = []
    monkeypatch.setattr(worker_module, "_build_worker", lambda *args, **kwargs: True)
    monkeypatch.setattr(
        worker_module, "drive",
        lambda store, state, **kwargs: resumed.append((state.case_id, state.task("task-001").status)),
    )

    assert worker_module.drain_workflow_jobs(store, object(), state.case_id, verbose=False) == 1
    assert resumed == [(state.case_id, "returned")]
    assert store.read("workflow_jobs", case_id=state.case_id, id=job["job_id"])["status"] == "waiting_for_user"


def test_recovered_reconciliation_observes_stop_and_cleans_up(tmp_path, monkeypatch):
    from orch import worker
    import agent_recon

    store = JsonStore(tmp_path)
    state = _reconciliation_state(store)
    job = ensure_reconciliation_job(store, state, state.tasks[0])
    drive_calls = []

    def interrupted_task(*args, **kwargs):
        store.request_stop(case_id=state.case_id, session=state.session,
                           turn_id=state.answers_turn, requested_by="usr-001")
        agent_recon.llm_client.check_stop()
        return SimpleNamespace(gate={"passed": True, "checks": []}, produced=[])

    monkeypatch.setattr(agent_recon, "run_task", interrupted_task)
    monkeypatch.setattr(worker, "drive", lambda *args, **kwargs: drive_calls.append(1))
    monkeypatch.setattr(worker, "_build_worker", lambda *args, **kwargs: True)

    assert worker.drain_workflow_jobs(store, object(), state.case_id, verbose=False) == 1
    assert drive_calls == []
    assert store.read("workflow_jobs", case_id=state.case_id, id=job["job_id"])["status"] == "canceled"
    assert not store.is_stop_requested(case_id=state.case_id, session=state.session, turn_id=state.answers_turn)
    assert state_module.load(store, state.case_id, state.session, state.answers_turn).tasks[0].status == "queued"
