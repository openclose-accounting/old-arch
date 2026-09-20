"""test_llm_client.py — `complete_with_tools`'s provider-safe request plumbing.

Phase 3 supplies `temperature=0` through its compatibility interface, but the
canonical gpt-5.6-luna provider rejects an explicit temperature, so the
request must omit it while `tags` still reach the audit row.

The OpenAI SDK itself is stubbed — this checks the request and audit row, not
that a real model call works.

Run: `python3 -m pytest backend/harness/agents/tests/test_llm_client.py -q`
"""

from __future__ import annotations

import sys
import threading
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "harness" / "agents"))

import llm_client  # noqa: E402


def test_uses_the_canonical_openai_endpoint_and_model():
    assert llm_client.OPENAI_BASE_URL == "https://api.openai.com/v1"
    assert llm_client._model() == "gpt-5.6-luna"


def test_token_limit_uses_the_parameter_supported_by_the_model():
    assert llm_client._token_limit_parameter("gpt-5.6-luna", 321) == {
        "max_completion_tokens": 321,
        "reasoning_effort": "none",
    }
    assert llm_client._token_limit_parameter("gpt-4.1", 321) == {
        "max_tokens": 321,
    }


class _FakeMessage:
    def __init__(self, content=None, tool_calls=None):
        self.content = content
        self.tool_calls = tool_calls


class _FakeResponse:
    def __init__(self, message):
        self.choices = [SimpleNamespace(message=message)]
        self.usage = SimpleNamespace(prompt_tokens=1, completion_tokens=1, total_tokens=2)


def test_complete_with_tools_passes_temperature_and_tags_to_the_audit_row(monkeypatch):
    captured_request = {}

    def fake_create_with_retry(client, request):
        captured_request.update(request)
        return _FakeResponse(_FakeMessage(content="done", tool_calls=None))

    monkeypatch.setattr(llm_client, "_openai_client", lambda: object())
    monkeypatch.setattr(llm_client, "_create_with_retry", fake_create_with_retry)

    rows = []
    llm_client.set_audit_sink(rows.append)
    try:
        llm_client.complete_with_tools(
            [{"role": "system", "content": "x"}], [], case_id="case-01",
            actor="agent_recon_batch", temperature=0,
            tags={"relationship_id": "relationship-001", "run": 2, "batch": 5},
        )
    finally:
        llm_client.set_audit_sink(None)

    assert "temperature" not in captured_request
    assert len(rows) == 1
    row = rows[0]
    assert row["relationship_id"] == "relationship-001"
    assert row["run"] == 2
    assert row["batch"] == 5
    assert row["by_entity"] == "agent-recon"   # _ENTITY_OF["agent_recon_batch"]


def test_complete_with_tools_omits_temperature_when_not_given(monkeypatch):
    captured_request = {}

    def fake_create_with_retry(client, request):
        captured_request.update(request)
        return _FakeResponse(_FakeMessage(content="done", tool_calls=None))

    monkeypatch.setattr(llm_client, "_openai_client", lambda: object())
    monkeypatch.setattr(llm_client, "_create_with_retry", fake_create_with_retry)

    llm_client.complete_with_tools(
        [{"role": "system", "content": "x"}], [], case_id="case-01", actor="agent_recon")

    assert "temperature" not in captured_request


def test_audit_sinks_are_isolated_between_concurrent_runs(monkeypatch):
    """A second case cannot redirect the first case's audit rows."""
    def fake_create_with_retry(client, request):
        return _FakeResponse(_FakeMessage(content="done", tool_calls=None))

    monkeypatch.setattr(llm_client, "_openai_client", lambda: object())
    monkeypatch.setattr(llm_client, "_create_with_retry", fake_create_with_retry)

    barrier = threading.Barrier(2)
    rows_a: list[dict] = []
    rows_b: list[dict] = []

    def run(sink, case_id):
        llm_client.set_audit_sink(sink)
        barrier.wait()
        llm_client.complete_with_tools(
            [{"role": "system", "content": case_id}], [],
            case_id=case_id, actor="agent_recon",
        )
        llm_client.set_audit_sink(None)

    first = threading.Thread(target=run, args=(rows_a.append, "case-a"))
    second = threading.Thread(target=run, args=(rows_b.append, "case-b"))
    first.start()
    second.start()
    first.join()
    second.join()

    assert len(rows_a) == 1
    assert len(rows_b) == 1
    assert rows_a[0]["request"]["messages"][0]["content"] == "case-a"
    assert rows_b[0]["request"]["messages"][0]["content"] == "case-b"
