#!/usr/bin/env python3
"""CLI for the p2b transaction-categorization pipeline.

    python run.py --shape 1_shape.json --map 2_position_map.json --board 3_board.json \
                  --client mike-a --year 2024 --entity individual --state ID \
                  [--backend ai|openai|heuristic]

Writes tests/output/r_<client_id>/{1_dispatch,runs/A-n/*,5_board,5_position_map}.json.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from categorize import pipeline
from categorize.env import load_env


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Dispatch p2a's shape/position_map/board through p2b's Sub-A categorization.")
    ap.add_argument("--shape", required=True, dest="shape_path")
    ap.add_argument("--map", required=True, dest="position_map_path")
    ap.add_argument("--board", required=True, dest="board_path")
    ap.add_argument("--client", required=True, dest="client_id")
    ap.add_argument("--year", required=True, type=int, dest="tax_year")
    ap.add_argument("--entity", required=True, dest="entity_type",
                     choices=["individual", "sole_prop", "s_corp", "partnership"])
    ap.add_argument("--state", default=None, help="omit for entities with no state")
    ap.add_argument("--backend", default="ai", choices=["ai", "openai", "heuristic"])
    args = ap.parse_args(argv)

    load_env()  # populate os.environ from the repo-root .env (real env wins)

    paths = {"shape": Path(args.shape_path), "map": Path(args.position_map_path),
             "board": Path(args.board_path)}
    for name, p in paths.items():
        if not p.exists():
            print(f"{name} file not found: {p}", file=sys.stderr)
            return 2

    shape = json.loads(paths["shape"].read_text())
    position_map = json.loads(paths["map"].read_text())
    board = json.loads(paths["board"].read_text())

    out_dir = pipeline.run_and_persist(
        shape, board, position_map, args.client_id, args.tax_year, args.entity_type, args.state,
        backend=args.backend,
    )
    print(f"saved: tests/output/{out_dir.name}/  (1_dispatch, runs/A-n, 5_board, 5_position_map)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
