"""p4 findings — the 13 kinds per p4-audit-ui-spec.md §Findings feed. Every
kind is something the Reconciliation tab already renders, serialized into
the shared schema (findings.py). Thresholds live in one block below per
client-design.md's "Design risks" note (seeded guesses, calibrate later).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import recon
from .findings import make_finding
from .resolve import resolve_artifact, resolve_graphs, resolve_run_sessions

LOW_RECONCILABLE_SHARE_THRESHOLD = 50.0
UNUSABLE_FACTS_FLOOR = 50
OUT_OF_PERIOD_FLOOR = 50

_DICT_REPR_RE = re.compile(r"\{'[^']+':")


def _read_artifact(case_dir: Path, name: str) -> dict | None:
    """None when the artifact doesn't exist (p4 never ran) — every kind that
    reads an artifact directly must degrade to zero findings, mirroring how
    recon.py's joins degrade to empty."""
    path = resolve_artifact(case_dir, name)
    return json.loads(path.read_text()) if path is not None else None


def _rejected_tie(case_dir: Path, tie_join: dict) -> list[dict]:
    doc = _read_artifact(case_dir, "tie_results")
    results = doc["ties"] if doc else []
    instances_by_id = {t["tie_id"]: t.get("instances", []) for t in results}

    findings = []
    for tie in tie_join["ties"]:
        if tie["status"] != "rejected":
            continue
        mismatches = [i for i in instances_by_id.get(tie["tie_id"], []) if i["status"] == "mismatch"]
        sample = ", ".join(f"{i['diff']:.2f}" for i in mismatches[:3] if i["diff"] is not None)
        findings.append(
            make_finding(
                phase="p4",
                kind="rejected_tie",
                primary_ref=tie["tie_id"],
                severity="high",
                title=f"Tie {tie['tie_id']} rejected ({tie['tie_type']})",
                description=(
                    f"score {tie['matched']}/{tie['checked']}, retry: {tie['retry'] or 'none'}. "
                    f"sample diffs: {sample or 'n/a'}."
                ),
                refs={
                    "tie_ids": [tie["tie_id"]],
                    "files": [tie["lhs"]["source_file_name"], tie["rhs"]["source_file_name"]],
                },
                read=["p4/3_tie_plan.json", "p4/4_tie_results.json"],
                suspect_code=["archive/backend/p4-reconciliation (recon/planner.py, recon/ties.py)"],
                suggested_action=(
                    "Read the planner transcript at p4/3_run/2_transcript.json; decide whether the "
                    "pairing, the catalogue tie_type, or the client's books are at fault; if pairing, "
                    "this is a §3 prompt/catalogue fix in archive/backend/p4-reconciliation."
                ),
            )
        )
    return findings


def _needs_human_exception(exception_join: dict) -> list[dict]:
    findings = []
    for exc in exception_join["exceptions"]:
        if exc["resolution"] == "explained":
            continue
        isolated = exc.get("isolated_to", {})
        findings.append(
            make_finding(
                phase="p4",
                kind="needs_human_exception",
                primary_ref=exc["exception_id"],
                severity="high",
                title=f"Exception {exc['exception_id']} needs human review",
                description=f"flag: {exc['flag_type']}. {exc['flag_description'] or ''}",
                refs={
                    "tie_ids": [exc["tie_id"]],
                    "transaction_ids": isolated.get("lhs_ids", []) + isolated.get("rhs_ids", []),
                },
                read=["p4/5_exceptions.json", "p4/6_outcome_maps.json"],
                suspect_code=["archive/backend/p4-reconciliation (recon/operator.py, Sub-R)"],
                suggested_action="Read the client question and isolated transaction(s); confirm with the client or resolve manually.",
            )
        )
    return findings


def _empty_derivation_graph(case_dir: Path) -> list[dict]:
    findings = []
    for path in resolve_graphs(case_dir):
        graph = json.loads(path.read_text())
        if len(graph["edges"]) == 0:
            unplaced_count = len(graph.get("unplaced", []))
            description = (
                f"0 edges, {unplaced_count} unplaced aggregate candidates."
                if unplaced_count
                else "0 edges and 0 candidates — the graph is completely empty; "
                "candidate detection itself found nothing in this sheet."
            )
            findings.append(
                make_finding(
                    phase="p4",
                    kind="empty_derivation_graph",
                    primary_ref=graph["source_file_name"],
                    severity="high",
                    title=f"Derivation graph has zero edges: {graph['source_file_name']}",
                    description=description,
                    refs={"files": [graph["source_file_name"]]},
                    read=[str(path.relative_to(case_dir)), "p2a2/5_formula_edges.json"],
                    suspect_code=[
                        "backend/services/p2a2-case-prep (§3 formula extraction)",
                        "archive/backend/p4-reconciliation (§2 heuristic pass)",
                    ],
                    suggested_action=(
                        "Determine whether the source .xlsx genuinely has no formulas or whether "
                        "p2a2 §3 failed to extract them; if genuine, the §2 heuristic pass needs a "
                        "label/adjacency rule for this sheet shape."
                    ),
                )
            )
    return findings


def _low_reconcilable_share(case_dir: Path) -> list[dict]:
    summary = recon.build_recon_summary(case_dir)
    facts = summary["facts"]
    if facts["total"] > 0 and facts["reconcilable_pct"] < LOW_RECONCILABLE_SHARE_THRESHOLD:
        return [
            make_finding(
                phase="p4",
                kind="low_reconcilable_share",
                primary_ref=case_dir.name,
                severity="high",
                title=f"Only {facts['reconcilable_pct']:.1f}% of facts were reconcilable",
                description=(
                    f"{facts['reconcilable']}/{facts['total']} facts actually reconcilable — "
                    f"below the {LOW_RECONCILABLE_SHARE_THRESHOLD:.0f}% floor."
                ),
                read=["p4/1_fact_table.json"],
                suggested_action="Review the Recon Summary funnel — high unusable/out-of-period counts are the likely driver.",
            )
        ]
    return []


def _insufficient_tie(tie_join: dict) -> list[dict]:
    findings = []
    for tie in tie_join["ties"]:
        if tie["status"] != "insufficient":
            continue
        findings.append(
            make_finding(
                phase="p4",
                kind="insufficient_tie",
                primary_ref=tie["tie_id"],
                severity="medium",
                title=f"Tie {tie['tie_id']} insufficient ({tie['tie_type']})",
                description=f"checked {tie['checked']}, one_sided {tie['one_sided']}.",
                refs={"tie_ids": [tie["tie_id"]]},
                read=["p4/3_tie_plan.json", "p4/4_tie_results.json"],
                suggested_action="Check whether the two sides share a common alignment grain; the planner may need an agg hint.",
            )
        )
    return findings


def _unmatched_measure(tie_join: dict) -> list[dict]:
    unmatched = tie_join["unmatched_measures"]
    files_by_measure: dict[str, set[str]] = {}
    for u in unmatched:
        files_by_measure.setdefault(u["measure"], set()).add(u["source_file_name"])

    findings = []
    for u in unmatched:
        files = files_by_measure[u["measure"]]
        description = u["reason"]
        if len(files) >= 2:
            description += (
                f" — same measure exists in {len(files)} files ({', '.join(sorted(files))}) — "
                "a pairing the planner could have made."
            )
        findings.append(
            make_finding(
                phase="p4",
                kind="unmatched_measure",
                primary_ref=f"{u['source_file_name']}::{u['measure']}",
                severity="medium",
                title=f"Unmatched measure {u['measure']} in {u['source_file_name']}",
                description=description,
                refs={"files": [u["source_file_name"]]},
                read=["p4/3_tie_plan.json"],
                suggested_action="Check the tie catalogue for a tie_type covering this measure, or confirm it's genuinely untieable.",
            )
        )
    return findings


def _unusable_facts(case_dir: Path) -> list[dict]:
    doc = _read_artifact(case_dir, "fact_table")
    fact_stats = doc.get("stats", {}) if doc else {}
    findings = []
    for reason, count in fact_stats.get("unusable_by_reason", {}).items():
        if count > UNUSABLE_FACTS_FLOOR:
            findings.append(
                make_finding(
                    phase="p4",
                    kind="unusable_facts",
                    primary_ref=reason,
                    severity="medium",
                    title=f"{count} facts unusable: {reason}",
                    description=f"{count} facts carry unusable_reason={reason}.",
                    read=["p4/1_fact_table.json"],
                    suggested_action=(
                        "If the reason starts with p3_flag:, resolve those flags on the "
                        "Categorization tab; if null_value, check p1/p2a2 extraction for that source."
                    ),
                )
            )
    return findings


def _out_of_period_facts(case_dir: Path) -> list[dict]:
    doc = _read_artifact(case_dir, "fact_table")
    fact_stats = doc.get("stats", {}) if doc else {}
    count = fact_stats.get("out_of_period", 0)
    if count > OUT_OF_PERIOD_FLOOR:
        return [
            make_finding(
                phase="p4",
                kind="out_of_period_facts",
                primary_ref=case_dir.name,
                severity="medium",
                title=f"{count} facts out of period",
                description=f"{count} facts fall outside the case period and were never reconciled.",
                read=["p4/1_fact_table.json"],
                suggested_action="Confirm the case period bounds are correct, or that these records genuinely belong to a different period.",
            )
        ]
    return []


def _unpolished_client_question(exception_join: dict) -> list[dict]:
    findings = []
    for exc in exception_join["exceptions"]:
        question = exc.get("client_question")
        if question and _DICT_REPR_RE.search(question):
            findings.append(
                make_finding(
                    phase="p4",
                    kind="unpolished_client_question",
                    primary_ref=exc["exception_id"],
                    severity="medium",
                    title=f"Client question for {exc['exception_id']} leaks internal repr",
                    description=question,
                    refs={"tie_ids": [exc["tie_id"]]},
                    read=["p4/6_outcome_maps.json"],
                    suspect_code=["archive/backend/p4-reconciliation (Sub-R prompt/template)"],
                    suggested_action=(
                        "Fix Sub-R's client-question template to render dims in plain language "
                        "instead of a Python dict-repr; this is a pipeline prompt fix, not a UI patch."
                    ),
                )
            )
    return findings


def _force_flagged_session(case_dir: Path, exception_join: dict) -> list[dict]:
    findings = []
    for session_id in exception_join["current_session_ids"]:
        report_path = case_dir / "p4" / "6_runs" / session_id / "3_report.json"
        if not report_path.exists():
            continue
        report = json.loads(report_path.read_text())
        if report.get("status") == "force_flagged":
            findings.append(
                make_finding(
                    phase="p4",
                    kind="force_flagged_session",
                    primary_ref=session_id,
                    severity="medium",
                    title=f"Session {session_id} force-flagged",
                    description=(
                        f"Sub-R hit the turn cap ({report.get('turns')} turns) and its leftovers were "
                        "force-flagged — a harness verdict, not a model judgment."
                    ),
                    read=[f"p4/6_runs/{session_id}/3_report.json"],
                    suggested_action="Review the session transcript; consider raising the turn cap or simplifying the exception cluster.",
                )
            )
    return findings


def _plan_validation_rejects(case_dir: Path, tie_join: dict) -> list[dict]:
    rejects = tie_join.get("rejected_at_validation", [])
    if not rejects:
        return []
    return [
        make_finding(
            phase="p4",
            kind="plan_validation_rejects",
            primary_ref=case_dir.name,
            severity="medium",
            title=f"{len(rejects)} tie-plan entries rejected at validation",
            description="The planner proposed ties that failed static validation before ever being executed.",
            read=["p4/3_tie_plan.json"],
            suggested_action="Read the rejected entries and the planner's system prompt — this is usually a catalogue mismatch.",
        )
    ]


def _stale_run_dirs(case_dir: Path, exception_join: dict) -> list[dict]:
    current = set(exception_join["current_session_ids"])
    all_sessions = sorted(p.name for p in resolve_run_sessions(case_dir))
    findings = []
    for session_id in all_sessions:
        if session_id in current:
            continue
        findings.append(
            make_finding(
                phase="p4",
                kind="stale_run_dirs",
                primary_ref=session_id,
                severity="info",
                title=f"Stale session dir {session_id}",
                description=(
                    f"p4/6_runs/{session_id} references exception ids absent from the current "
                    "5_exceptions.json — archive only, never joined as current state."
                ),
                read=[f"p4/6_runs/{session_id}/3_report.json"],
                suggested_action="Safe to leave (archive) or prune manually; never read as current state by the client-api.",
            )
        )
    return findings


def _unplaced_aggregates(case_dir: Path) -> list[dict]:
    """info severity precisely because the 0-edges/fully-unplaced case is
    already covered by empty_derivation_graph at high; still fires per file
    so the per-file candidate counts stay visible in the feed."""
    findings = []
    for path in resolve_graphs(case_dir):
        graph = json.loads(path.read_text())
        unplaced = graph.get("unplaced", [])
        if unplaced:
            findings.append(
                make_finding(
                    phase="p4",
                    kind="unplaced_aggregates",
                    primary_ref=graph["source_file_name"],
                    severity="info",
                    title=f"{len(unplaced)} unplaced aggregates in {graph['source_file_name']}",
                    description=f"{len(unplaced)} aggregate candidates the derivation graph never verified.",
                    refs={"files": [graph["source_file_name"]]},
                    read=[str(path.relative_to(case_dir))],
                    suggested_action="Review p2a2's formula-edge extraction for these candidates.",
                )
            )
    return findings


def generate(case_dir: Path) -> list[dict]:
    tie_join = recon.build_tie_join(case_dir)
    exception_join = recon.build_exception_join(case_dir)
    return [
        *_rejected_tie(case_dir, tie_join),
        *_needs_human_exception(exception_join),
        *_empty_derivation_graph(case_dir),
        *_low_reconcilable_share(case_dir),
        *_insufficient_tie(tie_join),
        *_unmatched_measure(tie_join),
        *_unusable_facts(case_dir),
        *_out_of_period_facts(case_dir),
        *_unpolished_client_question(exception_join),
        *_force_flagged_session(case_dir, exception_join),
        *_plan_validation_rejects(case_dir, tie_join),
        *_stale_run_dirs(case_dir, exception_join),
        *_unplaced_aggregates(case_dir),
    ]
