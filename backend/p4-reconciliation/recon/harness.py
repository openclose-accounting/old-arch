"""§6 Sub-R Harness — assemble / validate / completion-check / turn-cap /
persist (p4-spec.md §6 step 4), ported from p3's Sub-C harness and re-keyed
to exception_ids (p4-design.md's porting map). Two things p3's harness never
needed: mediating tool calls (validating arguments against case scope before
execution, logging every call) and validating that an outcome's `evidence`
cites tools the harness actually ran this session.
"""

from __future__ import annotations

import dataclasses
import datetime as _dt
import json
from pathlib import Path
from typing import Optional

from .tools import TOOLS, ToolContext, ToolError

_FLAG_VOCAB = {None, "conflict", "requires_more_information", "other"}


# ---------------------------------------------------------------------------
# Scope / ledger
# ---------------------------------------------------------------------------

def derive_scope(exception_ids: list[str]) -> dict[str, str]:
    return {eid: "pending" for eid in exception_ids}


# ---------------------------------------------------------------------------
# Tool mediation
# ---------------------------------------------------------------------------

def call_tool(ctx: ToolContext, tool_name: str, args: dict, call_log: list[dict]) -> dict:
    """Validates the tool exists and its arguments are well-formed (each tool
    function itself raises ToolError for out-of-scope ids), executes it, and
    appends {"tool", "args", "ok", "result_or_error"} to call_log — the record
    evidence validation checks against."""
    fn = TOOLS.get(tool_name)
    if fn is None:
        entry = {"tool": tool_name, "args": args, "ok": False, "error": f"unknown tool {tool_name!r}"}
        call_log.append(entry)
        raise ToolError(entry["error"])
    try:
        result = fn(ctx, **args)
        call_log.append({"tool": tool_name, "args": args, "ok": True})
        return result
    except ToolError as e:
        call_log.append({"tool": tool_name, "args": args, "ok": False, "error": str(e)})
        raise


# ---------------------------------------------------------------------------
# Validate
# ---------------------------------------------------------------------------

def validate_output(output: dict, scope_ledger: dict[str, str], call_log: list[dict]) -> tuple[dict, list[dict]]:
    """Returns (accepted, rejected) where rejected is [{"exception_id", "error"}, ...]."""
    accepted: dict = {}
    rejected: list[dict] = []
    called_tools = {c["tool"] for c in call_log if c.get("ok")}

    for exception_id, outcome in output.items():
        if exception_id not in scope_ledger:
            rejected.append({"exception_id": exception_id, "error": "exception_id outside dispatch scope"})
            continue
        if not isinstance(outcome, dict):
            rejected.append({"exception_id": exception_id, "error": "outcome is not an object"})
            continue

        resolution = outcome.get("resolution")
        flag_type = outcome.get("flag_type")
        flag_description = outcome.get("flag_description")
        client_question = outcome.get("client_question")
        evidence = outcome.get("evidence") or []

        if resolution not in (None, "explained"):
            rejected.append({"exception_id": exception_id, "error": f"resolution {resolution!r} not in (None, 'explained')"})
            continue
        if flag_type not in _FLAG_VOCAB:
            rejected.append({"exception_id": exception_id, "error": f"flag_type {flag_type!r} not in {sorted(str(f) for f in _FLAG_VOCAB)}"})
            continue
        if (resolution == "explained") != (flag_type is None):
            rejected.append({"exception_id": exception_id, "error": "flag_type must be null iff resolution is 'explained'"})
            continue
        if flag_type is not None and flag_description is None:
            rejected.append({"exception_id": exception_id, "error": "flag_description required when flag_type is set"})
            continue
        # No constraint the other way: resolution="explained" (flag_type null)
        # may still carry a plain-English flag_description explaining why —
        # only a *flag* strictly requires one.
        if client_question is not None and flag_type != "requires_more_information":
            rejected.append({"exception_id": exception_id, "error": "client_question must be null unless flag_type is 'requires_more_information'"})
            continue
        if flag_type == "requires_more_information" and not client_question:
            rejected.append({"exception_id": exception_id, "error": "client_question required when flag_type is 'requires_more_information'"})
            continue

        bad_evidence = [e for e in evidence if not any(tool in e for tool in called_tools)]
        if evidence and bad_evidence:
            rejected.append({"exception_id": exception_id,
                              "error": f"evidence cites a tool never called this session: {bad_evidence!r}"})
            continue

        accepted[exception_id] = {
            "resolution": resolution, "flag_type": flag_type, "flag_description": flag_description,
            "client_question": client_question, "evidence": evidence,
        }
    return accepted, rejected


def mark_resolved(scope_ledger: dict[str, str], accepted: dict) -> None:
    for exception_id in accepted:
        scope_ledger[exception_id] = "resolved"


# ---------------------------------------------------------------------------
# Completion check + cap
# ---------------------------------------------------------------------------

def completion_check(scope_ledger: dict[str, str]) -> list[str]:
    return [eid for eid, status in scope_ledger.items() if status == "pending"]


def cap_hit(turn: int, max_turns: int) -> bool:
    return turn >= max_turns


def force_flag_remaining(missing_ids: list[str]) -> dict:
    return {
        eid: {"resolution": None, "flag_type": "other", "flag_description": "turn cap hit",
              "client_question": None, "evidence": []}
        for eid in missing_ids
    }


# ---------------------------------------------------------------------------
# Completion report
# ---------------------------------------------------------------------------

def build_report(agent_id: str, scope_ledger: dict[str, str], turns: int,
                  all_outcomes: dict[str, dict], forced: bool) -> dict:
    resolved = [eid for eid, o in all_outcomes.items() if o.get("resolution") == "explained"]
    flagged = [eid for eid, o in all_outcomes.items() if o.get("flag_type") is not None]
    escalated = [eid for eid, o in all_outcomes.items() if o.get("flag_type") == "requires_more_information"]
    return {
        "agent_id": agent_id,
        "status": "force_flagged" if forced else "complete",
        "assigned": len(scope_ledger),
        "turns": turns,
        "resolved": resolved,
        "flagged": flagged,
        "client_questions_raised": escalated,
        "unresolved": completion_check(scope_ledger),
    }


# ---------------------------------------------------------------------------
# Persist
# ---------------------------------------------------------------------------

def persist_run(run_dir: Path, dispatch_packet: dict, transcript: list[dict],
                 llm_in: list, llm_out: list, report: dict) -> None:
    run_dir.mkdir(parents=True, exist_ok=True)
    _write(run_dir / "1_dispatch.json", dispatch_packet)
    _write(run_dir / "2_transcript.json", transcript)
    _write(run_dir / "2.1_llm_in.json", llm_in)
    _write(run_dir / "2.2_llm_out.json", llm_out)
    _write(run_dir / "3_report.json", report)


def _write(path: Path, obj) -> None:
    path.write_text(json.dumps(_asdict(obj), indent=2))


def _asdict(obj):
    if dataclasses.is_dataclass(obj):
        return dataclasses.asdict(obj)
    if isinstance(obj, dict):
        return {k: _asdict(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_asdict(x) for x in obj]
    return obj


def now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")
