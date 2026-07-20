import json

from clientapi.joins import build_join1, build_join2
from clientapi.journey import build_journey, build_reverse_indexes
from clientapi.resolve import _p4_dir


def test_journey_shared_spec_walkthrough(chua_dir):
    """3a9c1c17 reproduces the shared-spec walkthrough (audit-ui-shared.md
    §Transaction Journey): extraction -> dims -> pattern -> measure ->
    isolated out of tie15 -> exception x-001 -> R-1 flag -> client question,
    all in one panel. (Re-anchored off the live x-001 exception's isolated
    rhs id — chua is under active pipeline iteration per p3-spec's own
    caveat, so the specific transaction id demonstrating this walkthrough
    has moved more than once; assert behavior, not a frozen id forever.)"""
    j = build_journey(chua_dir, "3a9c1c17")
    assert j is not None

    assert j["current"]["measure"] == "clearing.card.amex"
    assert j["current"]["flag_type"] == "requires_more_information"

    assert j["pattern"] is not None
    assert j["pattern"]["pattern_id"] == j["current"]["pattern_id"]

    # this leaf's path has no row in p1's output at all (an aggregate/derived
    # cell, not a raw extracted one) — the journey must say so plainly
    # rather than going blank, distinct from "row exists, column didn't".
    assert j["p1"] is not None
    assert j["p1"]["row"] is None

    assert j["p2a2_dims"]["dims"]["period"] == "2026-02"
    assert j["p2a2_value"]["value"] == j["current"]["value"]

    # isolated OUT of its tie by the exception — no confirmed tie
    # participation to show, which the journey must render as "no ties",
    # not silently omit the whole exceptions section.
    assert j["ties"] == []

    assert len(j["exceptions"]) == 1
    assert j["exceptions"][0]["exception_id"] == "x-001"
    assert j["exceptions"][0]["client_question"] is not None
    assert j["exceptions"][0]["session_id"] == "R-1"

    assert j["current"]["edit_log"][-1]["by"] == "agent:R-1"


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


def test_journey_p1_row_found_but_column_unmatched(chua_dir):
    """c87ba9e7's BAL B/F column has null values case-wide — p1 never
    captured a cell under that label. The journey should still find the
    underlying p1 *row* (Sun Feb 01's date row exists, just with a
    different captured label) rather than silently going blank, so a human
    can tell "p1 saw this row" apart from "p1 never saw this row"."""
    j = build_journey(chua_dir, "c87ba9e7")
    assert j is not None
    assert j["current"]["source_cell"] is None
    assert j["p1"] is not None
    row = j["p1"]["row"]
    assert row is not None
    assert row["matched"] is False
    assert row["row_key"] == "Sun Feb 01 2026 08:00:00 GMT+0800 (Malaysia Time)"
    assert "DEBIT > CASHIER (RM)" in row["captured_labels"]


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
    # every id in a confirmed tie's matched instances should reverse-index
    # back (tie_id re-anchored to tie10 — chua is under active pipeline
    # iteration, see test_journey_shared_spec_walkthrough's note)
    results = json.loads((_p4_dir(chua_dir) / "4_tie_results.json").read_text())
    tie = next(t for t in results["ties"] if t["tie_id"] == "tie10")
    sample_instance = next(i for i in tie["instances"] if i["status"] == "match")
    for tid in sample_instance["rhs_ids"]:
        hits = reverse["ties"].get(tid, [])
        assert any(h["tie_id"] == "tie10" and h["side"] == "rhs" for h in hits)


def test_graph_summary_reports_empty_graphs(chua_dir):
    reverse = build_reverse_indexes(chua_dir)
    # chua's design doc claims 0 formula edges case-wide (4/4 empty graphs)
    assert all(g["edge_count"] == 0 for g in reverse["graph_summary"].values())
    assert len(reverse["graph_summary"]) == 4
