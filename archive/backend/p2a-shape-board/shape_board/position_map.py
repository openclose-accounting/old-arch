"""② init_position_map — identity + null skeleton.

One `PositionRecord` per leaf. Every assignment field is null; `edit_log`
starts empty. `transaction_id` is generated here, over the normalized path —
this is where two source labels that normalize to the same token must surface
loudly instead of one silently overwriting the other.
"""

from __future__ import annotations

import datetime as _dt
from typing import Optional

from .ids import transaction_id as _hash_id
from .models import PositionRecord


class CollisionError(Exception):
    """Two distinct source labels normalized to the same (source_tab, source_infile_path)."""


def init_position_map(leaves: list[tuple[Optional[str], str]], client_id: str,
                       source_file_name: str) -> list[PositionRecord]:
    now = _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")
    seen: set[tuple[Optional[str], str]] = set()
    records: list[PositionRecord] = []

    for source_tab, source_infile_path in leaves:
        key = (source_tab, source_infile_path)
        if key in seen:
            raise CollisionError(
                f"two source labels normalized to the same path — tab={source_tab!r} "
                f"path={source_infile_path!r}"
            )
        seen.add(key)
        records.append(PositionRecord(
            transaction_id=_hash_id(client_id, source_file_name, source_tab, source_infile_path),
            client_id=client_id,
            source_file_name=source_file_name,
            source_tab=source_tab,
            source_infile_path=source_infile_path,
            edit_log=[],
            created_at=now,
            updated_at=now,
        ))

    return records
