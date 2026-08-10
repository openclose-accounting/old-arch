"""Orchestration — compose the three steps and persist the phase outputs.

    run(p1_clean, client_id, tax_year, entity_type, state) -> (shape, position_map, board)

No model call anywhere in this file — p2a is byte-reproducible given the same
inputs (docs/p2a-shape-board/p2a-spec.md).
"""

from __future__ import annotations

import dataclasses
import datetime as _dt
import json
from pathlib import Path
from typing import Optional

from .board import init_board
from .extract_shape import extract_shape
from .models import Board, PositionRecord, Shape
from .position_map import init_position_map

OUTPUT = Path(__file__).resolve().parent.parent / "tests" / "output"


def run(p1_clean: dict, client_id: str, tax_year: int, entity_type: str,
        state: Optional[str]) -> tuple[Shape, list[PositionRecord], Board]:
    source_file_name = p1_clean.get("file")
    now = _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")

    tree, leaves = extract_shape(p1_clean)
    shape = Shape(
        source_file_name=source_file_name,
        client_id=client_id,
        tax_year=tax_year,
        entity_type=entity_type,
        state=state,
        tree=tree,
        generated_at=now,
    )

    position_map = init_position_map(leaves, client_id, source_file_name)
    board = init_board(position_map, client_id, source_file_name, tax_year)

    return shape, position_map, board


def run_and_persist(p1_clean: dict, client_id: str, tax_year: int, entity_type: str,
                     state: Optional[str], *, output_root: Path = OUTPUT) -> Path:
    """Run the pipeline and write the three numbered phase files. Returns the
    folder they were written to: <output_root>/r_<client_id>/ (mirrors p1's
    tests/output/r_<stem>/ convention)."""
    shape, position_map, board = run(p1_clean, client_id, tax_year, entity_type, state)

    out_dir = output_root / f"r_{client_id}"
    out_dir.mkdir(parents=True, exist_ok=True)
    _write(out_dir / "1_shape.json", shape)
    _write(out_dir / "2_position_map.json", position_map)
    _write(out_dir / "3_board.json", board)
    return out_dir


def _write(path: Path, obj) -> None:
    path.write_text(json.dumps(_asdict(obj), indent=2))


def _asdict(obj):
    if dataclasses.is_dataclass(obj):
        return dataclasses.asdict(obj)
    if isinstance(obj, list):
        return [_asdict(x) for x in obj]
    return obj
