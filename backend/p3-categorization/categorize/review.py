"""Human Review — the write-path contract for finalizing a case (p3-spec.md
§6). Not a UI: every human action funnels through the same Operator cascade
as §4 (pattern-level action, mechanical cascade to member records,
append-only edit_log), so there is exactly one writer for the whole system,
human or agent.
"""

from __future__ import annotations

import datetime as _dt

_ACTIONS = {"override", "resolve_flag", "accept_suggestion", "reject_suggestion"}


class ReviewActionError(Exception):
    pass


def review_action(case_all_transactions: dict, folded_shape: dict, pattern_id: str,
                   action: dict, by: str, *, suggestions: dict | None = None) -> dict:
    """action: {"type": "override"|"resolve_flag"|"accept_suggestion"|"reject_suggestion",
    "measure": ..., "flag_type": ..., "flag_description": ...} — fields used
    depend on type. Returns the (mutated in place) case_all_transactions."""
    action_type = action.get("type")
    if action_type not in _ACTIONS:
        raise ReviewActionError(f"unknown review action {action_type!r} (expected one of {sorted(_ACTIONS)})")

    patterns_by_id = {p["pattern_id"]: p for p in folded_shape["patterns"]}
    pattern = patterns_by_id.get(pattern_id)
    if pattern is None:
        raise ReviewActionError(f"pattern_id {pattern_id!r} not found in folded_shape")

    now = _now_iso()

    if action_type == "reject_suggestion":
        if suggestions is None:
            raise ReviewActionError("reject_suggestion requires the suggestions artifact")
        _set_suggestion_status(suggestions, pattern_id, "rejected")
        return case_all_transactions  # pattern stays flagged — no cascade to members

    if action_type == "accept_suggestion":
        if suggestions is None:
            raise ReviewActionError("accept_suggestion requires the suggestions artifact")
        suggestion = _find_suggestion(suggestions, pattern_id)
        measure = suggestion["suggested_measure"]
        outcome = {"measure": measure, "flag_type": None, "flag_description": None}
        _set_suggestion_status(suggestions, pattern_id, "accepted")
    elif action_type == "override":
        outcome = {
            "measure": action.get("measure"),
            "flag_type": action.get("flag_type"),
            "flag_description": action.get("flag_description"),
        }
    else:  # resolve_flag
        outcome = {
            "measure": action.get("measure"),
            "flag_type": None,
            "flag_description": None,
        }

    records_by_id = {r["transaction_id"]: r for r in case_all_transactions["records"]}
    for member_id in pattern["member_ids"]:
        record = records_by_id.get(member_id)
        if record is None or record.get("pattern_id") != pattern_id:
            continue
        record["measure"] = outcome["measure"]
        record["flag_type"] = outcome["flag_type"]
        record["flag_description"] = outcome["flag_description"]
        record.setdefault("edit_log", []).append({"by": by, "at": now, "action": action_type})
        record["updated_at"] = now

    return case_all_transactions


def _find_suggestion(suggestions: dict, pattern_id: str) -> dict:
    for s in suggestions.get("suggestions", []):
        if s["pattern_id"] == pattern_id:
            return s
    raise ReviewActionError(f"no suggestion for pattern_id {pattern_id!r}")


def _set_suggestion_status(suggestions: dict, pattern_id: str, status: str) -> None:
    for s in suggestions.get("suggestions", []):
        if s["pattern_id"] == pattern_id:
            s["status"] = status
            return
    raise ReviewActionError(f"no suggestion for pattern_id {pattern_id!r}")


def is_review_complete(case_all_transactions: dict) -> bool:
    return all(r.get("flag_type") is None for r in case_all_transactions["records"])


def finalize(case_all_transactions: dict) -> dict:
    case_all_transactions.setdefault("stats", {})["review_complete"] = is_review_complete(case_all_transactions)
    return case_all_transactions


def _now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")
