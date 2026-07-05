#!/usr/bin/env python3
"""Root CLI for the full pipeline — p1 (sheet extraction) -> p2a (shape & board)
-> p2b (transaction categorization).

    python run.py                                    # everything from run-config.txt
    python run.py mike-a.xlsx --process p1,p2a        # just the first two stages
    python run.py --process p2b --client mike-a --year 2024 --entity individual --state ID
    python run.py --list                              # show result folders for each stage

Edit run-config.txt for the common case; CLI flags override it. A stage you don't
run is read back from its own last tests/output/r_<name>/ on disk, so you can
re-run just p2b after tweaking p2a's output, etc.

p1a is a standalone comparison stage, not a link in the p1->p2a->p2b chain: it
re-runs sheet extraction through the truncated-raw-snapshot experiment (see
backend/p1-sheet-extractor/sheet_extractor/part2_snapshot.py — deliberately crosses
the ADR 1.2/1.3 "AI never sees a value" boundary) and writes to
backend/p1-sheet-extractor/tests/output_snapshot/, never touching p1's own output,
so `process = p1,p1a` lets you diff the two Part 2 strategies on the same file.
p2a/p2b always read from p1's (not p1a's) output.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / "run-config.txt"

P1_DIR = ROOT / "backend" / "p1-sheet-extractor"
P2A_DIR = ROOT / "backend" / "p2a-shape-board"
P2B_DIR = ROOT / "backend" / "p2b-transaction-categorization"
INPUT = ROOT / "input"

for d in (P1_DIR, P2A_DIR, P2B_DIR):
    sys.path.insert(0, str(d))

from sheet_extractor import pipeline as p1_pipeline  # noqa: E402
from sheet_extractor.env import load_env  # noqa: E402
from shape_board import pipeline as p2a_pipeline  # noqa: E402
from categorize import pipeline as p2b_pipeline  # noqa: E402

STAGES = ("p1", "p1a", "p2a", "p2b")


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
    """A bare filename resolves against the repo-root input/; a path is used as-is."""
    p = Path(name)
    return p if p.exists() or p.is_absolute() or len(p.parts) > 1 else INPUT / name


def _print_sheet_summary(sheets: list[dict]) -> None:
    for s in sheets:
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


def resolve_process(raw: str) -> list[str]:
    raw = (raw or "all").strip().lower()
    if raw == "all":
        # p1a is a standalone experiment that sends real cell values to the LLM
        # (see part2_snapshot.py) — never on by default, only via an explicit
        # `process = p1a` / `p1,p1a`.
        return [s for s in STAGES if s != "p1a"]
    requested = {p.strip() for p in raw.split(",") if p.strip()}
    unknown = requested - set(STAGES)
    if unknown:
        raise ValueError(f"unknown process(es): {', '.join(sorted(unknown))} "
                          f"(expected: {', '.join(STAGES)}, or `all`)")
    return [s for s in STAGES if s in requested]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Run the sheet -> shape/board -> categorization pipeline.")
    ap.add_argument("file", nargs="?", help="path/name of the .xlsx (default: run-config.txt)")
    ap.add_argument("--process", help="p1,p2a,p2b (comma-separated) or `all` — overrides run-config.txt")
    ap.add_argument("--sheet", action="append", dest="sheets",
                    help="sheet name (repeatable); default = all sheets")
    ap.add_argument("--backend", choices=["ai", "openai", "heuristic"],
                    help="override the backend from run-config.txt")
    ap.add_argument("--no-ai", action="store_true", help="shorthand for --backend heuristic")
    ap.add_argument("--formatted", action="store_true",
                    help="p1's clean output (Part 4) uses formatted values, e.g. $36,400.40")
    ap.add_argument("--client", dest="client_id", help="client id (default: the file's stem)")
    ap.add_argument("--year", type=int, dest="tax_year")
    ap.add_argument("--entity", dest="entity_type",
                    choices=["individual", "sole_prop", "s_corp", "partnership"])
    ap.add_argument("--state", help="omit for entities with no state")
    ap.add_argument("--list", action="store_true", help="list result folders for each stage")
    args = ap.parse_args(argv)

    if args.list:
        for label, out_dir in (("p1", P1_DIR / "tests" / "output"),
                               ("p1a", P1_DIR / "tests" / "output_snapshot"),
                               ("p2a", P2A_DIR / "tests" / "output"),
                               ("p2b", P2B_DIR / "tests" / "output")):
            results = sorted(p.name for p in out_dir.glob("r_*") if p.is_dir()) if out_dir.exists() else []
            print(f"{label}: " + (", ".join(results) if results else "(no results yet)"))
        return 0

    cfg = read_config()
    load_env()  # populate os.environ from the repo-root .env (real env wins)

    # CLI args win over run-config.txt
    file = args.file or cfg.get("file")
    backend = "heuristic" if args.no_ai else (args.backend or cfg.get("backend") or "ai")
    sheets = args.sheets or ([cfg["sheet"]] if cfg.get("sheet") else None)
    try:
        processes = resolve_process(args.process or cfg.get("process"))
    except ValueError as e:
        ap.error(str(e))
    client_id = args.client_id or cfg.get("client") or (Path(file).stem if file else None)
    tax_year = args.tax_year or (int(cfg["year"]) if cfg.get("year") else None)
    entity_type = args.entity_type or cfg.get("entity") or None
    state = args.state if args.state is not None else (cfg.get("state") or None)

    needs_p2 = "p2a" in processes or "p2b" in processes
    if needs_p2 and not (client_id and tax_year and entity_type):
        ap.error("p2a/p2b need --client/--year/--entity (or set client/year/entity in run-config.txt)")

    stem = Path(file).stem if file else None
    p1_out_dir = P1_DIR / "tests" / "output" / f"r_{stem}" if stem else None
    p2a_out_dir = P2A_DIR / "tests" / "output" / f"r_{client_id}" if client_id else None

    # ---- p1 — sheet extraction --------------------------------------------------
    p1_clean = None
    if "p1" in processes:
        if not file:
            ap.error("no file: pass one, or set `file =` in run-config.txt")
        path = resolve_file(file)
        if not path.exists():
            print(f"file not found: {path}", file=sys.stderr)
            return 2
        record = p1_pipeline.extract_file(str(path), backend=backend, sheets=sheets,
                                          formatted=args.formatted)
        print(f"[p1] {record['file']}  ({record['backend']} backend)")
        _print_sheet_summary(record["sheets"])
        print(f"[p1] saved: backend/p1-sheet-extractor/tests/output/{record['out_dir']}/")
        p1_out_dir = P1_DIR / "tests" / "output" / record["out_dir"]

    # ---- p1a — truncated raw-snapshot experiment (standalone, see part2_snapshot.py) --
    if "p1a" in processes:
        if not file:
            ap.error("no file: pass one, or set `file =` in run-config.txt")
        path = resolve_file(file)
        if not path.exists():
            print(f"file not found: {path}", file=sys.stderr)
            return 2
        if backend not in ("ai", "openai"):
            ap.error("p1a (snapshot experiment) needs backend ai or openai — "
                     "heuristic has no LLM to map real values against")
        snap_backend = "snapshot-openai" if backend == "openai" else "snapshot"
        record = p1_pipeline.extract_file(str(path), backend=snap_backend, sheets=sheets,
                                          formatted=args.formatted)
        print(f"[p1a] {record['file']}  ({record['backend']} backend, EXPERIMENTAL)")
        _print_sheet_summary(record["sheets"])
        print(f"[p1a] saved: backend/p1-sheet-extractor/tests/output_snapshot/{record['out_dir']}/")

    if "p2a" in processes:
        if p1_out_dir is None or not (p1_out_dir / "4_clean.json").exists():
            print(f"[p2a] no p1 output for {stem!r} — run p1 first "
                  f"(expected {p1_out_dir}/4_clean.json)", file=sys.stderr)
            return 2
        p1_clean = json.loads((p1_out_dir / "4_clean.json").read_text())

    # ---- p2a — shape & board ------------------------------------------------------
    if "p2a" in processes:
        p2a_out_dir = p2a_pipeline.run_and_persist(p1_clean, client_id, tax_year, entity_type, state)
        print(f"[p2a] saved: backend/p2a-shape-board/tests/output/{p2a_out_dir.name}/")

    # ---- p2b — transaction categorization ------------------------------------------
    if "p2b" in processes:
        if p2a_out_dir is None or not (p2a_out_dir / "1_shape.json").exists():
            print(f"[p2b] no p2a output for {client_id!r} — run p2a first "
                  f"(expected {p2a_out_dir}/1_shape.json)", file=sys.stderr)
            return 2
        shape = json.loads((p2a_out_dir / "1_shape.json").read_text())
        position_map = json.loads((p2a_out_dir / "2_position_map.json").read_text())
        board = json.loads((p2a_out_dir / "3_board.json").read_text())

        out_dir = p2b_pipeline.run_and_persist(shape, board, position_map, client_id, tax_year,
                                               entity_type, state, backend=backend)
        print(f"[p2b] saved: backend/p2b-transaction-categorization/tests/output/{out_dir.name}/")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
