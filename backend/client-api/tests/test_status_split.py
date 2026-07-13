import json
import os
import shutil

from clientapi.joins import build_join1
from clientapi.status_split import (
    compute_status_split,
    read_or_regenerate_status_split,
    write_status_split,
)


def test_bucket_counts_sum_to_pattern_count(chua_dir, mike_dir):
    for case_dir in (chua_dir, mike_dir):
        split = compute_status_split(case_dir)
        total = sum(split["summary"]["counts"].values())
        assert total == len(build_join1(case_dir))


def test_write_and_reread_status_split(tmp_path, mike_dir):
    dest = tmp_path / "mike-copy"
    shutil.copytree(mike_dir, dest)

    written = write_status_split(dest)
    status_dir = dest / "client" / "status"
    for name in ("summary", "assigned", "flagged", "skipped"):
        assert (status_dir / f"{name}.json").exists()

    reread = read_or_regenerate_status_split(dest)
    assert reread["summary"]["counts"] == written["summary"]["counts"]


def test_regenerates_when_stale(tmp_path, mike_dir):
    dest = tmp_path / "mike-copy2"
    shutil.copytree(mike_dir, dest)
    write_status_split(dest)

    summary_path = dest / "client" / "status" / "summary.json"
    before = json.loads(summary_path.read_text())

    target = dest / "p3" / "4_pattern_decisions.json"
    stat = target.stat()
    os.utime(target, (stat.st_atime, stat.st_mtime + 5))

    read_or_regenerate_status_split(dest)
    after = json.loads(summary_path.read_text())
    assert before["source_mtimes"] != after["source_mtimes"]


def test_write_is_deterministic_when_sources_unchanged(tmp_path, mike_dir):
    dest = tmp_path / "mike-copy3"
    shutil.copytree(mike_dir, dest)
    write_status_split(dest)

    assigned_path = dest / "client" / "status" / "assigned.json"
    before_text = assigned_path.read_text()
    write_status_split(dest)
    after_text = assigned_path.read_text()

    assert before_text == after_text
