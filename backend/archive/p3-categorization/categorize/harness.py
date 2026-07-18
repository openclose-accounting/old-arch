"""Sub-C Harness — assemble / validate / completion-check / turn-cap / persist
(p3-spec.md §3). Ported from p2b's harness.py, re-keyed to pattern_ids: the
ledger tracks patterns (not transaction_ids), scope comes from the dispatch
packet's own pattern list (not a derived sheet filter), and there is no
shape-paging branch — a file's pattern list is already small by construction
(folding compresses thousands of leaves to a few dozen patterns per file).
"""

from __future__ import annotations

import dataclasses
import datetime as _dt
import json
from pathlib import Path
from typing import Optional

from .registry import Registry

_FLAG_VOCAB = {None, "conflict", "requires_more_information", "other"}


# ---------------------------------------------------------------------------
# Scope / ledger
# ---------------------------------------------------------------------------

def derive_scope(packet) -> dict[str, str]:
    return {p["pattern_id"]: "pending" for p in packet.patterns}


# ---------------------------------------------------------------------------
# Validate
# ---------------------------------------------------------------------------

def validate_output(output: dict, scope_ledger: dict[str, str],
                     registry: Registry) -> tuple[dict, list[dict]]:
    """Returns (accepted, rejected) where rejected is [{"pattern_id", "error"}, ...] —
    invalid entries are rejected back with the specific error, never silently dropped."""
    accepted: dict = {}
    rejected: list[dict] = []
    for pattern_id, outcome in output.items():
        if pattern_id not in scope_ledger:
            rejected.append({"pattern_id": pattern_id, "error": "pattern_id outside dispatch scope"})
            continue
        if not isinstance(outcome, dict):
            rejected.append({"pattern_id": pattern_id, "error": "outcome is not an object"})
            continue

        measure = outcome.get("measure")
        flag_type = outcome.get("flag_type")
        flag_description = outcome.get("flag_description")

        if measure is not None and not registry.is_leaf(measure):
            rejected.append({"pattern_id": pattern_id, "error": f"measure {measure!r} is not a registry leaf"})
            continue
        if flag_type not in _FLAG_VOCAB:
            rejected.append({"pattern_id": pattern_id, "error": f"flag_type {flag_type!r} not in {sorted(str(f) for f in _FLAG_VOCAB)}"})
            continue
        if (flag_description is None) != (flag_type is None):
            rejected.append({"pattern_id": pattern_id, "error": "flag_description must be null iff flag_type is null"})
            continue

        accepted[pattern_id] = {"measure": measure, "flag_type": flag_type, "flag_description": flag_description}
    return accepted, rejected


def mark_resolved(scope_ledger: dict[str, str], accepted: dict) -> None:
    for pattern_id in accepted:
        scope_ledger[pattern_id] = "resolved"


# ---------------------------------------------------------------------------
# Completion check + cap
# ---------------------------------------------------------------------------

def completion_check(scope_ledger: dict[str, str]) -> list[str]:
    return [pid for pid, status in scope_ledger.items() if status == "pending"]


def cap_hit(turn: int, max_turns: int) -> bool:
    return turn >= max_turns


def force_flag_remaining(missing_ids: list[str]) -> dict:
    return {
        pid: {"measure": None, "flag_type": "other", "flag_description": "turn cap hit"}
        for pid in missing_ids
    }


# ---------------------------------------------------------------------------
# Completion report
# ---------------------------------------------------------------------------

def build_report(agent_id: str, scope_ledger: dict[str, str], turns: int,
                  all_outcomes: dict[str, dict], forced: bool) -> dict:
    flagged = [pid for pid, o in all_outcomes.items() if o.get("flag_type") is not None]
    measures_used = sorted({o["measure"] for o in all_outcomes.values()
                             if o.get("measure") and o.get("flag_type") is None})
    return {
        "agent_id": agent_id,
        "status": "force_flagged" if forced else "complete",
        "assigned": len(scope_ledger),
        "turns": turns,
        "flagged": flagged,
        "measures_used": measures_used,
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
