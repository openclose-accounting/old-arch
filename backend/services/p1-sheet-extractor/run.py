#!/usr/bin/env python3
"""CLI for the sheet extractor — local testing, no DB, no frontend.

The config-driven full pipeline that used to live at the repo root (`run.py` /
`run-config.txt` / `make run`) is archived under `archive/root-disk-cli/` — it
wrote its output to `cases/<id>/`. For p1 + p2a2 against the database, see
`pipeline.db_runner.run_case`. This script is for running p1 in isolation, with
explicit args:

    python run.py inbox/myfile.xlsx                 # ai backend (OpenAI; needs OPENAI_API_KEY)
    python run.py inbox/myfile.xlsx --backend openai
    python run.py inbox/myfile.xlsx --sheet "Income"
    python run.py --list                            # show result folders in tests/output/

Every run calls an LLM (one full-sheet snapshot call per sheet, see
sheet_extractor/part2_snapshot.py) — there is no no-API-key path.

Results are written to tests/output/r_<file-stem>/.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from sheet_extractor import pipeline
from sheet_extractor.env import load_env

load_env()  # populate os.environ from the repo-root .env (real env wins)

ROOT = Path(__file__).resolve().parent
REPO_ROOT = ROOT.parent.parent.parent
INPUT = REPO_ROOT / "tests" / "fixtures" / "input"
OUTPUT = ROOT / "tests" / "output"


def resolve_file(name: str) -> Path:
    """A bare filename resolves against the repo-root input/; a path is used as-is."""
    p = Path(name)
    return p if p.exists() or p.is_absolute() or len(p.parts) > 1 else INPUT / name


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Extract structured data from an .xlsx sheet.")
    ap.add_argument("file", nargs="?", help="path/name of the .xlsx")
    ap.add_argument("--sheet", action="append", dest="sheets",
                    help="sheet name (repeatable); default = all sheets")
    ap.add_argument("--backend", choices=["ai", "openai", "anthropic"], default="ai",
                    help="default: ai (Claude API). 'openai' calls any "
                         "OpenAI-compatible Chat Completions endpoint instead.")
    ap.add_argument("--formatted", action="store_true",
                    help="clean output (Part 4) uses formatted values, e.g. $36,400.40")
    ap.add_argument("--list", action="store_true", help="list result folders in tests/output/")
    args = ap.parse_args(argv)

    if args.list:
        results = sorted(p.name for p in OUTPUT.glob("r_*") if p.is_dir()) if OUTPUT.exists() else []
        print("tests/output/:")
        print("\n".join(f"  {r}" for r in results) or "  (no results yet)")
        return 0

    file = args.file
    backend = args.backend
    sheets = args.sheets

    if not file:
        ap.error("no file: pass the path/name of the .xlsx to extract")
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
    print(f"saved: tests/output/{record['out_dir']}/  "
          f"(1_fidelity, 2_schema, 3_result, 4_clean, 5_llm_in, 5_llm_out)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
