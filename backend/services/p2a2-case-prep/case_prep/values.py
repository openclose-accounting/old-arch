"""③ attach_values — the one value join.

Value join: walk `4_clean` by (tab, path) -> value. Records were minted by
walking this exact tree in ①, so a miss here is a bug, not a gap — loud
error (p2a2-spec.md §3).

Provenance join: `source_cell` / `value_formatted` / `number_format` from
`3_result`, matching tabs on a whitespace-stripped key (Seam A gap 2:
`"SUMMARY"` in `4_clean` vs `"SUMMARY "` in `3_result`) and rows by a
key-path built the same way on both sides: `<row.key>.<col, "." for " > ">`.
A record whose provenance can't be located gets nulls + a
`provenance_gaps` stat — not an error, since `3_result` may legitimately
cover less than `4_clean` (p1's table detection, promoted orphan rows).

One further real-data wrinkle: some sheets carry the same date as an
ISO-with-time string in `3_result` (`"2026-01-01T00:00:00"` OR, from a
different openpyxl round-trip path, `"2026-01-01 00:00:00"` with a space
instead of "T") but a bare ISO date in `4_clean` (`"2026-01-01"`). The
provenance map registers the bare-date form too for any row key that looks
like midnight-ISO, T or space — until it only matched "T", every space-form
sheet lost source_cell/value_formatted/number_format on EVERY day-grain row
(a `provenance_gaps` rate near 100%, not the occasional miss this stat is
meant to surface).

`number_format` is always null today — p1 does not yet emit it (design.md
Seam A gap 1, tracked as p2a2-task.md precondition 1). Absent-tolerated:
null field, no error, surfaced only in stats by pipeline.py.
"""

from __future__ import annotations

import re

from .models import CasePrepError

_ISO_DT_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})[T ]\d{2}:\d{2}:\d{2}$")


def attach_values(records: list, cleans: dict, results: dict) -> dict:
    for rec in records:
        clean = cleans[rec.source_file_name]
        rec.value = _lookup_value(clean, rec.source_tab, rec.path_segments)

    prov_maps = {file_name: _build_provenance_map(result) for file_name, result in results.items()}

    provenance_gaps = 0
    for rec in records:
        pmap = prov_maps.get(rec.source_file_name, {})
        key = ((rec.source_tab or "").strip(), ".".join(rec.path_segments))
        entry = pmap.get(key)
        if entry is None:
            provenance_gaps += 1
            rec.source_cell = None
            rec.value_formatted = None
            rec.number_format = None
        else:
            rec.source_cell = entry.get("source_cell")
            rec.value_formatted = entry.get("value_formatted")
            rec.number_format = entry.get("number_format")

    return {"provenance_gaps": provenance_gaps}


def _lookup_value(clean: dict, tab, segments: list):
    data = clean.get("data") or {}
    if tab not in data:
        raise CasePrepError(f"value join miss: tab {tab!r} not in 4_clean for {clean.get('file')!r}")
    node = data[tab]
    for seg in segments[:-1]:
        if not isinstance(node, dict) or seg not in node:
            raise CasePrepError(f"value join miss: path {segments!r} under tab {tab!r}")
        node = node[seg]
    last = segments[-1]
    if not isinstance(node, dict) or last not in node:
        raise CasePrepError(f"value join miss: path {segments!r} under tab {tab!r}")
    return node[last]


def _build_provenance_map(result: dict) -> dict:
    m: dict = {}
    for sheet in result.get("sheets", []) or []:
        stripped_sheet = (sheet.get("sheet") or "").strip()
        for table in sheet.get("tables", []) or []:
            for row in table.get("rows", []) or []:
                row_key = row.get("key")
                for col_key, val in (row.get("values") or {}).items():
                    col_dotted = col_key.replace(" > ", ".")
                    full_path = f"{row_key}.{col_dotted}" if row_key is not None else col_dotted
                    entry = {
                        "source_cell": val.get("source_cell"),
                        "value_formatted": val.get("value_formatted"),
                        "number_format": val.get("number_format"),
                    }
                    m[(stripped_sheet, full_path)] = entry
                    if row_key is not None:
                        date_only = _date_only(row_key)
                        if date_only and date_only != row_key:
                            m.setdefault((stripped_sheet, f"{date_only}.{col_dotted}"), entry)
    return m


def _date_only(key: str):
    m = _ISO_DT_RE.match(key)
    return m.group(1) if m else None
