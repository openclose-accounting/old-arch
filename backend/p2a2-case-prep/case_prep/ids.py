"""Deterministic identity — transaction_id (ported verbatim from old p2a's
shape_board/ids.py, per p2a2-task.md: "its ids.py hash function is ported here
verbatim") plus pattern_id, which reuses the same short-hash primitive.

    transaction_id = short_hash(client_id, source_file_name, source_tab, source_infile_path)
    pattern_id     = short_hash(source_file_name, source_tab, template)

case_id is deliberately excluded from transaction_id's inputs so ids stay
stable across re-runs and across cases (p2a2-spec.md §1).
"""

from __future__ import annotations

import hashlib
from typing import Optional

_SEP = "\x1f"  # unit separator — keeps fields from bleeding into each other when joined


def short_hash(*parts: str) -> str:
    key = _SEP.join(parts)
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:8]


def transaction_id(client_id: str, source_file_name: str, source_tab: Optional[str],
                    source_infile_path: str) -> str:
    return short_hash(client_id, source_file_name, source_tab or "", source_infile_path)


def pattern_id(source_file_name: str, source_tab: Optional[str], template: str) -> str:
    return short_hash(source_file_name, source_tab or "", template)
