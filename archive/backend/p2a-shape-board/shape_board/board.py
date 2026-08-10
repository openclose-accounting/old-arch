"""③ init_board — empty workspace, ids only.

Only the three inception columns exist at init: `unassigned` (everything
starts here), `flagged`, `skip`. Every tax-form column is created later by p2b.
"""

from __future__ import annotations

import datetime as _dt

from .models import Board, PositionRecord


def init_board(position_map: list[PositionRecord], client_id: str, source_file_name: str,
               tax_year: int) -> Board:
    now = _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")
    return Board(
        source_file_name=source_file_name,
        client_id=client_id,
        tax_year=tax_year,
        status="pending",
        columns={
            "unassigned": [r.transaction_id for r in position_map],
            "flagged": [],
            "skip": [],
        },
        generated_at=now,
    )
