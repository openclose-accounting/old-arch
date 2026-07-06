"""Cell-address parsing — shared by Part 2 (snapshot) and Part 3 (execute).

Split out on its own because both parts need the same "A12" -> ("A", 12) parse and
neither owns the other.
"""

from __future__ import annotations

import re

_ADDR = re.compile(r"^([A-Z]+)(\d+)$")


def split_addr(addr: str) -> tuple[str, int]:
    m = _ADDR.match(addr)
    if not m:
        raise ValueError(f"bad address: {addr}")
    return m.group(1), int(m.group(2))
