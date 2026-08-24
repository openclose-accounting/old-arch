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

A second, larger wrinkle in the same family: when a sheet has MORE THAN ONE
table, `4_clean` nests every table's rows one level deeper than `3_result`
does, under a table-identity key — usually the table's own `table_title`
(`"Jan-26"`, `"Feb-26"`, ...), sometimes some other p1-chosen label for the
untitled table (`"DATE"`). `3_result` never carries that wrapper: each table
is already its own object in `sheets[].tables[]`, so its rows need no extra
namespacing to tell them apart from another table's rows. The row/col path
built from `path_segments` therefore always has one extra leading segment
that the provenance map never registered — a GUARANTEED miss for every leaf
in every table of a multi-table sheet, not an occasional gap. `attach_values`
retries with that leading segment dropped before giving up; a false match
this way would need some OTHER table's row+col path to collide exactly with
this one's, which real sheet data does not do in practice. Single-table
sheets are unaffected — the retry only runs after the direct lookup misses,
so a sheet with no wrapper to begin with never reaches it.

A third wrinkle, independent of the first two and often stacked on top of
the second: a row with exactly one value can come out of `4_clean` as a
BARE LEAF — the row-label segment itself IS the value, with no column
segment underneath it (`clean["Jan-26"]["AMEX"] == 109.26`, not
`{"AMEX": {"value": 109.26}}`). `3_result` never does this: every row's
`values` dict always has at least one entry, and p1 names a single-value
row's one and only column literally `"value"`. So even a correct row+wrapper
match falls one segment short — `"AMEX"` against a provenance map that only
has `"AMEX.value"`. `attach_values` retries every candidate path (direct,
wrapper-stripped) with `.value` appended before giving up, for the same
reason the wrapper retry is safe: only tried after every plainer candidate
has already missed.

A fourth wrinkle: some rows in `3_result` have `key: None` outright — p1
could not name them (an isolated/uncaptured cell, or a lone value promoted
into its own single-row table). Naively, that leaves nothing to build a row
path from, so the old fallback registered the row's provenance keyed by its
COLUMN NAME alone — discarding row identity entirely, and colliding with
every other key-less row in the sheet that happens to share a column name.
But `3_result` still names the row's own cell (`row["source"]["ind_var_cell"]`),
and `4_clean` has independently landed on the same convention for exactly
these leaves: it labels them `"(<cell>)"` in parens (`"(C35)"` for
`ind_var_cell` `"C35"`). `_build_provenance_map` now synthesizes that same
`"(<cell>)"` form as the row key whenever `key` is missing, which is what
finally lets them join — the wrapper-stripping and `.value`-suffix retries
above take care of whatever shape (single- or multi-column) the row turns
out to have.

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
        tab = (rec.source_tab or "").strip()

        # Two independent shape mismatches, so up to four candidate paths:
        # the direct one, the multi-table-wrapper-stripped one (see module
        # docstring's second wrinkle), and each of those again with the
        # bare-leaf `.value` suffix (the third wrinkle). Tried in order,
        # first hit wins — every candidate past the first is a fallback that
        # only runs once every plainer one has already missed, so this can
        # only recover a gap, never turn an existing correct match into a
        # wrong one.
        paths = [rec.path_segments]
        if len(rec.path_segments) > 1:
            paths.append(rec.path_segments[1:])
        candidates = [".".join(p) for p in paths]
        candidates += [f"{c}.value" for c in candidates]

        entry = None
        for candidate in candidates:
            entry = pmap.get((tab, candidate))
            if entry is not None:
                break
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
                if row_key is None:
                    # See the module docstring's fourth wrinkle. Falls
                    # through to the old no-row-identity behavior only if
                    # even `ind_var_cell` is missing (should not happen in
                    # practice — p1 always names the row's own cell).
                    ind_var_cell = (row.get("source") or {}).get("ind_var_cell")
                    if ind_var_cell:
                        row_key = f"({ind_var_cell})"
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
