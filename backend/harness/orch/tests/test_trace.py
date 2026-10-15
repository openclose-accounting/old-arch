from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "harness"))

from orch import trace  # noqa: E402


class CapturingStore:
    def __init__(self):
        self.rows = []

    def append(self, artifact, row, **kwargs):
        self.rows.append((artifact, row, kwargs))


def test_trace_keeps_safe_summary_fields_and_omits_source_payloads():
    store = CapturingStore()

    trace.log_event(
        store,
        case_id="case-001",
        session="session-001",
        thread="turn-001",
        phase="observe",
        entity="orchestrator",
        event="intent_classified",
        input={"turn_id": "turn-001", "prompt": "private prompt", "amount_cents": 12345},
        output={"intent": "new_query", "response": "private response"},
        meta={"job_id": "job-" + "a" * 24, "api_key": "private key"},
    )

    artifact, row, scope = store.rows[0]
    assert artifact == "orch_trace"
    assert row["input"] == {"turn_id": "turn-001"}
    assert row["output"] == {"intent": "new_query"}
    assert row["meta"] == {"job_id": "job-" + "a" * 24}
    assert "private" not in repr(row)
    assert scope == {"case_id": "case-001", "by_entity": "orchestrator", "session": "session-001"}


def test_trace_drops_unstructured_text_and_list_payloads():
    store = CapturingStore()

    trace.log_event(
        store,
        case_id="case-001",
        session="session-001",
        thread="turn-001",
        phase="observe",
        entity="orchestrator",
        event="large_payload",
        input="x" * 2000,
        output=list(range(30)),
    )

    row = store.rows[0][1]
    assert row["input"] == {}
    assert row["output"] == {}


@pytest.mark.parametrize("payload", [
    "private prompt containing RM 123.45 and a secret",
    {"name": "private source description", "reason": "api_key=private-secret"},
    {"status": "private-secret", "reply_id": "reply-private-secret", "round": 123.45},
    {"result": {"count": 12345, "prompt": "private prompt"}},
    {"count": {"status": "private-secret"}, "turn_id": ["private prompt"]},
])
def test_trace_rejects_source_values_hidden_in_summary_fields(payload):
    store = CapturingStore()
    trace.log_event(store, case_id="case-001", session="session-001", thread="turn-001",
                    phase="observe", entity="orchestrator", event="input_checked", input=payload)

    assert store.rows[0][1]["input"] == {}


def test_trace_keeps_only_typed_identifiers_counts_and_known_codes():
    store = CapturingStore()
    trace.log_event(store, case_id="case-001", session="session-001", thread="turn-001",
                    phase="observe", entity="orchestrator", event="input_checked",
                    input={"turn_id": "turn-001", "job_id": "job-" + "a" * 24,
                           "count": 2, "round": 1, "status": "running", "should_close": False},
                    output={"reason": "worker_unavailable", "verdict": "budget_hit"})

    row = store.rows[0][1]
    assert row["input"] == {"turn_id": "turn-001", "job_id": "job-" + "a" * 24,
                            "count": 2, "round": 1, "status": "running", "should_close": False}
    assert row["output"] == {"reason": "worker_unavailable", "verdict": "budget_hit"}


def test_trace_store_failure_does_not_fail_the_orchestration_step(caplog):
    class BrokenStore:
        def append(self, *_args, **_kwargs):
            raise RuntimeError("private-source-value")

    trace.log_event(
        BrokenStore(),
        case_id="case-001",
        session="session-001",
        thread="turn-001",
        phase="observe",
        entity="orchestrator",
        event="intent_classified",
    )

    assert "orchestration trace write failed" in caplog.text
    assert "private-source-value" not in caplog.text
