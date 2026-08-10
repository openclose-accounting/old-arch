"""Case-specific profiling driver for chua-a-2026-02 — deliberately NOT part
of profiler_scan.py itself: which anomaly checks apply to which file/range
is case knowledge (like p2a2's case.json manifest), not a generic algorithm.
This is the real (non-simulated) profile build for the case, run once at
session start (design.md §4 step 3) and persisted under
`cases/<case_id>/p3/case-memory/profiles/` — case-level, not session-scoped
(one profile build serves every session under p3/session-<n>/, which each
copy these files rather than re-run the profiler).

    python3 build_profiles.py            # writes the four real profile JSONs
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from cellstore import CellStore  # noqa: E402
from profiler_scan import (  # noqa: E402
    build_period_label_by_row, detect_blank_sibling_label, detect_broken_formulas,
    detect_cross_period_formula, detect_non_monotonic_block_dates, detect_text_stored_numbers,
    find_shared_anchor_rows, scan_sheet,
)

ROOT = Path(__file__).resolve().parents[3]
INPUT = ROOT / "tests" / "fixtures" / "input"
CASE_ID = "chua-a-2026-02"
PROFILES_DIR = ROOT / "cases" / CASE_ID / "p3" / "case-memory" / "profiles"

FILES = {
    "SS": INPUT / "chua-a-Sales-Summary-Feb'26.xlsx",
    "SPA": INPUT / "chua-a-Sales-Payment-Analysis-Feb'26.xlsx",
    "CIH": INPUT / "chua-a-CASH-IN-HAND-REPORT-(PAV)-022026.xlsx",
    "CCR": INPUT / "chua-a-CREDIT-CARD-RECONCILITION-2026-CBSB.xlsx",
}
REAL_NAMES = {
    "SS": "chua-a-Sales-Summary-Feb'26.xlsx",
    "SPA": "chua-a-Sales-Payment-Analysis-Feb'26.xlsx",
    "CIH": "chua-a-CASH-IN-HAND-REPORT-(PAV)-022026.xlsx",
    "CCR": "chua-a-CREDIT-CARD-RECONCILITION-2026-CBSB.xlsx",
}


def build_ss_profile(cs: CellStore) -> dict:
    sheet = scan_sheet(cs, "SS", "Sheet1", last_col="AN", date_column="B", data_row_end=36)
    anomalies = detect_text_stored_numbers(cs, "SS", "Sheet1", "T", 9, 38)
    sheet.anomaly_notes.extend(anomalies)
    return {"produced_by": "profiler_scan", "file_name": REAL_NAMES["SS"],
            "sha256": cs.sha256("SS"), "sheets": {"Sheet1": sheet.as_dict()},
            "semantics": {}}


def build_spa_profile(cs: CellStore) -> dict:
    sheet = scan_sheet(cs, "SPA", "Sheet1", last_col="T", date_column="B", data_row_end=37)
    return {"produced_by": "profiler_scan", "file_name": REAL_NAMES["SPA"],
            "sha256": cs.sha256("SPA"), "sheets": {"Sheet1": sheet.as_dict()},
            "semantics": {}}


def build_cih_profile(cs: CellStore) -> dict:
    sheet = scan_sheet(cs, "CIH", "CASH COLLECTION", last_col="F", date_column="A", data_row_end=35)
    sheet.anomaly_notes.extend(detect_broken_formulas(cs, "CIH", "CASH COLLECTION", "L36:L45"))
    return {"produced_by": "profiler_scan", "file_name": REAL_NAMES["CIH"],
            "sha256": cs.sha256("CIH"), "sheets": {"CASH COLLECTION": sheet.as_dict()},
            "semantics": {}}


def build_ccr_profile(cs: CellStore) -> dict:
    sn = "SUMMARY "
    labels = build_period_label_by_row(cs, "CCR", sn, "A", 1, 22)
    anchors = find_shared_anchor_rows(cs, "CCR", sn, "E1:E22")
    summary_anomalies = []
    for addr in ("E13", "E22"):
        summary_anomalies.extend(detect_cross_period_formula(cs, "CCR", sn, addr, labels,
                                                              shared_anchor_rows=anchors))
    summary_anomalies.extend(detect_non_monotonic_block_dates(cs, "CCR", sn, "A", 2, 17))
    summary_anomalies.extend(detect_blank_sibling_label(cs, "CCR", sn, "B", "C", 17, 20))

    summary_profile = {"produced_by": "profiler_scan", "file_name": REAL_NAMES["CCR"],
                       "sheet_name": sn, "header_row": None, "data_row_start": 2, "data_row_end": 22,
                       "date_axis": None, "junk_rows": [],
                       "anomaly_notes": [n.as_dict() for n in summary_anomalies], "semantics": {}}

    # MBB/SINOPAY carry ~2 years of monthly history (rows up to ~1002) — the
    # date-axis profile is scoped to the case period + subtotal row, same
    # scoping principle as CellStore.build_value_index's `_scoping_decision`
    # (sim finding 3): a full-history pass would exceed the 500-cell read
    # cap for no benefit, since only Feb 2026 (rows 675-703) is in scope.
    mbb_sheet = scan_sheet(cs, "CCR", "MBB MERCHANT STATEMENT", last_col="N", date_column="A",
                           data_row_end=703, header_override=1, data_row_override=675)
    sinopay_sheet = scan_sheet(cs, "CCR", "SINOPAY MERCHANT STATEMENT", last_col="N",
                               date_column="A", data_row_end=703, header_override=1,
                               data_row_override=675)

    return {"produced_by": "profiler_scan", "file_name": REAL_NAMES["CCR"],
            "sha256": cs.sha256("CCR"),
            "sheets": {"SUMMARY": summary_profile, "MBB MERCHANT STATEMENT": mbb_sheet.as_dict(),
                      "SINOPAY MERCHANT STATEMENT": sinopay_sheet.as_dict()},
            "semantics": {
                "MBB MERCHANT STATEMENT!C703": "Column-C's Feb block subtotal is dated 2026-03-01 "
                    "(displays '1-Mar-26') -- a posting-day-after-month-close convention; the "
                    "client's own workbook already treats C703 as February's figure (SUMMARY!J16 "
                    "formula-refs it directly).",
            }}


def build_and_persist(profiles_dir: Path | None = None) -> dict[str, Path]:
    """Build the four real profiles and write them out.

    `profiles_dir` is an argument, not a module global, for the same reason
    `Workspace`'s root and `PgStore`'s pool are: a caller that wants the output
    somewhere else should not have to patch a module attribute. It defaults to
    `PROFILES_DIR` so the CLI below is unchanged; tests pass a tmp dir, which is
    what stops a test run from writing into the working tree.
    """
    dest = profiles_dir or PROFILES_DIR
    cs = CellStore(FILES)
    builders = {"SS": build_ss_profile, "SPA": build_spa_profile,
               "CIH": build_cih_profile, "CCR": build_ccr_profile}
    dest.mkdir(parents=True, exist_ok=True)
    out_paths = {}
    for key, builder in builders.items():
        profile = builder(cs)
        out_path = dest / f"{REAL_NAMES[key]}.json"
        out_path.write_text(json.dumps(profile, indent=2, default=str))
        out_paths[key] = out_path
    return out_paths


if __name__ == "__main__":
    paths = build_and_persist()
    for k, p in paths.items():
        print(f"[profiler_scan] {k}: {p.relative_to(ROOT)}")
