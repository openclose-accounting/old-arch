#!/usr/bin/env python3
"""Root CLI for the batch pipeline — p1 (sheet extraction) -> p2a2 (case prep).

Three stages that used to run here are **archived**, each superseded rather than
deleted; every one is still readable under `archive/backend/`:

  * p2a (shape & board) -> `archive/backend/p2a-shape-board/`, superseded by
    p2a2 (`docs/p2a2-case-prep/p2a2-spec.md`: "p2a2 supersedes p2a"). p2a2 keeps
    its transaction_id minting and no-AI rule, and drops `board.json`, per-file
    scoping, and `position_map.json`.
  * p3 (categorization, old numbering) -> `archive/backend/p3-categorization/`
  * p4 (reconciliation, old numbering) -> `archive/backend/p4-reconciliation/`,
    superseded by p3-recon, which is a live event-driven session under
    `backend/services/p3-reconciliation/` + `backend/harness/`, not a batch pass.

The last two sit either side of the locked pN vocabulary flip (p3 =
reconciliation, p4 = categorization, always — `docs/p3-recon/p3-recon-spec.md`).
None are runnable from this CLI; `--process p2a|p3|p4` fails with a pointer.
Historical p3/p4 output stays under `cases/<case>/p3|p4/` and the client-api
still serves it (`/recon-legacy/*`).

    python run.py                                    # everything from run-config.txt
    python run.py mike-a.xlsx --process p1            # just extraction
    python run.py --process p2a2 --case chua-a-2026-02   # case-manifest-keyed, not file-keyed
    python run.py --list                              # show result folders for each stage

Edit run-config.txt for the common case; CLI flags override it. A stage you don't
run is read back from its own last output on disk.

p1 is keyed by a single file; p2a2 is keyed by a case, reading
`cases/<case>/case.json` (or a direct path via --case) and every listed file's p1
pair. Client metadata (entity type, tax year) is no longer a CLI concern — it
comes from the onboarding wizard and the case manifest (`store/onboarding.py`,
`store/project.py`); the `--client/--year/--entity/--state` flags existed only
for p2a and went with it.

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

P1_DIR = ROOT / "backend" / "services" / "p1-sheet-extractor"
P2A2_DIR = ROOT / "backend" / "services" / "p2a2-case-prep"
INPUT = ROOT / "tests" / "fixtures" / "input"
CASES_ROOT = ROOT / "cases"

for d in (P1_DIR, P2A2_DIR):
    sys.path.insert(0, str(d))
# `backend/` itself, for the `pipeline` package — the stage-agnostic entry
# point this CLI and `orch/tools_pipeline.py` both call.
sys.path.insert(0, str(ROOT / "backend"))

STAGES = ("p1", "p2a2")

# Named so an archived stage fails with a pointer instead of "unknown stage" —
# the stage is gone from live code paths, not from the vocabulary. The note is
# per-stage because what survives differs: p3/p4 left case output that the
# client-api still serves, p2a wrote only to its own tests/output/ and has no
# consumer at all.
ARCHIVED_STAGES = {
    "p2a": ("archive/backend/p2a-shape-board/",
            "superseded by p2a2; it wrote only to its own tests/output/, nothing reads it"),
    "p3": ("archive/backend/p3-categorization/",
           "historical output under cases/<case>/p3/ is still served by the client-api"),
    "p4": ("archive/backend/p4-reconciliation/",
           "historical output under cases/<case>/p4/ is still served by the client-api"),
}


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
    """A bare filename resolves against tests/fixtures/input/; a path is used as-is."""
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
    archived = requested & ARCHIVED_STAGES.keys()
    if archived:
        detail = "; ".join(f"{s} -> {ARCHIVED_STAGES[s][0]} ({ARCHIVED_STAGES[s][1]})"
                           for s in sorted(archived))
        raise ValueError(f"archived and no longer runnable here: {detail}")
    unknown = requested - set(STAGES)
    if unknown:
        raise ValueError(f"unknown process(es): {', '.join(sorted(unknown))} "
                          f"(expected: {', '.join(STAGES)}, or `all`)")
    return [s for s in STAGES if s in requested]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Run the sheet-extraction -> case-prep pipeline (p1 -> p2a2).")
    ap.add_argument("file", nargs="?", help="path/name of the .xlsx (default: run-config.txt)")
    ap.add_argument("--process", help="p1,p2a2 (comma-separated) or `all` — overrides run-config.txt "
                    "(p2a, p3 and p4 are archived — see archive/backend/)")
    ap.add_argument("--sheet", action="append", dest="sheets",
                    help="sheet name (repeatable); default = all sheets")
    ap.add_argument("--backend", choices=["ai", "openai", "heuristic"],
                    help="override the backend from run-config.txt. p1 needs ai/openai "
                         "(it always calls an LLM).")
    ap.add_argument("--no-ai", action="store_true", help="shorthand for --backend heuristic")
    ap.add_argument("--formatted", action="store_true",
                    help="p1's clean output (Part 4) uses formatted values, e.g. $36,400.40")
    ap.add_argument("--case", help="p2a2 only: case_id under cases/, or a direct path to case.json")
    ap.add_argument("--delay", type=float,
                    help="seconds to pause before each upstream LLM call (p1) — "
                         "overrides run-config.txt's `delay`, helps avoid 429s")
    ap.add_argument("--list", action="store_true", help="list result folders for each stage")
    args = ap.parse_args(argv)

    if args.list:
        legacy_p1 = P1_DIR / "tests" / "output"
        results = sorted(p.name for p in legacy_p1.glob("r_*") if p.is_dir()) if legacy_p1.exists() else []
        print("p1 (no --case yet): " + (", ".join(results) if results else "(no results yet)"))
        for label, glob in (("p1", "*/p1/r_*"), ("p2a2", "*/p2a2"), ("p3 (archived, historical output only)", "*/p3"), ("p4 (archived, historical output only)", "*/p4")):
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
    case_arg = args.case or cfg.get("case")
    if "p2a2" in processes and not case_arg:
        ap.error("p2a2 needs --case <case_id or path to case.json> (or set case = in run-config.txt)")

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

    # ---- p1 — sheet extraction --------------------------------------------------
    p1_clean = None
    if "p1" in processes:
        if not file:
            ap.error("no file: pass one, or set `file =` in run-config.txt")
        if backend not in ("ai", "openai"):
            ap.error("p1 needs backend ai or openai — it always calls an LLM "
                     "(a full-sheet snapshot per sheet)")
        path = resolve_file(file)
        if not path.exists():
            print(f"file not found: {path}", file=sys.stderr)
            return 2
        # Through backend/pipeline/, the same entry point the harness calls
        # (`orch/tools_pipeline.py`). This CLI is now one caller of the stage,
        # not the only way to reach it.
        from pipeline import Workspace, run_p1
        from sheet_extractor import pipeline as p1_pipeline

        record = run_p1(path, backend=backend, sheets=sheets, formatted=args.formatted)
        print(f"[p1] {record['file']}  ({record['backend']} backend)")
        _print_sheet_summary(record["sheets"])
        if p1_case_id:
            p1_out_dir = Workspace(cases_root=CASES_ROOT).save_p1(p1_case_id, record)
        else:
            p1_out_dir = P1_DIR / "tests" / "output" / record["dir_name"]
            p1_pipeline.persist(record, p1_out_dir)
        print(f"[p1] saved: {p1_out_dir.relative_to(ROOT)}/")

    # ---- p2a2 — case prep (case-manifest-keyed, not file-keyed) --------------------
    if "p2a2" in processes:
        try:
            case_id, case_path = resolve_case(case_arg)
        except FileNotFoundError as e:
            print(f"[p2a2] case manifest not found: {case_arg!r} (looked for {e})", file=sys.stderr)
            return 2
        case = json.loads(case_path.read_text())

        # The runner loads p1's output for any file p1 did not just produce in
        # this process, so the "a stage you don't run is read back from disk"
        # behaviour is preserved — it is simply no longer the ONLY way the two
        # stages can connect.
        from pipeline import Workspace, run_pipeline

        try:
            res = run_pipeline(["p2a2"], case=case,
                               workspace=Workspace(cases_root=CASES_ROOT), backend=backend)
        except FileNotFoundError as e:
            print(f"[p2a2] {e}", file=sys.stderr)
            return 2
        print(f"[p2a2] saved: cases/{res.out_dirs['p2a2'].parent.name}/p2a2/")

    # p4-reconciliation (old numbering) is archived — superseded by p3-recon, the
    # live event-driven session (docs/p3-recon/p3-recon-spec.md "Supersedes"). It
    # ran here as a batch pass; that entry point is gone. Its historical output
    # under cases/<case>/p4/ stays on disk and the client-api still serves it via
    # /recon-legacy/*. `resolve_process` rejects `--process p4` with a pointer.

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
