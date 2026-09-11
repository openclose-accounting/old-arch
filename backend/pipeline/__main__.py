"""`python -m pipeline` — run p1, p2a2 and measure assignment against a Store.

    PYTHONPATH=backend python3 -m pipeline --organization organization-dev --case chua-a-2026-02
    PYTHONPATH=backend python3 -m pipeline --root sandbox --case chua-a-2026-02 --stage p1

Why this exists. `db_runner` has done database-in/database-out since the pipeline
was ported, but it had no entry point — the only CLI was the repo-root `run.py`,
which drove the *directory* backend and wrote `cases/<id>/p1|p2a2/`. That CLI is
archived (`archive/root-disk-cli/`), so without this module there was no way to
produce derived rows from a terminal at all: `seed_dev.py` deliberately seeds only
authored data, on the grounds that a fixture which drifts from its generator is
worse than none.

`--organization` and `--root` select the adapter and are the only difference
between running on Postgres and running on files, matching `orch/run.py`.

THE MANIFEST. p2a2 is manifest-keyed and `case_metadata` has no `files` column —
that was deliberate, because the file list is a query against `case_workbooks`.
So the manifest is reconstructed here rather than read from a `case.json`:

  1. `p2a2_0_case`, if a previous run stored it (authoritative — it is the exact
     manifest that produced the existing rows).
  2. Otherwise built from `case_workbooks`: `{"case_id", "files": [{"file": ...}]}`,
     which is the shape `db_runner` consumes (`entry["file"]`).
  3. `--manifest path.json` overrides both, for the richer fixture `case.json`.

Reconstruction is sufficient because `db_runner` and `runner.run_p2a2` read only
`case["case_id"]` and `case["files"]` off the manifest; everything else p2a2 needs
(period, measures, tie types) it reads from `case_metadata` in the Store.

`--backend` defaults to `openai`, not `db_runner`'s own `ai` default: this repo's
.env carries OPENAI_* and no ANTHROPIC_API_KEY, so `ai` would fail on a stock
checkout. Cost is real either way — p1 makes one LLM call per sheet.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from pipeline.db_runner import (  # noqa: E402
    PipelineIOError,
    run_case,
    run_measures_for_case,
    run_p1_for_file,
    run_p2a2_for_case,
)


def _load_env() -> None:
    """Export .env into the process. `routing.env_secret_resolver` reads os.environ
    and the organization password lives there, so `--organization` fails on
    SecretMissing without this — and p1 needs OPENAI_* from the same file.
    setdefault so a real environment variable always wins."""
    path = _BACKEND.parent / ".env"
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def open_store(args):
    """The one place this CLI decides which adapter it is talking to.

    `router()` is imported lazily so the `--root` path never needs psycopg, a
    control-plane DSN, or a network — same reasoning as `orch/run.py:open_store`.
    """
    if args.organization and args.root:
        raise SystemExit(
            "--root and --organization are mutually exclusive: --root runs on "
            "files, --organization runs on that organization's database")
    if args.organization:
        from store.onboarding import router  # noqa: PLC0415 — see docstring

        return router().store_for(args.organization)
    if args.root:
        from store.json_store import JsonStore  # noqa: PLC0415

        return JsonStore(Path(args.root))
    raise SystemExit("pass --organization <id> (Postgres) or --root <dir> (files)")


def load_manifest(store, case_id: str, explicit: str | None) -> dict:
    """See THE MANIFEST in the module docstring."""
    if explicit:
        case = json.loads(Path(explicit).read_text())
        if "files" not in case:
            raise SystemExit(f"{explicit} has no 'files' — not a case manifest")
        return case

    from store.port import NotFound  # noqa: PLC0415

    try:
        stored = store.read("p2a2_0_case", case_id=case_id)["payload"]
        if stored.get("files"):
            return stored
    except (NotFound, KeyError, TypeError):
        pass  # first run for this case — build it from the workbooks instead

    file_ids = store.list_ids("case_workbooks", case_id=case_id)
    if not file_ids:
        raise SystemExit(
            f"case {case_id!r} has no workbooks in case_workbooks — seed or upload "
            f"them first (make seed, or pipeline.db_runner.put_workbook)")
    names = sorted(store.read("case_workbooks", case_id=case_id, id=fid)["filename"]
                   for fid in file_ids)
    return {"case_id": case_id, "files": [{"file": n} for n in names]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m pipeline",
        description="Run p1 / p2a2 against a Store — database in, database out.")
    ap.add_argument("--organization", help="run against this organization's database")
    ap.add_argument("--root", help="run against a JsonStore directory instead")
    ap.add_argument("--case", required=True, help="case_id")
    ap.add_argument("--stage", default="all", choices=("all", "p1", "p2a2", "measures"),
                    help="measures assigns `measure` to p2a2's label patterns — one LLM "
                         "call per batch of patterns, over labels only")
    ap.add_argument("--backend", default="openai", choices=("openai", "ai"),
                    help="p1's extraction backend (default openai — see module docstring)")
    ap.add_argument("--manifest", help="path to a case.json, overriding reconstruction")
    ap.add_argument("--echo-log", action="store_true")
    args = ap.parse_args(argv)

    _load_env()
    store = open_store(args)
    case = load_manifest(store, args.case, args.manifest)
    print(f"[pipeline] case={args.case} stage={args.stage} backend={args.backend} "
          f"files={len(case['files'])}")

    try:
        if args.stage == "all":
            out = run_case(store, case_id=args.case, case=case,
                           backend=args.backend, echo_log=args.echo_log)
            n_rows = sum(r.get("transactions", 0) for r in out["p1"])
            print(f"[p1]    {len(out['p1'])} file(s), {n_rows} transaction row(s)")
            _report_p2a2(out["p2a2"])
            if out.get("measures"):
                _report_measures(out["measures"])
        elif args.stage == "p1":
            by_name = {store.read("case_workbooks", case_id=args.case, id=fid)["filename"]: fid
                       for fid in store.list_ids("case_workbooks", case_id=args.case)}
            for entry in case["files"]:
                fid = by_name.get(entry["file"])
                if fid is None:
                    raise PipelineIOError(
                        f"{entry['file']!r} is in the manifest but not in case_workbooks")
                info = run_p1_for_file(store, case_id=args.case, file_id=fid,
                                       backend=args.backend, echo_log=args.echo_log)
                print(f"[p1]    {entry['file']} — {info['transactions']} transaction row(s)")
        elif args.stage == "p2a2":
            _report_p2a2(run_p2a2_for_case(store, case_id=args.case, case=case))
        else:
            _report_measures(run_measures_for_case(store, case_id=args.case))
    except PipelineIOError as exc:
        # A stage that could not run is a failure, never a plausible empty success.
        print(f"[pipeline] FAILED: {exc}", file=sys.stderr)
        return 1
    return 0


def _report_measures(res: dict) -> None:
    # Labelling only, nothing persisted (`pipeline/measures.py`'s module note
    # on why `file_profiles.columns` isn't written yet).
    print(f"[measures] {res['assigned']}/{res['patterns']} pattern(s) assigned")
    if res.get("flagged"):
        print(f"[measures] flagged: {', '.join(res['flagged'])}")
    if res.get("rejected"):
        # A pattern with no measure is a gap you can see; a wrong one is not.
        # Never silent.
        print(f"[measures] WARNING: {len(res['rejected'])} pattern(s) left unassigned "
              f"after one re-prompt")


def _report_p2a2(res: dict) -> None:
    # No transaction count here any more: p1's row builder owns
    # `case_all_transactions` now (D1, `notes/todo.md` T3) — `[p1]` above
    # already reports each file's row count.
    print(f"[p2a2]  {res['formula_edges']} formula edges, {len(res['files'])} file(s)")


if __name__ == "__main__":
    raise SystemExit(main())
