"""Orchestration — compose Orchestrator / Harness / Sub-Agent A / Operator and
persist the phase outputs.

    run(shape, board, position_map, client_id, tax_year, entity_type, state)
        -> (board, position_map, run_records)          # pure in-memory

    run_and_persist(...) -> Path                        # + writes to disk

The per-Sub-A loop lives in _run_one_agent: Assemble -> run_agent -> validate
-> Operator.apply -> completion-check -> maybe re-prompt/page -> repeat. This
mirrors p2b-design.md's "Full role-output trace" A-2 two-turn worked example
almost line for line.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Optional

from . import agent, harness, memory, operator, orchestrator
from .models import TranscriptTurn
from .registry import load_registry

OUTPUT = Path(__file__).resolve().parent.parent / "tests" / "output"


def run(
    shape: dict,
    board: dict,
    position_map: list[dict],
    client_id: str,
    tax_year: int,
    entity_type: str,
    state: Optional[str],
    *,
    backend: str = "ai",
    client_notes: Optional[list[dict]] = None,
    user_notes: Optional[list[str]] = None,
    orchestrator_instructions: Optional[list[str]] = None,
    leaf_threshold: int = 40,
    page_leaf_cap: int = 40,
    max_turns: int = 6,
    max_steps: int = 40,
    start_n: int = 1,
    agent_fn=None,
    workspace_root: Path = memory.WORKSPACE,
) -> tuple[dict, list[dict], list[dict]]:
    registry = load_registry()
    packets = orchestrator.dispatch(
        shape, board, position_map, client_id, tax_year, entity_type, state,
        client_notes=client_notes, user_notes=user_notes,
        orchestrator_instructions=orchestrator_instructions, start_n=start_n,
    )

    held: dict = {}
    run_records: list[dict] = []
    for packet in packets:
        board, position_map, held, record = _run_one_agent(
            packet, registry, board, position_map, held,
            backend=backend, leaf_threshold=leaf_threshold, page_leaf_cap=page_leaf_cap,
            max_turns=max_turns, max_steps=max_steps, agent_fn=agent_fn,
            workspace_root=workspace_root,
        )
        run_records.append(record)

    board = operator.finalize(board)
    return board, position_map, run_records


def run_and_persist(
    shape: dict, board: dict, position_map: list[dict],
    client_id: str, tax_year: int, entity_type: str, state: Optional[str],
    *, output_root: Path = OUTPUT, backend: str = "ai",
    workspace_root: Path = memory.WORKSPACE, **kwargs,
) -> Path:
    """Runs the pipeline and writes 1_dispatch.json, runs/A-n/*, 5_board.json,
    5_position_map.json under <output_root>/r_<client_id>/ (mirrors p1's
    tests/output/r_<stem>/ convention)."""
    board, position_map, run_records = run(
        shape, board, position_map, client_id, tax_year, entity_type, state,
        backend=backend, workspace_root=workspace_root, **kwargs,
    )

    out_dir = output_root / f"r_{client_id}"
    out_dir.mkdir(parents=True, exist_ok=True)

    _write(out_dir / "1_dispatch.json", {
        "run_id": f"{client_id}-{tax_year}-r1",
        "packets": [r["packet"] for r in run_records],
    })

    for record in run_records:
        agent_id = record["packet"].sub_agent_id
        run_dir = out_dir / "runs" / agent_id
        harness.persist_run(run_dir, record["session"], record["transcript"], record["report"])
        memory.snapshot_memory(agent_id, run_dir, workspace_root=workspace_root)
        _persist_llm_io(run_dir, record, backend=backend)

    _write(out_dir / "5_board.json", board)
    _write(out_dir / "5_position_map.json", position_map)
    return out_dir


# ---------------------------------------------------------------------------
# Per-Sub-A multi-turn loop
# ---------------------------------------------------------------------------

def _run_one_agent(packet, registry, board, position_map, held, *, backend,
                    leaf_threshold, page_leaf_cap, max_turns, max_steps,
                    agent_fn, workspace_root) -> tuple[dict, list, dict, dict]:
    sheet = packet.input_range["sheet"]
    scope_ledger = harness.derive_scope(packet, position_map)
    path_to_id = harness.path_to_id_map(position_map, scope_ledger)

    if not scope_ledger:
        session = harness.assemble(packet, scope_ledger, registry, "",
                                    leaf_threshold=leaf_threshold, max_turns=max_turns, max_steps=max_steps)
        report = harness.build_report(packet.sub_agent_id, scope_ledger, 0, {}, path_to_id, forced=False)
        return board, position_map, held, {
            "packet": packet, "session": session, "transcript": [], "report": report,
            "harness_llm": {"skip_reason": "no transactions in scope for this sheet"},
            "subagent_llm_in": [], "subagent_llm_out": [],
        }

    memory_text = memory.read_memory(packet.sub_agent_id, workspace_root=workspace_root)
    session = harness.assemble(packet, scope_ledger, registry, memory_text,
                                leaf_threshold=leaf_threshold, max_turns=max_turns, max_steps=max_steps)

    sheet_tree = harness.sheet_subtree(packet.input_range["shape"], sheet)
    if session.assemble_mode == "small_shape_single_pass":
        pages = [sheet_tree]
        # Small shapes skip the skim pass entirely — the harness never asks an
        # LLM anything here, so there's no prompt/response to capture.
        harness_llm: dict = {"skip_reason": "small_shape_single_pass"}
    else:
        harness_llm = {}
        relevant = agent.skim_sections(session, backend=backend, capture=harness_llm)
        pages = harness.page_shape(sheet_tree, relevant, page_leaf_cap)

    default_call = lambda s, focus, mem_in, capture=None: agent.run_agent(
        s, focus, mem_in, backend=backend, capture=capture)
    call = agent_fn or default_call

    transcript: list[TranscriptTurn] = []
    subagent_llm_in: list = []
    subagent_llm_out: list = []
    all_outcomes: dict = {}
    turn = 0
    processed = 0
    forced = False
    reprompt_reason = None

    page_iter = iter(pages)
    current_page = next(page_iter, None)
    input_ids = harness.ids_in_page(current_page, sheet, position_map) if current_page else list(scope_ledger)

    while True:
        turn += 1
        capture: dict = {}
        if agent_fn is None:
            output, memory_out = call(session, current_page, memory_text, capture=capture)
        else:
            output, memory_out = call(session, current_page, memory_text)
        subagent_llm_in.append(capture.get("llm_in"))
        subagent_llm_out.append(capture.get("llm_out"))
        if memory_out is not None:
            memory.write_memory(packet.sub_agent_id, memory_out, workspace_root=workspace_root)
            memory_text = memory_out  # carry forward; a None turn keeps the prior text

        accepted, _rejected = harness.validate_output(output, scope_ledger, registry, path_to_id)
        board, position_map, held = operator.apply(accepted, packet.sub_agent_id, sheet, board, position_map, held=held)
        harness.mark_resolved(scope_ledger, accepted, path_to_id)
        all_outcomes.update(accepted)
        processed += len(accepted)

        transcript.append(TranscriptTurn(turn, input_ids, reprompt_reason, output, memory_out))

        if harness.cap_hit(turn, processed, session.caps):
            missing = harness.completion_check(scope_ledger)
            if missing:
                forced_out = harness.force_flag_remaining(missing, position_map)
                board, position_map, held = operator.apply(forced_out, packet.sub_agent_id, sheet, board, position_map, held=held)
                harness.mark_resolved(scope_ledger, forced_out, path_to_id)
                all_outcomes.update(forced_out)
                transcript.append(TranscriptTurn(turn + 1, missing, "step/turn cap hit", forced_out, None))
                forced_reason = "mechanical step/turn-cap force-flag (no LLM call)"
                subagent_llm_in.append(f"no llm used because {forced_reason}")
                subagent_llm_out.append(f"no llm used because {forced_reason}")
                turn += 1
                forced = True
            break

        current_page = next(page_iter, None)
        if current_page is not None:
            input_ids = harness.ids_in_page(current_page, sheet, position_map)
            reprompt_reason = None
            continue

        missing = harness.completion_check(scope_ledger)
        if not missing:
            break
        missing_paths = list(harness.id_to_path_map(position_map, missing).values())
        current_page = harness.focus_from_paths(missing_paths)
        input_ids = missing
        reprompt_reason = f"completion check: {', '.join(missing)} still pending after turn {turn}"

    report = harness.build_report(packet.sub_agent_id, scope_ledger, turn, all_outcomes, path_to_id, forced)
    return board, position_map, held, {
        "packet": packet, "session": session, "transcript": transcript, "report": report,
        "harness_llm": harness_llm, "subagent_llm_in": subagent_llm_in, "subagent_llm_out": subagent_llm_out,
    }


# ---------------------------------------------------------------------------
# Serialization
# ---------------------------------------------------------------------------

def _placeholder(reason: str) -> str:
    return f"no llm used because {reason}"


def _persist_llm_io(run_dir: Path, record: dict, *, backend: str) -> None:
    """Writes 2.1/2.2_harness_llm_*.json and 3.1/3.2_subagent_llm_*.json —
    always, so their presence doesn't depend on knowing the pipeline's
    internals. Each holds the literal prompt built for the harness's skim
    pass / each Sub-A turn, and its raw (unparsed) response — or, when no LLM
    was actually involved (small-shape runs skip the skim call entirely; the
    heuristic backend never produces raw text), a plain-English placeholder
    saying why."""
    harness_llm = record.get("harness_llm") or {}
    harness_reason = harness_llm.get("skip_reason") or f"backend={backend}"
    _write(run_dir / "2.1_harness_llm_in.json",
           harness_llm.get("llm_in") if harness_llm.get("llm_in") is not None else _placeholder(harness_reason))
    _write(run_dir / "2.2_harness_llm_out.json",
           harness_llm.get("llm_out") if harness_llm.get("llm_out") is not None else _placeholder(harness_reason))

    subagent_llm_in = record.get("subagent_llm_in") or [_placeholder("no transactions in scope for this sheet")]
    subagent_llm_out = record.get("subagent_llm_out") or [_placeholder("no transactions in scope for this sheet")]
    _write(run_dir / "3.1_subagent_llm_in.json", subagent_llm_in)
    _write(run_dir / "3.2_subagent_llm_out.json",
           [v if v is not None else _placeholder(f"backend={backend}") for v in subagent_llm_out])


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
