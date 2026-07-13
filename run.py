#!/usr/bin/env python3
"""Root CLI for the full pipeline — p1 (sheet extraction) -> p2a2 (case prep)
-> p3 (categorization) -> p4 (reconciliation). p2a (shape & board) remains as
an independent legacy stage; p2b (its categorization partner) has been
archived and replaced by p3.

    python run.py                                    # everything from run-config.txt
    python run.py mike-a.xlsx --process p1,p2a        # just the first two stages
    python run.py --process p2a2 --case chua-a-2026-02   # case-manifest-keyed, not file-keyed
    python run.py --process p3 --case chua-a-2026-02     # p3 also case-keyed, chains after p2a2
    python run.py --process p4 --case chua-a-2026-02     # p4 also case-keyed, chains after p3
    python run.py --list                              # show result folders for each stage

Edit run-config.txt for the common case; CLI flags override it. A stage you don't
run is read back from its own last output on disk, so you can re-run just p3
after tweaking the registry, etc.

Unlike p1/p2a (keyed by a single file), p2a2/p3/p4 are keyed by a case: p2a2
reads `cases/<case>/case.json` (or a direct path via --case) and every listed
file's p1 pair; p3 reads p2a2's own output for that same case; p4 reads p3's
final output plus p2a2's formula_edges/case_shape. None of them need
--client/--year/--entity/--state.

Stage modules are imported lazily, only for the stage(s) actually requested —
so e.g. `--process p1` still works even if another stage's backend directory
is mid-refactor or temporarily absent.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / "run-config.txt"

P1_DIR = ROOT / "backend" / "p1-sheet-extractor"
P2A2_DIR = ROOT / "backend" / "p2a2-case-prep"
P2A_DIR = ROOT / "backend" / "p2a-shape-board"
P3_DIR = ROOT / "backend" / "p3-categorization"
P4_DIR = ROOT / "backend" / "p4-reconciliation"
INPUT = ROOT / "input"
CASES_ROOT = ROOT / "cases"

for d in (P1_DIR, P2A2_DIR, P2A_DIR, P3_DIR, P4_DIR):
    sys.path.insert(0, str(d))

STAGES = ("p1", "p2a2", "p2a", "p3", "p4")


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


def resolve_case(case_arg: str) -> tuple[str, Path]:
    """A case arg is either a case_id under cases/ or a direct path to a case.json.
    Returns (case_id, case_path)."""
    case_path = Path(case_arg)
    if not case_path.exists():
        case_path = CASES_ROOT / case_arg / "case.json"
    if not case_path.exists():
        raise FileNotFoundError(case_path)
    case_id = json.loads(case_path.read_text())["case_id"]
    return case_id, case_path


def resolve_process(raw: str) -> list[str]:
    raw = (raw or "all").strip().lower()
    if raw == "all":
        return list(STAGES)
    requested = {p.strip() for p in raw.split(",") if p.strip()}
    unknown = requested - set(STAGES)
    if unknown:
        raise ValueError(f"unknown process(es): {', '.join(sorted(unknown))} "
                          f"(expected: {', '.join(STAGES)}, or `all`)")
    return [s for s in STAGES if s in requested]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Run the sheet -> shape/board -> categorization pipeline.")
    ap.add_argument("file", nargs="?", help="path/name of the .xlsx (default: run-config.txt)")
    ap.add_argument("--process", help="p1,p2a2,p2a,p3,p4 (comma-separated) or `all` — overrides run-config.txt")
    ap.add_argument("--sheet", action="append", dest="sheets",
                    help="sheet name (repeatable); default = all sheets")
    ap.add_argument("--backend", choices=["ai", "openai", "heuristic"],
                    help="override the backend from run-config.txt. p1 needs ai/openai "
                         "(it always calls an LLM); heuristic is p3/p4-only.")
    ap.add_argument("--no-ai", action="store_true", help="shorthand for --backend heuristic")
    ap.add_argument("--formatted", action="store_true",
                    help="p1's clean output (Part 4) uses formatted values, e.g. $36,400.40")
    ap.add_argument("--client", dest="client_id", help="client id (default: the file's stem)")
    ap.add_argument("--year", type=int, dest="tax_year")
    ap.add_argument("--entity", dest="entity_type",
                    choices=["individual", "sole_prop", "s_corp", "partnership"])
    ap.add_argument("--state", help="omit for entities with no state")
    ap.add_argument("--case", help="p2a2/p3/p4 only: case_id under cases/, or a direct path to case.json")
    ap.add_argument("--delay", type=float,
                    help="seconds to pause before each upstream LLM call (p1/p3) — "
                         "overrides run-config.txt's `delay`, helps avoid 429s")
    ap.add_argument("--list", action="store_true", help="list result folders for each stage")
    args = ap.parse_args(argv)

    if args.list:
        legacy_p1 = P1_DIR / "tests" / "output"
        results = sorted(p.name for p in legacy_p1.glob("r_*") if p.is_dir()) if legacy_p1.exists() else []
        print("p1 (no --case yet): " + (", ".join(results) if results else "(no results yet)"))
        for label, out_dir in (("p2a", P2A_DIR / "tests" / "output"),):
            results = sorted(p.name for p in out_dir.glob("r_*") if p.is_dir()) if out_dir.exists() else []
            print(f"{label}: " + (", ".join(results) if results else "(no results yet)"))
        for label, glob in (("p1", "*/p1/r_*"), ("p2a2", "*/p2a2"), ("p3", "*/p3"), ("p4", "*/p4")):
            if label == "p1":
                results = sorted(f"{p.parent.parent.name}/{p.name}" for p in CASES_ROOT.glob(glob)) if CASES_ROOT.exists() else []
            else:
                results = sorted(p.parent.name for p in CASES_ROOT.glob(glob)) if CASES_ROOT.exists() else []
            print(f"{label}: " + (", ".join(results) if results else "(no results yet)"))
        return 0

    cfg = read_config()
    from sheet_extractor.env import load_env
    load_env()  # populate os.environ from the repo-root .env (real env wins)

    delay = args.delay if args.delay is not None else (float(cfg["delay"]) if cfg.get("delay") else None)
    if delay:
        os.environ["OPENAI_CALL_DELAY"] = str(delay)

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

    if "p2a" in processes and not (client_id and tax_year and entity_type):
        ap.error("p2a needs --client/--year/--entity (or set client/year/entity in run-config.txt)")
    case_arg = args.case or cfg.get("case")
    if ("p2a2" in processes or "p3" in processes or "p4" in processes) and not case_arg:
        ap.error("p2a2/p3/p4 need --case <case_id or path to case.json> (or set case = in run-config.txt)")

    # p1 is file-keyed but, when run as part of a case (--case given), its output
    # is written under cases/<case_id>/p1/ instead of the legacy backend location —
    # same convention as p2a2/p3, and it means p1 output moves with the rest of the
    # case's artifacts and doesn't need re-running once it's there.
    p1_case_id = None
    if case_arg:
        try:
            p1_case_id, _ = resolve_case(case_arg)
        except FileNotFoundError as e:
            print(f"case manifest not found: {case_arg!r} (looked for {e})", file=sys.stderr)
            return 2
    stem = Path(file).stem if file else None
    if stem:
        case_p1_dir = (CASES_ROOT / p1_case_id / "p1" / f"r_{stem}") if p1_case_id else None
        legacy_p1_dir = P1_DIR / "tests" / "output" / f"r_{stem}"
        p1_out_dir = case_p1_dir if case_p1_dir and case_p1_dir.exists() else legacy_p1_dir
    else:
        p1_out_dir = None
    p2a_out_dir = P2A_DIR / "tests" / "output" / f"r_{client_id}" if client_id else None

    # ---- p1 — sheet extraction --------------------------------------------------
    p1_clean = None
    if "p1" in processes:
        if not file:
            ap.error("no file: pass one, or set `file =` in run-config.txt")
        if backend not in ("ai", "openai"):
            ap.error("p1 needs backend ai or openai — it always calls an LLM "
                     "(a full-sheet snapshot per sheet); heuristic is p3-only")
        path = resolve_file(file)
        if not path.exists():
            print(f"file not found: {path}", file=sys.stderr)
            return 2
        p1_out_root = (CASES_ROOT / p1_case_id / "p1") if p1_case_id else None
        from sheet_extractor import pipeline as p1_pipeline
        record = p1_pipeline.extract_file(str(path), backend=backend, sheets=sheets,
                                          formatted=args.formatted, out_root=p1_out_root)
        print(f"[p1] {record['file']}  ({record['backend']} backend)")
        _print_sheet_summary(record["sheets"])
        p1_out_dir = (p1_out_root or (P1_DIR / "tests" / "output")) / record["out_dir"]
        print(f"[p1] saved: {p1_out_dir.relative_to(ROOT)}/")

    # ---- p2a2 — case prep (case-manifest-keyed, not file-keyed) --------------------
    if "p2a2" in processes:
        try:
            case_id, case_path = resolve_case(case_arg)
        except FileNotFoundError as e:
            print(f"[p2a2] case manifest not found: {case_arg!r} (looked for {e})", file=sys.stderr)
            return 2
        case = json.loads(case_path.read_text())

        from case_prep import pipeline as p2a2_pipeline
        p1_outputs = {}
        for entry in case["files"]:
            file_stem = Path(entry["file"]).stem
            out_dir = CASES_ROOT / case_id / "p1" / f"r_{file_stem}"
            clean_path, result_path = out_dir / "4_clean.json", out_dir / "3_result.json"
            if not clean_path.exists() or not result_path.exists():
                print(f"[p2a2] no p1 output for {entry['file']!r} — run p1 first "
                      f"(expected {out_dir}/4_clean.json + 3_result.json)", file=sys.stderr)
                return 2
            p1_outputs[entry["file"]] = (json.loads(clean_path.read_text()), json.loads(result_path.read_text()))

        p2a2_out_dir = p2a2_pipeline.run_and_persist(case, p1_outputs, cases_root=CASES_ROOT)
        print(f"[p2a2] saved: cases/{p2a2_out_dir.parent.name}/p2a2/")

    if "p2a" in processes:
        if p1_out_dir is None or not (p1_out_dir / "4_clean.json").exists():
            print(f"[p2a] no p1 output for {stem!r} — run p1 first "
                  f"(expected {p1_out_dir}/4_clean.json)", file=sys.stderr)
            return 2
        p1_clean = json.loads((p1_out_dir / "4_clean.json").read_text())

    # ---- p2a — shape & board ------------------------------------------------------
    if "p2a" in processes:
        from shape_board import pipeline as p2a_pipeline
        p2a_out_dir = p2a_pipeline.run_and_persist(p1_clean, client_id, tax_year, entity_type, state)
        print(f"[p2a] saved: backend/p2a-shape-board/tests/output/{p2a_out_dir.name}/")

    # ---- p3 — categorization (case-keyed, chains after p2a2) ----------------------
    if "p3" in processes:
        try:
            case_id, case_path = resolve_case(case_arg)
        except FileNotFoundError as e:
            print(f"[p3] case manifest not found: {case_arg!r} (looked for {e})", file=sys.stderr)
            return 2
        p2a2_dir = CASES_ROOT / case_id / "p2a2"
        required = ("0_case.json", "4_folded_shape.json", "5_case_all_transactions.json")
        if not all((p2a2_dir / f).exists() for f in required):
            print(f"[p3] no p2a2 output for {case_id!r} — run p2a2 first "
                  f"(expected {p2a2_dir}/{{{','.join(required)}}})", file=sys.stderr)
            return 2
        case = json.loads((p2a2_dir / "0_case.json").read_text())
        folded_shape = json.loads((p2a2_dir / "4_folded_shape.json").read_text())
        case_all_transactions = json.loads((p2a2_dir / "5_case_all_transactions.json").read_text())

        from categorize import pipeline as p3_pipeline
        p3_out_dir = p3_pipeline.run_and_persist(case, folded_shape, case_all_transactions,
                                                  cases_root=CASES_ROOT, backend=backend)
        print(f"[p3] saved: cases/{p3_out_dir.parent.name}/p3/")

    # ---- p4 — reconciliation (case-keyed, chains after p3) ------------------------
    if "p4" in processes:
        try:
            case_id, case_path = resolve_case(case_arg)
        except FileNotFoundError as e:
            print(f"[p4] case manifest not found: {case_arg!r} (looked for {e})", file=sys.stderr)
            return 2
        p2a2_dir = CASES_ROOT / case_id / "p2a2"
        p3_dir = CASES_ROOT / case_id / "p3"
        required_p2a2 = ("0_case.json", "5_formula_edges.json", "5_case_shape.json")
        required_p3 = ("6_case_all_transactions.json",)
        if not all((p2a2_dir / f).exists() for f in required_p2a2):
            print(f"[p4] no p2a2 output for {case_id!r} — run p2a2 first "
                  f"(expected {p2a2_dir}/{{{','.join(required_p2a2)}}})", file=sys.stderr)
            return 2
        if not all((p3_dir / f).exists() for f in required_p3):
            print(f"[p4] no p3 output for {case_id!r} — run p3 first "
                  f"(expected {p3_dir}/{{{','.join(required_p3)}}})", file=sys.stderr)
            return 2
        case = json.loads((p2a2_dir / "0_case.json").read_text())
        formula_edges = json.loads((p2a2_dir / "5_formula_edges.json").read_text())
        case_shape = json.loads((p2a2_dir / "5_case_shape.json").read_text())
        case_all_transactions = json.loads((p3_dir / "6_case_all_transactions.json").read_text())

        if backend not in ("ai", "openai", "heuristic"):
            ap.error("p4 needs backend ai, openai, or heuristic")
        from recon import pipeline as p4_pipeline
        p4_out_dir = p4_pipeline.run_and_persist(case, case_all_transactions, formula_edges, case_shape,
                                                  cases_root=CASES_ROOT, backend=backend)
        print(f"[p4] saved: cases/{p4_out_dir.parent.name}/p4/")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
