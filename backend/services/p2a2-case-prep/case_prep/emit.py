"""⑤ emit — stamp pattern_id, init p3 fields, compute stats, and shape the
four §5 artifacts p3/p4 consume (p2a2-spec.md §5). Writing files to disk is
pipeline.py's job — this module only builds the four in-memory dicts.
"""

from __future__ import annotations

import dataclasses
import datetime as _dt


def emit(case: dict, records: list, folded: dict, formula_edges: dict,
         case_shape: dict, dim_stats: dict, value_stats: dict) -> dict:
    now = _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")

    member_pattern = {}
    for pattern in folded["patterns"]:
        for member_id in pattern.member_ids:
            member_pattern[member_id] = pattern.pattern_id

    for rec in records:
        rec.pattern_id = member_pattern[rec.transaction_id]
        rec.created_at = now
        rec.updated_at = now

    stats = {
        "records": len(records),
        "files": len(case["files"]),
        "period_coverage": round(dim_stats["with_period"] / len(records), 4) if records else 0.0,
        "dim_flags": sum(1 for r in records if r.dim_flags),
        "null_values": sum(1 for r in records if r.value is None),
        "out_of_period": dim_stats["out_of_period"],
        "provenance_gaps": value_stats["provenance_gaps"],
    }

    case_all_transactions = {
        "case_id": case["case_id"],
        "records": [_record_dict(r) for r in records],
        "stats": stats,
    }
    folded_shape = {
        "case_id": case["case_id"],
        "patterns": [_pattern_dict(p) for p in folded["patterns"]],
        "stats": folded["stats"],
    }
    formula_edges_out = {
        "case_id": case["case_id"],
        "edges": [dataclasses.asdict(e) for e in formula_edges["edges"]],
        "stats": formula_edges["stats"],
    }
    case_shape_out = {"case_id": case["case_id"], "files": case_shape}

    return {
        "case_all_transactions": case_all_transactions,
        "folded_shape": folded_shape,
        "formula_edges": formula_edges_out,
        "case_shape": case_shape_out,
    }


def _record_dict(r) -> dict:
    return {
        "transaction_id": r.transaction_id,
        "source_file_name": r.source_file_name,
        "source_tab": r.source_tab,
        "source_infile_path": r.source_infile_path,
        "dims": r.dims,
        "dim_segment_index": r.dim_segment_index,
        "dim_flags": r.dim_flags,
        "value": r.value,
        "value_formatted": r.value_formatted,
        "source_cell": r.source_cell,
        "number_format": r.number_format,
        "measure": r.measure,
        "pattern_id": r.pattern_id,
        "flag_type": r.flag_type,
        "flag_description": r.flag_description,
        "note": r.note,
        "edit_log": r.edit_log,
        "created_at": r.created_at,
        "updated_at": r.updated_at,
    }


def _pattern_dict(p) -> dict:
    return {
        "pattern_id": p.pattern_id,
        "source_file_name": p.source_file_name,
        "source_tab": p.source_tab,
        "template": p.template,
        "leaf_count": p.leaf_count,
        "dims_coverage": p.dims_coverage,
        "member_ids": p.member_ids,
        "samples": p.samples,
    }
