"""llm_client.py — the one shared LLM call wrapper for backend/agents/*.
Uses the OpenAI SDK: this repo's .env carries OPENAI_API_KEY / OPENAI_BASE_URL
/ OPENAI_MODEL, not Anthropic credentials, and the OpenAI client reads all
three from the environment automatically (no explicit key/base_url plumbing
needed here). agent_intent.py and agent_chat.py both call through this
instead of each reimplementing the client-construction boilerplate — and any
future sub-agent that gains a real LLM call (suba_tie, agent_recon's wake,
a later p4 agent) should too, rather than starting a second log.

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


def _log_call(*, case_id: str, actor: str, model: str, system: str, user: str,
              max_tokens: int, response: str | None = None, error: str | None = None) -> None:
    row = {
        "ts": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="milliseconds"),
        "actor": actor,
        "request": {"model": model, "max_tokens": max_tokens,
                    "messages": [{"role": "system", "content": system},
                                {"role": "user", "content": user}]},
        "response": response, "error": error,
    }
    try:
        log_path = _session_dir(case_id) / "llm_calls.jsonl"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a") as f:
            f.write(json.dumps(row) + "\n")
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


def complete(system: str, user: str, *, case_id: str, actor: str, max_tokens: int = 1024) -> str:
    """One single-turn OpenAI chat-completion call, logged to
    `<case_id>`'s active session under `actor`'s name. Always raises
    RuntimeError on any failure (missing SDK, missing/bad API key, network,
    rate limit) so callers only ever need to catch one type to decide how
    to degrade."""
    _load_env()
    try:
        import openai
    except ImportError as e:  # pragma: no cover
        raise RuntimeError("openai SDK not installed. `pip install openai`.") from e

    model = _model()
    try:
        client = openai.OpenAI()  # reads OPENAI_API_KEY / OPENAI_BASE_URL
        resp = client.chat.completions.create(
            model=model,
            max_tokens=max_tokens,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        )
        text = resp.choices[0].message.content or ""
        _log_call(case_id=case_id, actor=actor, model=model, system=system, user=user,
                  max_tokens=max_tokens, response=text)
        return text
    except Exception as e:
        _log_call(case_id=case_id, actor=actor, model=model, system=system, user=user,
                  max_tokens=max_tokens, error=str(e))
        raise RuntimeError(f"openai call failed: {e}") from e
