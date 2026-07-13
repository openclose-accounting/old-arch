"""Findings generator — chua snapshot expectations (task doc ⑦), the
determinism contract, and the lifecycle rule (fixing a source condition makes
its finding disappear rather than change shape)."""
import json
import shutil
from collections import Counter

import pytest

from clientapi.findings import compute_findings, read_or_regenerate_findings, write_findings
from clientapi.resolve import resolve_artifact


def mark_review_complete(case_dir):
    """Fixes the review_incomplete source condition in the file the join
    actually reads (p4/7_ wins over p3/6_ when p4 has run)."""
    txn_path = resolve_artifact(case_dir, "case_all_transactions")
    doc = json.loads(txn_path.read_text())
    doc["stats"]["review_complete"] = True
    txn_path.write_text(json.dumps(doc))


@pytest.fixture(scope="module")
def chua_findings(request):
    from conftest import CASES_ROOT

    return compute_findings(CASES_ROOT / "chua-a-2026-02")


def kinds(result):
    return Counter(f["kind"] for f in result["findings"])


# ---------------------------------------------------------------- chua counts


def test_chua_p3_kind_counts(chua_findings):
    counts = kinds(chua_findings)
    assert counts["flagged_pattern"] == 61
    assert counts["review_incomplete"] == 1
    assert counts["vacuous_suggestion"] >= 1


def test_chua_low_file_assignment_includes_sales_summary(chua_findings):
    files = [
        f["refs"]["files"][0]
        for f in chua_findings["findings"]
        if f["kind"] == "low_file_assignment"
    ]
    assert any("Sales-Summary" in name for name in files)


def test_chua_p4_kind_counts(chua_findings):
    counts = kinds(chua_findings)
    assert counts["rejected_tie"] == 3
    assert counts["empty_derivation_graph"] == 4
    assert counts["unmatched_measure"] == 11
    assert counts["needs_human_exception"] == 1
    assert counts["unpolished_client_question"] == 1
    assert counts["stale_run_dirs"] == 11
    assert counts["insufficient_tie"] == 5
    assert counts["plan_validation_rejects"] == 0


def test_chua_low_reconcilable_share_fires(chua_findings):
    hits = [f for f in chua_findings["findings"] if f["kind"] == "low_reconcilable_share"]
    assert len(hits) == 1
    assert "15.8%" in hits[0]["title"]


def test_chua_unplaced_aggregates_total_210(chua_findings):
    hits = [f for f in chua_findings["findings"] if f["kind"] == "unplaced_aggregates"]
    total = sum(int(f["title"].split()[0]) for f in hits)
    assert total == 210


def test_chua_summary_counts_match_findings(chua_findings):
    summary = chua_findings["summary"]
    assert summary["total"] == len(chua_findings["findings"])
    by_phase_sev = Counter((f["phase"], f["severity"]) for f in chua_findings["findings"])
    for phase, sevs in summary["counts"].items():
        for sev, n in sevs.items():
            assert by_phase_sev[(phase, sev)] == n


def test_findings_sorted_severity_first(chua_findings):
    order = {"high": 0, "medium": 1, "info": 2}
    ranks = [order[f["severity"]] for f in chua_findings["findings"]]
    assert ranks == sorted(ranks)


def test_finding_ids_deterministic_and_unique(chua_findings):
    ids = [f["finding_id"] for f in chua_findings["findings"]]
    assert len(ids) == len(set(ids))
    for f in chua_findings["findings"]:
        assert f["finding_id"] == f"{f['phase']}:{f['kind']}:" + f["finding_id"].split(":", 2)[2]


def test_every_finding_has_agent_read_paths(chua_findings):
    """Goal 3's acceptance shape: an agent must be able to act from
    for_agent.read alone."""
    for f in chua_findings["findings"]:
        assert f["for_agent"]["read"], f["finding_id"]
        assert f["suggested_action"]


# ------------------------------------------------------- determinism on disk


@pytest.fixture
def mike_copy(mike_dir, tmp_path):
    dest = tmp_path / "mike-a-2024"
    dest.mkdir()
    shutil.copy2(mike_dir / "case.json", dest / "case.json")
    for phase in ("p1", "p2a2", "p3", "p4"):
        shutil.copytree(mike_dir / phase, dest / phase)
    return dest


def test_two_writes_byte_identical(mike_copy):
    write_findings(mike_copy)
    audit = mike_copy / "client" / "audit"
    first = {p.name: p.read_bytes() for p in audit.iterdir()}
    write_findings(mike_copy)
    second = {p.name: p.read_bytes() for p in audit.iterdir()}
    assert first == second
    assert set(first) == {"summary.json", "p3_findings.json", "p4_findings.json", "findings.json"}


# ------------------------------------------------------------------ lifecycle


def test_fixing_source_condition_removes_finding(mike_copy):
    before = kinds(compute_findings(mike_copy))
    assert before["review_incomplete"] == 1

    mark_review_complete(mike_copy)

    after = kinds(compute_findings(mike_copy))
    assert after["review_incomplete"] == 0
    # only that finding disappears; nothing else changes shape
    before["review_incomplete"] = 0
    assert after == {k: v for k, v in before.items() if v}


def test_read_or_regenerate_serves_fresh_and_regenerates_stale(mike_copy):
    first = write_findings(mike_copy)
    served = read_or_regenerate_findings(mike_copy)
    assert served["summary"] == first["summary"]

    mark_review_complete(mike_copy)

    regenerated = read_or_regenerate_findings(mike_copy)
    assert regenerated["summary"]["source_mtimes"] != first["summary"]["source_mtimes"]
    assert kinds(regenerated)["review_incomplete"] == 0
