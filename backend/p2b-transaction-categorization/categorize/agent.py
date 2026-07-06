"""Sub-Agent A — 100% of the categorization thinking, 0% of the writing.

Three backends, mirroring p1-sheet-extractor/sheet_extractor/part2_snapshot.py's
ai/openai backend pattern (this module additionally keeps a heuristic backend,
unlike p1's):
  - ai_agent        : Claude API (Anthropic SDK).
  - openai_agent     : any OpenAI-compatible Chat Completions endpoint, stdlib
                       urllib only.
  - heuristic_agent : deterministic, no network — implements the worked
                       example's patterns so tests never need an API key.

Every call returns (output_map, memory_out). output_map's values are the
uniform {position, flag_type, flag_description} object (p2b-spec.md
§Sub-Agent A Output Format). Sub-A never receives amounts — only labels via
shape.json and this module's `focus` dicts.
"""

from __future__ import annotations

import json
import os
import socket
import time
import urllib.error
import urllib.request
from typing import Optional

from .harness import paths_in_focus


def run_agent(session, focus: dict, memory_in: str, *, backend: str = "ai",
              capture: Optional[dict] = None) -> tuple[dict, Optional[str]]:
    """Every call returns (output_map, memory_out). If `capture` is passed, it's
    filled in-place with {"llm_in": {"system", "user"}, "llm_out": <raw text,
    or None for the heuristic backend, which never produces one>} — the exact
    prompt built for this turn and the model's unparsed response, for audit."""
    if capture is not None:
        capture["llm_in"] = build_llm_input(session, focus, memory_in)
    if backend == "heuristic":
        output, memory_out, raw = heuristic_agent(session, focus, memory_in)
    elif backend == "ai":
        output, memory_out, raw = ai_agent(session, focus, memory_in)
    elif backend == "openai":
        output, memory_out, raw = openai_agent(session, focus, memory_in)
    else:
        raise ValueError(f"unknown backend: {backend!r}")
    if capture is not None:
        capture["llm_out"] = raw
    return output, memory_out


def skim_sections(session, *, backend: str = "ai", capture: Optional[dict] = None) -> list[str]:
    """Large-shape skim pass: Sub-A marks which top-level sections of its
    assigned sheet are relevant. heuristic default: everything (mike-a never
    exercises a real relevance judgment here; keep it simple per task doc).

    `capture`, if passed, is filled the same way as run_agent's: {"llm_in",
    "llm_out"} — the prompt is built regardless of backend so it's visible even
    when the heuristic stand-in never sends it anywhere."""
    sheet_tree = (session.assembled_context["shape"].get("tree") or {}).get(
        session.assembled_context["sheet"]) or {}
    prompt = (
        f"List the top-level section keys under sheet {session.assembled_context['sheet']!r} "
        f"that are relevant to categorization. Sections: {list(sheet_tree.keys())}. "
        "Respond with ONLY a JSON array of section-key strings, no prose."
    )
    if capture is not None:
        capture["llm_in"] = {"system": None, "user": prompt}
    if backend == "heuristic":
        if capture is not None:
            capture["llm_out"] = None
        return list(sheet_tree.keys())
    if backend in ("ai", "openai"):
        text = _call_text(prompt, backend)
        if capture is not None:
            capture["llm_out"] = text
        try:
            return json.loads(_strip_fence(text))
        except (json.JSONDecodeError, TypeError):
            return list(sheet_tree.keys())
    raise ValueError(f"unknown backend: {backend!r}")


# ---------------------------------------------------------------------------
# Shared prompt building
# ---------------------------------------------------------------------------

_SYSTEM = """You categorize tax transactions by LABEL ONLY — you are never given, \
and must never infer, a dollar amount. You are given a slice of a client's \
transaction shape (labels only) for one sheet, the full Position Registry, \
client/user notes, and your own working memory from a prior turn.

For every transaction in the given focus, resolve it to ONE uniform outcome \
object: {"position": <dot-path from the registry, or null>, "flag_type": \
<null, "conflict", "requires_more_information", or "other">, \
"flag_description": <plain-English detail, or null exactly when flag_type is \
null>}.

Rules:
- Parent grouping is a strong signal: if a section name suggests a category \
(e.g. RENTAL_PROPERTY_EXPENSES), every child in that group is presumptively \
that category's expenses unless there's a concrete reason to deviate (a \
client note flags a personal/business split, a capital-expenditure signal, \
etc).
- flag_type "conflict": more than one registry position is defensible.
- flag_type "requires_more_information": a missing client fact would settle \
it (e.g. an unconfirmed personal/business split noted in client_notes).
- flag_type "other": nothing in the ENTIRE registry fits — a genuine taxonomy \
gap. Do not invent a new registry leaf.
- A computed total/subtotal row (per orchestrator_instructions) is a CLEAN \
skip: {"position": null, "flag_type": null, "flag_description": null}.
- Never read or infer a value — you only ever see labels.

Return ONLY a JSON object: {"memory": <updated working-memory markdown text, \
or null if unchanged>, "output": {"<source_infile_path>": <outcome object>, \
...}} — one key per transaction in the given focus, no wildcard/prefix keys \
even when a whole group shares one outcome object."""


def _build_prompt(session, focus: dict, memory_in: str) -> str:
    ctx = session.assembled_context
    return json.dumps({
        "sheet": ctx["sheet"],
        "position_registry": ctx["registry_text"],
        "orchestrator_instructions": ctx["orchestrator_instructions"],
        "client_notes": ctx["client_notes"],
        "user_notes": ctx["user_notes"],
        "working_memory": memory_in or "",
        "focus": focus,
    }, indent=2)


def build_llm_input(session, focus: dict, memory_in: str) -> dict:
    """The exact system + user content sent to (or, for the heuristic backend,
    that would be sent to) the model for one turn — built the same way
    regardless of backend so it's inspectable even without a real API call."""
    return {"system": _SYSTEM, "user": _build_prompt(session, focus, memory_in)}


def _strip_fence(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("```", 2)[1]
        text = text[4:] if text.lower().startswith("json") else text
    return text.strip()


def _parse_envelope(text: str) -> tuple[dict, Optional[str]]:
    data = json.loads(_strip_fence(text))
    return data.get("output") or {}, data.get("memory")


# ---------------------------------------------------------------------------
# AI backend (Anthropic)
# ---------------------------------------------------------------------------

def _anthropic_model() -> str:
    return os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-6")


def ai_agent(session, focus: dict, memory_in: str) -> tuple[dict, Optional[str], str]:
    try:
        import anthropic
    except ImportError as e:  # pragma: no cover
        raise RuntimeError(
            "anthropic SDK not installed. `pip install anthropic`, or run with "
            "backend='heuristic' for local testing without the API."
        ) from e

    client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY
    msg = client.messages.create(
        model=_anthropic_model(),
        max_tokens=4096,
        system=_SYSTEM,
        messages=[{"role": "user", "content": _build_prompt(session, focus, memory_in)}],
    )
    text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
    output, memory_out = _parse_envelope(text)
    return output, memory_out, text


def _call_text(prompt: str, backend: str) -> str:
    """Used by skim_sections for the simpler single-string-out prompts."""
    if backend == "ai":
        import anthropic
        client = anthropic.Anthropic()
        msg = client.messages.create(
            model=_anthropic_model(), max_tokens=1024,
            messages=[{"role": "user", "content": prompt}],
        )
        return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
    base_url, api_key, model = _openai_cfg()
    if not api_key:
        raise RuntimeError("no API key: set OPENAI_API_KEY (or ILMU_API_KEY) in .env or the environment.")
    payload = {"model": model, "messages": [{"role": "user", "content": prompt}], "temperature": 0}
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=float(os.environ.get("OPENAI_TIMEOUT", "300"))) as resp:
        body = json.loads(resp.read().decode())
    return body["choices"][0]["message"]["content"]


# ---------------------------------------------------------------------------
# OpenAI-compatible backend
# ---------------------------------------------------------------------------

def _openai_cfg() -> tuple[str, Optional[str], str]:
    base = os.environ.get("OPENAI_BASE_URL", "https://api.ilmu.ai/v1")
    key = os.environ.get("OPENAI_API_KEY") or os.environ.get("ILMU_API_KEY")
    model = os.environ.get("OPENAI_MODEL", "ilmu-glm-5.1")
    return base, key, model


def openai_agent(session, focus: dict, memory_in: str) -> tuple[dict, Optional[str], str]:
    base_url, api_key, model = _openai_cfg()
    if not api_key:
        raise RuntimeError(
            "no API key: set OPENAI_API_KEY (or ILMU_API_KEY) in .env or the environment. "
            "Or run with backend='heuristic' for no-key local testing."
        )
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": _SYSTEM},
            {"role": "user", "content": _build_prompt(session, focus, memory_in)},
        ],
        "response_format": {"type": "json_object"},
        "temperature": 0,
    }
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    timeout = float(os.environ.get("OPENAI_TIMEOUT", "300"))
    retries = int(os.environ.get("OPENAI_RETRIES", "2"))
    last_err = None
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = json.loads(resp.read().decode())
            text = body["choices"][0]["message"]["content"]
            output, memory_out = _parse_envelope(text)
            return output, memory_out, text
        except (TimeoutError, socket.timeout, urllib.error.URLError) as e:
            last_err = e
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504):
                last_err = e
            else:
                raise
        time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"openai backend failed after {retries + 1} attempt(s) (timeout={timeout}s): {last_err}")


# ---------------------------------------------------------------------------
# Heuristic backend — deterministic, no network, used by every unit test
# ---------------------------------------------------------------------------

_LABEL_HINTS = [
    (("total",), None),  # handled specially — clean skip
    (("insurance",), "schedule_e.expenses.insurance"),
    (("propertytax", "property_tax", "taxes"), "schedule_e.expenses.taxes"),
    (("repair",), "schedule_e.expenses.repairs"),
    (("supplies",), "schedule_e.expenses.supplies"),
    (("depreciation",), "schedule_e.expenses.depreciation"),
    (("advertising",), "schedule_e.expenses.advertising"),
    (("legal",), "schedule_e.expenses.legal"),
    (("internet", "tv", "gas", "power", "electric", "water", "utilit"), "schedule_e.expenses.utilities"),
    (("rental_income", "real_estate"), "schedule_e.income.gross_rents"),
    (("social_security",), "form_1040.line_6a"),
]


def _guess_position(path: str, sheet: str) -> Optional[str]:
    norm = path.lower()
    for keywords, position in _LABEL_HINTS:
        if any(k in norm for k in keywords):
            return position
    if "rental_property_expenses" in norm:
        return "schedule_e.expenses.other"
    return None


def _is_total(path: str) -> bool:
    return path.split(".")[-1].lower() == "total" or "total" in path.lower().split(".")[-1]


def _note_for(path: str, session) -> Optional[dict]:
    """Client note whose applies_to matches this transaction — resolved by
    the caller passing an id-keyed lookup; heuristic works off scope_transactions
    order since it doesn't have position_map, so instead match by keyword in
    client_notes' info mentioning the path's leaf label."""
    leaf = path.split(".")[-1].lower()
    for note in session.assembled_context.get("client_notes", []):
        info = (note.get("info") or "").lower()
        if leaf.replace("_", " ") in info or leaf.lower() in info.replace(" ", "_").lower():
            return note
    return None


def heuristic_agent(session, focus: dict, memory_in: str) -> tuple[dict, Optional[str], None]:
    sheet = session.assembled_context["sheet"]
    paths = paths_in_focus(focus)
    output: dict = {}
    learned: list[str] = []

    for path in paths:
        if _is_total(path):
            output[path] = {"position": None, "flag_type": None, "flag_description": None}
            continue

        note = _note_for(path, session)
        guess = _guess_position(path, sheet)

        if note and any(kw in (note.get("info") or "").lower() for kw in ("split", "unconfirmed", "not confirmed")):
            output[path] = {
                "position": guess,
                "flag_type": "requires_more_information",
                "flag_description": note["info"],
            }
            learned.append(f"{path}: RESOLVED -> flag requires_more_information ({note['info']})")
            continue

        if guess is None:
            output[path] = {
                "position": None,
                "flag_type": "other",
                "flag_description": f"no registry leaf covers {path}",
            }
            learned.append(f"{path}: RESOLVED -> flag other (taxonomy gap)")
            continue

        # Clean matches aren't memory-worthy on their own — only exceptions
        # (flags) are worth a future-turn note. Keeps single-turn, all-clean
        # runs from writing a memory file at all.
        output[path] = {"position": guess, "flag_type": None, "flag_description": None}

    memory_out = None
    if learned:
        prior = memory_in or ""
        memory_out = (prior + ("\n" if prior else "") + "\n".join(learned)).strip()
    return output, memory_out, None  # deterministic, no network — no raw text form exists
