"""Orchestration — compose the three parts and persist results to test-log/.

    extract(sheet) = execute( ai_schema( fidelity(sheet) ), fidelity(sheet) )

No database, no frontend. Each run gets an id; results are written as JSON under
test-log/ and appended to test-log/index.json (the "diff id array").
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
from .log import RunLog
from .models import CellStore

OUTPUT = Path(__file__).resolve().parent.parent / "tests" / "output"


def extract_sheet(store: CellStore, *, backend: str = "ai",
                  logger: RunLog | None = None) -> dict:
    """Run Parts 2+3 on an already-read sheet. Returns a plain-dict result."""
    log = logger or RunLog()
    sheet = store.sheet

    log.log("Part 2", f"{sheet}: structural pre-pass ({len(store.cells)} cells)")
    summary = prepass.build_summary(store)

    log.log("Part 2", f"{sheet}: relationship schema via '{backend}' backend…")
    schema = p2.build_schema(summary, backend=backend)
    if schema.refused:
        log.log("Part 2", f"{sheet}: REFUSED — {schema.refuse_reason}")
        return {"sheet": sheet, "status": "refused",
                "reason": schema.refuse_reason, "summary": summary}
    log.log("Part 2", f"{sheet}: mapped {schema.table_count} table(s)")

    log.log("Part 3", f"{sheet}: executing schema (copy + verify)…")
    results = p3.execute(schema, store)
    nrows = sum(len(r.rows) for r in results)
    nwarn = sum(len(r.warnings) for r in results)
    log.log("Part 3", f"{sheet}: done — {nrows} row(s), {nwarn} warning(s)")
    return {
        "sheet": sheet,
        "status": "ok",
        "schema": _asdict(schema),
        "tables": [_asdict(r) for r in results],
    }


def extract_file(path: str, *, backend: str = "ai", sheets: list[str] | None = None,
                 echo_log: bool = True) -> dict:
    """Read a workbook and extract every (or selected) sheet. Persists to tests/output/."""
    path = str(path)
    log = RunLog(echo=echo_log)
    log.log("start", f"{Path(path).name}  (backend={backend})")

    log.log("Part 1", "fidelity read (dual-pass openpyxl)…")
    stores = p1.read_workbook(path)
    log.log("Part 1", f"read {len(stores)} sheet(s): {', '.join(stores)}")

    targets = sheets or list(stores)
    sheet_results = []
    for name in targets:
        if name not in stores:
            log.log("Part 2", f"{name}: MISSING (not in workbook)")
            sheet_results.append({"sheet": name, "status": "missing"})
            continue
        try:
            sheet_results.append(extract_sheet(stores[name], backend=backend, logger=log))
        except Exception as e:  # fail loud, but capture per-sheet so others still run
            log.log("Part 3", f"{name}: ERROR — {e}")
            sheet_results.append({"sheet": name, "status": "error", "error": str(e)})

    stem = Path(path).stem
    record = {
        "file": Path(path).name,
        "path": path,
        "backend": backend,
        "created_at": _dt.datetime.now().isoformat(timespec="seconds"),
        "result_file": f"r_{stem}.json",
        "sheets": sheet_results,
    }
    log.log("done", f"saved tests/output/{record['result_file']}")
    record["log"] = log.lines
    _persist(record, stem)
    return record


# ---------------------------------------------------------------------------
# persistence — one named result file per input: tests/output/r_<name>.json
# ---------------------------------------------------------------------------

def _persist(record: dict, stem: str) -> str:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    out = OUTPUT / f"r_{stem}.json"
    out.write_text(json.dumps(record, indent=2, default=_json_default))
    return out.name


def _asdict(obj):
    return dataclasses.asdict(obj) if dataclasses.is_dataclass(obj) else obj


def _json_default(o):
    if isinstance(o, (_dt.datetime, _dt.date)):
        return o.isoformat()
    return str(o)
