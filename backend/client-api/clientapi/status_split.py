"""Partitions Join 1 into assigned/flagged/skipped, writes client/status/*.

Also a `python -m clientapi.status_split cases/<id>` CLI — the serverless
path from client-task.md's "How to run locally" section.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from .joins import build_join1
from .resolve import freshness_token


def _bucket_row(row: dict) -> dict:
    base = {
        "pattern_id": row["pattern_id"],
        "template": row["template"],
        "source_file_name": row["source_file_name"],
        "source_tab": row["source_tab"],
        "leaf_count": row["leaf_count"],
        "hinted": row["hinted"],
        "decided_by": row["decided_by"],
        "has_suggestion": row["has_suggestion"],
    }
    if row["bucket"] == "assigned":
        base["measure"] = row["measure"]
    elif row["bucket"] == "flagged":
        base["flag_type"] = row["flag_type"]
        base["flag_description"] = row["flag_description"]
    return base


def compute_status_split(case_dir: Path) -> dict:
    buckets = {"assigned": [], "flagged": [], "skipped": []}
    for row in build_join1(case_dir):
        buckets[row["bucket"]].append(_bucket_row(row))
    summary = {
        "counts": {k: len(v) for k, v in buckets.items()},
        "source_mtimes": list(freshness_token(case_dir)),
    }
    return {"summary": summary, **buckets}


def write_status_split(case_dir: Path) -> dict:
    split = compute_status_split(case_dir)
    status_dir = case_dir / "client" / "status"
    status_dir.mkdir(parents=True, exist_ok=True)
    for name in ("summary", "assigned", "flagged", "skipped"):
        (status_dir / f"{name}.json").write_text(json.dumps(split[name], indent=2))
    return split


def read_or_regenerate_status_split(case_dir: Path) -> dict:
    """Serves GET /status-split: regenerates when the recorded token is
    stale, otherwise reads straight off disk (the spec's safety-net rule)."""
    summary_path = case_dir / "client" / "status" / "summary.json"
    if not summary_path.exists():
        return write_status_split(case_dir)

    summary = json.loads(summary_path.read_text())
    recorded_token = [tuple(pair) for pair in summary.get("source_mtimes", [])]
    current_token = list(freshness_token(case_dir))
    if recorded_token != current_token:
        return write_status_split(case_dir)

    status_dir = case_dir / "client" / "status"
    return {
        "summary": summary,
        "assigned": json.loads((status_dir / "assigned.json").read_text()),
        "flagged": json.loads((status_dir / "flagged.json").read_text()),
        "skipped": json.loads((status_dir / "skipped.json").read_text()),
    }


if __name__ == "__main__":
    result = write_status_split(Path(sys.argv[1]))
    print(json.dumps(result["summary"], indent=2))
