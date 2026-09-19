import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from contracts.evidence import EvidenceDocument  # noqa: E402
from document_import.stackifier_adapter import (  # noqa: E402
    StackifierImportError,
    StackifierDocumentImportSkill,
)


@pytest.fixture
def document():
    return EvidenceDocument(
        document_id="doc-1",
        source_type="pdf",
        filename="bank.pdf",
        content_hash="b" * 64,
        immutable_source="case/doc-1/bank.pdf",
        processing_run_id="run-1",
    )


def test_stackifier_result_becomes_canonical_rows(document):
    result = {
        "status": "needs_review",
        "rows": [
            {
                "row_id": "transaction_0001",
                "type": "transaction",
                "status": "accepted",
                "fields": {
                    "date": {"normalized_value": "2026-02-01", "evidence_ids": ["ev-1"]},
                    "description": {"normalized_value": "CARD SETTLEMENT", "evidence_ids": ["ev-1"]},
                    "credit": {
                        "normalized_value": "100.10",
                        "currency": "MYR",
                        "evidence_ids": ["ev-1"],
                    },
                },
            }
        ],
    }
    evidence = [
        {
            "evidence_id": "ev-1",
            "page_number": 1,
            "bbox": [0, 0, 10, 10],
            "text": "CARD SETTLEMENT 100.10",
        }
    ]

    imported = StackifierDocumentImportSkill().from_result(
        document=document, result=result, evidence_set=evidence
    )

    assert imported.rows[0].fields["date"] == "2026-02-01"
    assert imported.rows[0].money_fields["credit"].decimal_text == "100.10"
    assert imported.rows[0].evidence_ids == ("ev-1",)
    assert imported.evidence[0].locator.page == 1


def test_adapter_rejects_unbacked_evidence(document):
    result = {
        "rows": [
            {
                "row_id": "transaction_0001",
                "type": "transaction",
                "fields": {
                    "credit": {"normalized_value": "100.10", "currency": "MYR", "evidence_ids": ["missing"]}
                },
            }
        ]
    }

    with pytest.raises(StackifierImportError, match="missing Stackifier evidence"):
        StackifierDocumentImportSkill().from_result(document=document, result=result, evidence_set=[])


def test_adapter_rejects_float_money(document):
    result = {
        "rows": [
            {
                "row_id": "transaction_0001",
                "type": "transaction",
                "fields": {
                    "credit": {"normalized_value": 100.10, "currency": "MYR", "evidence_ids": ["ev-1"]}
                },
            }
        ]
    }
    evidence = [{"evidence_id": "ev-1", "page_number": 1, "bbox": [0, 0, 10, 10], "text": "100.10"}]

    with pytest.raises(StackifierImportError, match="float"):
        StackifierDocumentImportSkill().from_result(document=document, result=result, evidence_set=evidence)
