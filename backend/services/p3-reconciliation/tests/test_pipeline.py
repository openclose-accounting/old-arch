"""Phase 1 acceptance: CLI-verify hand-written proposals for chua TIE-1/2/3
against the real workbooks (docs/p3-recon/p3-recon-task.md Phase 1). Numbers
must match cases/chua-a-2026-02/recon-SIM/ exactly — that simulation is the
golden source, independently re-derived via openpyxl.

Run: `python3 -m pytest backend/services/p3-reconciliation/tests/test_pipeline.py -q`
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
SVC_DIR = ROOT / "backend" / "services" / "p3-reconciliation"
CONTRACTS_DIR = ROOT / "backend" / "contracts"
sys.path.insert(0, str(SVC_DIR))
sys.path.insert(0, str(SVC_DIR.parent.parent))  # so `import contracts` resolves as a package

from cellstore import CellStore  # noqa: E402
from contracts.dispatch import Anchor, Selector, SideSpec, Tie, Transform  # noqa: E402
from verifier import resolve_side, verify_tie  # noqa: E402

INPUT = ROOT / "tests" / "fixtures" / "input"

FILES = {
    "SS": INPUT / "chua-a-Sales-Summary-Feb'26.xlsx",
    "SPA": INPUT / "chua-a-Sales-Payment-Analysis-Feb'26.xlsx",
    "CIH": INPUT / "chua-a-CASH-IN-HAND-REPORT-(PAV)-022026.xlsx",
    "CCR": INPUT / "chua-a-CREDIT-CARD-RECONCILITION-2026-CBSB.xlsx",
}


def _cellstore() -> CellStore:
    return CellStore({k: v for k, v in FILES.items()})


def test_tie1_cash_vs_cih_matched_28_of_28():
    cs = _cellstore()
    tie = Tie(relationship_type="cash<->cash_book",
              lhs=SideSpec(Anchor("h", "Sheet1"), Selector(["T"])),
              rhs=SideSpec(Anchor("h", "CASH COLLECTION"), Selector(["E"])),
              tolerance_policy="exact")
    lhs = resolve_side(cs, tie.lhs, 9, 36, file_name="SS", sheet_name="Sheet1", date_column="B")
    rhs = resolve_side(cs, tie.rhs, 8, 35, file_name="CIH", sheet_name="CASH COLLECTION", date_column="A")

    result = verify_tie(tie, lhs, rhs, tie_id="tie-001")

    assert result.match_str() == "28/28"
    assert result.lhs_sum == 8637.45
    assert result.rhs_sum == 8637.45
    assert result.mismatched == 0
    assert result.one_sided == 0


def test_tie2_ss_vs_spa_cross_check_224_of_224():
    cs = _cellstore()
    # tender -> (SS column, SPA local-tender column)
    tenders = {
        "AMEX": ("R", "D"), "CASH": ("T", "F"), "MASTER": ("Z", "H"),
        "MYDEBIT": ("AA", "J"), "ONLINETRANSFER": ("AC", "L"),
        "TNG": ("AH", "N"), "VISA": ("AL", "P"), "CV50": ("V", "R"),
    }
    total_checked = total_matched = total_mismatched = total_one_sided = 0
    for tender, (ss_col, spa_col) in tenders.items():
        tie = Tie(relationship_type="ss_spa_cross_check",
                  lhs=SideSpec(Anchor("h", "Sheet1"), Selector([ss_col])),
                  rhs=SideSpec(Anchor("h", "Sheet1"), Selector([spa_col])),
                  tolerance_policy="exact")
        lhs = resolve_side(cs, tie.lhs, 9, 36, file_name="SS", sheet_name="Sheet1", date_column="B")
        rhs = resolve_side(cs, tie.rhs, 10, 37, file_name="SPA", sheet_name="Sheet1", date_column="B")
        result = verify_tie(tie, lhs, rhs, tie_id=f"tie-002-{tender}")
        total_checked += result.checked
        total_matched += result.matched
        total_mismatched += result.mismatched
        total_one_sided += result.one_sided

    assert total_checked == 224  # 28 days x 8 tenders
    assert total_matched == 224
    assert total_mismatched == 0
    assert total_one_sided == 0


def test_tie3_amex_vs_mbb_label_mismatch_resolved_28_of_28():
    """MBB!C703 (the Feb subtotal) is dated 2026-03-01, not February — the
    label-mismatch trap (docs/p3-recon/p3-recon-design.md worked example).
    Day-level 9-36/675-702 rows exclude the subtotal row, so the day loop
    itself is a clean 28/28; the label mismatch is a monthly-total-only
    concern (verified separately below), not a day-grain blocker."""
    cs = _cellstore()
    tie = Tie(relationship_type="amex<->acquirer",
              lhs=SideSpec(Anchor("h", "Sheet1"), Selector(["R"])),
              rhs=SideSpec(Anchor("h", "MBB MERCHANT STATEMENT"), Selector(["C"])),
              tolerance_policy="exact")
    lhs = resolve_side(cs, tie.lhs, 9, 36, file_name="SS", sheet_name="Sheet1", date_column="B")
    rhs = resolve_side(cs, tie.rhs, 675, 702, file_name="CCR", sheet_name="MBB MERCHANT STATEMENT",
                        date_column="A")

    result = verify_tie(tie, lhs, rhs, tie_id="tie-003")

    assert result.match_str() == "28/28"
    assert result.lhs_sum == 1478.6
    assert round(result.rhs_sum, 2) == 1478.6

    # The label-mismatch resolution itself: C703 (dated 2026-03-01, displays
    # "1-Mar-26") holds February's monthly total, corroborated two ways
    # (V2): SUMMARY!J16 formula-refs it directly, and SPA!C38=20 (AMEX
    # transaction count) rides alongside the same amount.
    c703 = cs.read_cell("CCR", "MBB MERCHANT STATEMENT", "C703")
    assert round(c703["value"], 2) == 1478.6
    assert c703["number_format"] not in (None, "General")  # dated cell, distinct display format

    j16 = cs.read_cell("CCR", "SUMMARY ", "J16")
    assert j16["formula"] == "='MBB MERCHANT STATEMENT'!C703"

    spa_c38 = cs.read_cell("SPA", "Sheet1", "C38")
    assert spa_c38["value"] == 20


def test_cih_l40_broken_ref_formula_captured():
    """The #REF! finding the profiler flags (Phase 2) — confirm CellStore
    captures the raw formula text even though the value resolves to None."""
    cs = _cellstore()
    l40 = cs.read_cell("CIH", "CASH COLLECTION", "L40")
    assert l40["formula"] == "=#REF!"
    assert l40["value"] is None


def test_reexecution_check_passes_on_tie1():
    from verifier import reexecute
    cs = _cellstore()
    tie = Tie(relationship_type="cash<->cash_book",
              lhs=SideSpec(Anchor("h", "Sheet1"), Selector(["T"])),
              rhs=SideSpec(Anchor("h", "CASH COLLECTION"), Selector(["E"])),
              tolerance_policy="exact")
    lhs = resolve_side(cs, tie.lhs, 9, 36, file_name="SS", sheet_name="Sheet1", date_column="B")
    rhs = resolve_side(cs, tie.rhs, 8, 35, file_name="CIH", sheet_name="CASH COLLECTION", date_column="A")
    claimed = verify_tie(tie, lhs, rhs, tie_id="tie-001")

    errors = reexecute(tie, lhs, rhs, claimed)
    assert errors == []


def test_net_residuals_and_incremental_upgrade_link():
    """The Feb-5/Feb-11 escalation shape (design.md §8's worked example,
    reproduced with real numbers in the simulation): a 2-family correlation
    upgraded to 3-family must link to the prior seq, never duplicate
    (sim finding 6)."""
    from residuals import FamilyResidual, merge_day_pair, net_residuals

    two_family = [
        FamilyResidual("card-credit", "2026-02-05", 521.0),
        FamilyResidual("card-debit", "2026-02-05", 253.0),
    ]
    first_pass = net_residuals(two_family)
    assert len(first_pass) == 1
    assert first_pass[0].families == ["card-credit", "card-debit"]
    assert first_pass[0].totals == [521.0, 253.0]
    assert first_pass[0].nets_to_zero is False

    three_family = two_family + [FamilyResidual("wallet", "2026-02-05", 962.0)]
    second_pass = net_residuals(three_family)
    assert len(second_pass) == 1
    assert second_pass[0].families == ["card-credit", "card-debit", "wallet"]
    assert round(sum(second_pass[0].totals), 2) == 1736.0

    upgraded, prior_seq = merge_day_pair(
        existing=first_pass, new=second_pass[0],
        existing_seq_by_days={("2026-02-05",): 9},
    )
    assert prior_seq == 9
    assert upgraded.upgraded_from_seq == 9
    assert "seq9" in upgraded.note


def test_net_residuals_swap_days_net_to_zero_not_escalated():
    """Card-swap-netting days (Feb 6/7/16) net to exactly zero and must not
    be flagged as an escalation candidate — that's the hypothesis
    mechanism's job, not residuals.py's."""
    from residuals import FamilyResidual, net_residuals

    swap_day = [
        FamilyResidual("card-credit", "2026-02-06", 118.8),
        FamilyResidual("card-debit", "2026-02-06", -118.8),
    ]
    result = net_residuals(swap_day)
    assert len(result) == 1
    assert result[0].nets_to_zero is True


# ---------------------------------------------------------------------------
# Phase 2 — profiler_scan, against the real workbooks
# ---------------------------------------------------------------------------

def test_profiler_header_and_data_row_detection():
    from profiler_scan import detect_data_row_start, detect_header_row
    cs = _cellstore()
    assert detect_header_row(cs, "SS", "Sheet1", last_col="AN") == 7
    assert detect_data_row_start(cs, "SS", "Sheet1", 7, last_col="AN") == 9

    # SPA's two-tier header: group labels row 8, sub-labels row 9 — the
    # data-row detector must skip row 9 (still labels), landing on row 10.
    spa_header = detect_header_row(cs, "SPA", "Sheet1", last_col="T")
    assert detect_data_row_start(cs, "SPA", "Sheet1", spa_header, last_col="T") == 10

    assert detect_header_row(cs, "CIH", "CASH COLLECTION", last_col="F") == 6
    assert detect_data_row_start(cs, "CIH", "CASH COLLECTION", 6, last_col="F") == 8


def test_profiler_date_axis_parse_confidence():
    from profiler_scan import profile_date_axis
    cs = _cellstore()

    ss_axis = profile_date_axis(cs, "SS", "Sheet1", "B", 9, 36)
    assert ss_axis.stored_as == "datetime"
    assert ss_axis.parse_confidence == "not_applicable"

    # SPA: d/m/Y text, day>12 disambiguates (real fixture: row37 = '28/2/2026').
    spa_axis = profile_date_axis(cs, "SPA", "Sheet1", "B", 10, 37)
    assert spa_axis.stored_as == "text_d_m_y"
    assert spa_axis.parse_confidence == "unambiguous"

    # CIH: tz-suffixed verbose text; every weekday cross-validates against
    # the embedded calendar date.
    cih_axis = profile_date_axis(cs, "CIH", "CASH COLLECTION", "A", 8, 35)
    assert cih_axis.stored_as == "text_verbose_tz"
    assert cih_axis.parse_confidence == "unambiguous"


def test_profiler_finds_all_four_documented_anomalies():
    """The four real findings the simulation documented (recon-SIM's
    SIMULATION_REPORT.md §7), rebuilt here by genuine deterministic
    detection rather than copied from the sim."""
    from profiler_scan import (
        build_period_label_by_row, detect_blank_sibling_label, detect_broken_formulas,
        detect_cross_period_formula, detect_non_monotonic_block_dates,
        detect_text_stored_numbers, find_shared_anchor_rows,
    )
    cs = _cellstore()

    l40 = detect_broken_formulas(cs, "CIH", "CASH COLLECTION", "L36:L45")
    assert [n.cell for n in l40] == ["L40"]
    assert l40[0].severity == "warning"

    ss_text = detect_text_stored_numbers(cs, "SS", "Sheet1", "T", 9, 38)
    assert any(n.cell == "T38" for n in ss_text)

    sn = "SUMMARY "
    labels = build_period_label_by_row(cs, "CCR", sn, "A", 1, 22)
    anchors = find_shared_anchor_rows(cs, "CCR", sn, "E1:E22")
    e_notes = []
    for addr in ("E13", "E22"):
        e_notes.extend(detect_cross_period_formula(cs, "CCR", sn, addr, labels,
                                                    shared_anchor_rows=anchors))
    assert {n.cell for n in e_notes} == {"E13", "E22"}
    assert all(n.severity == "warning" for n in e_notes)
    assert anchors == {5: ["E13", "E22"]}  # the fixed-anchor reuse signal

    a17 = detect_non_monotonic_block_dates(cs, "CCR", sn, "A", 2, 17)
    assert [n.cell for n in a17] == ["A17"]
    assert a17[0].severity == "cosmetic"

    b19 = detect_blank_sibling_label(cs, "CCR", sn, "B", "C", 17, 20)
    assert [n.cell for n in b19] == ["B19"]
    assert b19[0].severity == "cosmetic"


def test_build_profiles_persists_real_case_artifacts(tmp_path):
    """Runs the actual profile build (build_profiles.py) and checks the persisted
    JSON — the first real (non-simulated) artifacts of the new system.

    Writes to `tmp_path`, not the module default: this used to persist into
    `cases/<id>/p3/case-memory/profiles/` in the repo, so merely running the
    suite mutated the working tree (and recreated `cases/` after it was
    archived). What is under test is the profile content, not the location."""
    import json
    from build_profiles import build_and_persist

    dest = tmp_path / "profiles"
    paths = build_and_persist(dest)
    assert set(paths) == {"SS", "SPA", "CIH", "CCR"}
    for p in paths.values():
        assert p.exists()
        assert p.parent == dest

    ccr = json.loads(paths["CCR"].read_text())
    defect_classes = {n["defect_class"] for n in ccr["sheets"]["SUMMARY"]["anomaly_notes"]}
    assert defect_classes == {"suspect_cross_period_formula", "block_date_year_typo", "blank_row_label"}

    cih = json.loads(paths["CIH"].read_text())
    assert cih["sheets"]["CASH COLLECTION"]["anomaly_notes"][0]["cell"] == "L40"


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))


# ------------------------------------------------------------------ lag rule


def _lag_spec():
    import sys as _sys
    _sys.path.insert(0, str(ROOT / "backend"))
    from pipeline.recon_specs import load_specs
    return load_specs("chua-a-2026-02")["tie-006"]["lag"]


def _run_lag():
    import sys as _sys
    _sys.path.insert(0, str(ROOT / "backend" / "harness" / "agents"))
    import suba_tie

    cs = _cellstore()
    cs.index_range("SS", "Sheet1", "P9:AN36")
    cs.index_range("CCR", "SINOPAY MERCHANT STATEMENT", "C675:T702")
    spec = _lag_spec()
    lhs, rhs = spec["lhs"], spec["rhs"]
    return suba_tie.diagnose_lag_tie(
        tie_id="tie-006", cellstore=cs,
        lhs_file=lhs["file"], lhs_sheet=lhs["sheet"], lhs_col=lhs["column"],
        lhs_row_start=lhs["row_start"], lhs_row_end=lhs["row_end"],
        date_col=lhs["date_column"],
        rhs_file=rhs["file"], rhs_sheet=rhs["sheet"],
        rhs_row_start=rhs["row_start"], rhs_row_end=rhs["row_end"],
        lag_components=spec["components"])


def test_lag_rule_reproduces_the_demo_26_of_28():
    """The acceptance number from the v2 sessions. 15/28 agree without the
    lag, so the rule is doing real work rather than restating a match."""
    stats, hyp = _run_lag()
    assert (stats["lag_matched"], stats["n"]) == (26, 28)
    assert stats["naive_matched"] == 15
    assert hyp["support"] == "26/28"


def test_lag_residuals_are_feb_5_and_11():
    """The two days the demo escalated cross-family. They stay residual on
    this tie ON PURPOSE — that is what the cross-family stage picks up."""
    stats, _ = _run_lag()
    assert [r["day"] for r in stats["residuals"]] == ["2026-02-05", "2026-02-11"]
    assert [r["diff"] for r in stats["residuals"]] == [-962.0, -829.0]


def test_lag_residuals_carry_a_real_date_not_a_derived_one():
    """`date_col` was in this signature from the start and the body never read
    it, so rows came back identified only by sheet row number — which the one
    historical caller turned into a day with `f"2026-02-{row - 8:02d}"`, a
    literal month, year and offset. Cross-family netting aligns on `day`, and
    a row number from a different sheet aligns with nothing.
    """
    from verifier import normalize_date

    stats, _ = _run_lag()
    cs = _cellstore()
    cs.index_range("SS", "Sheet1", "P9:AN36")
    spec = _lag_spec()["lhs"]
    # What the sheet's own date column says at each row — the source of truth
    # the function must be reading, rather than any arithmetic on the index.
    by_row = {spec["row_start"] + i: normalize_date(c["value"])
              for i, c in enumerate(cs.read_column(spec["file"], spec["sheet"],
                                                   spec["date_column"],
                                                   spec["row_start"], spec["row_end"]))}
    entries = stats["residuals"] + stats["explained"]
    assert entries, "nothing classified — the assertion below would be vacuous"
    for entry in entries:
        assert entry["day"] == by_row[entry["row"]]


def test_lag_sums_reconcile_against_the_residuals():
    """lhs_sum - rhs_sum has to equal the residuals it reports, or the sides
    and the per-day classification disagree about the same numbers."""
    stats, _ = _run_lag()
    assert round(stats["lhs_sum"] - stats["rhs_sum"], 2) == round(
        sum(r["diff"] for r in stats["residuals"]), 2)


def test_lag_explained_days_are_the_ones_the_lag_rule_rescued():
    """A day is `explained` only when the naive comparison failed and the lag
    rule closed it — explained + naive_matched + residuals must be the whole
    period, with nothing counted twice."""
    stats, _ = _run_lag()
    assert all(e["explained_by"] == "hyp-alipay-lag" for e in stats["explained"])
    assert stats["naive_matched"] + len(stats["explained"]) == stats["lag_matched"]
    assert stats["lag_matched"] + len(stats["residuals"]) == stats["n"]
