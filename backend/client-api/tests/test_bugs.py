"""Bug Board CRUD + export — snapshot frozen at flag time (the rerun-proofing
contract), closed category enum, markdown export persisted to
client/exports/."""
import json
import shutil

import pytest

from clientapi import bugs


@pytest.fixture
def chua_copy(chua_dir, tmp_path):
    """Bugs write to client/ — never touch the committed case. p3/ here is
    chua's real p2a2/p3/p4 have moved to archive/ (p3/ itself is now the
    new p3-recon session, not the old categorization output the bug
    snapshotting reads) — copy archive/ wholesale alongside p1/p2a2."""
    dest = tmp_path / "chua-a-2026-02"
    dest.mkdir()
    shutil.copy2(chua_dir / "case.json", dest / "case.json")
    for phase in ("p1", "p2a2"):
        shutil.copytree(chua_dir / phase, dest / phase)
    shutil.copytree(chua_dir / "archive", dest / "archive")
    return dest


def test_create_bug_on_tie_freezes_snapshot(chua_copy):
    bug = bugs.create_bug(
        chua_copy,
        refs={"tie_id": "T-COM-001"},
        category="wrong_pairing",
        title="Planner paired completeness LHS to the CBSB file",
        description="Should have been the payment-analysis file; 0/28 with diffs like 1,943.60.",
    )
    assert bug["bug_id"] == "bug-1"
    assert bug["refs"] == {"tie_id": "T-COM-001"}
    assert bug["snapshot"]["tie"]["tie_id"] == "T-COM-001"
    assert bug["snapshot"]["tie"]["status"] == "rejected"
    assert bug["status"] == "open"
    assert bug["exported_at"] is None

    on_disk = json.loads((chua_copy / "client" / "bugs.json").read_text())
    assert on_disk["case_id"] == "chua-a-2026-02"
    assert len(on_disk["bugs"]) == 1


def test_create_bug_on_pattern_and_exception(chua_copy):
    pattern_bug = bugs.create_bug(
        chua_copy,
        refs={"pattern_id": "5b80cc4d"},
        category="bad_suggestion",
        title="Vacuous 0==0 suggestion at confidence high",
        description="",
    )
    assert pattern_bug["snapshot"]["pattern"]["pattern_id"] == "5b80cc4d"

    exc_bug = bugs.create_bug(
        chua_copy,
        refs={"exception_id": "x-001"},
        category="other",
        title="Client question leaks dict-repr",
        description="",
    )
    assert exc_bug["bug_id"] == "bug-2"
    assert exc_bug["snapshot"]["exception"]["exception_id"] == "x-001"


def test_create_bug_validation(chua_copy):
    with pytest.raises(ValueError, match="category"):
        bugs.create_bug(chua_copy, refs={"tie_id": "T-COM-001"}, category="nope", title="t", description="")
    with pytest.raises(ValueError, match="refs"):
        bugs.create_bug(chua_copy, refs={}, category="other", title="t", description="")
    with pytest.raises(ValueError, match="title"):
        bugs.create_bug(chua_copy, refs={"tie_id": "T-COM-001"}, category="other", title="  ", description="")


def test_snapshot_survives_pipeline_rerun(chua_copy):
    """The rerun-proofing ship-check: flag a bug, then change the pipeline
    file out from under it — the snapshot must still carry what was seen at
    flag time."""
    bug = bugs.create_bug(
        chua_copy,
        refs={"tie_id": "T-COM-001"},
        category="wrong_pairing",
        title="t",
        description="",
    )
    assert bug["snapshot"]["tie"]["status"] == "rejected"

    results_path = chua_copy / "archive" / "p4" / "4_tie_results.json"
    doc = json.loads(results_path.read_text())
    for tie in doc["ties"]:
        if tie["tie_id"] == "T-COM-001":
            tie["status"] = "confirmed"
    results_path.write_text(json.dumps(doc))

    on_disk = json.loads((chua_copy / "client" / "bugs.json").read_text())
    assert on_disk["bugs"][0]["snapshot"]["tie"]["status"] == "rejected"


def test_update_bug_status_only_patchable_fields(chua_copy):
    bugs.create_bug(chua_copy, refs={"tie_id": "T-COM-001"}, category="other", title="t", description="")
    updated = bugs.update_bug(chua_copy, "bug-1", {"status": "closed", "refs": {"tie_id": "hacked"}})
    assert updated["status"] == "closed"
    assert updated["refs"] == {"tie_id": "T-COM-001"}
    assert bugs.update_bug(chua_copy, "bug-999", {"status": "closed"}) is None
    with pytest.raises(ValueError):
        bugs.update_bug(chua_copy, "bug-1", {"status": "wontfix"})


def test_export_writes_markdown_and_stamps(chua_copy):
    bugs.create_bug(
        chua_copy,
        refs={"tie_id": "T-COM-001"},
        category="wrong_pairing",
        title="Planner paired the wrong LHS file",
        description="CBSB instead of payment analysis.",
    )
    bugs.create_bug(
        chua_copy,
        refs={"pattern_id": "5b80cc4d"},
        category="bad_suggestion",
        title="Vacuous suggestion",
        description="",
    )

    result = bugs.export_markdown(chua_copy)
    assert result["bug_ids"] == ["bug-1", "bug-2"]
    assert "- [ ] **tie `T-COM-001`**" in result["markdown"]
    assert "- [ ] **pattern `5b80cc4d`**" in result["markdown"]
    assert "wrong_pairing" in result["markdown"]

    export_path = chua_copy / result["path"]
    assert export_path.exists()
    assert export_path.read_text() == result["markdown"]
    assert result["path"].startswith("client/exports/")

    on_disk = json.loads((chua_copy / "client" / "bugs.json").read_text())
    assert all(b["exported_at"] is not None for b in on_disk["bugs"])


def test_export_selected_subset_and_empty_error(chua_copy):
    bugs.create_bug(chua_copy, refs={"tie_id": "T-COM-001"}, category="other", title="a", description="")
    bugs.create_bug(chua_copy, refs={"tie_id": "T-CAS-003"}, category="other", title="b", description="")

    result = bugs.export_markdown(chua_copy, ["bug-2"])
    assert result["bug_ids"] == ["bug-2"]
    on_disk = json.loads((chua_copy / "client" / "bugs.json").read_text())
    assert on_disk["bugs"][0]["exported_at"] is None
    assert on_disk["bugs"][1]["exported_at"] is not None

    with pytest.raises(ValueError, match="no bugs selected"):
        bugs.export_markdown(chua_copy, ["bug-999"])
