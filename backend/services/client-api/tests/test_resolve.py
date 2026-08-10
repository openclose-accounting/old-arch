import os
import shutil

import pytest

from clientapi.resolve import (
    find_cases_root,
    find_repo_root,
    freshness_token,
    list_cases,
    resolve_artifact,
    resolve_registry,
)


def test_list_cases_includes_both_fixtures():
    root = find_cases_root()
    cases = list_cases(root)
    assert "chua-a-2026-02" in cases
    assert "mike-a-2024" in cases


def test_resolve_artifact_chua(chua_dir):
    assert resolve_artifact(chua_dir, "folded_shape").name == "5_folded_shape.json"
    assert resolve_artifact(chua_dir, "case_all_transactions").name == "7_case_all_transactions.json"
    assert resolve_artifact(chua_dir, "fact_table") is not None


def test_resolve_artifact_mike(mike_dir):
    assert resolve_artifact(mike_dir, "case_all_transactions").name == "7_case_all_transactions.json"
    assert resolve_artifact(mike_dir, "fact_table") is not None


def test_resolve_artifact_falls_back_when_p4_absent(no_p4_dir):
    path = resolve_artifact(no_p4_dir, "case_all_transactions")
    assert path is not None
    assert path.parts[-2:] == ("p3", "6_case_all_transactions.json")
    assert resolve_artifact(no_p4_dir, "fact_table") is None


def test_resolve_registry(chua_dir, mike_dir):
    # the CONFIG root (contains input/), not the cases root — the two are
    # different directories now that the case tree is a detached fixture
    root = find_repo_root()
    assert resolve_registry(chua_dir, root).name == "acct-1.0.json"
    assert resolve_registry(mike_dir, root).exists()


def test_unknown_artifact_name_raises(chua_dir):
    with pytest.raises(KeyError):
        resolve_artifact(chua_dir, "not_a_real_artifact")


def test_freshness_token_changes_on_touch(tmp_path, chua_dir):
    dest = tmp_path / "chua-copy"
    shutil.copytree(chua_dir, dest)

    token_before = freshness_token(dest)
    target = resolve_artifact(dest, "pattern_decisions")
    stat = target.stat()
    os.utime(target, (stat.st_atime, stat.st_mtime + 5))
    token_after = freshness_token(dest)

    assert token_before != token_after
