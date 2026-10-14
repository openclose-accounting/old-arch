"""① assemble_records — walk + identity + case_shape byproduct.

Depth-first walk of every file's `4_clean.data`: tab = first level, every
leaf below (including `None`-valued) becomes one record. The same walk also
builds a labels-only nested tree per file and tab as `case_shape`, so the
detailed records and flattened view come from one traversal.

Identity: `source_infile_path` keeps the client's RAW segments verbatim
and does not normalize them. Real fixture data
contains labels with a literal "." (e.g. "Trans. Count", "Gross Amount
Excl."), so joining raw segments with "." would create a phantom segment if
anything ever re-split the string. Nothing here ever does — `path_segments`
(the unescaped list) is what every other stage indexes with — but the
persisted `source_infile_path` string still needs to be unambiguous on its
own, so each segment's literal dots are escaped to "‧" (U+2024 ONE DOT
LEADER) before the segments are joined with ".".
"""

from __future__ import annotations

from typing import Optional

from .ids import transaction_id
from .models import CasePrepError, Record

_DOT_ESCAPE = "․"  # ONE DOT LEADER — visually a period, structurally not one


def _escape_segment(label: str) -> str:
    return label.replace(".", _DOT_ESCAPE)


def _is_leaf(value) -> bool:
    return not (isinstance(value, dict) and len(value) > 0)


def assemble_records(case: dict, cleans: dict) -> tuple[list[Record], dict, dict]:
    """cleans: {file_name: 4_clean.json dict (already loaded)}.

    Returns (records, case_shape, stats). case_shape byproduct:
    {file_name: {tab: <labels-only nested tree, leaf -> null>}}.
    """
    client_id = case.get("client_id") or case.get("case_id", "").split("-")[0]
    records: list[Record] = []
    case_shape: dict = {}
    seen_ids: dict[str, tuple] = {}

    # A case may legitimately carry no workbooks — one can be opened empty and have files
    # uploaded afterwards — so absent and empty are the same thing here. That yields zero
    # records, not an error: "no files yet" is a state, and the missing-artifact raise
    # below is for a file the manifest DOES name but p1 never produced.
    files = case.get("files") or []

    for entry in files:
        file_name = entry["file"]
        if file_name not in cleans:
            raise CasePrepError(f"missing p1 artifact for manifest file: {file_name!r}")
        clean = cleans[file_name]
        data = clean.get("data") or {}

        file_shape: dict = {}
        for tab, tab_body in data.items():
            tab_shape = _walk(tab_body or {}, [], client_id, file_name, tab, records, seen_ids)
            file_shape[tab] = tab_shape
        case_shape[file_name] = file_shape

    stats = {"records": len(records), "files": len(files)}
    return records, case_shape, stats


def _walk(node: dict, path_segments: list, client_id: str, file_name: str,
          tab: Optional[str], records: list, seen_ids: dict) -> dict:
    shape: dict = {}
    for label, value in node.items():
        segments = path_segments + [label]
        if _is_leaf(value):
            shape[label] = None
            _mint(client_id, file_name, tab, segments, records, seen_ids)
        else:
            shape[label] = _walk(value, segments, client_id, file_name, tab, records, seen_ids)
    return shape


def _mint(client_id: str, file_name: str, tab: Optional[str], segments: list,
          records: list, seen_ids: dict) -> None:
    source_infile_path = ".".join(_escape_segment(s) for s in segments)
    tid = transaction_id(client_id, file_name, tab, source_infile_path)

    key = (file_name, tab, source_infile_path)
    if tid in seen_ids and seen_ids[tid] != key:
        raise CasePrepError(
            f"transaction_id collision: {tid!r} minted for both {seen_ids[tid]!r} and {key!r}")
    seen_ids[tid] = key

    records.append(Record(
        transaction_id=tid,
        source_file_name=file_name,
        source_tab=tab,
        source_infile_path=source_infile_path,
        path_segments=segments,
    ))
