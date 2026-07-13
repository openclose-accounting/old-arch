"""Join 3 (ties/exceptions) — the p4 tab's read layer, mirroring joins.py's
shape: tie_plan ⋈ tie_results keyed tie_id; exceptions ⋈ outcome_maps ⋈
clusters ⋈ *current* 6_runs sessions keyed exception_id. Memoized on
freshness_token like joins.py — a changed token drops both memos.

Stale-session guard (client-design.md §Freshness): current state comes from
`6_outcome_maps.json` + `5_exceptions.json` only. `6_runs/R-n` dirs are
resolved on demand and only counted "current" when one of their
flagged/resolved/unresolved ids appears in the case's *current*
`5_exceptions.json` — orphaned dirs from a prior rerun are never joined in
as if they were live state."""
from __future__ import annotations

import json
from pathlib import Path

from .resolve import (
    freshness_token,
    resolve_artifact,
    resolve_graphs,
    resolve_planner_run,
    resolve_run_session,
    resolve_run_sessions,
    resolve_tie_catalogue,
)

_memo: dict[tuple, object] = {}


def _cached(case_dir: Path, kind: str, builder):
    key = (str(case_dir.resolve()), kind, freshness_token(case_dir))
    if key not in _memo:
        _memo[key] = builder(case_dir)
    return _memo[key]


def _load(path: Path) -> dict:
    return json.loads(path.read_text())


def _load_or(path: Path | None, default: dict) -> dict:
    return _load(path) if path is not None else default


def _current_sessions(case_dir: Path, current_exception_ids: set[str]) -> dict[str, dict]:
    """Sub-R session reports whose flagged/resolved/unresolved ids overlap
    the case's *current* exceptions — i.e. sessions from the latest p4 run,
    never a stale dir left over from an earlier rerun."""
    sessions = {}
    for session_dir in resolve_run_sessions(case_dir):
        report_path = session_dir / "3_report.json"
        if not report_path.exists():
            continue
        report = _load(report_path)
        touched = (
            set(report.get("flagged", []))
            | set(report.get("resolved", []))
            | set(report.get("unresolved", []))
        )
        if touched & current_exception_ids:
            sessions[session_dir.name] = report
    return sessions


def _build_exception_join(case_dir: Path) -> dict:
    exceptions_doc = _load_or(
        resolve_artifact(case_dir, "exceptions"), {"exceptions": [], "clusters": []}
    )
    exceptions = exceptions_doc["exceptions"]
    clusters = {c["cluster_id"]: c for c in exceptions_doc.get("clusters", [])}
    outcomes = _load_or(resolve_artifact(case_dir, "outcome_maps"), {"outcomes": {}})["outcomes"]

    current_ids = {e["exception_id"] for e in exceptions}
    sessions = _current_sessions(case_dir, current_ids)
    session_for_exception: dict[str, str] = {}
    for session_id, report in sessions.items():
        touched = (
            report.get("flagged", []) + report.get("resolved", []) + report.get("unresolved", [])
        )
        for eid in touched:
            session_for_exception[eid] = session_id

    fact_map = build_fact_map(case_dir)
    rows = []
    for exc in exceptions:
        outcome = outcomes.get(exc["exception_id"], {})
        session_id = session_for_exception.get(exc["exception_id"])
        session_report = sessions.get(session_id) if session_id else None
        cluster = clusters.get(exc.get("cluster_id"))
        isolated_to = exc.get("isolated_to", {})
        rows.append(
            {
                **exc,
                "resolution": outcome.get("resolution"),
                "flag_type": outcome.get("flag_type"),
                "flag_description": outcome.get("flag_description"),
                "client_question": outcome.get("client_question"),
                "evidence": outcome.get("evidence", []),
                "cluster_signature": cluster.get("shared_signature") if cluster else None,
                "session_id": session_id,
                "session_status": session_report.get("status") if session_report else None,
                "session_turns": session_report.get("turns") if session_report else None,
                "lhs_facts": _resolve_ids(fact_map, isolated_to.get("lhs_ids", [])),
                "rhs_facts": _resolve_ids(fact_map, isolated_to.get("rhs_ids", [])),
            }
        )
    return {"exceptions": rows, "current_session_ids": sorted(sessions.keys())}


def build_exception_join(case_dir: Path) -> dict:
    return _cached(case_dir, "exception_join", _build_exception_join)


def _build_tie_join(case_dir: Path) -> dict:
    plan = _load_or(
        resolve_artifact(case_dir, "tie_plan"),
        {"tie_instances": [], "unmatched_measures": [], "rejected_at_validation": []},
    )
    results = _load_or(resolve_artifact(case_dir, "tie_results"), {"ties": []})
    results_by_id = {t["tie_id"]: t for t in results["ties"]}

    exception_counts: dict[str, int] = {}
    for exc in build_exception_join(case_dir)["exceptions"]:
        tie_id = exc.get("tie_id")
        if tie_id:
            exception_counts[tie_id] = exception_counts.get(tie_id, 0) + 1

    rows = []
    for plan_row in plan["tie_instances"]:
        tie_id = plan_row["tie_id"]
        result_row = results_by_id.get(tie_id, {})
        rows.append(
            {
                "tie_id": tie_id,
                "tie_type": plan_row["tie_type"],
                "lhs": plan_row["lhs"],
                "rhs": plan_row["rhs"],
                "align_on": plan_row["align_on"],
                "tolerance": plan_row["tolerance"],
                "rationale": plan_row["rationale"],
                "status": result_row.get("status"),
                "checked": result_row.get("checked", 0),
                "matched": result_row.get("matched", 0),
                "within_tolerance": result_row.get("within_tolerance", 0),
                "mismatched": result_row.get("mismatched", 0),
                "one_sided": result_row.get("one_sided", 0),
                "score": result_row.get("score", 0.0),
                "retry": result_row.get("retry"),
                "exception_count": exception_counts.get(tie_id, 0),
            }
        )
    return {
        "ties": rows,
        "unmatched_measures": plan["unmatched_measures"],
        "rejected_at_validation": plan.get("rejected_at_validation", []),
    }


def build_tie_join(case_dir: Path) -> dict:
    return _cached(case_dir, "tie_join", _build_tie_join)


def _catalogue(case_dir: Path) -> dict:
    # shared across all cases (input/tie_catalogue/ is repo-root, not
    # per-case) but memoized per case_dir anyway — cheap either way.
    return _load(resolve_tie_catalogue())


# matches p4-audit-ui-spec.md §Screen R2's fixed tolerance dictionary, but
# computed from the catalogue's actual numeric fields rather than hardcoded
# so it stays correct if the catalogue's numbers ever change.
def tolerance_label(policy_name: str | None, catalogue: dict) -> str | None:
    if not policy_name:
        return None
    policy = catalogue.get("tolerance_policies", {}).get(policy_name)
    if policy is None:
        return policy_name
    kind = policy.get("kind", policy_name)
    if kind == "exact":
        return f"|diff| ≤ {policy['abs_tolerance']}"
    if kind == "cash_rounding":
        return f"|diff| ≤ {policy['unit']} × cash-transaction count"
    if kind == "lag_window":
        return f"±{policy['max_offset_days']} days, best offset kept"
    if kind == "lag_and_fee":
        return f"±{policy['max_offset_days']} days, plus fitted fee ≤{policy['max_fee_rate'] * 100:.1f}%"
    return policy_name


def _build_fact_map(case_dir: Path) -> dict[str, dict]:
    fact_doc = _load_or(resolve_artifact(case_dir, "fact_table"), {"facts": []})
    return {f["transaction_id"]: f for f in fact_doc["facts"]}


def build_fact_map(case_dir: Path) -> dict[str, dict]:
    return _cached(case_dir, "fact_map", _build_fact_map)


def _resolve_ids(fact_map: dict[str, dict], ids: list[str]) -> list[dict]:
    return [
        {
            "transaction_id": tid,
            "source_infile_path": fact_map[tid]["source_infile_path"],
            "value": fact_map[tid]["value"],
        }
        for tid in ids
        if tid in fact_map
    ]


def build_tie_detail(case_dir: Path, tie_id: str) -> dict | None:
    join = build_tie_join(case_dir)
    row = next((r for r in join["ties"] if r["tie_id"] == tie_id), None)
    if row is None:
        return None
    results = _load_or(resolve_artifact(case_dir, "tie_results"), {"ties": []})
    result_row = next((t for t in results["ties"] if t["tie_id"] == tie_id), {})
    tie_exceptions = [e for e in build_exception_join(case_dir)["exceptions"] if e.get("tie_id") == tie_id]

    fact_map = build_fact_map(case_dir)
    instances = []
    for instance in result_row.get("instances", []):
        instances.append(
            {
                **instance,
                "lhs_facts": _resolve_ids(fact_map, instance["lhs_ids"]),
                "rhs_facts": _resolve_ids(fact_map, instance["rhs_ids"]),
            }
        )

    return {
        **row,
        "instances": instances,
        "tolerance_label": tolerance_label(row["tolerance"].get("policy"), _catalogue(case_dir)),
        "exceptions": tie_exceptions,
    }


def build_recon_summary(case_dir: Path) -> dict:
    fact_stats = _load_or(resolve_artifact(case_dir, "fact_table"), {}).get("stats", {})
    total = fact_stats.get("facts", 0)
    unusable = fact_stats.get("unusable", 0)
    out_of_period = fact_stats.get("out_of_period", 0)
    reconcilable = max(total - unusable - out_of_period, 0)

    ties = build_tie_join(case_dir)["ties"]
    confirmed = [t for t in ties if t["status"] == "confirmed"]
    rejected = [t for t in ties if t["status"] == "rejected"]
    insufficient = [t for t in ties if t["status"] == "insufficient"]

    exceptions = build_exception_join(case_dir)["exceptions"]
    needs_human = sum(1 for e in exceptions if e["resolution"] != "explained")
    auto_explained = sum(1 for e in exceptions if e["resolution"] == "explained")

    graphs = [_load(p) for p in resolve_graphs(case_dir)]
    empty_graphs = sum(1 for g in graphs if len(g["edges"]) == 0)
    unplaced_total = sum(len(g.get("unplaced", [])) for g in graphs)

    status = _load_or(resolve_artifact(case_dir, "recon_report"), {}).get("status")

    return {
        "status": status,
        "facts": {
            "total": total,
            "unusable": unusable,
            "unusable_by_reason": fact_stats.get("unusable_by_reason", {}),
            "out_of_period": out_of_period,
            "reconcilable": reconcilable,
            "reconcilable_pct": (reconcilable / total * 100) if total else 0.0,
        },
        "ties": {"confirmed": len(confirmed), "rejected": len(rejected), "insufficient": len(insufficient)},
        "instances": {
            # scoped to confirmed ties only — rejected ties' mismatches are
            # pairing errors, not case-wide discrepancies (p4-spec's
            # mandatory which-ties footnote rule)
            "matched": sum(t["matched"] for t in confirmed),
            "within_tolerance": sum(t["within_tolerance"] for t in confirmed),
            "mismatched": sum(t["mismatched"] for t in confirmed),
            "rejected_mismatched": sum(t["mismatched"] for t in rejected),
        },
        "exceptions": {"needs_human": needs_human, "auto_explained": auto_explained},
        "coverage": {
            "unmatched_measures": len(build_tie_join(case_dir)["unmatched_measures"]),
            "unplaced_aggregates": unplaced_total,
            "empty_graphs": empty_graphs,
            "total_graphs": len(graphs),
        },
    }


def build_coverage(case_dir: Path) -> dict:
    tie_join = build_tie_join(case_dir)
    graphs = [_load(p) for p in resolve_graphs(case_dir)]
    fact_stats = _load_or(resolve_artifact(case_dir, "fact_table"), {}).get("stats", {})
    return {
        "unmatched_measures": tie_join["unmatched_measures"],
        "unplaced_by_file": [
            {"source_file_name": g["source_file_name"], "count": len(g.get("unplaced", []))}
            for g in graphs
        ],
        "unusable_by_reason": fact_stats.get("unusable_by_reason", {}),
        "out_of_period": fact_stats.get("out_of_period", 0),
        "insufficient_tie_ids": [t["tie_id"] for t in tie_join["ties"] if t["status"] == "insufficient"],
    }


def session_detail(case_dir: Path, r_id: str) -> dict | None:
    session_dir = resolve_run_session(case_dir, r_id)
    if session_dir is None:
        return None
    report_path = session_dir / "3_report.json"
    transcript_path = session_dir / "2_transcript.json"
    dispatch_path = session_dir / "1_dispatch.json"
    return {
        "session_id": r_id,
        "report": _load(report_path) if report_path.exists() else None,
        "transcript": _load(transcript_path) if transcript_path.exists() else None,
        "dispatch": _load(dispatch_path) if dispatch_path.exists() else None,
    }


def planner_session(case_dir: Path) -> dict | None:
    run_dir = resolve_planner_run(case_dir)
    if run_dir is None:
        return None
    transcript_path = run_dir / "2_transcript.json"
    dispatch_path = run_dir / "1_dispatch.json"
    return {
        "transcript": _load(transcript_path) if transcript_path.exists() else None,
        "dispatch": _load(dispatch_path) if dispatch_path.exists() else None,
    }
