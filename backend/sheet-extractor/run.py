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


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Extract structured data from an .xlsx sheet.")
    ap.add_argument("file", nargs="?", help="path to the .xlsx file")
    ap.add_argument("--sheet", action="append", dest="sheets",
                    help="sheet name (repeatable); default = all sheets")
    ap.add_argument("--backend", choices=["ai", "openai", "heuristic"], default="ai",
                    help="ai=Anthropic, openai=OpenAI-compatible (e.g. ilmu.ai), "
                         "heuristic=no-key guess (default: ai)")
    ap.add_argument("--no-ai", action="store_true",
                    help="shorthand for --backend heuristic (no API key needed)")
    ap.add_argument("--list", action="store_true", help="list the test-log index")
    args = ap.parse_args(argv)

    if args.list:
        idx = pipeline.INDEX
        print(idx.read_text() if idx.exists() else "[] (no runs yet)")
        return 0

    if not args.file:
        ap.error("provide a file, or use --list")
    if not Path(args.file).exists():
        print(f"file not found: {args.file}", file=sys.stderr)
        return 2

    backend = "heuristic" if args.no_ai else args.backend
    record = pipeline.extract_file(args.file, backend=backend, sheets=args.sheets)

    print(f"run id: {record['id']}  ({record['backend']} backend)")
    for s in record["sheets"]:
        status = s.get("status")
        line = f"  [{status}] {s['sheet']}"
        if status == "ok":
            ntables = len(s.get("tables", []))
            nrows = sum(len(t["rows"]) for t in s.get("tables", []))
            warns = sum(len(t.get("warnings", [])) for t in s.get("tables", []))
            line += f" — {ntables} table(s), {nrows} row(s), {warns} warning(s)"
        elif status == "refused":
            line += f" — {s.get('reason')}"
        elif status == "error":
            line += f" — {s.get('error')}"
        print(line)
    print(f"saved: test-log/{record['id']}.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
