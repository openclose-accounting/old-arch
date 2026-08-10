"""Asserts the committed dev-fixture cases still carry the exact fields
this component's joins depend on, so upstream shape drift breaks CI loudly
instead of the UI silently misreading data."""
import json

from clientapi.resolve import _p4_dir


def test_required_fields_present(chua_dir, mike_dir):
    for case_dir in (chua_dir, mike_dir):
        folded = json.loads((case_dir / "p2a2" / "5_folded_shape.json").read_text())
        assert all("member_ids" in p for p in folded["patterns"])

        p4 = _p4_dir(case_dir)  # archive/p4/ (migrated case) or p4/ (not yet)

        records = json.loads((p4 / "7_case_all_transactions.json").read_text())["records"]
        assert all("edit_log" in r for r in records)

        facts = json.loads((p4 / "1_fact_table.json").read_text())["facts"]
        assert all("unusable_reason" in f for f in facts)

        exceptions = json.loads((p4 / "5_exceptions.json").read_text())["exceptions"]
        assert all("isolated_to" in e for e in exceptions)

        ties = json.loads((p4 / "4_tie_results.json").read_text())["ties"]
        for tie in ties:
            assert all("lhs_ids" in inst and "rhs_ids" in inst for inst in tie["instances"])
