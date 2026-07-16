"""Join 4 (reverse indexes) + Transaction Journey assembly — the shared
spec's drill-down terminus (audit-ui-shared.md §Transaction Journey). One
request, one JSON: the tie-participation lookup (scan every tie's instances
for one id) and the exception/graph lookups are exactly the kind of join the
frontend shouldn't reimplement, so the backend indexes them once per case
load and this module walks them for a single transaction_id."""
from __future__ import annotations

import json
from pathlib import Path

from . import joins, recon
from .registry import load_registry
from .resolve import freshness_token, resolve_artifact, resolve_graphs, resolve_p1_result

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


def _find_record(records_doc: dict, txn_id: str) -> dict | None:
    return next((r for r in records_doc.get("records", []) if r["transaction_id"] == txn_id), None)


def _build_reverse_indexes(case_dir: Path) -> dict:
    tie_index: dict[str, list[dict]] = {}
    results = _load_or(resolve_artifact(case_dir, "tie_results"), {"ties": []})
    for tie in results.get("ties", []):
        for instance in tie.get("instances", []):
            for tid in instance.get("lhs_ids", []):
                tie_index.setdefault(tid, []).append({"tie_id": tie["tie_id"], "side": "lhs"})
            for tid in instance.get("rhs_ids", []):
                tie_index.setdefault(tid, []).append({"tie_id": tie["tie_id"], "side": "rhs"})

    exception_index: dict[str, list[dict]] = {}
    for exc in recon.build_exception_join(case_dir)["exceptions"]:
        for tid in exc["isolated_to"].get("lhs_ids", []):
            exception_index.setdefault(tid, []).append({"exception_id": exc["exception_id"], "side": "lhs"})
        for tid in exc["isolated_to"].get("rhs_ids", []):
            exception_index.setdefault(tid, []).append({"exception_id": exc["exception_id"], "side": "rhs"})

    graph_index: dict[str, list[dict]] = {}
    graph_summary: dict[str, dict] = {}
    for graph_path in resolve_graphs(case_dir):
        graph = _load(graph_path)
        file_name = graph["source_file_name"]
        graph_summary[file_name] = {"edge_count": len(graph.get("edges", []))}
        for edge in graph.get("edges", []):
            parent = edge["parent"]
            graph_index.setdefault(parent, []).append(
                {"role": "parent", "source_file_name": file_name, "children": edge["children"], "op": edge["op"]}
            )
            for child in edge["children"]:
                graph_index.setdefault(child, []).append(
                    {"role": "child", "source_file_name": file_name, "parent": parent, "op": edge["op"]}
                )

    return {"ties": tie_index, "exceptions": exception_index, "graph": graph_index, "graph_summary": graph_summary}


def build_reverse_indexes(case_dir: Path) -> dict:
    return _cached(case_dir, "reverse_indexes", _build_reverse_indexes)


def _find_p1_row(
    case_dir: Path,
    source_file_name: str,
    source_tab: str,
    source_cell: str | None,
    source_infile_path: str,
) -> dict | None:
    """Answers "what did p1 actually extract for this transaction" honestly.
    An exact `source_cell` match wins outright. Failing that, a transaction's
    `source_infile_path` is always `<p1 row key>.<column label>` (p2a2 §1's
    minting convention), so a prefix match against p1's row keys finds the
    same *row* even when this specific column was never captured as a cell —
    letting the journey distinguish "p1 saw this row but not this column"
    from "p1 never saw this row at all" instead of just going blank."""
    path = resolve_p1_result(case_dir, source_file_name)
    if path is None:
        return None
    doc = _load(path)
    row_hit = None
    for sheet in doc.get("sheets", []):
        if sheet.get("sheet") != source_tab:
            continue
        for table in sheet.get("tables", []):
            for row in table.get("rows", []):
                values = row.get("values", {})
                if source_cell is not None:
                    for label, cell in values.items():
                        if cell.get("source_cell") == source_cell:
                            return {
                                "matched": True,
                                "table_title": table.get("table_title"),
                                "row_key": row.get("key"),
                                "label": label,
                                "value": cell.get("value"),
                                "value_formatted": cell.get("value_formatted"),
                                "source_cell": cell.get("source_cell"),
                                "captured_labels": sorted(values.keys()),
                            }
                key = row.get("key")
                if row_hit is None and key and source_infile_path.startswith(f"{key}."):
                    row_hit = {
                        "matched": False,
                        "table_title": table.get("table_title"),
                        "row_key": key,
                        "label": None,
                        "value": None,
                        "value_formatted": None,
                        "source_cell": None,
                        "captured_labels": sorted(values.keys()),
                    }
    return row_hit


def _build_measure_info(case_dir: Path, current: dict, pattern: dict | None) -> dict:
    """Full measure detail for the Transaction Information panel's Measure
    sub-component — applies "regardless of status" (client-task.md's phase
    ⑤ note): an assigned leaf gets the case-wide registry badge + rollup
    stats from build_measures; a flagged leaf with a §5 suggestion still
    gets the *suggested* measure's registry badge (clearly marked
    unaccepted) so a human doesn't have to open Pattern Detail separately
    just to see what kind/normal_side a candidate measure carries; a leaf
    with neither is honestly "unassigned", not omitted."""
    measure_id = current.get("measure")
    if measure_id:
        row = next((m for m in joins.build_measures(case_dir)["measures"] if m["measure"] == measure_id), None)
        if row is not None:
            return {"status": "assigned", **row}
        return {"status": "assigned", "measure": measure_id}

    suggested = (pattern or {}).get("suggestion", {}).get("suggested_measure") if pattern else None
    if suggested:
        badge = load_registry(case_dir).get(suggested, {})
        return {
            "status": "suggested",
            "measure": suggested,
            "kind": badge.get("kind"),
            "normal_side": badge.get("normal_side"),
        }

    return {"status": "unassigned", "measure": None}


def build_journey(case_dir: Path, txn_id: str) -> dict | None:
    join2 = joins.build_join2(case_dir)
    current = join2.get(txn_id)
    if current is None:
        return None

    join1 = joins.build_join1(case_dir)
    pattern = next((p for p in join1 if p["pattern_id"] == current.get("pattern_id")), None)

    p1_path = resolve_p1_result(case_dir, current["source_file_name"])
    p1_stage = None
    if p1_path is not None:
        p1_stage = {
            "ref": str(p1_path.relative_to(case_dir)),
            "row": _find_p1_row(
                case_dir,
                current["source_file_name"],
                current["source_tab"],
                current.get("source_cell"),
                current["source_infile_path"],
            ),
        }

    identity = _find_record(_load_or(resolve_artifact(case_dir, "p2a2_identity"), {"records": []}), txn_id)
    dims_record = _find_record(_load_or(resolve_artifact(case_dir, "p2a2_dims"), {"records": []}), txn_id)
    value_record = _find_record(_load_or(resolve_artifact(case_dir, "p2a2_value"), {"records": []}), txn_id)

    reverse = build_reverse_indexes(case_dir)
    tie_join = recon.build_tie_join(case_dir)
    ties_by_id = {t["tie_id"]: t for t in tie_join["ties"]}
    exception_join = recon.build_exception_join(case_dir)
    exceptions_by_id = {e["exception_id"]: e for e in exception_join["exceptions"]}

    ties = []
    for hit in reverse["ties"].get(txn_id, []):
        tie = ties_by_id.get(hit["tie_id"])
        if tie is not None:
            ties.append(
                {
                    "tie_id": tie["tie_id"],
                    "side": hit["side"],
                    "tie_type": tie["tie_type"],
                    "status": tie["status"],
                    "checked": tie["checked"],
                    "matched": tie["matched"],
                }
            )

    exceptions = []
    for hit in reverse["exceptions"].get(txn_id, []):
        exc = exceptions_by_id.get(hit["exception_id"])
        if exc is not None:
            exceptions.append({**exc, "side": hit["side"]})

    return {
        "transaction_id": txn_id,
        "current": current,
        "pattern": pattern,
        "measure": _build_measure_info(case_dir, current, pattern),
        "p1": p1_stage,
        "p2a2_identity": identity,
        "p2a2_dims": dims_record,
        "p2a2_value": value_record,
        "graph_hits": reverse["graph"].get(txn_id, []),
        "graph_summary": reverse["graph_summary"].get(current["source_file_name"]),
        "ties": ties,
        "exceptions": exceptions,
    }
