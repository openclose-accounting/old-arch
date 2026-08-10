"""Fixture-driven tests — mirror the p2a2-design.md "Edge cases" checklist,
plus end-to-end golden checks against the two real case fixtures (using the
p1 output already committed under cases/<case_id>/p1/).

Run: `python tests/test_pipeline.py` or `python -m pytest`.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = ROOT.parent.parent.parent
sys.path.insert(0, str(ROOT))

from case_prep.dims import extract_dims                      # noqa: E402
from case_prep.fold import fold                                # noqa: E402
from case_prep.formulas import parse_formulas                  # noqa: E402
from case_prep.models import CasePrepError                     # noqa: E402
from case_prep.pipeline import run as pipeline_run              # noqa: E402
from case_prep.records import assemble_records                 # noqa: E402
from case_prep.values import attach_values                     # noqa: E402

CASE_PERIOD = {"start": "2026-02-01", "end": "2026-02-28"}


def _case(files, period=None, client_id="chua-a"):
    return {
        "case_id": "test-case",
        "client_id": client_id,
        "period": period or CASE_PERIOD,
        "files": files,
    }


def _clean(file, data):
    return {"file": file, "phase": "4_clean", "data": data}


def _result(sheet, rows, sheet_name=None):
    return {"file": "f", "sheets": [{"sheet": sheet_name or sheet,
                                     "tables": [{"rows": rows}]}]}


# --- None-valued leaf -----------------------------------------------------

def test_none_valued_leaf_becomes_record_folds_normally():
    case = _case([{"file": "f.xlsx", "outlet": None}])
    cleans = {"f.xlsx": _clean("f.xlsx", {"Tab": {"GRAB MART": None, "MBB": 10}})}
    records, shape, stats = assemble_records(case, cleans)
    assert stats["records"] == 2
    grab = next(r for r in records if r.path_segments == ["GRAB MART"])
    assert grab.value is None  # not attached yet at ①
    records, _ = extract_dims(records, case)
    attach_values(records, cleans, {"f.xlsx": _result("Tab", [])})
    grab = next(r for r in records if r.path_segments == ["GRAB MART"])
    assert grab.value is None
    folded = fold(records)
    assert folded["stats"]["leaves_covered"] == 2  # null leaf still folds, not dropped


# --- dot-in-label guard: no phantom segment --------------------------------

def test_label_with_literal_dot_no_phantom_segment():
    case = _case([{"file": "f.xlsx", "outlet": None}])
    cleans = {"f.xlsx": _clean("f.xlsx", {"Sheet1": {"2026-02-01": {"Trans. Count": 30}}})}
    records, shape, stats = assemble_records(case, cleans)
    rec = records[0]
    assert rec.path_segments == ["2026-02-01", "Trans. Count"]  # unescaped, 2 real segments
    assert "․" in rec.source_infile_path  # literal dot escaped in the persisted string
    assert rec.source_infile_path.count(".") == 1  # exactly one real separator


# --- date segment not at position 0 ----------------------------------------

def test_date_segment_not_at_position_zero():
    case = _case([{"file": "f.xlsx", "outlet": None}])
    cleans = {"f.xlsx": _clean("f.xlsx", {"MBB": {"DATE": {"2026-02-01": {"AMEX": 5}}}})}
    records, _, _ = assemble_records(case, cleans)
    records, _ = extract_dims(records, case)
    rec = records[0]
    assert rec.dim_segment_index == 1
    assert rec.dims["period"] == "2026-02-01"


# --- family consistency: sibling month tokens -------------------------------

def test_family_consistency_resolves_month_year():
    case = _case([{"file": "f.xlsx", "outlet": None}])
    cleans = {"f.xlsx": _clean("f.xlsx", {"SUMMARY": {
        "Dec-25": {"Total": 1}, "Jan-26": {"Total": 1},
        "Feb-25": {"Total": 1}, "Feb-26": {"Total": 1},
    }})}
    records, _, _ = assemble_records(case, cleans)
    records, _ = extract_dims(records, case)
    by_token = {r.path_segments[0]: r.dims for r in records}
    assert by_token["Feb-25"] == {"period": "2025-02", "grain": "month", "outlet": None}
    assert by_token["Dec-25"]["period"] == "2025-12"
    assert by_token["Jan-26"]["period"] == "2026-01"
    assert by_token["Feb-26"]["period"] == "2026-02"
    assert all(r.dim_flags == [] for r in records)


# --- lone ambiguous d/m/Y still flags -----------------------------------------

def test_lone_ambiguous_slash_date_flagged():
    # period spans two months so both d/m/Y and m/d/Y readings of "2/3" land inside
    case = _case([{"file": "f.xlsx", "outlet": None}],
                 period={"start": "2026-02-01", "end": "2026-03-31"})
    cleans = {"f.xlsx": _clean("f.xlsx", {"Tab": {"2/3/2026": {"Total": 1}}})}
    records, _, _ = assemble_records(case, cleans)
    records, stats = extract_dims(records, case)
    rec = records[0]
    assert "ambiguous_date" in rec.dim_flags
    assert stats["ambiguous_date"] == 1


# --- out-of-period resolved date: kept, counted, not flagged ------------------

def test_out_of_period_resolved_date_kept_not_flagged():
    case = _case([{"file": "f.xlsx", "outlet": None}])
    cleans = {"f.xlsx": _clean("f.xlsx", {"SUMMARY": {"Dec-25": {"Total": 1}}})}
    records, _, _ = assemble_records(case, cleans)
    records, stats = extract_dims(records, case)
    rec = records[0]
    assert rec.dims["period"] == "2025-12"
    assert rec.dim_flags == []
    assert stats["out_of_period"] == 1


# --- no case period: prepares normally, ambiguity falls back ------------------
#
# The period is optional (`case_metadata.period_start/end` are nullable and `/case/new`
# does not collect it). Bounds are consulted by exactly two parsers, so these pin what
# happens without them: everything unambiguous still resolves, and each ambiguous shape
# takes its documented default instead of raising.

def _case_no_period(files):
    case = _case(files)
    case["period"] = None
    return case


def test_no_period_unambiguous_dates_still_resolve():
    case = _case_no_period([{"file": "f.xlsx", "outlet": None}])
    cleans = {"f.xlsx": _clean("f.xlsx", {"Tab": {"2026-02-14": {"Total": 1}}})}
    records, _, _ = assemble_records(case, cleans)
    records, stats = extract_dims(records, case)
    assert records[0].dims["period"] == "2026-02-14"
    assert records[0].dims["grain"] == "day"
    assert stats["with_period"] == 1
    # Nothing can be outside bounds that do not exist.
    assert stats["out_of_period"] == 0


def test_no_period_ambiguous_slash_is_flagged_not_silently_guessed():
    """With bounds, `2/3/2026` may resolve cleanly. Without them the reading is a guess,
    so it defaults to d/m/Y and says so — the same treatment as bounds admitting both."""
    case = _case_no_period([{"file": "f.xlsx", "outlet": None}])
    cleans = {"f.xlsx": _clean("f.xlsx", {"Tab": {"2/3/2026": {"Total": 1}}})}
    records, _, _ = assemble_records(case, cleans)
    records, stats = extract_dims(records, case)
    assert records[0].dims["period"] == "2026-03-02"  # d/m/Y default
    assert "ambiguous_date" in records[0].dim_flags
    assert stats["ambiguous_date"] == 1


def test_no_period_month_token_reads_as_month():
    """`Feb-25` is day-25 only when bounds rule the month out. With no bounds there is
    nothing to rule it out, so the month reading wins."""
    case = _case_no_period([{"file": "f.xlsx", "outlet": None}])
    cleans = {"f.xlsx": _clean("f.xlsx", {"SUMMARY": {"Feb-25": {"Total": 1}}})}
    records, _, _ = assemble_records(case, cleans)
    records, stats = extract_dims(records, case)
    assert records[0].dims["period"] == "2025-02"
    assert records[0].dims["grain"] == "month"
    assert records[0].dim_flags == []


def test_no_period_and_no_files_is_not_an_error():
    """A case may be opened with neither a period nor workbooks. Zero records, no raise."""
    case = _case_no_period([])
    case["files"] = None
    records, _, _ = assemble_records(case, {})
    records, stats = extract_dims(records, case)
    assert records == []
    assert stats["with_period"] == 0


# --- tab whitespace mismatch: provenance join still matches -------------------

def test_tab_whitespace_mismatch_provenance_still_joins():
    case = _case([{"file": "f.xlsx", "outlet": None}])
    cleans = {"f.xlsx": _clean("f.xlsx", {"SUMMARY": {"AMEX": 5}})}
    results = {"f.xlsx": _result("SUMMARY", [{"key": None, "values": {
        "AMEX": {"value": 5, "value_formatted": "5.00", "source_cell": "C2"}}}],
        sheet_name="SUMMARY ")}
    records, _, _ = assemble_records(case, cleans)
    stats = attach_values(records, cleans, results)
    assert stats["provenance_gaps"] == 0
    assert records[0].source_cell == "C2"


# --- manifest file with no p1 artifact: error, not skip -----------------------

def test_missing_p1_artifact_is_error():
    case = _case([{"file": "missing.xlsx", "outlet": None}])
    try:
        assemble_records(case, {})
    except CasePrepError:
        return
    raise AssertionError("expected CasePrepError for missing p1 artifact")


# --- outlet: null file -------------------------------------------------------

def test_outlet_null_file_counted():
    case = _case([{"file": "f.xlsx", "outlet": None}])
    cleans = {"f.xlsx": _clean("f.xlsx", {"Tab": {"X": 1}})}
    records, _, _ = assemble_records(case, cleans)
    records, _ = extract_dims(records, case)
    assert records[0].dims["outlet"] is None


# --- hash collision surfaced as error -----------------------------------------

def test_hash_collision_is_error(monkeypatch):
    import case_prep.records as records_mod
    orig = records_mod.transaction_id
    records_mod.transaction_id = lambda *a, **k: "collide"
    try:
        case = _case([{"file": "f.xlsx", "outlet": None}])
        cleans = {"f.xlsx": _clean("f.xlsx", {"Tab": {"A": 1, "B": 2}})}
        try:
            assemble_records(case, cleans)
        except CasePrepError:
            return
        raise AssertionError("expected CasePrepError on transaction_id collision")
    finally:
        records_mod.transaction_id = orig


# --- partition invariant -------------------------------------------------------

def test_partition_invariant():
    case = _case([{"file": "f.xlsx", "outlet": None}])
    cleans = {"f.xlsx": _clean("f.xlsx", {"Tab": {"2026-02-01": {"A": 1}, "2026-02-02": {"A": 2}}})}
    records, _, _ = assemble_records(case, cleans)
    records, _ = extract_dims(records, case)
    folded = fold(records)
    all_ids = {r.transaction_id for r in records}
    member_ids = set()
    for p in folded["patterns"]:
        assert not (member_ids & set(p.member_ids))  # no id in two patterns
        member_ids |= set(p.member_ids)
    assert member_ids == all_ids


# --- formula ref to a cell with no record: unresolved_refs --------------------

def test_formula_unresolved_ref_kept():
    case = _case([{"file": "f.xlsx", "outlet": None}])
    cleans = {"f.xlsx": _clean("f.xlsx", {"Tab": {"2026-02-01": {"Total": 3}}})}
    results = {"f.xlsx": _result("Tab", [{"key": "2026-02-01", "values": {
        "Total": {"value": 3, "value_formatted": "3", "source_cell": "C1",
                  "formula": "=SUM(A1:B1)"}}}])}
    records, _, _ = assemble_records(case, cleans)
    attach_values(records, cleans, results)
    edges = parse_formulas(records, results)
    assert edges["stats"]["cells_with_formulas"] == 1
    edge = edges["edges"][0]
    assert edge.op == "sum"
    assert edge.unresolved_refs == ["A1", "B1"]  # no record maps to A1/B1


# --- mike-a-style all-null / all-singleton / empty edges ----------------------

def test_no_date_segments_all_null_singleton_fold():
    case = _case([{"file": "f.xlsx", "outlet": None}])
    cleans = {"f.xlsx": _clean("f.xlsx", {"Income": {"RENT": 100, "SS": 50}})}
    records, _, _ = assemble_records(case, cleans)
    records, dstats = extract_dims(records, case)
    assert dstats["with_period"] == 0
    folded = fold(records)
    assert all(p.leaf_count == 1 for p in folded["patterns"])


# --- idempotency: re-run on the same in-memory inputs -------------------------

def test_rerun_same_input_identical_ids():
    case = _case([{"file": "f.xlsx", "outlet": None}])
    cleans = {"f.xlsx": _clean("f.xlsx", {"Tab": {"2026-02-01": {"A": 1}, "2026-02-02": {"A": 2}}})}
    results = {"f.xlsx": _result("Tab", [])}
    p1_outputs = {"f.xlsx": (cleans["f.xlsx"], results["f.xlsx"])}
    prep1, _ = pipeline_run(case, p1_outputs)
    prep2, _ = pipeline_run(case, p1_outputs)
    ids1 = [r["transaction_id"] for r in prep1.case_all_transactions["records"]]
    ids2 = [r["transaction_id"] for r in prep2.case_all_transactions["records"]]
    assert ids1 == ids2
    pats1 = sorted(p["pattern_id"] for p in prep1.folded_shape["patterns"])
    pats2 = sorted(p["pattern_id"] for p in prep2.folded_shape["patterns"])
    assert pats1 == pats2


# --- golden: real chua-a-2026-02 fixture --------------------------------------

def _load_real_case(case_id):
    case_path = REPO_ROOT / "tests" / "fixtures" / "cases" / case_id / "case.json"
    case = json.loads(case_path.read_text())
    p1_root = REPO_ROOT / "tests" / "fixtures" / "cases" / case_id / "p1"
    p1_outputs = {}
    for entry in case["files"]:
        stem = Path(entry["file"]).stem
        out_dir = p1_root / f"r_{stem}"
        p1_outputs[entry["file"]] = (
            json.loads((out_dir / "4_clean.json").read_text()),
            json.loads((out_dir / "3_result.json").read_text()),
        )
    return case, p1_outputs


def test_golden_chua_j16_feb26_singleton():
    case, p1_outputs = _load_real_case("chua-a-2026-02")
    prep, _ = pipeline_run(case, p1_outputs)
    j16 = [p for p in prep.folded_shape["patterns"]
           if p["source_tab"] == "SUMMARY" and p["template"] == "{period}.(J16)"]
    assert len(j16) == 1
    assert j16[0]["leaf_count"] == 1
    assert j16[0]["dims_coverage"]["period_min"] == "2026-02"
    assert j16[0]["dims_coverage"]["period_max"] == "2026-02"


def test_golden_chua_partition_and_high_period_coverage():
    case, p1_outputs = _load_real_case("chua-a-2026-02")
    prep, _ = pipeline_run(case, p1_outputs)
    all_ids = {r["transaction_id"] for r in prep.case_all_transactions["records"]}
    member_ids = set()
    for p in prep.folded_shape["patterns"]:
        member_ids |= set(p["member_ids"])
    assert member_ids == all_ids
    assert prep.case_all_transactions["stats"]["period_coverage"] > 0.9


def test_golden_mike_a_all_singleton_all_null_empty_edges():
    case, p1_outputs = _load_real_case("mike-a-2024")
    prep, _ = pipeline_run(case, p1_outputs)
    assert all(r["dims"]["period"] is None for r in prep.case_all_transactions["records"])
    assert all(p["leaf_count"] == 1 for p in prep.folded_shape["patterns"])
    assert prep.formula_edges["edges"] == []


def test_golden_rerun_byte_identical_ids():
    case, p1_outputs = _load_real_case("chua-a-2026-02")
    prep1, _ = pipeline_run(case, p1_outputs)
    prep2, _ = pipeline_run(case, p1_outputs)
    ids1 = [r["transaction_id"] for r in prep1.case_all_transactions["records"]]
    ids2 = [r["transaction_id"] for r in prep2.case_all_transactions["records"]]
    assert ids1 == ids2
    pats1 = sorted(p["pattern_id"] for p in prep1.folded_shape["patterns"])
    pats2 = sorted(p["pattern_id"] for p in prep2.folded_shape["patterns"])
    assert pats1 == pats2


if __name__ == "__main__":
    import traceback

    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    passed = 0
    for fn in fns:
        try:
            if fn.__name__ == "test_hash_collision_is_error":
                fn(None)
            else:
                fn()
            print(f"  PASS  {fn.__name__}")
            passed += 1
        except Exception:
            print(f"  FAIL  {fn.__name__}")
            traceback.print_exc()
    print(f"\n{passed}/{len(fns)} passed")
    sys.exit(0 if passed == len(fns) else 1)
