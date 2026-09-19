import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from contracts.evidence import EvidenceDocument  # noqa: E402
from document_import.spreadsheet_adapter import SpreadsheetImportSkill  # noqa: E402


def test_tax_row_projects_to_the_same_canonical_boundary():
    document = EvidenceDocument(
        document_id="file-001",
        source_type="spreadsheet",
        filename="sales.xlsx",
        content_hash="c" * 64,
        immutable_source="case/file-001/sales.xlsx",
        processing_run_id="p1-run-1",
    )
    row, evidence = SpreadsheetImportSkill().from_tax_row(
        document=document,
        currency="MYR",
        row={
            "transaction_id": "abc12345",
            "file_id": "file-001",
            "sheet": "Sales",
            "source_row": 9,
            "columns": {"Business Date": "2026-02-01", "Amount": 62087.0},
            "cell_addrs": {"Business Date": "A9", "Amount": "B9"},
        },
    )

    assert row.money_fields["Amount"].decimal_text == "62087.0"
    assert row.validation_issues == ("legacy_float_normalized:Amount",)
    assert evidence[1].locator.cell == "B9"
