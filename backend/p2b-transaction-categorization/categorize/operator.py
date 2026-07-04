"""Operator — the only thing that touches board.json / position_map.json.

Resolves each Sub-A output key (source_infile_path) to a transaction_id,
writes board_position, moves the board column (creating tax-form columns on
demand — p2a only laid down unassigned/flagged/skip), appends edit_log, and
holds+flags a clash when the same id is already resolved by a different
agent_id (p2b-spec.md §Operator).

board / position_map are plain dicts / list-of-dicts (the JSON shapes p2a
emits), mutated in place and also returned for convenience.
"""

from __future__ import annotations

import datetime as _dt
from typing import Optional

_COLUMN_PREFIXES = {
    "schedule_e.income.": "schedule_e_income",
    "schedule_e.expenses.": "schedule_e_expenses",
    "schedule_c.income.": "schedule_c_income",
    "schedule_c.expenses.": "schedule_c_expenses",
    "form_1040.": "form_1040_other",
}

_SKIP_NOTE = "Agent-determined skip — no tax position applies"


def apply(accepted: dict, agent_id: str, sheet: str, board: dict, position_map: list[dict],
          *, held: Optional[dict] = None) -> tuple[dict, list[dict], dict]:
    held = {} if held is None else held
    now = _now_iso()

    path_to_id = {
        r["source_infile_path"]: r["transaction_id"]
        for r in position_map if r.get("source_tab") == sheet
    }
    id_to_record = {r["transaction_id"]: r for r in position_map}

    for path, outcome in accepted.items():
        tid = path_to_id.get(path)
        if tid is None:
            continue  # shouldn't happen — harness.validate_output already scoped this
        record = id_to_record[tid]

        last_writer = _last_agent_writer(record)
        if last_writer is not None and last_writer != agent_id:
            held.setdefault(tid, []).append({"agent_id": agent_id, "outcome": outcome})
            record["flag_type"] = "conflict"
            record["flag_description"] = (
                f"concurrent resolution: agent:{last_writer} and agent:{agent_id} "
                "both resolved this transaction"
            )
            record["edit_log"].append({"by": f"agent:{agent_id}", "at": now})
            record["updated_at"] = now
            _move_column(board, tid, "flagged")
            continue

        _write_record(record, outcome, agent_id, now)
        _move_column(board, tid, _column_for(outcome))

    return board, position_map, held


def finalize(board: dict) -> dict:
    board["status"] = "agent_complete"
    return board


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------

def _write_record(record: dict, outcome: dict, agent_id: str, now: str) -> None:
    position = outcome.get("position")
    flag_type = outcome.get("flag_type")
    record["board_position"] = position
    record["flag_type"] = flag_type
    record["flag_description"] = outcome.get("flag_description")
    if position is None and flag_type is None:
        record["note"] = _SKIP_NOTE
    record["edit_log"].append({"by": f"agent:{agent_id}", "at": now})
    record["updated_at"] = now


def _last_agent_writer(record: dict) -> Optional[str]:
    for entry in reversed(record.get("edit_log") or []):
        by = entry.get("by") or ""
        if by.startswith("agent:"):
            return by[len("agent:"):]
    return None


def _column_for(outcome: dict) -> str:
    if outcome.get("flag_type") is not None:
        return "flagged"
    position = outcome.get("position")
    if position is None:
        return "skip"
    for prefix, column in _COLUMN_PREFIXES.items():
        if position.startswith(prefix):
            return column
    return "flagged"  # defensive — a registry leaf outside the known form families


def _move_column(board: dict, transaction_id: str, dest: str) -> None:
    columns = board["columns"]
    for ids in columns.values():
        if transaction_id in ids:
            ids.remove(transaction_id)
    columns.setdefault(dest, [])
    if transaction_id not in columns[dest]:
        columns[dest].append(transaction_id)


def _now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")
