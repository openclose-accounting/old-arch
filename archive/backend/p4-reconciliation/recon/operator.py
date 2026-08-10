"""§7 Operator -> recon_report.json (p4-spec.md §7). The single deterministic
writer that merges tie results, auto-explained exceptions, Sub-R resolutions,
and coverage into the case's final artifact, and appends flags to a *copy* of
case_all_transactions — p3's own file is never touched (p4-design.md: "each
phase's final artifact stays immutable once its successor exists").
"""

from __future__ import annotations

import copy
import datetime as _dt


def finalize(case: dict, p3_case_all_transactions: dict, fact_stats: dict, graphs: list[dict],
             tie_plan: dict, tie_results: dict, exceptions_doc: dict, outcome_maps: dict,
             agent_ids: dict[str, str]) -> tuple[dict, dict]:
    """agent_ids: {exception_id: "R-n"} for needs_interpretation exceptions
    that reached Sub-R — auto_explained exceptions are attributed to
    "operator:p4" (no LLM involved). `tie_plan` is §3's own output (not
    `tie_results`, which is §4's — `unmatched_measures` is a planner-level
    concept, produced before confirmation ever runs). Returns
    (recon_report, case_all_transactions_copy)."""
    now = _now_iso()
    merged_exceptions = []
    client_questions: list[dict] = []
    needs_human = 0
    write_backs: list[dict] = []  # [{transaction_ids, flag_type, flag_description, by}]

    for exc in exceptions_doc["exceptions"]:
        merged = dict(exc)
        if exc["status"] == "auto_explained":
            hit = next((h for h in exc["detector_hits"] if h["confidence"] == "high"), None)
            merged["resolution"] = "explained"
            merged["flag_type"] = None
            merged["flag_description"] = None
            merged["explained_by"] = hit["detector"] if hit else None
            merged["client_question"] = None
            merged["by"] = "operator:p4"
        else:
            outcome = outcome_maps.get(exc["exception_id"])
            by = agent_ids.get(exc["exception_id"], "unknown")
            if outcome is None:
                outcome = {"resolution": None, "flag_type": "other",
                           "flag_description": "no Sub-R outcome recorded", "client_question": None,
                           "evidence": []}
            merged.update(outcome)
            merged["explained_by"] = None
            merged["by"] = f"agent:{by}"

            if merged["flag_type"] is not None:
                needs_human += 1
                ids = exc["isolated_to"]["lhs_ids"] + exc["isolated_to"]["rhs_ids"]
                write_backs.append({
                    "transaction_ids": ids, "flag_type": merged["flag_type"],
                    "flag_description": merged["flag_description"], "by": merged["by"],
                })
                if merged.get("client_question"):
                    client_questions.append({"question": merged["client_question"],
                                              "from_exceptions": [exc["exception_id"]]})

        merged_exceptions.append(merged)

    client_questions = _dedup_questions(client_questions)

    tie_summaries = [{k: v for k, v in t.items() if k != "instances"} for t in tie_results["ties"]]
    confirmed_ties = [t for t in tie_results["ties"] if t["status"] == "confirmed"]
    confirmed = len(confirmed_ties)
    rejected = sum(1 for t in tie_results["ties"] if t["status"] == "rejected")
    insufficient = sum(1 for t in tie_results["ties"] if t["status"] == "insufficient")
    # Scoped to confirmed ties only — a rejected tie's "checked" count is 28
    # mismatches from a wrong hypothesis, not real reconciliation activity;
    # mixing it in would understate the true match rate of the ties that
    # actually hold (p4-task.md audit finding).
    instances_checked = sum(t["checked"] for t in confirmed_ties)
    matched = sum(t["matched"] + t["within_tolerance"] for t in confirmed_ties)
    auto_explained = sum(1 for e in merged_exceptions if e["status"] == "auto_explained")

    coverage = {
        "unmatched_measures": tie_plan.get("unmatched_measures", []),
        "rejected_at_validation": tie_plan.get("rejected_at_validation", []),
        "insufficient_ties": [t["tie_id"] for t in tie_results["ties"] if t["status"] == "insufficient"],
        "rejected_ties": [t["tie_id"] for t in tie_results["ties"] if t["status"] == "rejected"],
        "unplaced_aggregates": [
            {"source_file_name": g["source_file_name"], **u}
            for g in graphs for u in g.get("unplaced", [])
        ],
        "unusable_facts": fact_stats.get("unusable_by_reason", {}),
    }

    recon_report = {
        "case_id": case.get("case_id"),
        "status": "recon_complete",
        "summary": {
            "ties_confirmed": confirmed, "ties_rejected": rejected, "ties_insufficient": insufficient,
            "instances_checked": instances_checked, "matched": matched,
            "auto_explained": auto_explained, "needs_human": needs_human,
        },
        "ties": tie_summaries,
        "exceptions": merged_exceptions,
        "client_questions": client_questions,
        "coverage": coverage,
        "edit_log": [{"by": "operator:p4", "at": now}],
    }

    case_all_transactions_copy = copy.deepcopy(p3_case_all_transactions)
    _apply_write_backs(case_all_transactions_copy, write_backs, now)

    return recon_report, case_all_transactions_copy


def _dedup_questions(questions: list[dict]) -> list[dict]:
    by_text: dict[str, dict] = {}
    for q in questions:
        entry = by_text.setdefault(q["question"], {"question": q["question"], "from_exceptions": []})
        entry["from_exceptions"].extend(q["from_exceptions"])
    return list(by_text.values())


def _apply_write_backs(case_all_transactions: dict, write_backs: list[dict], now: str) -> None:
    records_by_id = {r["transaction_id"]: r for r in case_all_transactions.get("records", [])}
    for wb in write_backs:
        for tid in wb["transaction_ids"]:
            record = records_by_id.get(tid)
            if record is None:
                continue
            record["flag_type"] = wb["flag_type"]
            record["flag_description"] = wb["flag_description"]
            record.setdefault("edit_log", []).append({"by": wb["by"], "at": now, "action": "p4_recon_flag"})
            record["updated_at"] = now


def _now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")
