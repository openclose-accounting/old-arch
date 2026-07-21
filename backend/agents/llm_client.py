"""llm_client.py — the one shared LLM call wrapper for backend/agents/*.
Uses the OpenAI SDK: this repo's .env carries OPENAI_API_KEY / OPENAI_BASE_URL
/ OPENAI_MODEL, not Anthropic credentials, and the OpenAI client reads all
three from the environment automatically (no explicit key/base_url plumbing
needed here). agent_intent.py and agent_chat.py both call through `complete`;
suba_tie_ai.py and agent_recon.wake() call through `complete_with_tools` —
any future sub-agent that gains a real LLM call should too, rather than
starting a second log or a second client construction.

Every call is logged into the CALLING session's own
cases/<id>/sessions/session-<n>/llm_calls.jsonl — one file per session, every
agent/actor appending to the same log, mirroring the llm_in/llm_out capture
convention docs/p3-recon/p3-recon-spec.md already specifies per-artifact
(§4.1), just consolidated per-session instead of split across work/ dirs.
`case_id` and `actor` are required, not optional, precisely so nothing calls
through here anonymously — every row in that log is attributable.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "client-api"))
from clientapi.recon_session import _session_dir  # noqa: E402

_ENV_LOADED = False


def _log_call(*, case_id: str, actor: str, request: dict,
              response=None, error: str | None = None) -> None:
    row = {
        "ts": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="milliseconds"),
        "actor": actor, "request": request, "response": response, "error": error,
    }
    try:
        log_path = _session_dir(case_id) / "llm_calls.jsonl"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a") as f:
            f.write(json.dumps(row, default=str) + "\n")
    except OSError:
        pass  # logging must never break the actual call


def _load_env() -> None:
    """Same tiny loader every other subproject carries (e.g.
    p4-reconciliation/recon/env.py) — no python-dotenv in this repo.
    setdefault so a real env var always wins over .env."""
    global _ENV_LOADED
    if _ENV_LOADED:
        return
    _ENV_LOADED = True
    env_path = Path(__file__).resolve().parents[2] / ".env"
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
        resp = client.chat.completions.create(**request)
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
        resp = client.chat.completions.create(**request)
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
