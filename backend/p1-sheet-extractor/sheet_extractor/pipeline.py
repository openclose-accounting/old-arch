"""Orchestration — compose the three parts and persist per-phase outputs.

    extract(sheet) = execute( ai_schema( fidelity(sheet) ), fidelity(sheet) )

No database, no frontend. Each input writes a folder tests/output/r_<name>/ with one
file per phase:
    1_fidelity.json  — Part 1 cell store (verbatim)
    2_schema.json    — Part 2 structural summary + relationship schema
    3_result.json    — Part 3 final records + run log
"""

from __future__ import annotations

import dataclasses
import datetime as _dt
import json
from pathlib import Path

from . import part1_fidelity as p1
from . import part2_prepass as prepass
from . import part2_schema as p2
from . import part3_execute as p3
from . import part4_clean as p4
from . import part5_shape as p5
from . import part6_assignment as p6
from .log import RunLog
from .models import CellStore

OUTPUT = Path(__file__).resolve().parent.parent / "tests" / "output"


def extract_sheet(store: CellStore, *, backend: str = "ai",
                  logger: RunLog | None = None) -> dict:
    """Run Parts 2+3 on a sheet. Returns the per-sheet artifacts for every phase:
    {sheet, status, summary, schema, tables, reason/error}."""
    log = logger or RunLog()
    sheet = store.sheet
    out = {"sheet": sheet}

    log.log("Part 2", f"{sheet}: structural pre-pass ({len(store.cells)} cells)")
    summary = prepass.build_summary(store)
    out["summary"] = summary

    log.log("Part 2", f"{sheet}: relationship schema via '{backend}' backend…")
    schema = p2.build_schema(summary, backend=backend)
    out["schema"] = _asdict(schema)
    if schema.refused:
        log.log("Part 2", f"{sheet}: REFUSED — {schema.refuse_reason}")
        out.update(status="refused", reason=schema.refuse_reason)
        return out
    log.log("Part 2", f"{sheet}: mapped {schema.table_count} table(s)")

    log.log("Part 3", f"{sheet}: executing schema (copy + verify)…")
    results = p3.execute(schema, store)
    nrows = sum(len(r.rows) for r in results)
    nwarn = sum(len(r.warnings) for r in results)
    log.log("Part 3", f"{sheet}: done — {nrows} row(s), {nwarn} warning(s)")
    out.update(status="ok", tables=[_asdict(r) for r in results])
    return out


def extract_file(path: str, *, backend: str = "ai", sheets: list[str] | None = None,
                 echo_log: bool = True, formatted: bool = False) -> dict:
    """Read a workbook, extract each sheet, write one file per phase. Returns a small
    record describing what happened (used by the CLI for its summary line)."""
    path = str(path)
    log = RunLog(echo=echo_log)
    log.log("start", f"{Path(path).name}  (backend={backend})")

    # Part 1 — fidelity read
    log.log("Part 1", "fidelity read (dual-pass openpyxl)…")
    stores = p1.read_workbook(path)
    log.log("Part 1", f"read {len(stores)} sheet(s): {', '.join(stores)}")

    targets = sheets or list(stores)
    per_sheet = []
    for name in targets:
        if name not in stores:
            log.log("Part 2", f"{name}: MISSING (not in workbook)")
            per_sheet.append({"sheet": name, "status": "missing"})
            continue
        try:
            per_sheet.append(extract_sheet(stores[name], backend=backend, logger=log))
        except Exception as e:  # fail loud per-sheet so others still run
            log.log("Part 3", f"{name}: ERROR — {e}")
            per_sheet.append({"sheet": name, "status": "error", "error": str(e)})

    stem = Path(path).stem
    out_dir = OUTPUT / f"r_{stem}"
    meta = {
        "file": Path(path).name,
        "path": path,
        "backend": backend,
        "created_at": _dt.datetime.now().isoformat(timespec="seconds"),
    }
    # Part 4 — clean projection
    log.log("Part 4", "projecting clean output…")
    clean = p4.project_sheets(per_sheet, formatted=formatted)

    # Part 5 — shape index
    log.log("Part 5", "extracting shape…")
    shape = p5.extract_shape(clean)

    # Part 6 — empty assignment map
    log.log("Part 6", "building assignment map…")
    assignment = p6.build_assignment(clean, Path(path).name)

    log.log("done", f"saved {out_dir.relative_to(OUTPUT.parent.parent)}/ (6 phase files)")
    _persist_phases(out_dir, meta, stores, targets, per_sheet, log.lines, clean, shape, assignment)

    return {
        "file": meta["file"],
        "backend": backend,
        "out_dir": out_dir.name,
        "sheets": [{"sheet": s["sheet"], "status": s.get("status"),
                    "tables": s.get("tables")} for s in per_sheet],
    }


# ---------------------------------------------------------------------------
# persistence — one folder per input, one file per phase
# ---------------------------------------------------------------------------

def _persist_phases(out_dir: Path, meta: dict, stores: dict[str, CellStore],
                    targets: list[str], per_sheet: list[dict], log: list[str],
                    clean: dict, shape: dict, assignment: dict) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)

    # Phase 1 — fidelity cell store (only the sheets we processed)
    phase1 = {**meta, "phase": "1_fidelity",
              "sheets": {name: _asdict(stores[name]) for name in targets
                         if name in stores}}
    _write(out_dir / "1_fidelity.json", phase1)

    # Phase 2 — structural summary + relationship schema
    phase2 = {**meta, "phase": "2_schema",
              "sheets": [{"sheet": s["sheet"], "status": s.get("status"),
                          "summary": s.get("summary"), "schema": s.get("schema"),
                          "reason": s.get("reason"), "error": s.get("error")}
                         for s in per_sheet]}
    _write(out_dir / "2_schema.json", phase2)

    # Phase 3 — final records + run log
    phase3 = {**meta, "phase": "3_result", "log": log,
              "sheets": [{"sheet": s["sheet"], "status": s.get("status"),
                          "tables": s.get("tables"), "reason": s.get("reason"),
                          "error": s.get("error")}
                         for s in per_sheet]}
    _write(out_dir / "3_result.json", phase3)

    # Phase 4 — clean projection (the consumable shape)
    phase4 = {**meta, "phase": "4_clean", "data": clean}
    _write(out_dir / "4_clean.json", phase4)

    # Phase 5 — shape index (dotted_path → [child_keys])
    phase5 = {**meta, "phase": "5_shape", "shape": shape}
    _write(out_dir / "5_shape.json", phase5)

    # Phase 6 — empty assignment map (file/leaf_path → {position, flag, ...})
    phase6 = {**meta, "phase": "6_assignment", "assignments": assignment}
    _write(out_dir / "6_assignment.json", phase6)


def _write(path: Path, obj) -> None:
    path.write_text(json.dumps(obj, indent=2, default=_json_default))


def _asdict(obj):
    return dataclasses.asdict(obj) if dataclasses.is_dataclass(obj) else obj


def _json_default(o):
    if isinstance(o, (_dt.datetime, _dt.date)):
        return o.isoformat()
    return str(o)
