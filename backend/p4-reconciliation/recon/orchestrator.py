"""§6 Orchestrator — dumb dispatcher, one Sub-R per §5 cluster (p4-spec.md §6
step 1). `auto_explained` exceptions never reach here — they skip straight to
§7 (p4-spec.md's gel check)."""

from __future__ import annotations

from .models import SubRDispatchPacket

_CASE_PASSTHROUGH_KEYS = ("case_id", "client_id", "entity_type", "country", "period", "user_notes")


def dispatch(case: dict, exceptions_doc: dict, tie_results: dict, tie_plan: dict,
             *, start_n: int = 1) -> list[SubRDispatchPacket]:
    """`tie_plan` (§3's own output) is where `unmatched_measures` actually
    lives — `tie_results` (§4's output) has no such field."""
    exceptions_by_id = {e["exception_id"]: e for e in exceptions_doc["exceptions"]}
    tie_results_by_id = {t["tie_id"]: t for t in tie_results["ties"]}
    outlets = sorted({f["outlet"] for f in case.get("files", []) if f.get("outlet")})
    case_ctx = {k: case[k] for k in _CASE_PASSTHROUGH_KEYS if k in case}
    unmatched = tie_plan.get("unmatched_measures", [])

    packets = []
    for i, cluster in enumerate(exceptions_doc["clusters"]):
        cluster_exceptions = [exceptions_by_id[eid] for eid in cluster["exception_ids"] if eid in exceptions_by_id]
        tie_ids = {e["tie_id"] for e in cluster_exceptions}
        tie_context = {
            tid: _tie_summary(tie_results_by_id[tid]) for tid in tie_ids if tid in tie_results_by_id
        }
        packets.append(SubRDispatchPacket(
            sub_agent_id=f"R-{start_n + i}",
            case=dict(case_ctx),
            outlets=outlets,
            cluster={"cluster_id": cluster["cluster_id"], "exceptions": cluster_exceptions},
            tie_context=tie_context,
            coverage_context={"unmatched_measures": unmatched},
        ))
    return packets


def _tie_summary(tie_result: dict) -> dict:
    return {k: v for k, v in tie_result.items() if k != "instances"}
