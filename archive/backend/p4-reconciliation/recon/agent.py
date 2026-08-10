"""Sub-R — the second (and last) LLM judgment point: what does a residual
discrepancy *mean*, and does a human need to be asked (p4-spec.md §6). Three
backends, same shape as p3's Sub-C agent.py, extended with a tool-call turn
loop — Sub-C was single-shot prompt -> outcome map; Sub-R interleaves tool
calls (harness.call_tool) before its final flat map.

`ai`/`openai` implement a real multi-turn tool-use loop but are **not yet
exercised against a live API** in this build (p4-task.md's precondition,
matching p3's own "wired but not run" note) — the heuristic backend is what
every test exercises, mechanically driven by §5's own detector_hits and the
`find_amount` tool rather than a hardcoded fixture lookup, so (unlike p3's
label-keyword table) it produces a real answer for any case's clusters.
"""

from __future__ import annotations

import json
import os
import socket
import time
import urllib.error
import urllib.request
from typing import Optional

from . import harness
from .tools import ToolContext, ToolError

_SYSTEM = """You interpret reconciliation exceptions in an accounting case. \
Each exception is a residual discrepancy between two sources that a prior tie \
check flagged as needing interpretation — no deterministic detector could \
auto-explain it. You have five read-only tools: get_tie_results(tie_id), \
drill(transaction_id), find_amount(amount, tolerance, dims_scope), \
compare(lhs, rhs, align_on, tolerance_policy), get_fact(transaction_id). Use \
them to investigate before answering — never guess a value you have not \
looked up.

For every exception_id in the given focus, resolve it to ONE outcome object: \
{"resolution": "explained" or null, "flag_type": null | "conflict" | \
"requires_more_information" | "other", "flag_description": <plain-English \
detail, or null exactly when flag_type is null>, "client_question": <a \
question a human accountant would ask the client, non-null only when \
flag_type is "requires_more_information">, "evidence": [<short strings \
naming the tool calls that informed this outcome>]}.

Rules:
- resolution "explained" requires flag_type null, and vice versa.
- "requires_more_information": you cannot resolve it without a client fact —
  draft the exact question.
- "conflict": more than one explanation is plausible and material.
- "other": you investigated and found nothing — a genuine unexplained gap.
- evidence must name tools you actually called this turn.

When you are done investigating and ready to answer, return ONLY a JSON
object: {"<exception_id>": <outcome object>, ...} — one key per exception_id
in the given focus, no more, no fewer. Until then, use tools."""

_TOOL_SCHEMAS = [
    {"name": "get_tie_results", "description": "Full tie summary + instances for a tie_id.",
     "input_schema": {"type": "object", "properties": {"tie_id": {"type": "string"}}, "required": ["tie_id"]}},
    {"name": "drill", "description": "Derivation-graph children of a transaction_id, if any.",
     "input_schema": {"type": "object", "properties": {"transaction_id": {"type": "string"}}, "required": ["transaction_id"]}},
    {"name": "find_amount", "description": "Facts whose value is within tolerance of amount, optionally scoped by dims.",
     "input_schema": {"type": "object", "properties": {
         "amount": {"type": "number"}, "tolerance": {"type": "number"},
         "dims_scope": {"type": "object"}}, "required": ["amount"]}},
    {"name": "compare", "description": "Ad-hoc tie run between two measure specs.",
     "input_schema": {"type": "object", "properties": {
         "lhs": {"type": "object"}, "rhs": {"type": "object"},
         "align_on": {"type": "array", "items": {"type": "string"}},
         "tolerance_policy": {"type": "string"}}, "required": ["lhs", "rhs", "align_on"]}},
    {"name": "get_fact", "description": "Full fact row for a transaction_id.",
     "input_schema": {"type": "object", "properties": {"transaction_id": {"type": "string"}}, "required": ["transaction_id"]}},
]


def run_agent(packet, focus_exception_ids: list[str], ctx: ToolContext, *, backend: str = "ai",
              capture: Optional[dict] = None, call_log: Optional[list[dict]] = None) -> dict:
    """One or more turns (tool calls interleaved) until a final flat outcome
    map is returned. `call_log`, if passed, accumulates every tool call this
    session makes — the harness's evidence-validation record."""
    call_log = call_log if call_log is not None else []
    focus = {e["exception_id"]: e for e in packet.cluster["exceptions"] if e["exception_id"] in set(focus_exception_ids)}

    if capture is not None:
        capture["llm_in"] = _build_llm_input(packet, focus)

    if backend == "heuristic":
        output, raw = heuristic_agent(packet, focus, ctx, call_log)
    elif backend == "ai":
        output, raw = ai_agent(packet, focus, ctx, call_log)
    elif backend == "openai":
        output, raw = openai_agent(packet, focus, ctx, call_log)
    else:
        raise ValueError(f"unknown backend: {backend!r}")

    if capture is not None:
        capture["llm_out"] = raw
    return output


def _build_llm_input(packet, focus: dict) -> dict:
    return {
        "system": _SYSTEM,
        "user": json.dumps({
            "sub_agent_id": packet.sub_agent_id, "case": packet.case, "outlets": packet.outlets,
            "cluster": {"cluster_id": packet.cluster["cluster_id"], "exceptions": list(focus.values())},
            "tie_context": packet.tie_context, "coverage_context": packet.coverage_context,
        }, indent=2),
    }


def _strip_fence(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("```", 2)[1]
        text = text[4:] if text.lower().startswith("json") else text
    return text.strip()


def _parse_output(text: str) -> dict:
    data = json.loads(_strip_fence(text))
    return data if isinstance(data, dict) else {}


# ---------------------------------------------------------------------------
# Heuristic backend — deterministic, no network; drives itself off §5's own
# detector_hits and the find_amount tool, not a hardcoded fixture table.
# ---------------------------------------------------------------------------

def heuristic_agent(packet, focus: dict, ctx: ToolContext, call_log: list[dict]) -> tuple[dict, None]:
    output: dict = {}
    for exception_id, exc in focus.items():
        try:
            harness.call_tool(ctx, "get_tie_results", {"tie_id": exc["tie_id"]}, call_log)
        except ToolError:
            pass

        weak_hits = [h for h in exc.get("detector_hits", []) if h["confidence"] in ("medium", "low")]
        if weak_hits:
            hit = weak_hits[0]
            output[exception_id] = {
                "resolution": "explained", "flag_type": None,
                "flag_description": f"{hit['detector']}: {hit['evidence']}",
                "client_question": None,
                "evidence": [f"get_tie_results({exc['tie_id']})", hit["evidence"]],
            }
            continue

        diff = exc.get("diff")
        if diff is None:
            # one_sided: no counterpart at all on the other side — there is
            # no diff to search for. Do NOT default to 0.0 (that spuriously
            # matches any unrelated near-zero fact via find_amount).
            missing_side = "lhs" if not exc["isolated_to"]["lhs_ids"] else "rhs"
            output[exception_id] = {
                "resolution": None, "flag_type": "requires_more_information",
                "flag_description": f"no {missing_side} counterpart at all for tie {exc['tie_id']} at {exc.get('dims')}",
                "client_question": (
                    f"We could not find a matching figure on the {missing_side} side of tie "
                    f"{exc['tie_id']} for {exc.get('dims')}. Was this period's source data captured?"
                ),
                "evidence": [f"get_tie_results({exc['tie_id']})"],
            }
            continue

        try:
            found = harness.call_tool(ctx, "find_amount", {"amount": diff, "tolerance": 0.01}, call_log)
        except ToolError:
            found = {"matches": []}

        if found["matches"]:
            m = found["matches"][0]
            output[exception_id] = {
                "resolution": "explained", "flag_type": None,
                "flag_description": f"diff {diff:.2f} matches {m['source_file_name']}::{m['source_infile_path']}",
                "client_question": None,
                "evidence": [f"get_tie_results({exc['tie_id']})", f"find_amount({diff:.2f})"],
            }
        else:
            dims = exc.get("dims", {})
            output[exception_id] = {
                "resolution": None, "flag_type": "requires_more_information",
                "flag_description": f"no explanation found for diff {diff:.2f} on tie {exc['tie_id']}",
                "client_question": (
                    f"There is an unexplained difference of {abs(diff):.2f} on tie {exc['tie_id']} "
                    f"for {dims}. Can you help confirm the source of this difference?"
                ),
                "evidence": [f"get_tie_results({exc['tie_id']})", f"find_amount({diff:.2f})"],
            }
    return output, None


# ---------------------------------------------------------------------------
# AI backend (Anthropic) — real multi-turn tool-use loop, not yet exercised
# live in this build (p4-task.md precondition).
# ---------------------------------------------------------------------------

def _anthropic_model() -> str:
    return os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-6")


def ai_agent(packet, focus: dict, ctx: ToolContext, call_log: list[dict]) -> tuple[dict, list]:  # pragma: no cover
    try:
        import anthropic
    except ImportError as e:
        raise RuntimeError(
            "anthropic SDK not installed. `pip install anthropic`, or run with "
            "backend='heuristic' for local testing without the API."
        ) from e

    client = anthropic.Anthropic()
    messages = [{"role": "user", "content": _build_llm_input(packet, focus)["user"]}]
    raw_turns = []
    max_tool_turns = 8

    for _ in range(max_tool_turns):
        msg = client.messages.create(
            model=_anthropic_model(), max_tokens=4096, system=_SYSTEM,
            tools=_TOOL_SCHEMAS, messages=messages,
        )
        raw_turns.append([b.model_dump() if hasattr(b, "model_dump") else str(b) for b in msg.content])

        if msg.stop_reason != "tool_use":
            text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
            return _parse_output(text), raw_turns

        messages.append({"role": "assistant", "content": msg.content})
        tool_results = []
        for block in msg.content:
            if getattr(block, "type", "") != "tool_use":
                continue
            try:
                result = harness.call_tool(ctx, block.name, block.input, call_log)
                tool_results.append({"type": "tool_result", "tool_use_id": block.id,
                                      "content": json.dumps(result)})
            except ToolError as e:
                tool_results.append({"type": "tool_result", "tool_use_id": block.id,
                                      "content": json.dumps({"error": str(e)}), "is_error": True})
        messages.append({"role": "user", "content": tool_results})

    raise RuntimeError(f"ai backend exceeded {max_tool_turns} tool-use turns without a final answer")


# ---------------------------------------------------------------------------
# OpenAI-compatible backend — same tool-loop shape, function-calling API.
# ---------------------------------------------------------------------------

def _openai_cfg() -> tuple[str, Optional[str], str]:
    base = os.environ.get("OPENAI_BASE_URL", "https://api.ilmu.ai/v1")
    key = os.environ.get("OPENAI_API_KEY") or os.environ.get("ILMU_API_KEY")
    model = os.environ.get("OPENAI_MODEL", "ilmu-glm-5.1")
    return base, key, model


def openai_agent(packet, focus: dict, ctx: ToolContext, call_log: list[dict]) -> tuple[dict, list]:  # pragma: no cover
    base_url, api_key, model = _openai_cfg()
    if not api_key:
        raise RuntimeError(
            "no API key: set OPENAI_API_KEY (or ILMU_API_KEY) in .env or the environment. "
            "Or run with backend='heuristic' for no-key local testing."
        )
    tools_payload = [{"type": "function", "function": {
        "name": t["name"], "description": t["description"], "parameters": t["input_schema"]}}
        for t in _TOOL_SCHEMAS]
    messages = [
        {"role": "system", "content": _SYSTEM},
        {"role": "user", "content": _build_llm_input(packet, focus)["user"]},
    ]
    raw_turns = []
    max_tool_turns = 8

    for _ in range(max_tool_turns):
        body = _openai_call(base_url, api_key, model, messages, tools_payload)
        raw_turns.append(body)
        choice = body["choices"][0]["message"]
        tool_calls = choice.get("tool_calls")

        if not tool_calls:
            return _parse_output(choice.get("content", "")), raw_turns

        messages.append(choice)
        for call in tool_calls:
            name = call["function"]["name"]
            args = json.loads(call["function"]["arguments"] or "{}")
            try:
                result = harness.call_tool(ctx, name, args, call_log)
                content = json.dumps(result)
            except ToolError as e:
                content = json.dumps({"error": str(e)})
            messages.append({"role": "tool", "tool_call_id": call["id"], "content": content})

    raise RuntimeError(f"openai backend exceeded {max_tool_turns} tool-use turns without a final answer")


def _openai_call(base_url: str, api_key: str, model: str, messages: list, tools_payload: list) -> dict:
    payload = {"model": model, "messages": messages, "tools": tools_payload, "temperature": 0}
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    timeout = float(os.environ.get("OPENAI_TIMEOUT", "300"))
    retries = int(os.environ.get("OPENAI_RETRIES", "6"))
    base = float(os.environ.get("OPENAI_BACKOFF_BASE", "2"))
    backoff_cap = float(os.environ.get("OPENAI_BACKOFF_CAP", "60"))
    last_err = None
    for attempt in range(retries + 1):
        retry_after = None
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode())
        except (TimeoutError, socket.timeout, urllib.error.URLError) as e:
            last_err = e
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504):
                last_err = e
                ra = e.headers.get("Retry-After") if e.headers else None
                if ra and str(ra).strip().isdigit():
                    retry_after = float(ra)
            else:
                raise
        if attempt == retries:
            break
        delay = retry_after if retry_after is not None else min(base ** (attempt + 1), backoff_cap)
        time.sleep(delay)
    raise RuntimeError(f"openai backend failed after {retries + 1} attempt(s) (timeout={timeout}s): {last_err}")
