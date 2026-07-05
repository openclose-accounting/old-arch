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
from . import part2_snapshot as p2s
from . import part3_execute as p3
from . import part4_clean as p4
from .log import RunLog
from .models import CellStore

OUTPUT = Path(__file__).resolve().parent.parent / "tests" / "output"
# Snapshot-experiment backends (ADR 1.3 deviation, see part2_snapshot.py) land in a
# separate sibling folder so they never overwrite the standard pipeline's results for
# the same file — diff the two folders to compare the two Part 2 strategies.
SNAPSHOT_OUTPUT = Path(__file__).resolve().parent.parent / "tests" / "output_snapshot"

_SNAPSHOT_BACKENDS = ("snapshot", "snapshot-openai")


def extract_sheet(store: CellStore, *, backend: str = "ai",
                  logger: RunLog | None = None) -> dict:
    """Run Parts 2+3 on a sheet. Returns the per-sheet artifacts for every phase:
    {sheet, status, summary, schema, tables, reason/error}."""
    log = logger or RunLog()
    sheet = store.sheet
    out = {"sheet": sheet}
    capture: dict = {}

    if backend in _SNAPSHOT_BACKENDS:
        inner = "openai" if backend == "snapshot-openai" else "ai"
        log.log("Part 2", f"{sheet}: full-sheet snapshot ({len(store.cells)} cells) via "
                          f"'{inner}' — EXPERIMENTAL, see part2_snapshot.py")
        summary = p2s.build_snapshot(store)
        out["summary"] = summary
        log.log("Part 2", f"{sheet}: relationship schema via snapshot backend "
                          f"(model='{inner}')…")
        schema = p2s.snapshot_schema(store, backend=inner, capture=capture)
    else:
        log.log("Part 2", f"{sheet}: structural pre-pass ({len(store.cells)} cells)")
        summary = prepass.build_summary(store)
        out["summary"] = summary
        log.log("Part 2", f"{sheet}: relationship schema via '{backend}' backend…")
        schema = p2.build_schema(summary, backend=backend, capture=capture)

    out["llm_in"] = capture.get("llm_in")
    out["llm_out"] = capture.get("llm_out")
    out["schema"] = _asdict(schema)
    if schema.refused:
        log.log("Part 2", f"{sheet}: REFUSED — {schema.refuse_reason}")
        out.update(status="refused", reason=schema.refuse_reason)
        return out
    log.log("Part 2", f"{sheet}: mapped {schema.table_count} table(s)")

    if store.hidden_rows or store.hidden_cols:
        log.log("Part 3", f"{sheet}: excluding {len(store.hidden_rows)} hidden row(s), "
                          f"{len(store.hidden_cols)} hidden col(s) before execution")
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
    out_base = SNAPSHOT_OUTPUT if backend in _SNAPSHOT_BACKENDS else OUTPUT
    out_dir = out_base / f"r_{stem}"
    meta = {
        "file": Path(path).name,
        "path": path,
        "backend": backend,
        "created_at": _dt.datetime.now().isoformat(timespec="seconds"),
    }
    # Part 4 — clean projection
    log.log("Part 4", "projecting clean output…")
    clean = p4.project_sheets(per_sheet, formatted=formatted)

    log.log("done", f"saved {out_dir.relative_to(out_base.parent.parent)}/ (phase files + llm i/o)")
    _persist_phases(out_dir, meta, stores, targets, per_sheet, log.lines, clean)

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
                    clean: dict) -> None:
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

    # Phase 5 — exact LLM input / output per sheet (mirrors p2b's llm_in/llm_out
    # capture). The prompt actually sent (system + user summary, downsampled if
    # large) and the raw model response, so a bad schema is debuggable without
    # re-running. A sheet with no capture (heuristic backend, or an error before
    # the call) gets a placeholder string.
    #
    # The `system` prompt is identical for every sheet (it's a static template),
    # so it is hoisted to the file's top level and written ONCE — the per-sheet
    # `sheets` map carries only each sheet's own `user` summary (the part that
    # actually differs), not a duplicate copy of the ~7 KB system block per sheet.
    # Snapshot backends (part2_snapshot.py) use this SAME {"system","user"}/raw
    # capture shape as the standard ai/openai backends, so no special-casing here.
    ph = "no llm output (backend error or non-AI backend)"
    system_prompt = next(
        (s["llm_in"]["system"] for s in per_sheet
         if isinstance(s.get("llm_in"), dict) and "system" in s["llm_in"]),
        None,
    )

    def _user_only(cap):
        if cap is None:
            return ph
        if isinstance(cap, dict):          # {"system", "user"} -> keep just user
            return cap.get("user")
        return cap                          # heuristic placeholder string

    llm_in = {s["sheet"]: _user_only(s.get("llm_in")) for s in per_sheet}
    llm_out = {s["sheet"]: (s.get("llm_out") if s.get("llm_out") is not None else ph)
               for s in per_sheet}
    _write(out_dir / "5_llm_in.json",
           {**meta, "phase": "5_llm_in", "system": system_prompt, "sheets": llm_in})
    _write(out_dir / "5_llm_out.json", {**meta, "phase": "5_llm_out", "sheets": llm_out})


def _write(path: Path, obj) -> None:
    path.write_text(json.dumps(obj, indent=2, default=_json_default))


def _asdict(obj):
    return dataclasses.asdict(obj) if dataclasses.is_dataclass(obj) else obj


def _json_default(o):
    if isinstance(o, (_dt.datetime, _dt.date)):
        return o.isoformat()
    return str(o)
