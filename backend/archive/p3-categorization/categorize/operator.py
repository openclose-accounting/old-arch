"""Operator — the only thing that writes case_all_transactions.json
(p3-spec.md §4). Rewritten around case_all_transactions (no board to move ids
through, per p3-design.md's porting map): expands each pattern outcome to its
member_ids via p2a2's fold, stamps exactly five fields on every member
record, runs the coverage check (every record in the case terminal — else
hard error, nothing partial ships), and emits pattern_decisions.json.
"""

from __future__ import annotations

import datetime as _dt

from .models import Decision


class CoverageError(Exception):
    """A record in the case never received a terminal outcome — hard fail,
    nothing partial ships (p3-spec.md §4)."""


class RecordMismatchError(Exception):
    """A member record's p2a2-stamped pattern_id doesn't match the pattern
    being expanded — Operator error, no write (design.md edge cases)."""


def apply(outcomes: dict, folded_shape: dict, case_all_transactions: dict,
          hints: dict, agent_ids: dict) -> tuple[dict, dict]:
    """outcomes: {pattern_id: {measure, flag_type, flag_description}}.
    agent_ids: {pattern_id: "C-n"} — which session decided it, for edit_log
    attribution and decided_by. Returns (case_all_transactions, pattern_decisions)."""
    records_by_id = {r["transaction_id"]: r for r in case_all_transactions["records"]}
    patterns_by_id = {p["pattern_id"]: p for p in folded_shape["patterns"]}
    hinted_ids = {h["pattern_id"] for h in hints.get("hints", [])}
    now = _now_iso()

    written_pattern_ids: set[str] = set()
    decisions = []

    for pattern_id, outcome in outcomes.items():
        pattern = patterns_by_id.get(pattern_id)
        if pattern is None:
            continue  # not this case's pattern — harness already scoped this per file

        agent_id = agent_ids.get(pattern_id, "unknown")
        for member_id in pattern["member_ids"]:
            record = records_by_id.get(member_id)
            if record is None:
                continue
            if record.get("pattern_id") != pattern_id:
                raise RecordMismatchError(
                    f"record {member_id} pattern_id {record.get('pattern_id')!r} "
                    f"!= expanding pattern {pattern_id!r}"
                )
            _write_record(record, outcome, agent_id, now)

        written_pattern_ids.add(pattern_id)
        decisions.append(Decision(
            pattern_id=pattern_id,
            source_file_name=pattern["source_file_name"],
            template=pattern["template"],
            leaf_count=pattern["leaf_count"],
            outcome=outcome,
            decided_by=f"agent:{agent_id}",
            hinted=pattern_id in hinted_ids,
            samples=pattern["samples"],
        ).as_dict())

    _coverage_check(folded_shape, written_pattern_ids)

    summary = _summary(decisions)
    pattern_decisions = {
        "case_id": case_all_transactions.get("case_id"),
        "decisions": decisions,
        "summary": summary,
    }
    return case_all_transactions, pattern_decisions


def _write_record(record: dict, outcome: dict, agent_id: str, now: str) -> None:
    record["measure"] = outcome.get("measure")
    record["flag_type"] = outcome.get("flag_type")
    record["flag_description"] = outcome.get("flag_description")
    record.setdefault("edit_log", []).append({
        "by": f"agent:{agent_id}", "at": now, "action": "categorize",
    })
    record["updated_at"] = now


def _coverage_check(folded_shape: dict, written_pattern_ids: set[str]) -> None:
    all_pattern_ids = {p["pattern_id"] for p in folded_shape["patterns"]}
    missing = all_pattern_ids - written_pattern_ids
    if missing:
        raise CoverageError(f"{len(missing)} pattern(s) never received a terminal outcome: {sorted(missing)}")


def _summary(decisions: list[dict]) -> dict:
    clean = sum(1 for d in decisions if d["outcome"].get("measure") and d["outcome"].get("flag_type") is None)
    skips = sum(1 for d in decisions if d["outcome"].get("measure") is None and d["outcome"].get("flag_type") is None)
    flagged = sum(1 for d in decisions if d["outcome"].get("flag_type") is not None)
    hinted = sum(1 for d in decisions if d["hinted"])
    return {"patterns": len(decisions), "clean": clean, "skips": skips, "flagged": flagged, "hinted": hinted}


def _now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")
