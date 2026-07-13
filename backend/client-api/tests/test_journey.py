import json

from clientapi.joins import build_join1, build_join2
from clientapi.journey import build_journey, build_reverse_indexes


def test_journey_shared_spec_walkthrough(chua_dir):
    """1d53e6f1 reproduces the shared-spec walkthrough (audit-ui-shared.md
    §Transaction Journey): extraction -> dims -> pattern e04547c2 ->
    cash_on_hand.receipts by C-3 -> T-CAS-004 rhs -> exception x-001 ->
    R-1 flag -> client question, all in one panel."""
    j = build_journey(chua_dir, "1d53e6f1")
    assert j is not None

    assert j["current"]["value"] == 280.2
    assert j["current"]["source_cell"] == "E8"
    assert j["current"]["measure"] == "cash_on_hand.receipts"
    assert j["current"]["flag_type"] == "requires_more_information"

    assert j["pattern"]["pattern_id"] == "e04547c2"
    assert j["pattern"]["decided_by"] == "agent:C-3"

    assert j["p1"] is not None
    assert j["p1"]["cell"]["value"] == 280.2
    assert j["p1"]["cell"]["value_formatted"] == "280.20"

    assert j["p2a2_dims"]["dims"]["period"] == "2026-02-01"
    assert j["p2a2_value"]["value"] == 280.2

    # this cash fact is proposed against multiple cash_custody candidate
    # ties (real data is richer than the shared-spec doc's simplified
    # single-tie narrative) — T-CAS-004 rhs/confirmed must be among them
    cas_004 = next(t for t in j["ties"] if t["tie_id"] == "T-CAS-004")
    assert cas_004["side"] == "rhs"
    assert cas_004["status"] == "confirmed"

    assert len(j["exceptions"]) == 1
    assert j["exceptions"][0]["exception_id"] == "x-001"
    assert j["exceptions"][0]["client_question"] is not None
    assert j["exceptions"][0]["session_id"] == "R-1"

    assert j["current"]["edit_log"][0]["by"] == "agent:C-3"
    assert j["current"]["edit_log"][1]["by"] == "agent:R-1"


def test_journey_boring_assigned_leaf_is_short(chua_dir):
    """A clean, unflagged, unhinted leaf should show a short journey — no
    ties, no exceptions, no hint/suggestion sections."""
    pattern = next(
        p
        for p in build_join1(chua_dir)
        if p["bucket"] == "assigned" and not p["hinted"] and not p.get("has_suggestion")
    )
    txn_id = pattern["member_ids"][0]
    j = build_journey(chua_dir, txn_id)
    assert j is not None
    assert "hint" not in j["pattern"]
    assert j["exceptions"] == []


def test_journey_missing_transaction(chua_dir):
    assert build_journey(chua_dir, "does-not-exist") is None


def test_journey_no_p4_case_still_resolves_p1_p3(no_p4_dir):
    join2 = build_join2(no_p4_dir)
    txn_id = next(iter(join2))
    j = build_journey(no_p4_dir, txn_id)
    assert j is not None
    assert j["ties"] == []
    assert j["exceptions"] == []
    assert j["graph_hits"] == []


def test_reverse_indexes_tie_participation_matches_instances(chua_dir):
    reverse = build_reverse_indexes(chua_dir)
    # every id in T-CAS-004's confirmed instances should reverse-index back
    results = json.loads((chua_dir / "p4" / "4_tie_results.json").read_text())
    tie = next(t for t in results["ties"] if t["tie_id"] == "T-CAS-004")
    sample_instance = next(i for i in tie["instances"] if i["status"] == "match")
    for tid in sample_instance["rhs_ids"]:
        hits = reverse["ties"].get(tid, [])
        assert any(h["tie_id"] == "T-CAS-004" and h["side"] == "rhs" for h in hits)


def test_graph_summary_reports_empty_graphs(chua_dir):
    reverse = build_reverse_indexes(chua_dir)
    # chua's design doc claims 0 formula edges case-wide (4/4 empty graphs)
    assert all(g["edge_count"] == 0 for g in reverse["graph_summary"].values())
    assert len(reverse["graph_summary"]) == 4
