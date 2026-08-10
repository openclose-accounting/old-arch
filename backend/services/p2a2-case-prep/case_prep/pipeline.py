"""Orchestration — compose ①→⑤ and persist each stage's output before the
next stage runs (p2a2-spec.md Interface, p2a2-design.md "Phase outputs on
disk"). No model call anywhere: p2a2 is byte-reproducible given the same
inputs.

    run(case, p1_outputs) -> CasePrep
    run_and_persist(case, p1_outputs, cases_root=...) -> Path

`p1_outputs`: {file_name: (4_clean_dict, 3_result_dict)} — the two p1
artifacts for every file in `case["files"]`, already loaded.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

from .dims import extract_dims
from .emit import emit
from .fold import fold
from .formulas import parse_formulas
from .models import CasePrep
from .records import assemble_records
from .values import attach_values

CASES_ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent / "cases"


def run(case: dict, p1_outputs: dict) -> tuple[CasePrep, dict]:
    """Returns (CasePrep, stage_snapshots) — stage_snapshots holds the
    intermediate 1_/2_/3_/4_ artifacts for run_and_persist to write; callers
    that only want the final four artifacts can ignore it."""
    cleans = {f: pair[0] for f, pair in p1_outputs.items()}
    results = {f: pair[1] for f, pair in p1_outputs.items()}

    records, case_shape, assemble_stats = assemble_records(case, cleans)
    snapshot_1 = [_snapshot_records(records)]

    records, dim_stats = extract_dims(records, case)
    snapshot_2 = [_snapshot_dims(records)]

    value_stats = attach_values(records, cleans, results)
    snapshot_3_values = [_snapshot_values(records)]
    formula_edges = parse_formulas(records, results)
    snapshot_3_formulas = {
        "case_id": case["case_id"],
        "edges": [dataclasses.asdict(e) for e in formula_edges["edges"]],
        "stats": formula_edges["stats"],
    }

    folded = fold(records)
    snapshot_4 = {
        "case_id": case["case_id"],
        "patterns": [dataclasses.asdict(p) for p in folded["patterns"]],
        "stats": folded["stats"],
    }

    artifacts = emit(case, records, folded, formula_edges, case_shape, dim_stats, value_stats)
    case_prep = CasePrep(
        case_all_transactions=artifacts["case_all_transactions"],
        folded_shape=artifacts["folded_shape"],
        formula_edges=artifacts["formula_edges"],
        case_shape=artifacts["case_shape"],
    )

    stage_snapshots = {
        "0_case": case,
        "1_records": snapshot_1[0],
        "2_records_dims": snapshot_2[0],
        "3_records_values": snapshot_3_values[0],
        "3_formula_edges": snapshot_3_formulas,
        "4_folded_shape": snapshot_4,
    }
    return case_prep, stage_snapshots


def run_and_persist(case: dict, p1_outputs: dict, *, cases_root: Path = CASES_ROOT) -> Path:
    case_prep, stages = run(case, p1_outputs)

    out_dir = cases_root / case["case_id"] / "p2a2"
    out_dir.mkdir(parents=True, exist_ok=True)

    _write(out_dir / "0_case.json", stages["0_case"])
    _write(out_dir / "1_records.json", stages["1_records"])
    _write(out_dir / "2_records_dims.json", stages["2_records_dims"])
    _write(out_dir / "3_records_values.json", stages["3_records_values"])
    _write(out_dir / "3_formula_edges.json", stages["3_formula_edges"])
    _write(out_dir / "4_folded_shape.json", stages["4_folded_shape"])
    _write(out_dir / "5_case_all_transactions.json", case_prep.case_all_transactions)
    _write(out_dir / "5_folded_shape.json", case_prep.folded_shape)
    _write(out_dir / "5_formula_edges.json", case_prep.formula_edges)
    _write(out_dir / "5_case_shape.json", case_prep.case_shape)

    return out_dir


def _snapshot_records(records: list) -> dict:
    return {"records": [{
        "transaction_id": r.transaction_id,
        "source_file_name": r.source_file_name,
        "source_tab": r.source_tab,
        "source_infile_path": r.source_infile_path,
    } for r in records]}


def _snapshot_dims(records: list) -> dict:
    return {"records": [{
        "transaction_id": r.transaction_id,
        "source_file_name": r.source_file_name,
        "source_tab": r.source_tab,
        "source_infile_path": r.source_infile_path,
        "dims": r.dims,
        "dim_segment_index": r.dim_segment_index,
        "dim_flags": r.dim_flags,
    } for r in records]}


def _snapshot_values(records: list) -> dict:
    return {"records": [{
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
    } for r in records]}


def _write(path: Path, obj) -> None:
    path.write_text(json.dumps(obj, indent=2, default=str))
