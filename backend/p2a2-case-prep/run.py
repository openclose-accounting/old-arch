#!/usr/bin/env python3
"""CLI for the p2a2 case-prep processor — deterministic, no AI, no API key.

    python run.py ../../cases/chua-a-2026-02/case.json
    python run.py ../../cases/chua-a-2026-02/case.json --p1-root /other/path

Reads each manifest file's p1 pair from p1's tests/output/r_<file-stem>/
(override with --p1-root) and writes cases/<case_id>/p2a2/*.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from case_prep import pipeline

ROOT = Path(__file__).resolve().parent
DEFAULT_P1_ROOT = ROOT.parent / "p1-sheet-extractor" / "tests" / "output"
CASES_ROOT = ROOT.parent.parent / "cases"


def _load_p1_outputs(case: dict, p1_root: Path) -> dict:
    outputs = {}
    for entry in case["files"]:
        file_name = entry["file"]
        stem = Path(file_name).stem
        out_dir = p1_root / f"r_{stem}"
        clean_path = out_dir / "4_clean.json"
        result_path = out_dir / "3_result.json"
        if not clean_path.exists() or not result_path.exists():
            print(f"missing p1 output for {file_name!r}: expected {out_dir}/", file=sys.stderr)
            sys.exit(2)
        outputs[file_name] = (
            json.loads(clean_path.read_text()),
            json.loads(result_path.read_text()),
        )
    return outputs


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Turn a case manifest + p1 outputs into the p2a2 artifact set.")
    ap.add_argument("case_json", help="path to the case's case.json manifest")
    ap.add_argument("--p1-root", default=None, help="override p1's tests/output/ root")
    args = ap.parse_args(argv)

    case_path = Path(args.case_json)
    if not case_path.exists():
        print(f"file not found: {case_path}", file=sys.stderr)
        return 2
    case = json.loads(case_path.read_text())

    p1_root = Path(args.p1_root) if args.p1_root else DEFAULT_P1_ROOT
    p1_outputs = _load_p1_outputs(case, p1_root)

    out_dir = pipeline.run_and_persist(case, p1_outputs, cases_root=CASES_ROOT)
    print(f"saved: {out_dir}/  (0_case … 5_case_all_transactions/5_folded_shape/"
          f"5_formula_edges/5_case_shape)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
