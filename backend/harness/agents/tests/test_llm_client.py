"""test_llm_client.py — `complete_with_tools`'s `temperature`/`tags` plumbing
(T9: Phase 3 batches call with `temperature=0` and
`tags={relationship_id, run, batch}`, and `llm_calls` must carry them).

The OpenAI SDK itself is stubbed — this only checks that `temperature` reaches
the request and `tags` reach the audit row, not that a real model call works.

Run: `python3 -m pytest backend/harness/agents/tests/test_llm_client.py -q`
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "harness" / "agents"))

import llm_client  # noqa: E402


def test_uses_the_canonical_openai_endpoint_and_model():
    assert llm_client.OPENAI_BASE_URL == "https://api.openai.com/v1"
    assert llm_client._model() == "gpt-5.6-luna"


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

    assert captured_request["temperature"] == 0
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
