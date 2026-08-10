"""normalize_label — human label -> path-safe token.

Deterministic and total: whitespace/punctuation collapse to a single `_`, case
is preserved. Idempotent — normalizing an already-normalized token is a no-op —
which is what lets `transaction_id` stay stable across re-runs.

    "Repairs, tools and parts"  ->  Repairs_tools_and_parts
    "REAL ESTATE 1099"          ->  REAL_ESTATE_1099
"""

from __future__ import annotations

import re

_NON_TOKEN_RE = re.compile(r"[^0-9A-Za-z]+")


def normalize_label(label) -> str:
    return _NON_TOKEN_RE.sub("_", str(label).strip()).strip("_")
