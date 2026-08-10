"""Shared data models — the contract between p2a2's stages and, ultimately,
p3/p4 (see docs/p2a2-case-prep/p2a2-spec.md §5).

`Record.path_segments` is deliberately NOT part of any persisted artifact —
it is the internal, unescaped, un-joined path used by every stage that needs
to index back into a p1 tree or substitute a single segment (dims, values,
fold). `source_infile_path` is the persisted, escaped, dot-joined string
(p2a2-design.md "Identity decision"). Keeping both means no stage ever has to
re-split a joined path string, which would misparse labels that themselves
contain a literal "." (e.g. "Trans. Count") — see records.py's escape.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Record:
    transaction_id: str
    source_file_name: str
    source_tab: Optional[str]
    source_infile_path: str
    path_segments: list = field(default_factory=list, repr=False)

    dims: dict = field(default_factory=lambda: {"period": None, "grain": None, "outlet": None})
    dim_segment_index: Optional[int] = None
    dim_flags: list = field(default_factory=list)

    value: object = None
    value_formatted: Optional[str] = None
    source_cell: Optional[str] = None
    number_format: Optional[str] = None

    pattern_id: Optional[str] = None
    measure: Optional[str] = None
    flag_type: Optional[str] = None
    flag_description: Optional[str] = None
    note: Optional[str] = None
    edit_log: list = field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""


@dataclass
class Pattern:
    pattern_id: str
    source_file_name: str
    source_tab: Optional[str]
    template: str
    leaf_count: int
    dims_coverage: dict
    member_ids: list
    samples: list


@dataclass
class FormulaEdge:
    parent: str
    children: list
    op: str
    formula_text: str
    unresolved_refs: list = field(default_factory=list)


class CasePrepError(Exception):
    """Loud, non-recoverable p2a2 error — a missing artifact or an id collision."""


@dataclass
class CasePrep:
    case_all_transactions: dict
    folded_shape: dict
    formula_edges: dict
    case_shape: dict
