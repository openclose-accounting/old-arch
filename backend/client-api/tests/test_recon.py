from clientapi.recon import (
    build_coverage,
    build_exception_join,
    build_recon_summary,
    build_tie_detail,
    build_tie_join,
    tolerance_label,
)


def test_tie_join_chua_count(chua_dir):
    ties = build_tie_join(chua_dir)["ties"]
    assert len(ties) == 10
    assert {t["status"] for t in ties} <= {"confirmed", "rejected", "insufficient"}


def test_tie_join_rejected_first_data_present(chua_dir):
    ties = build_tie_join(chua_dir)["ties"]
    rejected = [t for t in ties if t["status"] == "rejected"]
    assert len(rejected) == 3
    tcom001 = next(t for t in ties if t["tie_id"] == "T-COM-001")
    assert tcom001["status"] == "rejected"
    assert tcom001["retry"] == "re-planned once, rejected again"
    assert tcom001["lhs"]["source_file_name"] == "chua-a-CREDIT-CARD-RECONCILITION-2026-CBSB.xlsx"
    assert "rationale" in tcom001


def test_tie_join_mike_is_empty_plan(mike_dir):
    result = build_tie_join(mike_dir)
    assert result["ties"] == []
    assert len(result["unmatched_measures"]) > 0


def test_tie_join_no_p4_case_is_empty(no_p4_dir):
    result = build_tie_join(no_p4_dir)
    assert result["ties"] == []
    assert result["unmatched_measures"] == []


def test_tie_detail_has_instances_and_tolerance_label(chua_dir):
    detail = build_tie_detail(chua_dir, "T-COM-001")
    assert detail is not None
    # 28 daily rows + 1 monthly one_sided row (the "checked" count is 28 —
    # the monthly aggregate row is one_sided, not one of the checked pairs)
    assert len(detail["instances"]) == 29
    assert detail["checked"] == 28
    assert detail["tolerance_label"] is not None
    assert detail["exception_count"] == 0


def test_tie_detail_missing_tie(chua_dir):
    assert build_tie_detail(chua_dir, "does-not-exist") is None


def test_tie_detail_resolves_lhs_rhs_facts(chua_dir):
    detail = build_tie_detail(chua_dir, "T-CAS-004")
    matched = next(i for i in detail["instances"] if i["status"] == "match")
    assert len(matched["lhs_facts"]) == len(matched["lhs_ids"])
    assert matched["lhs_facts"][0]["source_infile_path"]
    assert matched["lhs_facts"][0]["value"] is not None


def test_exception_join_chua_has_one_exception(chua_dir):
    exceptions = build_exception_join(chua_dir)["exceptions"]
    assert len(exceptions) == 1
    exc = exceptions[0]
    assert exc["exception_id"] == "x-001"
    assert exc["tie_id"] == "T-CAS-004"
    assert exc["flag_type"] == "requires_more_information"
    assert exc["client_question"] is not None
    assert exc["lhs_facts"] == []
    assert len(exc["rhs_facts"]) == 1
    assert exc["rhs_facts"][0]["transaction_id"] == "1d53e6f1"
    assert exc["session_turns"] is not None


def test_exception_join_chua_current_session_count(chua_dir):
    """The ship-check test from client-task.md's Join 3 item: chua's 12-dir
    `6_runs/` yields exactly 1 current session (R-1) — the rest reference
    exception ids absent from the current `5_exceptions.json`."""
    result = build_exception_join(chua_dir)
    assert result["current_session_ids"] == ["R-1"]
    assert result["exceptions"][0]["session_id"] == "R-1"


def test_exception_join_mike_is_empty(mike_dir):
    result = build_exception_join(mike_dir)
    assert result["exceptions"] == []
    assert result["current_session_ids"] == []


def test_exception_join_no_p4_is_empty(no_p4_dir):
    result = build_exception_join(no_p4_dir)
    assert result["exceptions"] == []


def test_recon_summary_chua_funnel(chua_dir):
    summary = build_recon_summary(chua_dir)
    assert summary["facts"]["total"] == 4961
    assert summary["facts"]["reconcilable"] == 783
    assert abs(summary["facts"]["reconcilable_pct"] - 15.78) < 0.05
    assert summary["ties"] == {"confirmed": 2, "rejected": 3, "insufficient": 5}
    # footnote rule: confirmed-scoped instance tally, not case-wide
    assert summary["instances"]["matched"] == 55
    assert summary["instances"]["mismatched"] == 0
    assert summary["instances"]["rejected_mismatched"] > 0
    assert summary["exceptions"]["needs_human"] == 1
    assert summary["coverage"]["empty_graphs"] == 4
    assert summary["coverage"]["total_graphs"] == 4


def test_recon_summary_mike_is_zeroed_but_sane(mike_dir):
    summary = build_recon_summary(mike_dir)
    assert summary["ties"] == {"confirmed": 0, "rejected": 0, "insufficient": 0}
    assert summary["facts"]["total"] > 0


def test_recon_summary_no_p4_case_degrades_to_zero(no_p4_dir):
    summary = build_recon_summary(no_p4_dir)
    assert summary["facts"]["total"] == 0
    assert summary["facts"]["reconcilable_pct"] == 0.0
    assert summary["ties"] == {"confirmed": 0, "rejected": 0, "insufficient": 0}


def test_coverage_chua_unusable_by_reason(chua_dir):
    coverage = build_coverage(chua_dir)
    assert coverage["unusable_by_reason"]["p3_flag:conflict"] == 562
    assert len(coverage["unplaced_by_file"]) == 4
    assert len(coverage["insufficient_tie_ids"]) == 5


def test_tolerance_label_known_policies(chua_dir):
    from clientapi.recon import _catalogue

    catalogue = _catalogue(chua_dir)
    assert tolerance_label("cash_rounding", catalogue) is not None
    assert tolerance_label(None, catalogue) is None
    assert "0.05" in tolerance_label("cash_rounding", catalogue) or "cash" in tolerance_label(
        "cash_rounding", catalogue
    )
