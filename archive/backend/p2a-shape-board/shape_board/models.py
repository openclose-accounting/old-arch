"""Shared data models — the contract between p1, p2a, and p2b.

Shape / PositionRecord / Board are the three artifacts p2a emits (see
docs/p2a-shape-board/p2a-spec.md). Keeping every shape in one module means the
contract is defined exactly once.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Shape:
    """Label-only tree of every transaction — zero values, ever."""

    source_file_name: str
    client_id: str
    tax_year: int
    entity_type: str
    state: Optional[str]
    tree: dict
    generated_at: str


@dataclass
class PositionRecord:
    """One transaction. All assignment fields are null until p2b fills them."""

    transaction_id: str
    client_id: str
    source_file_name: str
    source_tab: Optional[str]
    source_infile_path: str
    board_position: Optional[str] = None
    flag_type: Optional[str] = None
    flag_description: Optional[str] = None
    confidence: Optional[float] = None
    note: Optional[str] = None
    edit_log: list = field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""


@dataclass
class Board:
    """Workspace: every transaction_id lives in exactly one column."""

    source_file_name: str
    client_id: str
    tax_year: int
    status: str
    columns: dict
    generated_at: str
