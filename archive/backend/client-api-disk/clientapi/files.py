"""Case file listing + the p1 read-only spreadsheet demo view
(docs/frontend/specs.md's Overview "Files" action; also the reconciliation
file pane, p3-recon-spec.md §6's "file pane ... v1 from p1"). Reads
`3_result.json` rather than `4_clean.json` — it already carries table_title/
row key/column label/source_cell per cell, i.e. the spreadsheet shape the UI
needs, with no extra flattening required."""
from __future__ import annotations

import json
from pathlib import Path

from .resolve import resolve_artifact, resolve_p1_result


def list_case_files(case_dir: Path) -> list[dict]:
    case_path = resolve_artifact(case_dir, "case")
    if case_path is None:
        return []
    case = json.loads(case_path.read_text())
    files = []
    for entry in case.get("files", []):
        file_name = entry["file"]
        files.append({
            "file": file_name,
            "outlet": entry.get("outlet"),
            "prepped": resolve_p1_result(case_dir, file_name) is not None,
        })
    return files


def build_file_demo(case_dir: Path, file_name: str) -> dict | None:
    path = resolve_p1_result(case_dir, file_name)
    if path is None:
        return None
    doc = json.loads(path.read_text())
    sheets = []
    for sheet in doc.get("sheets", []):
        tables = []
        for table in sheet.get("tables", []):
            columns: list[str] = []
            seen: set[str] = set()
            for row in table.get("rows", []):
                for label in row.get("values", {}):
                    if label not in seen:
                        seen.add(label)
                        columns.append(label)
            rows = [
                {"key": row.get("key"), "cells": row.get("values", {})}
                for row in table.get("rows", [])
            ]
            tables.append({"table_title": table.get("table_title"), "columns": columns, "rows": rows})
        sheets.append({"sheet": sheet.get("sheet"), "tables": tables})
    return {"file": file_name, "sheets": sheets}
