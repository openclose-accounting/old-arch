"""transaction_id — deterministic identity for a transaction.

    transaction_id = short_hash(client_id, source_file_name, source_tab, source_infile_path)

Computed on the *normalized* path, so the same transaction always gets the same
id across re-runs (p2a-design.md §Identity) — re-processing a client is
idempotent and never forks duplicates.
"""

from __future__ import annotations

import hashlib
from typing import Optional

_SEP = "\x1f"  # unit separator — keeps fields from bleeding into each other when joined


def transaction_id(client_id: str, source_file_name: str, source_tab: Optional[str],
                    source_infile_path: str) -> str:
    key = _SEP.join([client_id, source_file_name, source_tab or "", source_infile_path])
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:8]
