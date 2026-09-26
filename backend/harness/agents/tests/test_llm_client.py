"""test_llm_client.py — `complete_with_tools`'s provider-safe request plumbing.

Phase 3 supplies `temperature=0` through its compatibility interface. The
client keeps it only for models that support it, while `tags` stay in the audit row.

The OpenAI SDK itself is stubbed — this checks the request and audit row, not
that a real model call works.

Run: `python3 -m pytest backend/harness/agents/tests/test_llm_client.py -q`
"""

from __future__ import annotations

import pytest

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
    assert llm_client._model() == "gpt-6-luna"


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


def test_complete_with_tools_passes_supported_temperature_and_tags_to_the_audit_row(monkeypatch):
    captured_request = {}

    def fake_create_with_retry(client, request):
        captured_request.update(request)
        return _FakeResponse(_FakeMessage(content="done", tool_calls=None))

    monkeypatch.setattr(llm_client, "_openai_client", lambda: object())
    monkeypatch.setattr(llm_client, "_create_with_retry", fake_create_with_retry)
    monkeypatch.setattr(llm_client, "_model", lambda: "gpt-6-luna")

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


def test_complete_with_tools_omits_temperature_for_gpt5(monkeypatch):
    captured_request = {}

    def fake_create_with_retry(client, request):
        captured_request.update(request)
        return _FakeResponse(_FakeMessage(content="done", tool_calls=None))

    monkeypatch.setattr(llm_client, "_openai_client", lambda: object())
    monkeypatch.setattr(llm_client, "_create_with_retry", fake_create_with_retry)
    monkeypatch.setattr(llm_client, "_model", lambda: "gpt-5.6-luna")

    llm_client.complete_with_tools(
        [{"role": "system", "content": "x"}], [], case_id="case-01",
        actor="agent_recon_batch", temperature=0,
    )

    assert "temperature" not in captured_request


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


# ------------------------------------------------ `_create_with_retry` and 429s

def _rate_limit(error_type: str):
    try:
        import httpx2 as httpx
    except ImportError:
        import httpx
    import openai
    req = httpx.Request("POST", "https://api.openai.com/v1/chat/completions")
    return openai.RateLimitError(
        "429", response=httpx.Response(429, request=req),
        body={"type": error_type, "code": None, "message": "429"})


class _Client:
    """Raises `err` on every call and counts them."""

    def __init__(self, err):
        self.calls = 0
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))
        self._err = err

    def _create(self, **_):
        self.calls += 1
        raise self._err


def test_an_out_of_credits_429_fails_at_once(monkeypatch):
    """`insufficient_quota` is not transient — only billing clears it — so it
    must not be retried. Backing off on it cost ~41s per call, and because the
    worker drains turns one at a time, one out-of-credits account left the whole
    queue unresponsive for minutes per turn."""
    slept = []
    monkeypatch.setattr(llm_client.time, "sleep", slept.append)
    client = _Client(_rate_limit("insufficient_quota"))
    import openai
    try:
        llm_client._create_with_retry(client, {})
    except openai.RateLimitError:
        pass
    assert client.calls == 1, "an out-of-credits 429 was retried"
    assert slept == []


def test_a_real_rate_limit_still_backs_off(monkeypatch):
    """The other kind of 429 — too many requests — clears with time, and must
    keep its retries."""
    slept = []
    monkeypatch.setattr(llm_client.time, "sleep", slept.append)
    client = _Client(_rate_limit("rate_limit_exceeded"))
    import openai
    try:
        llm_client._create_with_retry(client, {})
    except openai.RateLimitError:
        pass
    assert client.calls == llm_client.OPENAI_RETRIES + 1
    assert len(slept) == llm_client.OPENAI_RETRIES


# ------------------------------------------------------------- check_stop --

class _TurnsStore:
    """Just enough store for `check_stop`: one session's `turns`."""

    def __init__(self, handled_by=None):
        self.turns = [{"turn_id": "turn-001", "type": "user", "handled_by": handled_by}]

    def read(self, artifact, *, case_id, session):
        assert artifact == "turns"
        return self.turns


@pytest.fixture()
def bound():
    def _bind(store):
        return llm_client.bind_turn(store, "case-01", "session-1", "turn-001")
    tokens = []
    yield lambda store: tokens.append(_bind(store))
    for t in reversed(tokens):
        llm_client.unbind_turn(t)


def test_check_stop_raises_once_the_bound_turn_is_concluded(bound):
    store = _TurnsStore()
    bound(store)
    llm_client.check_stop()  # open: must not raise
    store.turns[0]["handled_by"] = "turn-001"  # the Stop button concluded it
    with pytest.raises(llm_client.StopRequested):
        llm_client.check_stop()


def test_check_stop_is_a_no_op_with_no_bound_turn():
    """Direct callers (value_recon's own suite, scripts) have no turn a Stop
    button could have concluded."""
    llm_client.check_stop()


def test_a_stopped_turn_makes_no_model_call(bound):
    """The hard part of a hard stop: the check lives inside the one call
    wrapper, so no loop has to remember to make it."""
    bound(_TurnsStore(handled_by="turn-001"))

    class Client:
        class chat:
            class completions:
                @staticmethod
                def create(**kw):
                    raise AssertionError("a stopped turn reached the model")

    with pytest.raises(llm_client.StopRequested):
        llm_client._create_with_retry(Client, {"model": "x", "messages": []})


def test_stop_is_not_swallowed_by_except_exception():
    """Read tools, the titler and p1 profiling all `except Exception` and carry
    on; a stop must pass straight through them."""
    assert not issubclass(llm_client.StopRequested, Exception)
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
