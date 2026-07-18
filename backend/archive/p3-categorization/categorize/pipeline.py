"""Orchestration — compose §1 registry -> §2 hints -> §3 Sub-C harness -> §4
Operator write -> §5 residual repair, and persist every stage output under
cases/<case_id>/p3/ (p3-spec.md's Output Files table, p3-design.md's phase
outputs on disk). §6 (review) is exposed as a callable action (review.py),
not run automatically here — it needs a human.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Optional

from . import agent, harness, hints as hints_mod, operator, orchestrator, residual, review
from .registry import load_registry

CASES_ROOT = Path(__file__).resolve().parents[3] / "cases"


def run(case: dict, folded_shape: dict, case_all_transactions: dict, *,
        backend: str = "ai", max_turns: int = 4, agent_fn=None,
        min_instances: int = 2) -> dict:
    registry = load_registry(case["mode"], case["registry_version"])
    registry_used = {"mode": registry.mode, "registry_version": registry.registry_version}

    hints = hints_mod.build_hints(folded_shape, case_all_transactions, min_instances=min_instances)

    packets = orchestrator.dispatch(case, folded_shape, hints, registry)

    all_outcomes: dict[str, dict] = {}
    agent_ids: dict[str, str] = {}
    sessions = []
    for packet in packets:
        session = _run_session(packet, registry, backend=backend, max_turns=max_turns, agent_fn=agent_fn)
        sessions.append({"packet": packet, **session})
        for pattern_id, outcome in session["outcomes"].items():
            all_outcomes[pattern_id] = outcome
            agent_ids[pattern_id] = packet.sub_agent_id

    outcome_maps = {"outcomes": all_outcomes}

    case_all_transactions, pattern_decisions = operator.apply(
        all_outcomes, folded_shape, case_all_transactions, hints, agent_ids)

    suggestions = residual.build_suggestions(case_all_transactions, pattern_decisions, folded_shape,
                                              min_instances=min_instances)

    final = review.finalize(json.loads(json.dumps(case_all_transactions)))

    return {
        "registry_used": registry_used,
        "hints": hints,
        "sessions": sessions,
        "outcome_maps": outcome_maps,
        "case_all_transactions": case_all_transactions,
        "pattern_decisions": pattern_decisions,
        "repair_suggestions": suggestions,
        "final_case_all_transactions": final,
    }


def run_and_persist(case: dict, folded_shape: dict, case_all_transactions: dict, *,
                     cases_root: Path = CASES_ROOT, backend: str = "ai",
                     max_turns: int = 4, agent_fn=None, min_instances: int = 2) -> Path:
    result = run(case, folded_shape, case_all_transactions, backend=backend,
                 max_turns=max_turns, agent_fn=agent_fn, min_instances=min_instances)

    out_dir = cases_root / case["case_id"] / "p3"
    out_dir.mkdir(parents=True, exist_ok=True)

    _write(out_dir / "1_registry_used.json", result["registry_used"])
    _write(out_dir / "2_repair_hints.json", result["hints"])

    for session in result["sessions"]:
        packet = session["packet"]
        run_dir = out_dir / "3_runs" / packet.sub_agent_id
        harness.persist_run(
            run_dir, dataclasses.asdict(packet), session["transcript"],
            session["llm_in"], session["llm_out"], session["report"],
        )

    _write(out_dir / "3_outcome_maps.json", result["outcome_maps"])
    _write(out_dir / "4_case_all_transactions.json", result["case_all_transactions"])
    _write(out_dir / "4_pattern_decisions.json", result["pattern_decisions"])
    _write(out_dir / "5_repair_suggestions.json", result["repair_suggestions"])
    _write(out_dir / "6_case_all_transactions.json", result["final_case_all_transactions"])

    return out_dir


# ---------------------------------------------------------------------------
# Per-Sub-C session loop — assemble -> LLM turn(s) -> validate -> completion
# check -> re-prompt/cap -> persist (p3-spec.md §3 steps 2-6)
# ---------------------------------------------------------------------------

def _run_session(packet, registry, *, backend: str, max_turns: int, agent_fn) -> dict:
    scope_ledger = harness.derive_scope(packet)

    if not scope_ledger:
        report = harness.build_report(packet.sub_agent_id, scope_ledger, 0, {}, forced=False)
        return {"transcript": [], "llm_in": [], "llm_out": [], "report": report, "outcomes": {}}

    call = agent_fn or (lambda pkt, ids, capture=None: agent.run_agent(pkt, ids, backend=backend, capture=capture))

    transcript: list[dict] = []
    llm_ins: list = []
    llm_outs: list = []
    all_outcomes: dict = {}
    turn = 0
    forced = False
    reprompt_reason: Optional[str] = None
    focus = list(scope_ledger)

    while True:
        turn += 1
        capture: dict = {}
        if agent_fn is None:
            output = call(packet, focus, capture=capture)
        else:
            output = call(packet, focus)
        llm_ins.append(capture.get("llm_in"))
        llm_outs.append(capture.get("llm_out"))

        accepted, rejected = harness.validate_output(output, scope_ledger, registry)
        harness.mark_resolved(scope_ledger, accepted)
        all_outcomes.update(accepted)

        transcript.append({
            "turn": turn, "input_pattern_ids": focus, "reprompt_reason": reprompt_reason,
            "rejected": rejected, "outcome": accepted,
        })

        if harness.cap_hit(turn, max_turns):
            missing = harness.completion_check(scope_ledger)
            if missing:
                forced_out = harness.force_flag_remaining(missing)
                harness.mark_resolved(scope_ledger, forced_out)
                all_outcomes.update(forced_out)
                transcript.append({
                    "turn": turn + 1, "input_pattern_ids": missing,
                    "reprompt_reason": "turn/step cap hit", "rejected": [], "outcome": forced_out,
                })
                llm_ins.append("no llm used because turn cap hit (mechanical force-flag)")
                llm_outs.append("no llm used because turn cap hit (mechanical force-flag)")
                forced = True
            break

        missing = harness.completion_check(scope_ledger)
        if not missing and not rejected:
            break

        focus = missing if missing else [r["pattern_id"] for r in rejected]
        reprompt_reason = (
            f"completion check: {len(missing)} pattern(s) still pending after turn {turn}"
            if missing else f"validation rejected {len(rejected)} pattern(s) after turn {turn}"
        )

    report = harness.build_report(packet.sub_agent_id, scope_ledger, turn, all_outcomes, forced)
    return {"transcript": transcript, "llm_in": llm_ins, "llm_out": llm_outs, "report": report, "outcomes": all_outcomes}


# ---------------------------------------------------------------------------
# Serialization
# ---------------------------------------------------------------------------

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
