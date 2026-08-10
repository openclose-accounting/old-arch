"""Orchestrator — dumb dispatcher, no relevance judgment (p3-spec.md §3).

One Sub-C per `case.files[]` entry (chua: 4 sessions; mike-a: 1). The packet
carries that file's patterns + that file's hints verbatim + registry prompt
text + case pass-throughs + client/user notes — no values, no member_ids, no
other files' patterns.
"""

from __future__ import annotations

from .models import DispatchPacket
from .registry import Registry

_CASE_PASSTHROUGH_KEYS = (
    "case_id", "client_id", "entity_type", "country", "period", "mode", "registry_version",
)


def dispatch(case: dict, folded_shape: dict, hints: dict, registry: Registry, *,
             start_n: int = 1) -> list[DispatchPacket]:
    patterns_by_file: dict[str, list[dict]] = {}
    for p in folded_shape["patterns"]:
        patterns_by_file.setdefault(p["source_file_name"], []).append(p)

    hints_by_pattern = {h["pattern_id"]: h for h in hints.get("hints", [])}

    client_notes = case.get("client_notes") or []
    user_notes = case.get("user_notes") or []
    case_ctx = {k: case[k] for k in _CASE_PASSTHROUGH_KEYS if k in case}

    packets = []
    for i, entry in enumerate(case["files"]):
        file_name = entry["file"]
        file_patterns = patterns_by_file.get(file_name, [])
        pattern_ids = {p["pattern_id"] for p in file_patterns}
        file_hints = [hints_by_pattern[pid] for pid in pattern_ids if pid in hints_by_pattern]

        packets.append(DispatchPacket(
            sub_agent_id=f"C-{start_n + i}",
            case=dict(case_ctx),
            source_file_name=file_name,
            patterns=[_pattern_view(p) for p in file_patterns],
            repair_hints=file_hints,
            registry_text=registry.as_prompt_text(),
            client_notes=_notes_for_file(client_notes, file_patterns),
            user_notes=list(user_notes),
        ))
    return packets


def _pattern_view(p: dict) -> dict:
    """The packet's view of a pattern — no member_ids, no values."""
    return {
        "pattern_id": p["pattern_id"],
        "source_tab": p["source_tab"],
        "template": p["template"],
        "leaf_count": p["leaf_count"],
        "dims_coverage": p["dims_coverage"],
        "samples": p["samples"],
    }


def _notes_for_file(client_notes: list[dict], file_patterns: list[dict]) -> list[dict]:
    """A note applies to this packet if its applies_to is null (case-wide) or
    names a pattern_id in this file's scope."""
    pattern_ids = {p["pattern_id"] for p in file_patterns}
    return [n for n in client_notes if n.get("applies_to") is None or n.get("applies_to") in pattern_ids]
