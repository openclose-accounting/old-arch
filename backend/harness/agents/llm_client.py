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


# `actor` is the calling MODULE; `by_entity` is the domain-checked identity the
# database accepts (`entity_ref`). They are not the same alphabet, and writing the
# former into the latter is why every append below used to fail. Same translation
# `store/project.py::_ENTITY_OF` already does for `produced_by` — kept as a second
# table only because that one maps pipeline producers and this one maps LLM callers;
# the overlapping entries must agree.
_ENTITY_OF = {
    "agent_recon": "agent-recon",
    "agent_recon_batch": "agent-recon",
    "suba_tie_ai": "subA-recon",
    "suba_tie": "subA-recon",
    "suba_crosstie": "subA-crosstie",
    "critic": "critic",
    "intent-classifier": "intent-classifier",
    "orchestrator": "orchestrator",
    # Not an agent — a utility call that names a session. `system` is what
    # `run.py::_maybe_title_session` already writes the session row under, so the
    # audit log agrees with the record it produced.
    "title-generator": "system",
}

_SINK_BROKEN = False


def _usage_of(resp) -> dict:
    """`usage` is NOT NULL, and it is the column the whole rate-limit question is
    answered from — without it, "where did the tokens go" needs the prompts
    re-tokenised by hand. Absent on a failed call, `{}` rather than null."""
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
    """Build the row in the shape `llm_calls` actually has.

    It used to be `{ts, actor, request, response, error}` — none of which are
    columns except `request` and `response`. Every append raised
    `StoreError: llm_calls: no such column(s) actor, error, ts`, and the
    `except Exception: pass` below turned that into silence, so on Postgres this
    log had never recorded a single call. Debugging a turn meant reconstructing
    the model's tool calls from the activity feed and inference.

    `case_id` stays required but is not part of the row: the sink is wired per case
    by the orch, which scopes the append itself. It is kept in the signature so no
    call site can log anonymously (see the module docstring), and so that a process
    handling two cases has to confront the fact that AUDIT_SINK is one global bound
    to one of them. `thread` is added by the sink for the same reason inverted —
    only the orch knows which thread a call belongs to.
    """
    global _SINK_BROKEN
    if AUDIT_SINK is None:
        return  # unwired (a direct library call, not an orch run) — nothing to log to
    row = {
        "created_at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="milliseconds"),
        "by_entity": _ENTITY_OF.get(actor, actor),
        "model": model,
        "request": request,
        # NOT NULL, so a failure is recorded AS the response rather than dropping the
        # row. A call that raised is exactly the one worth having in the log.
        "response": {"error": error} if error is not None else response,
        "usage": usage or {},
        "latency_ms": latency_ms,
        **(tags or {}),
    }
    try:
        AUDIT_SINK(row)
    except Exception as e:  # noqa: BLE001
        # Logging must never break the actual call — but it must not be INVISIBLE
        # either. Once per process: a broken sink is one bug, not one per call, and
        # a message on every call would bury the run it is describing.
        if not _SINK_BROKEN:
            _SINK_BROKEN = True
            print(f"[llm_client] audit sink is failing, LLM calls are NOT being "
                  f"logged: {type(e).__name__}: {e}", flush=True)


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

    `temperature`, when given, is passed straight through to the request —
    Phase 3 batches (`value_recon/batches.py`) call with `0` so the same
    batch replays identically (`recon-crux.md` § 5). `tags` is merged into
    the audit row rather than the request: `relationship_id`/`run`/`batch`
    are `llm_calls` columns (`table2.md`), not part of what was asked of the
    model.
    """
    model = _model()
    request = {"model": model, "max_tokens": max_tokens, "messages": messages, "tools": tools}
    if temperature is not None:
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
