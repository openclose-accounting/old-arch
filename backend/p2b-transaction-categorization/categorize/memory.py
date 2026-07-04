"""Working memory — Sub-A's own read -> update -> carry-forward scratchpad.

workspace/A-n/p2b-memory.md is the live file threaded turn-to-turn by the
Harness (it only carries the file, never authors it — see p2b-design.md
§Sub-Agent A). It carries no write authority over board.json/position_map.json.
"""

from __future__ import annotations

import shutil
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parent.parent / "workspace"


def memory_path(agent_id: str, *, workspace_root: Path = WORKSPACE) -> Path:
    return workspace_root / agent_id / "p2b-memory.md"


def read_memory(agent_id: str, *, workspace_root: Path = WORKSPACE) -> str:
    p = memory_path(agent_id, workspace_root=workspace_root)
    return p.read_text() if p.exists() else ""


def write_memory(agent_id: str, text: str, *, workspace_root: Path = WORKSPACE) -> None:
    p = memory_path(agent_id, workspace_root=workspace_root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


def snapshot_memory(agent_id: str, run_dir: Path, *, workspace_root: Path = WORKSPACE) -> None:
    """Copies the live workspace file to run_dir/memory.md, only if it exists
    (single-turn runs that never wrote memory produce no snapshot)."""
    src = memory_path(agent_id, workspace_root=workspace_root)
    if src.exists():
        shutil.copy(src, run_dir / "memory.md")
