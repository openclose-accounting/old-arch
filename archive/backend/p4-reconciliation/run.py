#!/usr/bin/env python3
"""CLI for the p4 reconciliation pipeline — case dir -> recon_report.json.

    python run.py ../../cases/chua-a-2026-02 --backend heuristic   # keyless
    python run.py ../../cases/chua-a-2026-02 --backend ai          # real Recon Planner + Sub-R

Reads cases/<case_id>/p3/6_case_all_transactions.json (p3's final output) and
cases/<case_id>/p2a2/{5_formula_edges,5_case_shape}.json, and writes
cases/<case_id>/p4/*. Re-runnable — re-running regenerates everything from
p3's committed output.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from recon import pipeline
from recon.env import load_env

CASES_ROOT = Path(__file__).resolve().parents[3] / "cases"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Reconcile a case's categorized transactions (p4).")
    ap.add_argument("case_dir", help="path to cases/<case_id>/ (reads its p3/ and p2a2/ subdirs)")
    ap.add_argument("--backend", default="heuristic", choices=["ai", "openai", "heuristic"])
    ap.add_argument("--max-turns", type=int, default=4)
    ap.add_argument("--catalogue-version", default="1.0")
    args = ap.parse_args(argv)

    load_env()

    case_dir = Path(args.case_dir)
    p3_path = case_dir / "p3" / "6_case_all_transactions.json"
    p2a2_dir = case_dir / "p2a2"
    case_path = p2a2_dir / "0_case.json"
    formula_edges_path = p2a2_dir / "5_formula_edges.json"
    case_shape_path = p2a2_dir / "5_case_shape.json"

    for label, p in (("case.json", case_path), ("p3 case_all_transactions", p3_path),
                      ("formula_edges", formula_edges_path), ("case_shape", case_shape_path)):
        if not p.exists():
            print(f"missing artifact ({label}): {p}", file=sys.stderr)
            return 2

    case = json.loads(case_path.read_text())
    case_all_transactions = json.loads(p3_path.read_text())
    formula_edges = json.loads(formula_edges_path.read_text())
    case_shape = json.loads(case_shape_path.read_text())

    out_dir = pipeline.run_and_persist(
        case, case_all_transactions, formula_edges, case_shape,
        cases_root=CASES_ROOT, catalogue_version=args.catalogue_version,
        backend=args.backend, max_turns=args.max_turns,
    )
    print(f"saved: cases/{out_dir.parent.name}/p4/  "
          f"(1_fact_table, 2_derivation_graph_*, 3_run, 3_tie_plan, 4_tie_results, "
          f"5_exceptions, 6_runs/R-n, 6_outcome_maps, 7_recon_report, 7_case_all_transactions)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
