"""llm_client.py — the one shared LLM call wrapper for backend/harness/agents/*.
Uses the OpenAI SDK: this repo's .env carries OPENAI_API_KEY / OPENAI_BASE_URL
/ OPENAI_MODEL, not Anthropic credentials, and the OpenAI client reads all
three from the environment automatically (no explicit key/base_url plumbing
needed here). agent_intent.py and agent_chat.py both call through `complete`;
suba_tie_ai.py and agent_recon.wake() call through `complete_with_tools` —
any future sub-agent that gains a real LLM call should too, rather than
starting a second log or a second client construction.

Every call is logged through `AUDIT_SINK` into the Store's session-scoped
`llm_calls` log (Bucket 5) — one log per session, every agent/actor appending
to the same place, mirroring the llm_in/llm_out capture convention
docs/p3-recon/p3-recon-spec.md already specifies per-artifact (§4.1), just
consolidated per-session instead of split across work/ dirs. Whichever Store
is open decides where that lands: `b5-audit/<session>/llm_calls.jsonl` on
files, the `llm_calls` table on Postgres.

There is deliberately NO filesystem fallback. This used to *also* append to
`cases/<id>/sessions/session-<n>/llm_calls.jsonl` unconditionally, which meant
a Postgres run still wrote the repo's `cases/` tree on every single LLM call —
the one write that would have quietly resurrected that tree after it was
archived. Nothing ever read those files back.

`case_id` and `actor` are required, not optional, precisely so nothing calls
through here anonymously — every row in that log is attributable.
"""

from __future__ import annotations

import datetime as _dt
import os
import time
from pathlib import Path

_ENV_LOADED = False

# The ONE destination for the audit row, set by the orch harness (`run.py`'s
# `_wire_audit_sink`) so calls land in Bucket 5 of whichever Store is open.
# A hook rather than a parameter because every existing caller would otherwise
# have to thread it through, and rather than a second client because there must
# only ever be one.
# Signature: fn(row: dict) -> None. Failures here must never break a call.
AUDIT_SINK = None


def set_audit_sink(fn) -> None:
    global AUDIT_SINK
    AUDIT_SINK = fn


def _log_call(*, case_id: str, actor: str, request: dict,
              response=None, error: str | None = None) -> None:
    # `case_id` stays required but is not part of the row: the sink is wired per
    # case by the orch, which scopes the append itself. It is kept in the
    # signature so no call site can log anonymously (see the module docstring),
    # and so that a process handling two cases has to confront the fact that
    # AUDIT_SINK is one global bound to one of them.
    row = {
        "ts": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="milliseconds"),
        "actor": actor, "request": request, "response": response, "error": error,
    }
    if AUDIT_SINK is None:
        return  # unwired (a direct library call, not an orch run) — nothing to log to
    try:
        AUDIT_SINK(row)
    except Exception:
        pass  # logging must never break the actual call


def _load_env() -> None:
    """Same tiny loader every other subproject carries (e.g.
    p1-sheet-extractor/sheet_extractor/env.py) — no python-dotenv in this repo.
    setdefault so a real env var always wins over .env."""
    global _ENV_LOADED
    if _ENV_LOADED:
        return
    _ENV_LOADED = True
    env_path = Path(__file__).resolve().parents[3] / ".env"
    if not env_path.exists():
        return
    for raw in env_path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


def _model() -> str:
    return os.environ.get("OPENAI_MODEL", "gpt-4o-mini")


def _openai_client():
    _load_env()
    try:
        import openai
    except ImportError as e:  # pragma: no cover
        raise RuntimeError("openai SDK not installed. `pip install openai`.") from e
    return openai.OpenAI()  # reads OPENAI_API_KEY / OPENAI_BASE_URL


_MAX_RETRIES = 5  # transient-error backoff only — never a second (mock) code path


def _create_with_retry(client, request: dict):
    """Retries the SAME real call on a transient failure (429 rate limit, or
    a 5xx from the provider) with exponential backoff honoring `Retry-After`
    when the SDK surfaces one. This is not a fallback in the sense the build
    forbids — it never changes what is called or fabricates a response, it
    just re-issues the identical request. A tight per-account TPM cap (seen
    live: 30000 TPM on gpt-4.1) makes 429s routine on any multi-call run, not
    an edge case worth crashing the whole turn over."""
    import openai

    delay = 1.0
    for attempt in range(_MAX_RETRIES + 1):
        try:
            return client.chat.completions.create(**request)
        except (openai.RateLimitError, openai.InternalServerError, openai.APIConnectionError) as e:
            if attempt >= _MAX_RETRIES:
                raise
            wait = delay
            retry_after = getattr(getattr(e, "response", None), "headers", {}).get("retry-after") \
                if getattr(e, "response", None) is not None else None
            if retry_after:
                try:
                    wait = max(wait, float(retry_after))
                except ValueError:
                    pass
            time.sleep(wait)
            delay = min(delay * 2, 30.0)
    raise AssertionError("unreachable")  # pragma: no cover


def complete(system: str, user: str, *, case_id: str, actor: str, max_tokens: int = 1024) -> str:
    """One single-turn OpenAI chat-completion call, logged to
    `<case_id>`'s active session under `actor`'s name. Always raises
    RuntimeError on any failure (missing SDK, missing/bad API key, network,
    rate limit) so callers only ever need to catch one type to decide how
    to degrade."""
    model = _model()
    request = {"model": model, "max_tokens": max_tokens,
              "messages": [{"role": "system", "content": system},
                           {"role": "user", "content": user}]}
    try:
        client = _openai_client()
        resp = _create_with_retry(client, request)
        text = resp.choices[0].message.content or ""
        _log_call(case_id=case_id, actor=actor, request=request, response=text)
        return text
    except Exception as e:
        _log_call(case_id=case_id, actor=actor, request=request, error=str(e))
        raise RuntimeError(f"openai call failed: {e}") from e


def complete_with_tools(messages: list[dict], tools: list[dict], *, case_id: str, actor: str,
                        max_tokens: int = 2048) -> dict:
    """Multi-turn, tool-calling variant of `complete`. `messages` is the
    FULL conversation so far (system + prior turns + tool results) — the
    caller owns the loop and appends this call's return value plus any tool
    results before calling again. Returns the raw assistant turn as
    {"role": "assistant", "content": str|None, "tool_calls": [...]|None} —
    never raises for a model that chose not to call a tool (content-only is
    valid), only for actual call failures (missing SDK/key, network, etc.),
    exactly like `complete`."""
    model = _model()
    request = {"model": model, "max_tokens": max_tokens, "messages": messages, "tools": tools}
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
        _log_call(case_id=case_id, actor=actor, request=request, response=turn)
        return turn
    except Exception as e:
        _log_call(case_id=case_id, actor=actor, request=request, error=str(e))
        raise RuntimeError(f"openai call failed: {e}") from e
