"""Orchestration — compose §1 fact table -> §2 derivation graphs -> §3 tie
planning -> §4 tie confirmation (with the §4->§3 retry loop) -> §5 backward
walk/detectors -> §6 Sub-R harness -> §7 Operator, and persist every stage
output under cases/<case_id>/p4/ (p4-spec.md's Output Files table,
p4-design.md's phase outputs on disk).
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Optional

from . import agent, facts as facts_mod, graph as graph_mod, harness, operator, orchestrator, planner, ties, walk
from .catalogue import load_catalogue
from .tools import ToolContext

CASES_ROOT = Path(__file__).resolve().parents[4] / "cases"
_MAX_TURNS = 4


def _tie_signature(ti: dict) -> tuple:
    return (
        ti["lhs"]["source_file_name"], tuple(sorted(ti["lhs"]["measures"])),
        ti["rhs"]["source_file_name"], tuple(sorted(ti["rhs"]["measures"])),
    )


def run(case: dict, case_all_transactions: dict, formula_edges: dict, case_shape: dict, *,
        catalogue_version: str = "1.0", backend: str = "heuristic", max_turns: int = _MAX_TURNS,
        planner_agent_fn=None, subr_agent_fn=None) -> dict:
    catalogue = load_catalogue(catalogue_version)

    # ---- §1 ------------------------------------------------------------
    fact_table = facts_mod.assemble_facts(case, case_all_transactions)
    facts = fact_table["facts"]

    # ---- §2 --------------------------------------------------------------
    graphs = [graph_mod.build_graph(entry["file"], facts, formula_edges) for entry in case["files"]]
    graph_mod.apply_node_roles(facts, graphs)

    # ---- §3 (owns its own one-shot re-prompt on static validation errors) ---
    planner_run = planner.plan_and_validate(inventory := planner.build_measure_inventory(facts),
                                             catalogue, case, backend=backend, agent_fn=planner_agent_fn)
    tie_plan = planner_run["tie_plan"]
    planner_transcript = planner_run["transcript"]
    planner_llm_in, planner_llm_out = planner_run["llm_in"], planner_run["llm_out"]

    # ---- §4 (owns the one-shot §4->§3 retry loop) ---------------------------
    def _replan(rejected_summaries: list[dict]) -> list[dict]:
        # p4-spec.md §4: rejected ties go back to the planner once, carrying
        # scores + sample diffs (a heuristic backend has no notion of "try a
        # different pairing" and will reproduce the same instances, which
        # reject again and die — the correct terminal behavior for a backend
        # with no alternative hypothesis; ai/openai backends get the
        # rejection context via tie_rejections and may propose a real
        # alternative).
        replan_capture: dict = {}
        replan_raw = planner.run_planner(inventory, catalogue, case, backend=backend,
                                          agent_fn=planner_agent_fn, capture=replan_capture,
                                          tie_rejections=rejected_summaries)
        rejected_ids = {r["tie_id"] for r in rejected_summaries}
        rejected_types = {r["tie_type"] for r in rejected_summaries}
        # A deterministic (or duplicate-prone) backend regenerates its whole
        # plan on re-prompt, including ties that were already fine — filtering
        # by tie_type alone would re-add those as spurious duplicates. Exclude
        # anything whose (lhs, rhs) signature already belongs to a tie that
        # isn't one of the ones actually being retried.
        kept_signatures = {
            _tie_signature(ti) for ti in tie_plan["tie_instances"] if ti["tie_id"] not in rejected_ids
        }
        replacements = [
            ti for ti in replan_raw["tie_instances"]
            if ti["tie_type"] in rejected_types and _tie_signature(ti) not in kept_signatures
        ]
        accepted_replacements, _ = planner.validate_tie_instances(replacements, inventory, catalogue)
        planner_transcript.append({"turn": len(planner_transcript) + 1,
                                    "reprompt_reason": "§4 rejected ties, one retry",
                                    "rejected_tie_types": sorted(rejected_types),
                                    "accepted_tie_ids": [ti["tie_id"] for ti in accepted_replacements]})
        planner_llm_in.append(replan_capture.get("llm_in"))
        planner_llm_out.append(replan_capture.get("llm_out"))
        return accepted_replacements

    tie_results = ties.confirm_ties(tie_plan["tie_instances"], facts, catalogue, replan_fn=_replan)

    # ---- §5 ------------------------------------------------------------------
    exceptions_doc = walk.walk_and_detect(tie_results, graphs, facts)

    # ---- §6 (Sub-R harness, one session per cluster) --------------------------
    ctx = ToolContext(facts, graphs, tie_results["ties"], catalogue)
    packets = orchestrator.dispatch(case, exceptions_doc, tie_results, tie_plan)
    all_outcomes: dict[str, dict] = {}
    agent_ids: dict[str, str] = {}
    sessions = []
    for packet in packets:
        session = _run_subr_session(packet, ctx, backend=backend, max_turns=max_turns, agent_fn=subr_agent_fn)
        sessions.append({"packet": packet, **session})
        for exception_id, outcome in session["outcomes"].items():
            all_outcomes[exception_id] = outcome
            agent_ids[exception_id] = packet.sub_agent_id

    outcome_maps = {"outcomes": all_outcomes}

    # ---- §7 --------------------------------------------------------------------
    recon_report, case_all_transactions_final = operator.finalize(
        case, case_all_transactions, fact_table["stats"], graphs, tie_plan, tie_results,
        exceptions_doc, all_outcomes, agent_ids,
    )

    return {
        "fact_table": fact_table,
        "graphs": graphs,
        "planner": {
            "inventory": inventory, "transcript": planner_transcript,
            "llm_in": planner_llm_in, "llm_out": planner_llm_out,
            "tie_plan": tie_plan,
        },
        "tie_results": tie_results,
        "exceptions": exceptions_doc,
        "subr_sessions": sessions,
        "outcome_maps": outcome_maps,
        "recon_report": recon_report,
        "case_all_transactions_final": case_all_transactions_final,
    }


def run_and_persist(case: dict, case_all_transactions: dict, formula_edges: dict, case_shape: dict, *,
                     cases_root: Path = CASES_ROOT, catalogue_version: str = "1.0",
                     backend: str = "heuristic", max_turns: int = _MAX_TURNS,
                     planner_agent_fn=None, subr_agent_fn=None) -> Path:
    result = run(case, case_all_transactions, formula_edges, case_shape,
                 catalogue_version=catalogue_version, backend=backend, max_turns=max_turns,
                 planner_agent_fn=planner_agent_fn, subr_agent_fn=subr_agent_fn)

    out_dir = cases_root / case["case_id"] / "p4"
    out_dir.mkdir(parents=True, exist_ok=True)

    _write(out_dir / "1_fact_table.json", result["fact_table"])
    for g in result["graphs"]:
        _write(out_dir / f"2_derivation_graph_{g['source_file_name']}.json", g)

    run_dir = out_dir / "3_run"
    run_dir.mkdir(parents=True, exist_ok=True)
    _write(run_dir / "1_dispatch.json", {"inventory": result["planner"]["inventory"],
                                          "catalogue_version": catalogue_version, "case": case})
    _write(run_dir / "2_transcript.json", result["planner"]["transcript"])
    _write(run_dir / "2.1_llm_in.json", result["planner"]["llm_in"])
    _write(run_dir / "2.2_llm_out.json", result["planner"]["llm_out"])
    _write(out_dir / "3_tie_plan.json", result["planner"]["tie_plan"])

    _write(out_dir / "4_tie_results.json", result["tie_results"])
    _write(out_dir / "5_exceptions.json", result["exceptions"])

    for session in result["subr_sessions"]:
        packet = session["packet"]
        sub_run_dir = out_dir / "6_runs" / packet.sub_agent_id
        harness.persist_run(sub_run_dir, dataclasses.asdict(packet), session["transcript"],
                             session["llm_in"], session["llm_out"], session["report"])
    _write(out_dir / "6_outcome_maps.json", result["outcome_maps"])

    _write(out_dir / "7_recon_report.json", result["recon_report"])
    _write(out_dir / "7_case_all_transactions.json", result["case_all_transactions_final"])

    return out_dir


# ---------------------------------------------------------------------------
# Per-Sub-R session loop — assemble -> tool-using LLM turn(s) -> validate ->
# completion check -> re-prompt/cap -> persist (p4-spec.md §6 step 4)
# ---------------------------------------------------------------------------

def _run_subr_session(packet, ctx: ToolContext, *, backend: str, max_turns: int, agent_fn) -> dict:
    scope_ledger = harness.derive_scope([e["exception_id"] for e in packet.cluster["exceptions"]])

    if not scope_ledger:
        report = harness.build_report(packet.sub_agent_id, scope_ledger, 0, {}, forced=False)
        return {"transcript": [], "llm_in": [], "llm_out": [], "report": report, "outcomes": {}}

    call = agent_fn or (lambda pkt, ids, capture=None, call_log=None:
                         agent.run_agent(pkt, ids, ctx, backend=backend, capture=capture, call_log=call_log))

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
        call_log: list[dict] = []
        if agent_fn is None:
            output = call(packet, focus, capture=capture, call_log=call_log)
        else:
            output = call(packet, focus)
        llm_ins.append(capture.get("llm_in"))
        llm_outs.append(capture.get("llm_out"))

        accepted, rejected = harness.validate_output(output, scope_ledger, call_log)
        harness.mark_resolved(scope_ledger, accepted)
        all_outcomes.update(accepted)

        transcript.append({
            "turn": turn, "input_exception_ids": focus, "reprompt_reason": reprompt_reason,
            "tool_calls": call_log, "rejected": rejected, "outcome": accepted,
        })

        if harness.cap_hit(turn, max_turns):
            missing = harness.completion_check(scope_ledger)
            if missing:
                forced_out = harness.force_flag_remaining(missing)
                harness.mark_resolved(scope_ledger, forced_out)
                all_outcomes.update(forced_out)
                transcript.append({
                    "turn": turn + 1, "input_exception_ids": missing,
                    "reprompt_reason": "turn/step cap hit", "tool_calls": [], "rejected": [],
                    "outcome": forced_out,
                })
                llm_ins.append("no llm used because turn cap hit (mechanical force-flag)")
                llm_outs.append("no llm used because turn cap hit (mechanical force-flag)")
                forced = True
            break

        missing = harness.completion_check(scope_ledger)
        if not missing and not rejected:
            break

        focus = missing if missing else [r["exception_id"] for r in rejected]
        reprompt_reason = (
            f"completion check: {len(missing)} exception(s) still pending after turn {turn}"
            if missing else f"validation rejected {len(rejected)} exception(s) after turn {turn}"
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
