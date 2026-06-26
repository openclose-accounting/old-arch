"""Orchestration — compose the three parts and persist results to test-log/.

    extract(sheet) = execute( ai_schema( fidelity(sheet) ), fidelity(sheet) )

No database, no frontend. Each run gets an id; results are written as JSON under
test-log/ and appended to test-log/index.json (the "diff id array").
"""

from __future__ import annotations

import dataclasses
import datetime as _dt
import json
import uuid
from pathlib import Path

from . import part1_fidelity as p1
from . import part2_prepass as prepass
from . import part2_schema as p2
from . import part3_execute as p3
from .models import CellStore

TEST_LOG = Path(__file__).resolve().parent.parent / "test-log"
INDEX = TEST_LOG / "index.json"


def extract_sheet(store: CellStore, *, backend: str = "ai") -> dict:
    """Run Parts 2+3 on an already-read sheet. Returns a plain-dict result."""
    summary = prepass.build_summary(store)
    schema = p2.build_schema(summary, backend=backend)
    if schema.refused:
        return {"sheet": store.sheet, "status": "refused",
                "reason": schema.refuse_reason, "summary": summary}
    results = p3.execute(schema, store)
    return {
        "sheet": store.sheet,
        "status": "ok",
        "schema": _asdict(schema),
        "tables": [_asdict(r) for r in results],
    }


def extract_file(path: str, *, backend: str = "ai", sheets: list[str] | None = None) -> dict:
    """Read a workbook and extract every (or selected) sheet. Persists to test-log/."""
    path = str(path)
    stores = p1.read_workbook(path)
    targets = sheets or list(stores)
    sheet_results = []
    for name in targets:
        if name not in stores:
            sheet_results.append({"sheet": name, "status": "missing"})
            continue
        try:
            sheet_results.append(extract_sheet(stores[name], backend=backend))
        except Exception as e:  # fail loud, but capture per-sheet so others still run
            sheet_results.append({"sheet": name, "status": "error", "error": str(e)})

    run_id = uuid.uuid4().hex[:12]
    record = {
        "id": run_id,
        "file": Path(path).name,
        "path": path,
        "backend": backend,
        "created_at": _dt.datetime.now().isoformat(timespec="seconds"),
        "sheets": sheet_results,
    }
    _persist(record)
    return record


# ---------------------------------------------------------------------------
# persistence
# ---------------------------------------------------------------------------

def _persist(record: dict) -> None:
    TEST_LOG.mkdir(exist_ok=True)
    out = TEST_LOG / f"{record['id']}.json"
    out.write_text(json.dumps(record, indent=2, default=_json_default))
    index = []
    if INDEX.exists():
        index = json.loads(INDEX.read_text())
    index.append({
        "id": record["id"],
        "file": record["file"],
        "created_at": record["created_at"],
        "backend": record["backend"],
        "sheets": [{"sheet": s["sheet"], "status": s.get("status")}
                   for s in record["sheets"]],
        "result_file": out.name,
    })
    INDEX.write_text(json.dumps(index, indent=2))


def _asdict(obj):
    return dataclasses.asdict(obj) if dataclasses.is_dataclass(obj) else obj


def _json_default(o):
    if isinstance(o, (_dt.datetime, _dt.date)):
        return o.isoformat()
    return str(o)
