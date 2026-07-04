"""Sub-A Harness — Assemble + gatekeeping. One instance's worth of logic per
dispatched Sub-A, implemented as pure functions over explicit state (no
side-effecting classes), threaded through the loop in pipeline.py.

See docs/p2b-transaction-categorization/p2b-spec.md §Sub-A Harness: Assemble /
§Sub-A Harness Responsibilities.
"""

from __future__ import annotations

import dataclasses
import datetime as _dt
import json
from pathlib import Path
from typing import Optional

from .models import AgentSession, CompletionReport, TranscriptTurn
from .registry import Registry


# ---------------------------------------------------------------------------
# Scope
# ---------------------------------------------------------------------------

def derive_scope(packet, position_map: list[dict]) -> dict[str, str]:
    """Every position_map record whose source_tab matches the dispatch's
    assigned sheet — the Orchestrator only names the sheet, never enumerates
    ids."""
    sheet = packet.input_range["sheet"]
    return {
        r["transaction_id"]: "pending"
        for r in position_map
        if r.get("source_tab") == sheet
    }


def path_to_id_map(position_map: list[dict], scope_ledger: dict[str, str]) -> dict[str, str]:
    """source_infile_path -> transaction_id, restricted to this Sub-A's scope
    (disambiguates paths that repeat across sheets)."""
    return {
        r["source_infile_path"]: r["transaction_id"]
        for r in position_map
        if r["transaction_id"] in scope_ledger
    }


def id_to_path_map(position_map: list[dict], ids: list[str]) -> dict[str, str]:
    id_set = set(ids)
    return {r["transaction_id"]: r["source_infile_path"] for r in position_map if r["transaction_id"] in id_set}


# ---------------------------------------------------------------------------
# Assemble — small vs large branch
# ---------------------------------------------------------------------------

def measure_shape(scope_size: int, leaf_threshold: int = 40) -> str:
    """Branch on the assigned sheet's own scope size — this is what keeps
    context proportional to a single page rather than the whole multi-sheet
    shape (p2b-task.md: 'never the sheet's leaf count')."""
    return "small" if scope_size <= leaf_threshold else "large"


def assemble(packet, scope_ledger: dict[str, str], registry: Registry,
             memory_text: str, *, leaf_threshold: int = 40,
             max_turns: int = 6, max_steps: int = 200) -> AgentSession:
    mode = measure_shape(len(scope_ledger), leaf_threshold)
    assemble_mode = "small_shape_single_pass" if mode == "small" else "large_shape_skim_then_page"
    assembled_context = {
        "shape": packet.input_range["shape"],
        "sheet": packet.input_range["sheet"],
        "scope_transactions": list(scope_ledger),
        "client_notes": packet.client_notes,
        "user_notes": packet.user_notes,
        "orchestrator_instructions": packet.orchestrator_instructions,
        "memory": memory_text,
        "registry_text": registry.as_prompt_text(),
    }
    return AgentSession(
        sub_agent_id=packet.sub_agent_id,
        assemble_mode=assemble_mode,
        assembled_context=assembled_context,
        caps={"max_turns": max_turns, "max_steps": max_steps},
        scope_ledger=dict(scope_ledger),
    )


def sheet_subtree(shape: dict, sheet: str) -> dict:
    return (shape.get("tree") or {}).get(sheet) or {}


def page_shape(sheet_tree: dict, relevant_sections: Optional[list[str]],
               page_leaf_cap: int = 40) -> list[dict]:
    """Mechanical truncation at section boundaries: flattens (section, leaf)
    pairs in order, chunks into page_leaf_cap-sized groups, regroups each
    chunk back into a {section: [leaf, ...]} page dict. No relevance or
    meaning judgment here — that already happened in the skim pass."""
    sections = relevant_sections if relevant_sections is not None else list(sheet_tree.keys())

    flat: list[tuple[str, Optional[str]]] = []
    for section in sections:
        val = sheet_tree.get(section)
        if val is None:
            flat.append((section, None))  # promoted titleless leaf
        elif isinstance(val, list):
            for leaf in val:
                flat.append((section, leaf))
        # unknown shapes are skipped — extract_shape only produces None/list

    if not flat:
        return []

    pages: list[dict] = []
    for i in range(0, len(flat), page_leaf_cap):
        chunk = flat[i:i + page_leaf_cap]
        page: dict = {}
        for section, leaf in chunk:
            if leaf is None:
                page[section] = None
            else:
                page.setdefault(section, [])
                page[section].append(leaf)
        pages.append(page)
    return pages


def paths_in_focus(focus: dict) -> list[str]:
    """Flattens a focus/page dict ({section: [leaf, ...] | None}) into the
    full dotted source_infile_paths it covers."""
    paths: list[str] = []
    for section, val in focus.items():
        if val is None:
            paths.append(section)
        else:
            for leaf in val:
                paths.append(f"{section}.{leaf}")
    return paths


def ids_in_page(page: dict, sheet: str, position_map: list[dict]) -> list[str]:
    """Resolve a page's (section, leaf) entries back to transaction_ids via
    source_infile_path, for transcript input_ids bookkeeping."""
    paths = set(paths_in_focus(page))
    return [
        r["transaction_id"] for r in position_map
        if r.get("source_tab") == sheet and r["source_infile_path"] in paths
    ]


def focus_from_paths(paths: list[str]) -> dict:
    """Reconstructs a focus dict from a flat list of dotted paths — used to
    build a re-prompt's focus from harness.completion_check's missing ids
    (after resolving ids -> paths)."""
    focus: dict = {}
    for path in paths:
        if "." in path:
            section, leaf = path.split(".", 1)
            focus.setdefault(section, [])
            focus[section].append(leaf)
        else:
            focus[path] = None
    return focus


# ---------------------------------------------------------------------------
# Validate
# ---------------------------------------------------------------------------

def validate_output(output: dict, scope_ledger: dict[str, str], registry: Registry,
                     path_to_id: dict[str, str]) -> tuple[dict, list[str]]:
    """Returns (accepted, rejected_paths). Rejects a key if it doesn't resolve
    to an id in this Sub-A's scope, or its position isn't a real registry leaf."""
    accepted: dict = {}
    rejected: list[str] = []
    for path, outcome in output.items():
        tid = path_to_id.get(path)
        if tid is None or tid not in scope_ledger:
            rejected.append(path)
            continue
        position = outcome.get("position")
        if position is not None and not registry.is_leaf(position):
            rejected.append(path)
            continue
        accepted[path] = outcome
    return accepted, rejected


def mark_resolved(scope_ledger: dict[str, str], accepted: dict, path_to_id: dict[str, str]) -> None:
    for path in accepted:
        tid = path_to_id.get(path)
        if tid is not None:
            scope_ledger[tid] = "resolved"


# ---------------------------------------------------------------------------
# Completion check + cap
# ---------------------------------------------------------------------------

def completion_check(scope_ledger: dict[str, str]) -> list[str]:
    return [tid for tid, status in scope_ledger.items() if status == "pending"]


def cap_hit(turn: int, processed: int, caps: dict) -> bool:
    return turn >= caps["max_turns"] or processed >= caps["max_steps"]


def force_flag_remaining(missing_ids: list[str], position_map: list[dict]) -> dict:
    id_to_path = id_to_path_map(position_map, missing_ids)
    return {
        path: {
            "position": None,
            "flag_type": "other",
            "flag_description": "step/turn cap hit — unresolved, forced to human review",
        }
        for path in id_to_path.values()
    }


# ---------------------------------------------------------------------------
# Completion report
# ---------------------------------------------------------------------------

def build_report(agent_id: str, scope_ledger: dict[str, str], turns: int,
                  all_outcomes: dict[str, dict], path_to_id: dict[str, str],
                  forced: bool) -> CompletionReport:
    flagged = []
    positions_used: set[str] = set()
    for path, outcome in all_outcomes.items():
        tid = path_to_id.get(path)
        flag_type = outcome.get("flag_type")
        if flag_type is not None and tid is not None:
            flagged.append({"id": tid, "flag_type": flag_type})
        position = outcome.get("position")
        if position and flag_type is None:
            positions_used.add(position)

    unresolved = completion_check(scope_ledger)
    return CompletionReport(
        agent_id=agent_id,
        status="force_flagged" if forced else "complete",
        assigned=len(scope_ledger),
        turns=turns,
        flagged=flagged,
        positions_used=sorted(positions_used),
        unresolved=unresolved,
    )


# ---------------------------------------------------------------------------
# Persist
# ---------------------------------------------------------------------------

def persist_run(run_dir: Path, session: AgentSession, transcript: list[TranscriptTurn],
                 report: CompletionReport) -> None:
    """Writes 2_session.json / 3_transcript.json / 4_report.json. The
    memory.md snapshot is memory.py's job (memory.snapshot_memory), called
    separately by pipeline.py right after this."""
    run_dir.mkdir(parents=True, exist_ok=True)
    _write(run_dir / "2_session.json", session)
    _write(run_dir / "3_transcript.json", transcript)
    _write(run_dir / "4_report.json", report)


def _write(path: Path, obj) -> None:
    path.write_text(json.dumps(_asdict(obj), indent=2))


def _asdict(obj):
    if dataclasses.is_dataclass(obj):
        return dataclasses.asdict(obj)
    if isinstance(obj, list):
        return [_asdict(x) for x in obj]
    return obj


def now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")
