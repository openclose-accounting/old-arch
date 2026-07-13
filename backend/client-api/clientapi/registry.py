"""Registry loader — measure path -> {kind, normal_side} for badge display
on the Measure Board (Screen 1b) and Pattern Board."""
from __future__ import annotations

import json
from pathlib import Path

from .resolve import resolve_registry


def load_registry(case_dir: Path, root: Path | None = None) -> dict[str, dict]:
    registry_path = resolve_registry(case_dir, root)
    registry = json.loads(registry_path.read_text())
    return {
        m["path"]: {"kind": m["kind"], "normal_side": m["normal_side"]}
        for m in registry["measures"]
    }
