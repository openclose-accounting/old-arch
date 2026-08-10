#!/usr/bin/env python3
"""CLI for the p2a shape & board processor — deterministic, no AI, no API key.

    python run.py <4_clean.json> --client mike-a --year 2024 --entity individual --state ID

Writes tests/output/r_<client_id>/{1_shape,2_position_map,3_board}.json.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from shape_board import pipeline


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Turn p1's 4_clean.json into shape.json / position_map.json / board.json.")
    ap.add_argument("clean_json", help="path to p1's 4_clean.json")
    ap.add_argument("--client", required=True, dest="client_id")
    ap.add_argument("--year", required=True, type=int, dest="tax_year")
    ap.add_argument("--entity", required=True, dest="entity_type",
                     choices=["individual", "sole_prop", "s_corp", "partnership"])
    ap.add_argument("--state", default=None, help="omit for entities with no state")
    args = ap.parse_args(argv)

    path = Path(args.clean_json)
    if not path.exists():
        print(f"file not found: {path}", file=sys.stderr)
        return 2
    p1_clean = json.loads(path.read_text())

    out_dir = pipeline.run_and_persist(p1_clean, args.client_id, args.tax_year,
                                        args.entity_type, args.state)
    print(f"saved: tests/output/{out_dir.name}/  (1_shape, 2_position_map, 3_board)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
