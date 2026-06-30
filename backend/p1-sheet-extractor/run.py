#!/usr/bin/env python3
"""CLI for the sheet extractor — local testing, no DB, no frontend.

Drop an .xlsx into inbox/ (or point anywhere) and run:

    python run.py inbox/myfile.xlsx                 # AI backend (needs ANTHROPIC_API_KEY)
    python run.py inbox/myfile.xlsx --no-ai         # heuristic backend, no key needed
    python run.py inbox/myfile.xlsx --sheet "Income"
    python run.py --list                            # show the test-log id array

Results are written to test-log/<id>.json and indexed in test-log/index.json.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from sheet_extractor import pipeline
from sheet_extractor.env import load_env

load_env()  # populate os.environ from .env (real env wins)

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / "run-config.txt"
INPUT = ROOT / "tests" / "input"
OUTPUT = ROOT / "tests" / "output"


def read_config() -> dict:
    """Parse run-config.txt (key = value lines)."""
    cfg = {}
    if CONFIG.exists():
        for line in CONFIG.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            cfg[k.strip()] = v.strip()
    return cfg


def resolve_file(name: str) -> Path:
    """A bare filename resolves against tests/input/; a path is used as-is."""
    p = Path(name)
    return p if p.exists() or p.is_absolute() or len(p.parts) > 1 else INPUT / name


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Extract structured data from an .xlsx sheet.")
    ap.add_argument("file", nargs="?", help="path/name of the .xlsx (default: run-config.txt)")
    ap.add_argument("--sheet", action="append", dest="sheets",
                    help="sheet name (repeatable); default = all sheets")
    ap.add_argument("--backend", choices=["ai", "openai", "heuristic"],
                    help="override the backend from run-config.txt")
    ap.add_argument("--no-ai", action="store_true", help="shorthand for --backend heuristic")
    ap.add_argument("--formatted", action="store_true",
                    help="clean output (Part 4) uses formatted values, e.g. $36,400.40")
    ap.add_argument("--list", action="store_true", help="list result folders in tests/output/")
    args = ap.parse_args(argv)

    if args.list:
        results = sorted(p.name for p in OUTPUT.glob("r_*") if p.is_dir()) if OUTPUT.exists() else []
        print("\n".join(results) or "(no results yet)")
        return 0

    cfg = read_config()
    # CLI args win over run-config.txt
    file = args.file or cfg.get("file")
    backend = "heuristic" if args.no_ai else (args.backend or cfg.get("backend") or "ai")
    sheets = args.sheets or ([cfg["sheet"]] if cfg.get("sheet") else None)

    if not file:
        ap.error("no file: pass one, or set `file =` in run-config.txt")
    path = resolve_file(file)
    if not path.exists():
        print(f"file not found: {path}", file=sys.stderr)
        return 2

    record = pipeline.extract_file(str(path), backend=backend, sheets=sheets,
                                   formatted=args.formatted)

    print(f"{record['file']}  ({record['backend']} backend)")
    for s in record["sheets"]:
        status = s.get("status")
        line = f"  [{status}] {s['sheet']}"
        if status == "ok":
            tables = s.get("tables") or []
            nrows = sum(len(t["rows"]) for t in tables)
            warns = sum(len(t.get("warnings", [])) for t in tables)
            line += f" — {len(tables)} table(s), {nrows} row(s), {warns} warning(s)"
        elif status == "refused":
            line += f" — {s.get('reason')}"
        elif status == "error":
            line += f" — {s.get('error')}"
        print(line)
    print(f"saved: tests/output/{record['out_dir']}/  (1_fidelity, 2_schema, 3_result, 4_clean, 5_shape, 6_assignment)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
