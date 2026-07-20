"""llm_client.py — the one shared LLM call wrapper for backend/agents/*.
Uses the OpenAI SDK: this repo's .env carries OPENAI_API_KEY / OPENAI_BASE_URL
/ OPENAI_MODEL, not Anthropic credentials, and the OpenAI client reads all
three from the environment automatically (no explicit key/base_url plumbing
needed here). agent_intent.py and agent_chat.py both call through this
instead of each reimplementing the client-construction boilerplate.
"""

from __future__ import annotations

import os
from pathlib import Path

_ENV_LOADED = False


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


def complete(system: str, user: str, *, max_tokens: int = 1024) -> str:
    """One single-turn OpenAI chat-completion call. Always raises
    RuntimeError on any failure (missing SDK, missing/bad API key, network,
    rate limit) so callers only ever need to catch one type to decide how
    to degrade."""
    _load_env()
    try:
        import openai
    except ImportError as e:  # pragma: no cover
        raise RuntimeError("openai SDK not installed. `pip install openai`.") from e

    try:
        client = openai.OpenAI()  # reads OPENAI_API_KEY / OPENAI_BASE_URL
        resp = client.chat.completions.create(
            model=_model(),
            max_tokens=max_tokens,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        )
        return resp.choices[0].message.content or ""
    except Exception as e:
        raise RuntimeError(f"openai call failed: {e}") from e
