"""Shared OpenAI calls with application retries and turn-scoped cancellation.

Calls require case/actor attribution and use the context-local Store audit sink.
The selected Store owns persistence; there is no separate filesystem fallback.
"""

from __future__ import annotations

import datetime as _dt
import os
import time
from contextvars import ContextVar
from pathlib import Path

from contracts.config import (
    OPENAI_BACKOFF_BASE_SECONDS,
    OPENAI_BACKOFF_CAP_SECONDS,
    OPENAI_BASE_URL,
    OPENAI_MODEL,
    OPENAI_RETRIES,
    OPENAI_TIMEOUT_SECONDS,
    load_repo_env,
)

# Context-local sinks keep concurrent cases isolated; sink failures cannot break calls.
_AUDIT_SINK: ContextVar = ContextVar("openclose_audit_sink", default=None)
_ACTIVE_TURN: ContextVar = ContextVar("openclose_active_turn", default=None)


class StopRequested(BaseException):
    """Cancellation bypasses generic Exception handlers and provider retries."""


def bind_turn(store, *, case_id: str, session: str, turn_id: str):
    """Bind the active turn so calls can check Stop and attribute audit rows."""
    return _ACTIVE_TURN.set((store, case_id, session, turn_id))


def unbind_turn(token) -> None:
    """Restore the prior active-turn context after a worker finishes."""
    _ACTIVE_TURN.reset(token)


def check_stop() -> None:
    """Raise StopRequested when the bound turn has a durable Stop request."""
    active = _ACTIVE_TURN.get()
    if active is None:
        return
    store, case_id, session, turn_id = active
    for turn in store.read("turns", case_id=case_id, session=session):
        if turn.get("turn_id") == turn_id and turn.get("handled_by"):
            raise StopRequested(f"{case_id}/{session} {turn_id} was stopped")
    is_stop_requested = getattr(store, "is_stop_requested", None)
    if is_stop_requested is not None and is_stop_requested(
        case_id=case_id, session=session, turn_id=turn_id,
    ):
        raise StopRequested(f"stop requested for {turn_id}")


def set_audit_sink(fn) -> None:
    """Set the context-local callback used to persist attributed model calls."""
    _AUDIT_SINK.set(fn)


# Module actor names map to database entity identifiers.
_ENTITY_OF = {
    "agent_recon": "agent-recon",
    "agent_recon_batch": "agent-recon",
    "suba_tie_ai": "subA-recon",
    "suba_tie": "subA-recon",
    "suba_crosstie": "subA-crosstie",
    "critic": "critic",
    "intent-classifier": "intent-classifier",
    "orchestrator": "orchestrator",
    # Session titles are system-authored, not agent-authored.
    "title-generator": "system",
}

_SINK_BROKEN = False


class StopRequested(BaseException):
    """The turn this code is working for has been concluded by someone else —
    in practice, the human pressed Stop (`orch.run.stop_session`). Raised by
    `check_stop`, which runs before EVERY model call (`_create_with_retry`),
    so once a turn is stopped no further tokens are spent on it.

    A `BaseException`, like `KeyboardInterrupt`, on purpose: the codebase has
    many `except Exception` blocks that turn a failure into a tool error and
    carry on (read tools, the session titler, p1 profiling), and a stop must
    not be one of the things they absorb. It is caught in exactly one place,
    `orch.run.trigger`.

    Lives here because every loop that can reach a model call already does a
    bare `import llm_client` (`orch/loop.py`, `agents/agent_recon.py`,
    `value_recon/batches.py`) — a second import path into `store.*` from
    `agent_recon.py` or `batches.py` risks the namespace shadowing `run.py`'s
    sys.path comment warns about (T13).
    """


# The turn the current thread is working for — `(store, case_id, session, turn_id)`,
# bound by `orch.run.trigger` for exactly the duration of one turn. A ContextVar, so
# each thread (the embedded worker, a request handler) sees only its own binding.
_ACTIVE_TURN: ContextVar[tuple | None] = ContextVar("llm_client_active_turn", default=None)


def bind_turn(store, case_id: str, session: str, turn_id: str):
    """Bind the turn this thread's model calls are spent on. Returns the token
    `unbind_turn` needs."""
    return _ACTIVE_TURN.set((store, case_id, session, turn_id))


def unbind_turn(token=None) -> None:
    """Release the binding: `token` restores what was there before (the end of
    `trigger`); no token clears it (the turn concluded itself — nothing after
    that is spent on it, so a later check must not read its own conclusion as
    a stop)."""
    if token is not None:
        _ACTIVE_TURN.reset(token)
    else:
        _ACTIVE_TURN.set(None)


def check_stop() -> None:
    """Raise `StopRequested` if the bound turn is no longer open.

    There is ONE signal for "this turn is over": `turns.handled_by` — the same
    column the worker queues on and the chat pane's spinner reads. Stop does not
    leave a note for a loop to maybe notice; it concludes the turn
    (`orch.run.stop_session`), and every piece of in-flight work finds that out
    here, before its next model call or user-visible write. The call already in
    flight when Stop lands finishes (synchronous, non-streaming — see
    `_create_with_retry`); nothing after it runs.

    No bound turn (direct callers, tests, value_recon's own suite) is a real,
    silent no-op: there is no turn for a Stop button to have concluded.
    """
    bound = _ACTIVE_TURN.get()
    if bound is None:
        return
    store, case_id, session, turn_id = bound
    is_stop_requested = getattr(store, "is_stop_requested", None)
    if is_stop_requested is not None and is_stop_requested(
        case_id=case_id, session=session, turn_id=turn_id,
    ):
        raise StopRequested(f"stop requested for {turn_id}")
    read = getattr(store, "read", None)
    if read is None:
        return
    for t in read("turns", case_id=case_id, session=session):
        if t.get("turn_id") == turn_id:
            if t.get("handled_by"):
                raise StopRequested(f"{case_id}/{session} {turn_id} was stopped")
            return


def _usage_of(resp) -> dict:
    """Return token usage or an empty object for the non-null audit field."""
    u = getattr(resp, "usage", None)
    if u is None:
        return {}
    return {
        "prompt_tokens": getattr(u, "prompt_tokens", None),
        "completion_tokens": getattr(u, "completion_tokens", None),
        "total_tokens": getattr(u, "total_tokens", None),
    }


def _log_call(*, case_id: str, actor: str, request: dict, model: str,
              latency_ms: int, usage: dict | None = None,
              response=None, error: str | None = None,
              tags: dict | None = None) -> None:
    """Append an attributed call through the case-scoped sink, without propagating sink errors."""
    global _SINK_BROKEN
    sink = _AUDIT_SINK.get()
    if sink is None:
        return  # unwired (a direct library call, not an orch run) — nothing to log to
    row = {
        "created_at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="milliseconds"),
        "by_entity": _ENTITY_OF.get(actor, actor),
        "model": model,
        "request": request,
        # Failed calls still populate the non-null response field.
        "response": {"error": error} if error is not None else response,
        "usage": usage or {},
        "latency_ms": latency_ms,
        **(tags or {}),
    }
    try:
        sink(row)
    except Exception as e:  # noqa: BLE001
        # Report once per process without interrupting provider work.
        if not _SINK_BROKEN:
            _SINK_BROKEN = True
            print(f"[llm_client] audit sink is failing, LLM calls are NOT being "
                  f"logged: {type(e).__name__}: {e}", flush=True)


def _model() -> str:
    return OPENAI_MODEL


def _token_limit_parameter(model: str, max_tokens: int) -> dict:
    """Return the completion-limit field accepted by the configured model."""
    key = "max_completion_tokens" if model.startswith("gpt-5") else "max_tokens"
    parameters = {key: max_tokens}
    # This GPT-5 tool contract requires reasoning to be disabled.
    if model.startswith("gpt-5"):
        parameters["reasoning_effort"] = "none"
    return parameters


def _openai_client():
    load_repo_env(Path(__file__).resolve().parents[3] / ".env")
    try:
        import openai
    except ImportError as e:  # pragma: no cover
        raise RuntimeError("openai SDK not installed. `pip install openai`.") from e
    return openai.OpenAI(
        api_key=os.environ.get("OPENAI_API_KEY"),
        base_url=OPENAI_BASE_URL,
        timeout=OPENAI_TIMEOUT_SECONDS,
        max_retries=0,
    )


def _create_with_retry(client, request: dict):
    """Retry identical transient requests with backoff; never retry insufficient quota."""
    import openai

    delay = OPENAI_BACKOFF_BASE_SECONDS
    for attempt in range(OPENAI_RETRIES + 1):
        check_stop()
        try:
            return client.chat.completions.create(**request)
        except (openai.RateLimitError, openai.InternalServerError, openai.APIConnectionError) as e:
            # A 429 is two different things. `rate_limit_exceeded` is transient — back
            # off and it clears. `insufficient_quota` means the account has no credits,
            # and nothing clears that but billing, so backing off only spends time: it
            # took ~41s to fail one call, every turn makes at least two, and the worker
            # drains turns one at a time — so a single out-of-credits account left the
            # whole queue unresponsive for minutes per turn. Fail at once instead.
            if isinstance(e, openai.RateLimitError) and getattr(e, "type", None) == "insufficient_quota":
                raise
            if attempt >= OPENAI_RETRIES:
                raise
            wait = delay
            retry_after = getattr(getattr(e, "response", None), "headers", {}).get("retry-after") \
                if getattr(e, "response", None) is not None else None
            if retry_after:
                try:
                    wait = max(wait, float(retry_after))
                except ValueError:
                    pass
            check_stop()
            time.sleep(wait)
            delay = min(delay * 2, OPENAI_BACKOFF_CAP_SECONDS)
    raise AssertionError("unreachable")  # pragma: no cover


def complete(system: str, user: str, *, case_id: str, actor: str, max_tokens: int = 1024) -> str:
    """One single-turn OpenAI chat-completion call, logged to
    `<case_id>`'s active session under `actor`'s name. Always raises
    RuntimeError on any failure (missing SDK, missing/bad API key, network,
    rate limit) so callers only ever need to catch one type to decide how
    to degrade."""
    model = _model()
    request = {"model": model, **_token_limit_parameter(model, max_tokens),
              "messages": [{"role": "system", "content": system},
                           {"role": "user", "content": user}]}
    t0 = time.monotonic()
    try:
        client = _openai_client()
        resp = _create_with_retry(client, request)
        text = resp.choices[0].message.content or ""
        _log_call(case_id=case_id, actor=actor, request=request, model=model,
                  latency_ms=int((time.monotonic() - t0) * 1000),
                  usage=_usage_of(resp), response=text)
        return text
    except Exception as e:
        _log_call(case_id=case_id, actor=actor, request=request, model=model,
                  latency_ms=int((time.monotonic() - t0) * 1000), error=str(e))
        raise RuntimeError(f"openai call failed: {e}") from e


def complete_with_tools(messages: list[dict], tools: list[dict], *, case_id: str, actor: str,
                        max_tokens: int = 2048, temperature: float | None = None,
                        tags: dict | None = None) -> dict:
    """Multi-turn, tool-calling variant of `complete`. `messages` is the
    FULL conversation so far (system + prior turns + tool results) — the
    caller owns the loop and appends this call's return value plus any tool
    results before calling again. Returns the raw assistant turn as
    {"role": "assistant", "content": str|None, "tool_calls": [...]|None} —
    never raises for a model that chose not to call a tool (content-only is
    valid), only for actual call failures (missing SDK/key, network, etc.),
    exactly like `complete`.

    `temperature` remains in the compatibility interface, but the canonical
    gpt-5.6-luna provider rejects an explicit value and uses its default.
    Phase 3 batches (`value_recon/batches.py`) still supply `0` through that
    interface. `tags` is merged into
    the audit row rather than the request: `relationship_id`/`run`/`batch`
    are `llm_calls` columns (`organization.sql`), not part of what was asked of the
    model.
    """
    model = _model()
    request = {"model": model, **_token_limit_parameter(model, max_tokens),
               "messages": messages, "tools": tools}
    # GPT-5-family models reject an explicit temperature, including 0. Keep
    # the public skill interface stable, but omit the unsupported parameter at
    # the one canonical provider boundary.
    if temperature is not None and not model.startswith("gpt-5"):
        request["temperature"] = temperature
    t0 = time.monotonic()
    try:
        client = _openai_client()
        resp = _create_with_retry(client, request)
        msg = resp.choices[0].message
        turn = {
            "role": "assistant",
            "content": msg.content,
            "tool_calls": [
                {"id": tc.id, "type": "function",
                 "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                for tc in (msg.tool_calls or [])
            ] or None,
        }
        _log_call(case_id=case_id, actor=actor, request=request, model=model,
                  latency_ms=int((time.monotonic() - t0) * 1000),
                  usage=_usage_of(resp), response=turn, tags=tags)
        return turn
    except Exception as e:
        _log_call(case_id=case_id, actor=actor, request=request, model=model,
                  latency_ms=int((time.monotonic() - t0) * 1000), error=str(e), tags=tags)
        raise RuntimeError(f"openai call failed: {e}") from e
