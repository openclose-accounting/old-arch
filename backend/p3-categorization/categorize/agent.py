"""Sub-C — the one judgment step: pattern -> measure (or a typed flag). Three
backends, ported from p2b's agent.py (ai/openai/heuristic plumbing is exactly
what p3 needs; only the prompt content and output shape change — p3-spec.md
§3, p3-design.md's porting map).

Sub-C never sees a value — only labels (templates/samples), structure
(dims_coverage), the registry, hints' evidence strings, and notes.
"""

from __future__ import annotations

import json
import os
import re
import socket
import time
import urllib.error
import urllib.request
from typing import Optional

from .registry import Registry


def run_agent(packet, focus_pattern_ids: list[str], *, backend: str = "ai",
              capture: Optional[dict] = None) -> dict:
    """One turn: propose an outcome for every pattern_id in focus. Returns a
    flat {pattern_id: {measure, flag_type, flag_description}} map — the
    harness validates before anything is trusted. `capture`, if passed, is
    filled with {"llm_in": {...}, "llm_out": <raw text or None>}."""
    focus_patterns = [p for p in packet.patterns if p["pattern_id"] in set(focus_pattern_ids)]
    focus_hints = [h for h in packet.repair_hints if h["pattern_id"] in set(focus_pattern_ids)]

    if capture is not None:
        capture["llm_in"] = build_llm_input(packet, focus_patterns, focus_hints)

    if backend == "heuristic":
        output, raw = heuristic_agent(packet, focus_patterns, focus_hints)
    elif backend == "ai":
        output, raw = ai_agent(packet, focus_patterns, focus_hints)
    elif backend == "openai":
        output, raw = openai_agent(packet, focus_patterns, focus_hints)
    else:
        raise ValueError(f"unknown backend: {backend!r}")

    if capture is not None:
        capture["llm_out"] = raw
    return output


# ---------------------------------------------------------------------------
# Shared prompt building
# ---------------------------------------------------------------------------

_SYSTEM = """You categorize accounting/tax patterns by LABEL ONLY — you are never \
given, and must never infer, a dollar amount. You are given one source file's \
full pattern list (every distinct label-shape in that file, folded from its \
individual transactions), that file's pre-computed junk-label hints, the full \
measure Registry, client/user notes, and case context.

For every pattern in the given focus, resolve it to ONE uniform outcome \
object: {"measure": <dot-path from the registry, or null>, "flag_type": \
<null, "conflict", "requires_more_information", or "other">, \
"flag_description": <plain-English detail, or null exactly when flag_type is \
null>}.

Rules:
- Siblings under one source_tab are a strong signal — patterns in the same \
tab/section are presumptively the same family of measure unless there's a \
concrete reason to deviate.
- A computed total/subtotal/difference row is a CLEAN skip: \
{"measure": null, "flag_type": null, "flag_description": null}.
- A junk-labeled pattern (opaque extraction artifact) with a hint attached: \
use the hint's evidence to resolve it in one pass if the evidence is \
convincing — don't reflexively flag it.
- flag_type "conflict": more than one registry measure is defensible.
- flag_type "requires_more_information": a missing client fact would settle \
it.
- flag_type "other": nothing in the registry fits — a genuine taxonomy gap — \
or a junk label with no hint and no plausible measure. Do not invent a new \
registry leaf.
- Never read or infer a value — you only ever see labels, structure, and \
code-produced evidence strings (which never contain raw amounts).

Return ONLY a JSON object: {"<pattern_id>": <outcome object>, ...} — one key \
per pattern_id in the given focus, no more, no fewer."""


def _build_prompt(packet, focus_patterns: list[dict], focus_hints: list[dict]) -> str:
    return json.dumps({
        "sub_agent_id": packet.sub_agent_id,
        "case": packet.case,
        "source_file_name": packet.source_file_name,
        "patterns": focus_patterns,
        "repair_hints": focus_hints,
        "registry": packet.registry_text,
        "client_notes": packet.client_notes,
        "user_notes": packet.user_notes,
    }, indent=2)


def build_llm_input(packet, focus_patterns: list[dict], focus_hints: list[dict]) -> dict:
    return {"system": _SYSTEM, "user": _build_prompt(packet, focus_patterns, focus_hints)}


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
# AI backend (Anthropic)
# ---------------------------------------------------------------------------

def _anthropic_model() -> str:
    return os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-6")


def ai_agent(packet, focus_patterns: list[dict], focus_hints: list[dict]) -> tuple[dict, str]:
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
        messages=[{"role": "user", "content": _build_prompt(packet, focus_patterns, focus_hints)}],
    )
    text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
    return _parse_output(text), text


# ---------------------------------------------------------------------------
# OpenAI-compatible backend
# ---------------------------------------------------------------------------

def _openai_cfg() -> tuple[str, Optional[str], str]:
    base = os.environ.get("OPENAI_BASE_URL", "https://api.ilmu.ai/v1")
    key = os.environ.get("OPENAI_API_KEY") or os.environ.get("ILMU_API_KEY")
    model = os.environ.get("OPENAI_MODEL", "ilmu-glm-5.1")
    return base, key, model


def openai_agent(packet, focus_patterns: list[dict], focus_hints: list[dict]) -> tuple[dict, str]:
    call_delay = float(os.environ.get("OPENAI_CALL_DELAY", "0"))
    if call_delay:
        time.sleep(call_delay)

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
            {"role": "user", "content": _build_prompt(packet, focus_patterns, focus_hints)},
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
    retries = int(os.environ.get("OPENAI_RETRIES", "6"))
    base = float(os.environ.get("OPENAI_BACKOFF_BASE", "2"))
    backoff_cap = float(os.environ.get("OPENAI_BACKOFF_CAP", "60"))
    last_err = None
    for attempt in range(retries + 1):
        retry_after = None
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = json.loads(resp.read().decode())
            text = body["choices"][0]["message"]["content"]
            return _parse_output(text), text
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
    raise RuntimeError(
        f"openai backend failed after {retries + 1} attempt(s) (timeout={timeout}s): {last_err}"
    )


# ---------------------------------------------------------------------------
# Heuristic backend — deterministic, no network, used by every unit test
# ---------------------------------------------------------------------------

_TOTAL_WORDS = ("total", "subtotal", "grand total", "difference", "bal b/f", "bal c/f",
                "balance_bf", "balance_cf", "year")

# (keywords, file-name substring or None for any file) -> measure
_LABEL_HINTS: list[tuple[tuple[str, ...], Optional[str], str]] = [
    # Sales Summary
    ("gross amount excl", "Sales-Summary", "sales.gross"),
    ("discount", "Sales-Summary", "sales.discounts"),
    ("net sales", "Sales-Summary", "sales.net"),
    ("charges", "Sales-Summary", "sales.service_charges"),
    ("tax", "Sales-Summary", "sales.tax_collected"),
    ("adj", "Sales-Summary", "sales.adjustments"),
    ("trans", "Sales-Summary", "stats.trans_count"),
    ("guest", "Sales-Summary", "stats.guest_count"),
    # Payment Analysis (tender awaiting settlement -> clearing.*)
    ("amex", "Payment-Analysis", "clearing.card.amex"),
    ("visa", "Payment-Analysis", "clearing.card.visa"),
    ("master", "Payment-Analysis", "clearing.card.master"),
    ("mydebit", "Payment-Analysis", "clearing.card.debit"),
    ("tng", "Payment-Analysis", "clearing.ewallet.tng"),
    ("grab", "Payment-Analysis", "clearing.ewallet.grab"),
    ("onlinetransfer", "Payment-Analysis", "clearing.online_transfer"),
    ("cv50", "Payment-Analysis", "clearing.voucher"),
    ("voucher", "Payment-Analysis", "clearing.voucher"),
    ("cash", "Payment-Analysis", "clearing.cash"),
    ("trans", "Payment-Analysis", "stats.trans_count"),
    # Cash In Hand
    ("bal b/f", "CASH-IN-HAND", "cash_on_hand.balance_bf"),
    ("bal c/f", "CASH-IN-HAND", "cash_on_hand.balance_cf"),
    ("cashier", "CASH-IN-HAND", "cash_on_hand.receipts"),
    ("bank in", "CASH-IN-HAND", "cash_on_hand.deposits_to_bank"),
    ("petty cash", "CASH-IN-HAND", "cash_on_hand.petty_cash_out"),
    # Credit Card Reconciliation (bank/settlement side)
    ("mbb", "RECONCILITION", "bank.deposits.cash"),
    ("amex", "RECONCILITION", "bank.settlements.card.amex"),
    ("visa", "RECONCILITION", "bank.settlements.card.visa"),
    ("master", "RECONCILITION", "bank.settlements.card.master"),
    ("dcard", "RECONCILITION", "bank.settlements.card.debit"),
    ("tng", "RECONCILITION", "bank.settlements.ewallet.tng"),
    # mike-a (tax mode)
    ("real estate", None, "schedule_e.income.gross_rents"),
    ("rental income", None, "schedule_e.income.gross_rents"),
    ("social_security", None, "form_1040.line_6a"),
    ("social security", None, "form_1040.line_6a"),
    ("internet", None, "schedule_e.expenses.utilities"),
    ("water", None, "schedule_e.expenses.utilities"),
    ("sewer", None, "schedule_e.expenses.utilities"),
    ("garbage", None, "schedule_e.expenses.utilities"),
    ("power", None, "schedule_e.expenses.utilities"),
    ("gas", None, "schedule_e.expenses.utilities"),
    ("lawn", None, "schedule_e.expenses.other"),
    ("cleaning", None, "schedule_e.expenses.other"),
    ("irrigation", None, "schedule_e.expenses.other"),
    ("other maint", None, "schedule_e.expenses.repairs"),
    ("repair", None, "schedule_e.expenses.repairs"),
    ("supplies", None, "schedule_e.expenses.supplies"),
    ("insurance", None, "schedule_e.expenses.insurance"),
    ("property tax", None, "schedule_e.expenses.taxes"),
]


def _is_total(template: str) -> bool:
    norm = template.lower()
    return any(w in norm for w in _TOTAL_WORDS)


def _guess_measure(label: str, source_file_name: str) -> Optional[str]:
    norm = re.sub(r"[^a-z0-9]+", " ", label.lower())
    for keywords, file_hint, measure in _LABEL_HINTS:
        if file_hint and file_hint not in source_file_name:
            continue
        kw = keywords if isinstance(keywords, tuple) else (keywords,)
        if any(k in norm for k in kw):
            return measure
    return None


def _hint_guess(pattern: dict, hints_by_id: dict, source_file_name: str) -> Optional[str]:
    hint = hints_by_id.get(pattern["pattern_id"])
    if not hint or hint.get("confidence") != "high":
        return None
    for hyp in hint.get("hypotheses", []):
        guess = _guess_measure(hyp["evidence"], source_file_name)
        if guess:
            return guess
    return None


def heuristic_agent(packet, focus_patterns: list[dict], focus_hints: list[dict]) -> tuple[dict, None]:
    hints_by_id = {h["pattern_id"]: h for h in focus_hints}
    output: dict = {}

    for p in focus_patterns:
        template = p["template"]
        pattern_id = p["pattern_id"]

        if _is_total(template) or "(uncaptured cells)" in template and template.rsplit(".", 1)[-1].startswith("col_"):
            output[pattern_id] = {"measure": None, "flag_type": None, "flag_description": None}
            continue

        guess = _guess_measure(template, packet.source_file_name)
        if guess is None:
            guess = _hint_guess(p, hints_by_id, packet.source_file_name)
            if guess is not None:
                output[pattern_id] = {"measure": guess, "flag_type": None, "flag_description": None}
                continue

        if guess is None:
            output[pattern_id] = {
                "measure": None, "flag_type": "other",
                "flag_description": f"no registry measure covers {template!r}",
            }
            continue

        output[pattern_id] = {"measure": guess, "flag_type": None, "flag_description": None}

    return output, None  # deterministic, no network — no raw text form exists
