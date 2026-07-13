"""Join 1 (patterns) and Join 2 (record map) — the two case-level joins this
phase's endpoints read from. Memoized on (case_dir, freshness_token); a
changed token means at least one source file changed, so a new entry gets
built rather than reusing stale data (client-design.md's freshness rule —
nothing is ever cached across a token change)."""
from __future__ import annotations

import json
from pathlib import Path

from .registry import load_registry
from .resolve import freshness_token, resolve_artifact

_memo: dict[tuple, object] = {}


def _cached(case_dir: Path, kind: str, builder):
    key = (str(case_dir.resolve()), kind, freshness_token(case_dir))
    if key not in _memo:
        _memo[key] = builder(case_dir)
    return _memo[key]


def _load(path: Path) -> dict:
    return json.loads(path.read_text())


def _build_join1(case_dir: Path) -> list[dict]:
    folded = _load(resolve_artifact(case_dir, "folded_shape"))
    decisions_doc = _load(resolve_artifact(case_dir, "pattern_decisions"))
    decisions = {d["pattern_id"]: d for d in decisions_doc["decisions"]}

    hints_path = resolve_artifact(case_dir, "repair_hints")
    hints = {}
    if hints_path is not None:
        hints = {h["pattern_id"]: h for h in _load(hints_path)["hints"]}

    suggestions_path = resolve_artifact(case_dir, "repair_suggestions")
    suggestions = {}
    if suggestions_path is not None:
        suggestions = {s["pattern_id"]: s for s in _load(suggestions_path)["suggestions"]}

    rows = []
    for pattern in folded["patterns"]:
        pattern_id = pattern["pattern_id"]
        decision = decisions.get(pattern_id)
        outcome = decision["outcome"] if decision else {}
        measure = outcome.get("measure")
        flag_type = outcome.get("flag_type")
        hinted = bool(decision["hinted"]) if decision else False
        suggestion = suggestions.get(pattern_id)
        hint = hints.get(pattern_id)
        has_suggestion = suggestion is not None

        if flag_type:
            bucket = "flagged"
        elif measure is None:
            bucket = "skipped"
        else:
            bucket = "assigned"

        status_dots = []
        if hinted:
            status_dots.append("hinted")
        if flag_type:
            status_dots.append("flagged")
        if bucket == "skipped":
            status_dots.append("skip")
        if bucket == "assigned" and not hinted:
            status_dots.append("clean")
        if flag_type and has_suggestion:
            status_dots.append("suggested")

        row = {
            "pattern_id": pattern_id,
            "template": pattern["template"],
            "source_file_name": pattern["source_file_name"],
            "source_tab": pattern["source_tab"],
            "leaf_count": pattern["leaf_count"],
            "dims_coverage": pattern.get("dims_coverage"),
            "member_ids": pattern["member_ids"],
            "samples": pattern.get("samples"),
            "measure": measure,
            "flag_type": flag_type,
            "flag_description": outcome.get("flag_description"),
            "decided_by": decision.get("decided_by") if decision else None,
            "hinted": hinted,
            "bucket": bucket,
            "has_suggestion": has_suggestion,
            "status_dots": status_dots,
        }
        if hint is not None:
            row["hint"] = hint
        if suggestion is not None:
            row["suggestion"] = suggestion
        rows.append(row)
    return rows


def _build_join2(case_dir: Path) -> dict[str, dict]:
    records_doc = _load(resolve_artifact(case_dir, "case_all_transactions"))
    records = {r["transaction_id"]: dict(r) for r in records_doc["records"]}

    fact_path = resolve_artifact(case_dir, "fact_table")
    if fact_path is not None:
        for fact in _load(fact_path)["facts"]:
            txn_id = fact["transaction_id"]
            if txn_id in records:
                records[txn_id]["usable"] = fact["usable"]
                records[txn_id]["unusable_reason"] = fact["unusable_reason"]
                records[txn_id]["in_period"] = fact["in_period"]
                records[txn_id]["node_role"] = fact["node_role"]
    return records


def _build_stats(case_dir: Path) -> dict:
    return _load(resolve_artifact(case_dir, "case_all_transactions")).get("stats", {})


def build_join1(case_dir: Path) -> list[dict]:
    return _cached(case_dir, "join1", _build_join1)


def build_join2(case_dir: Path) -> dict[str, dict]:
    return _cached(case_dir, "join2", _build_join2)


def get_stats(case_dir: Path) -> dict:
    return _cached(case_dir, "stats", _build_stats)


def build_pattern_detail(case_dir: Path, pattern_id: str) -> dict | None:
    row = next((r for r in build_join1(case_dir) if r["pattern_id"] == pattern_id), None)
    if row is None:
        return None
    join2 = build_join2(case_dir)
    member_leaves = [join2[mid] for mid in row["member_ids"] if mid in join2]
    return {**row, "member_leaves": member_leaves}


def build_measures(case_dir: Path) -> dict:
    join1 = build_join1(case_dir)
    join2 = build_join2(case_dir)
    registry = load_registry(case_dir)

    by_measure: dict[str, dict] = {}
    for row in join1:
        if row["bucket"] != "assigned":
            continue
        measure = row["measure"]
        entry = by_measure.setdefault(
            measure, {"measure": measure, "pattern_count": 0, "leaf_count": 0, "patterns": []}
        )
        entry["pattern_count"] += 1
        entry["leaf_count"] += row["leaf_count"]
        entry["patterns"].append(row["pattern_id"])

    value_sums: dict[str, float] = {}
    for record in join2.values():
        measure = record.get("measure")
        value = record.get("value")
        if measure is None or value is None:
            continue
        value_sums[measure] = value_sums.get(measure, 0.0) + value

    measures = []
    for measure, entry in sorted(by_measure.items()):
        badge = registry.get(measure, {})
        kind = badge.get("kind")
        row = {**entry, "kind": kind, "normal_side": badge.get("normal_side")}
        if kind == "monetary":
            row["value_sum"] = value_sums.get(measure, 0.0)
        measures.append(row)

    flagged_leaf_count = sum(r["leaf_count"] for r in join1 if r["bucket"] == "flagged")
    skipped_leaf_count = sum(r["leaf_count"] for r in join1 if r["bucket"] == "skipped")

    return {
        "measures": measures,
        "pinned": [
            {"status": "flagged", "leaf_count": flagged_leaf_count},
            {"status": "skipped", "leaf_count": skipped_leaf_count},
        ],
    }


# matches client-design.md's low_file_assignment finding threshold default
LOW_FILE_ASSIGNMENT_THRESHOLD = 75.0


def build_case_summary(case_dir: Path) -> dict:
    """Case Summary's tallies are a record-level pass over case_all_
    transactions (p3-spec §Case Summary) — each record already carries its
    own measure/flag_type, propagated per-record by p3. This is a different
    number from Join 1's pattern-level leaf_count sums (build_measures'
    pinned buckets)."""
    join2 = build_join2(case_dir)
    stats = get_stats(case_dir)

    by_file: dict[str, dict] = {}
    flagged_by_type: dict[str, int] = {}
    assigned = flagged = skipped = 0

    for record in join2.values():
        measure = record.get("measure")
        flag_type = record.get("flag_type")
        file_name = record.get("source_file_name")
        file_entry = by_file.setdefault(
            file_name, {"source_file_name": file_name, "record_count": 0, "assigned_count": 0}
        )
        file_entry["record_count"] += 1

        if flag_type:
            flagged += 1
            flagged_by_type[flag_type] = flagged_by_type.get(flag_type, 0) + 1
        elif measure is None:
            skipped += 1
        else:
            assigned += 1
            file_entry["assigned_count"] += 1

    total = len(join2)

    def pct(count: int) -> float:
        return (count / total * 100) if total else 0.0

    by_file_rows = []
    for file_name, entry in sorted(by_file.items()):
        assigned_pct = (
            entry["assigned_count"] / entry["record_count"] * 100 if entry["record_count"] else 0.0
        )
        by_file_rows.append(
            {
                "source_file_name": file_name,
                "record_count": entry["record_count"],
                "assigned_pct": assigned_pct,
                "low_assignment": assigned_pct < LOW_FILE_ASSIGNMENT_THRESHOLD,
            }
        )

    return {
        "records": total,
        "files": len(by_file_rows),
        "review_complete": stats.get("review_complete"),
        "assigned": {"count": assigned, "pct": pct(assigned)},
        "flagged": {"count": flagged, "pct": pct(flagged), "by_type": flagged_by_type},
        "skipped": {"count": skipped, "pct": pct(skipped)},
        "by_file": by_file_rows,
    }
