#!/usr/bin/env python3
"""CLI for the p3 categorization pipeline — case dir -> filled
case_all_transactions.json.

    python run.py ../../cases/chua-a-2026-02 --backend heuristic   # keyless
    python run.py ../../cases/chua-a-2026-02 --backend ai          # real Sub-C

Reads cases/<case_id>/p2a2/{0_case,4_folded_shape,5_case_all_transactions}.json
and writes cases/<case_id>/p3/*. Re-runnable — each stage reads its own
upstream artifact fresh, so re-running after fixing e.g. the registry just
regenerates everything downstream of it.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from categorize import pipeline
from categorize.env import load_env

CASES_ROOT = Path(__file__).resolve().parents[2] / "cases"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Fill in measures for a case's folded patterns (p3 categorization).")
    ap.add_argument("case_dir", help="path to cases/<case_id>/ (reads its p2a2/ subdir)")
    ap.add_argument("--backend", default="ai", choices=["ai", "openai", "heuristic"])
    ap.add_argument("--max-turns", type=int, default=4)
    ap.add_argument("--min-instances", type=int, default=2,
                     help="min consistent instances for a hint/suggestion identity")
    args = ap.parse_args(argv)

    load_env()

    case_dir = Path(args.case_dir)
    p2a2_dir = case_dir / "p2a2"
    case_path = p2a2_dir / "0_case.json"
    folded_path = p2a2_dir / "4_folded_shape.json"
    cat_path = p2a2_dir / "5_case_all_transactions.json"

    for label, p in (("case.json", case_path), ("folded_shape", folded_path), ("case_all_transactions", cat_path)):
        if not p.exists():
            print(f"missing p2a2 artifact ({label}): {p}", file=sys.stderr)
            return 2

    case = json.loads(case_path.read_text())
    folded_shape = json.loads(folded_path.read_text())
    case_all_transactions = json.loads(cat_path.read_text())

    out_dir = pipeline.run_and_persist(
        case, folded_shape, case_all_transactions,
        cases_root=CASES_ROOT, backend=args.backend,
        max_turns=args.max_turns, min_instances=args.min_instances,
    )
    print(f"saved: cases/{out_dir.parent.name}/p3/  "
          f"(1_registry_used, 2_repair_hints, 3_runs/C-n, 3_outcome_maps, "
          f"4_case_all_transactions, 4_pattern_decisions, 5_repair_suggestions, "
          f"6_case_all_transactions)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
