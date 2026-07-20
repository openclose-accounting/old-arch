import json
import os
import shutil

from clientapi.joins import (
    build_case_summary,
    build_join1,
    build_join2,
    build_measures,
    build_pattern_detail,
)
from clientapi.resolve import _p4_dir


def test_join1_row_count_matches_folded_shape(chua_dir):
    rows = build_join1(chua_dir)
    folded = json.loads((chua_dir / "p2a2" / "5_folded_shape.json").read_text())
    assert len(rows) == len(folded["patterns"])


def test_join1_buckets_partition_all_patterns(chua_dir):
    rows = build_join1(chua_dir)
    assert {r["bucket"] for r in rows} <= {"assigned", "flagged", "skipped"}
    counted = sum(1 for r in rows if r["bucket"] in ("assigned", "flagged", "skipped"))
    assert counted == len(rows)


def test_join1_mike(mike_dir):
    assert len(build_join1(mike_dir)) > 0


def test_join2_keys_are_transaction_ids(chua_dir):
    join2 = build_join2(chua_dir)
    records = json.loads((_p4_dir(chua_dir) / "7_case_all_transactions.json").read_text())["records"]
    assert len(join2) == len(records)
    assert records[0]["transaction_id"] in join2


def test_join2_has_fact_tags_when_p4_ran(chua_dir):
    join2 = build_join2(chua_dir)
    assert "usable" in next(iter(join2.values()))


def test_join2_no_fact_tags_without_p4(no_p4_dir):
    join2 = build_join2(no_p4_dir)
    assert len(join2) > 0
    assert all("usable" not in row for row in join2.values())


def test_memo_busts_on_token_change(tmp_path, mike_dir):
    dest = tmp_path / "mike-copy"
    shutil.copytree(mike_dir, dest)
    build_join1(dest)  # prime the memo

    target = dest / "p3" / "4_pattern_decisions.json"
    data = json.loads(target.read_text())
    first_id = data["decisions"][0]["pattern_id"]
    data["decisions"][0]["outcome"]["flag_type"] = "other"
    data["decisions"][0]["outcome"]["flag_description"] = "test mutation"
    target.write_text(json.dumps(data))
    stat = target.stat()
    os.utime(target, (stat.st_atime, stat.st_mtime + 5))

    rows_after = build_join1(dest)
    after_row = next(r for r in rows_after if r["pattern_id"] == first_id)
    assert after_row["flag_type"] == "other"


def test_pattern_detail_resolves_members(chua_dir):
    pid = build_join1(chua_dir)[0]["pattern_id"]
    detail = build_pattern_detail(chua_dir, pid)
    assert detail is not None
    assert len(detail["member_leaves"]) <= detail["leaf_count"]
    assert len(detail["member_leaves"]) > 0


def test_pattern_detail_missing_pattern(chua_dir):
    assert build_pattern_detail(chua_dir, "does-not-exist") is None


def test_measures_value_sum_matches_hand_sum(chua_dir):
    result = build_measures(chua_dir)
    records = json.loads((_p4_dir(chua_dir) / "7_case_all_transactions.json").read_text())["records"]
    monetary_row = next(r for r in result["measures"] if r.get("value_sum") is not None)
    measure = monetary_row["measure"]
    hand_sum = sum(
        r["value"] for r in records if r.get("measure") == measure and r.get("value") is not None
    )
    assert monetary_row["value_sum"] == hand_sum


def test_case_summary_counts_sum_to_total_records(chua_dir, mike_dir):
    for case_dir in (chua_dir, mike_dir):
        summary = build_case_summary(case_dir)
        total = (
            summary["assigned"]["count"] + summary["flagged"]["count"] + summary["skipped"]["count"]
        )
        assert total == summary["records"]
        assert sum(f["record_count"] for f in summary["by_file"]) == summary["records"]


def test_case_summary_chua_sales_summary_low_assignment(chua_dir):
    summary = build_case_summary(chua_dir)
    sales_summary = next(
        f for f in summary["by_file"] if f["source_file_name"] == "chua-a-Sales-Summary-Feb'26.xlsx"
    )
    assert abs(sales_summary["assigned_pct"] - 63.27) < 0.1
    assert sales_summary["low_assignment"] is True
    # matches the ⑥ ship-check's own cited figure elsewhere in client-task.md
    assert summary["flagged"]["by_type"]["conflict"] == 562


def test_case_summary_review_complete_from_stats(chua_dir):
    summary = build_case_summary(chua_dir)
    assert summary["review_complete"] is False


def test_case_summary_no_p4_case_still_summarizes(no_p4_dir):
    summary = build_case_summary(no_p4_dir)
    assert summary["records"] > 0
    total = summary["assigned"]["count"] + summary["flagged"]["count"] + summary["skipped"]["count"]
    assert total == summary["records"]
