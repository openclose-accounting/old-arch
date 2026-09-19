"""Orchestration — compose the three parts and persist per-phase outputs.

    extract(sheet) = execute( snapshot_schema( fidelity(sheet) ), fidelity(sheet) )

No database, no frontend. Each input writes a folder tests/output/r_<name>/ with one
file per phase:
    1_fidelity.json  — Part 1 cell store (verbatim)
    2_schema.json    — Part 2 full-sheet snapshot + relationship schema
    3_result.json    — Part 3 final records + run log
"""

from __future__ import annotations

import dataclasses
import datetime as _dt
import json
from pathlib import Path
from typing import Callable

from . import part1_fidelity as p1
from . import part2_snapshot as p2s
from . import part3_execute as p3
from . import part4_clean as p4
from .log import RunLog
from .models import CellStore

OUTPUT = Path(__file__).resolve().parent.parent / "tests" / "output"


class ExtractionCancelled(Exception):
    """Raised out of `run()` when `cancel_check` reports true between sheets.

    Cooperative and per-sheet, not per-LLM-call: the loop in `run()` is the
    only place cheap to check without threading a cancel token through the
    model client. A sheet already mid-flight finishes; nothing after it runs.
    """


def extract_sheet(store: CellStore, *, backend: str = "openai",
                  logger: RunLog | None = None) -> dict:
    """Run Parts 2+3 on a sheet. Returns the per-sheet artifacts for every phase:
    {sheet, status, summary, schema, tables, reason/error}."""
    log = logger or RunLog()
    sheet = store.sheet
    out = {"sheet": sheet}
    capture: dict = {}

    log.log("Part 2", f"{sheet}: full-sheet snapshot ({len(store.cells)} cells)")
    summary = p2s.build_snapshot(store)
    out["summary"] = summary
    log.log("Part 2", f"{sheet}: relationship schema via '{backend}' backend…")
    schema = p2s.snapshot_schema(store, backend=backend, capture=capture)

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


def run(path: str, *, backend: str = "openai", sheets: list[str] | None = None,
        echo_log: bool = True, formatted: bool = False,
        cancel_check: Callable[[], bool] | None = None) -> dict:
    """Read a workbook and extract every sheet. **Computes nothing to disk.**

    This is the half a harness can call. `extract_file()` below is this plus
    persistence, kept for the standalone CLI — the split exists because a
    caller that already has a Store (or wants the result in memory) should not
    have to write a `tests/output/` tree to get it.

    Returns the full in-memory result: the phase payloads a persister needs,
    plus the small summary record the CLI prints.

    `cancel_check`, if given, is polled before Part 1 and before each sheet's
    Part 2+3 — the LLM-bound work — and raises `ExtractionCancelled` the
    moment it reports true. Nothing partial is returned: a caller that wants
    "stop wasting model calls, and never persist a half-run extraction" gets
    exactly that, at the cost of a sheet already in flight still finishing.
    """
    path = str(path)
    log = RunLog(echo=echo_log)
    log.log("start", f"{Path(path).name}  (backend={backend})")

    if cancel_check and cancel_check():
        raise ExtractionCancelled(f"cancelled before {Path(path).name}")

    # Part 1 — fidelity read
    log.log("Part 1", "fidelity read (dual-pass openpyxl)…")
    stores = p1.read_workbook(path)
    log.log("Part 1", f"read {len(stores)} sheet(s): {', '.join(stores)}")

    targets = sheets or list(stores)
    per_sheet = []
    for name in targets:
        if cancel_check and cancel_check():
            raise ExtractionCancelled(f"cancelled before sheet {name!r}")
        if name not in stores:
            log.log("Part 2", f"{name}: MISSING (not in workbook)")
            per_sheet.append({"sheet": name, "status": "missing"})
            continue
        try:
            per_sheet.append(extract_sheet(stores[name], backend=backend, logger=log))
        except Exception as e:  # fail loud per-sheet so others still run
            log.log("Part 3", f"{name}: ERROR — {e}")
            per_sheet.append({"sheet": name, "status": "error", "error": str(e)})

    meta = {
        "file": Path(path).name,
        "path": path,
        "backend": backend,
        "created_at": _dt.datetime.now().isoformat(timespec="seconds"),
    }
    # Part 4 — clean projection
    log.log("Part 4", "projecting clean output…")
    clean = p4.project_sheets(per_sheet, formatted=formatted)

    return {
        "file": meta["file"],
        "backend": backend,
        "dir_name": f"r_{Path(path).stem}",
        "sheets": [{"sheet": s["sheet"], "status": s.get("status"),
                    "tables": s.get("tables")} for s in per_sheet],
        # Everything a persister needs, and nothing a caller has to re-derive.
        "_phases": {"meta": meta, "stores": stores, "targets": targets,
                    "per_sheet": per_sheet, "log_lines": log.lines, "clean": clean},
    }


def extract_file(path: str, *, backend: str = "openai", sheets: list[str] | None = None,
                 echo_log: bool = True, formatted: bool = False,
                 out_root: Path | None = None,
                 cancel_check: Callable[[], bool] | None = None) -> dict:
    """`run()` plus persistence — one folder per input, one file per phase.

    out_root overrides the default tests/output/ location — the root CLI passes
    cases/<case_id>/p1/ so a case's p1 runs land next to its p2a2/p3 output."""
    record = run(path, backend=backend, sheets=sheets, echo_log=echo_log,
                 formatted=formatted, cancel_check=cancel_check)
    out_dir = (out_root or OUTPUT) / record["dir_name"]
    persist(record, out_dir)
    return {k: v for k, v in record.items() if k != "_phases"} | {"out_dir": out_dir.name}


def persist(record: dict, out_dir: Path) -> Path:
    """Write `run()`'s result as the phase files. Separated so the caller
    chooses the destination — including not writing at all."""
    p = record["_phases"]
    _persist_phases(out_dir, p["meta"], p["stores"], p["targets"], p["per_sheet"],
                    p["log_lines"], p["clean"])
    return out_dir


# ---------------------------------------------------------------------------
# persistence — one folder per input, one file per phase
# ---------------------------------------------------------------------------

def phases(record: dict) -> dict[str, dict]:
    """The four phase payloads, in memory, keyed by their file stem.

    Split out of `_persist_phases` so a caller can get `3_result` and `4_clean`
    — the two p2a2 actually consumes — without a disk round-trip. `run.py` used
    to re-read them from `cases/<id>/p1/r_<stem>/`, which is what made the
    stage boundary a filesystem path instead of a function call.
    """
    p = record["_phases"]
    meta, stores, targets = p["meta"], p["stores"], p["targets"]
    per_sheet = p["per_sheet"]
    return {
        # Phase 1 — fidelity cell store (only the sheets we processed)
        "1_fidelity": {**meta, "phase": "1_fidelity",
                       "sheets": {name: _asdict(stores[name]) for name in targets
                                  if name in stores}},
        # Phase 2 — structural summary + relationship schema
        "2_schema": {**meta, "phase": "2_schema",
                     "sheets": [{"sheet": s["sheet"], "status": s.get("status"),
                                 "summary": s.get("summary"), "schema": s.get("schema"),
                                 "reason": s.get("reason"), "error": s.get("error")}
                                for s in per_sheet]},
        # Phase 3 — final records + run log
        "3_result": {**meta, "phase": "3_result", "log": p["log_lines"],
                     "sheets": [{"sheet": s["sheet"], "status": s.get("status"),
                                 "tables": s.get("tables"), "reason": s.get("reason"),
                                 "error": s.get("error")}
                                for s in per_sheet]},
        # Phase 4 — clean projection (the consumable shape)
        "4_clean": {**meta, "phase": "4_clean", "data": p["clean"]},
    }


def _persist_phases(out_dir: Path, meta: dict, stores: dict[str, CellStore],
                    targets: list[str], per_sheet: list[dict], log: list[str],
                    clean: dict) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)

    for stem, payload in phases({"_phases": {
        "meta": meta, "stores": stores, "targets": targets,
        "per_sheet": per_sheet, "log_lines": log, "clean": clean,
    }}).items():
        _write(out_dir / f"{stem}.json", payload)

    # Phase 5 — exact LLM input / output per sheet (mirrors p2b's llm_in/llm_out
    # capture). The prompt actually sent (system + user snapshot) and the raw
    # model response, so a bad schema is debuggable without re-running. A sheet
    # with no capture (an error before the call) gets a placeholder string.
    #
    # The `system` prompt is identical for every sheet (it's a static template),
    # so it is hoisted to the file's top level and written ONCE — the per-sheet
    # `sheets` map carries only each sheet's own `user` snapshot (the part that
    # actually differs), not a duplicate copy of the ~7 KB system block per sheet.
    ph = "no llm output (backend error)"
    system_prompt = next(
        (s["llm_in"]["system"] for s in per_sheet
         if isinstance(s.get("llm_in"), dict) and "system" in s["llm_in"]),
        None,
    )

    def _user_only(cap):
        if cap is None:
            return ph
        return cap.get("user")              # {"system", "user"} -> keep just user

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
