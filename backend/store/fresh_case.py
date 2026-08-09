#!/usr/bin/env python3
"""fresh_case.py — reset a sandbox case to a genuinely blank harness state.

`run.py reset --level derived` wipes the buckets but then a re-projection
puts the OLD SESSION'S ANSWERS back: `project.py` reads the legacy
`p3/session-N/` tree, so recon results, the coverage plan's terminal
phases, the open questions and the swap-netting hypotheses all come back
with it. That is correct for reproducing the golden case, and wrong for
"let me drive the harness myself and see what it works out".

This script projects and then strips the *answers* while keeping the
*inputs*:

  KEPT (the case as it stands before anyone reconciles it)
    b1-raw/            the 4 workbooks + intake manifest
    case_all_transactions   p2a2 output
    file_profiles/     deterministic profiler scan of the workbooks
    append_note_accrued     profiler data-quality findings (E13/E22/L40...)
    recon_data/*/definition.json
                       WHAT CAN be reconciled — config, not history:
                       built from recon_runtime._build_tie_catalog(), which
                       is hardcoded, not read from any past session.
    case_metadata / client_metadata / recon_data_report

  STRIPPED (what a past run concluded)
    recon_data/*/results.jsonl      every verdict/residual
    b3-state/questions/             q-01, q-02
    b3-state/case_state_working_notes/   the hypotheses
    recon_plan/*.phase              -> "proposed", exception/rationale cleared
    b4-session/ b5-audit/ b6-deliverables/ runs/   the conversation itself

**Why definitions must stay.** The v1 action-tool catalogue
(`tools.md § 4`) has no tool that mints a recon — `assign_task` takes
`recon_ids` that must already resolve. Delete the definitions and the orch
has nothing it can dispatch against, so the harness cannot reconcile
anything at all. Recon *creation* is a coverage-planner capability that
this build does not have.

Usage:
    python3 backend/store/fresh_case.py --case chua-a-2026-02 --root sandbox
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from store import project  # noqa: E402
from store.json_store import JsonStore  # noqa: E402

# Terminal phases a past run concluded; reset to `proposed`. Anything else
# (already `proposed`) is left alone.
_CONCLUDED_PHASES = {
    "tied", "tied_with_open_exception", "open_exception", "waived",
    "missing_document",
}


def fresh(src_case_root: Path, root: Path, case_id: str) -> dict:
    case_dir = root / "cases" / case_id

    shutil.rmtree(case_dir, ignore_errors=True)
    shutil.rmtree(root / "runs", ignore_errors=True)

    store = JsonStore(root)
    project.run(src_case_root, store, case_id)

    counts = {"results_cleared": 0, "questions_deleted": 0,
              "working_notes_deleted": 0, "plans_reset": 0}

    for f in (case_dir / "b2-derived" / "recon_data").glob("*/results.jsonl"):
        f.write_text("")
        counts["results_cleared"] += 1

    for f in (case_dir / "b3-state" / "questions").glob("*.json"):
        f.unlink()
        counts["questions_deleted"] += 1

    for f in (case_dir / "b3-state" / "case_state_working_notes").glob("*.jsonl"):
        f.unlink()
        counts["working_notes_deleted"] += 1

    for f in (case_dir / "b3-state" / "recon_plan").glob("*.json"):
        d = json.loads(f.read_text())
        if d.get("phase") in _CONCLUDED_PHASES:
            d["phase"] = "proposed"
            d["exception"] = None
            d["rationale"] = None
            f.write_text(json.dumps(d, indent=2, default=str))
            counts["plans_reset"] += 1

    # The conversation, its audit trail, and anything already delivered.
    for bucket in ("b4-session", "b5-audit", "b6-deliverables"):
        shutil.rmtree(case_dir / bucket, ignore_errors=True)

    return counts


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="fresh_case.py")
    ap.add_argument("--case", default="chua-a-2026-02")
    ap.add_argument("--root", default="sandbox")
    args = ap.parse_args(argv)

    repo = Path(__file__).resolve().parents[2]
    counts = fresh(repo / "cases" / args.case, Path(args.root), args.case)

    print(f"{args.case} reset to a blank harness state:")
    for k, v in counts.items():
        print(f"  {k:24} {v}")
    print("  conversation + audit + deliverables removed")
    print("\nkept: b1-raw workbooks, p2a2 transactions, file profiles,")
    print("      profiler findings, and the recon definitions (config).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
