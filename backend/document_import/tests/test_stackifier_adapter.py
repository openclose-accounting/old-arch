import sys
from dataclasses import replace
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from contracts.evidence import EvidenceDocument  # noqa: E402
from document_import.stackifier_adapter import (  # noqa: E402
    PDFImportCancelled,
    StackifierImportError,
    StackifierDocumentImportSkill,
    _bounded_reducto_client,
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
                    "date": {"normalized_value": "2026-02-01", "raw_text": "01 Feb 2026",
                              "status": "accepted", "evidence_ids": ["ev-date"]},
                    "description": {"normalized_value": "CARD SETTLEMENT", "raw_text": "CARD SETTLEMENT",
                                     "status": "needs_review", "issues": ["value_ambiguous"],
                                     "evidence_ids": ["ev-description"]},
                    "credit": {
                        "normalized_value": "100.10",
                        "currency": "MYR",
                        "evidence_ids": ["ev-credit"],
                    },
                },
            }
        ],
    }
    evidence = [
        {
            "evidence_id": "ev-date",
            "page_number": 1,
            "bbox": [0, 0, 10, 10], "page_width_px": 100, "page_height_px": 100,
            "text": "01 Feb 2026",
        }, {
            "evidence_id": "ev-description", "page_number": 1,
            "bbox": [10, 0, 30, 10], "page_width_px": 100, "page_height_px": 100,
            "text": "CARD SETTLEMENT",
        }, {
            "evidence_id": "ev-credit", "page_number": 1,
            "bbox": [30, 0, 50, 10], "page_width_px": 100, "page_height_px": 100,
            "text": "100.10", "ocr_confidence": 0.91,
        }
    ]

    imported = StackifierDocumentImportSkill().from_result(
        document=document, result=result, evidence_set=evidence
    )

    assert imported.rows[0].fields["date"] == "2026-02-01"
    assert imported.rows[0].money_fields["credit"].decimal_text == "100.10"
    assert imported.rows[0].evidence_ids == ("ev-date", "ev-description", "ev-credit")
    assert imported.rows[0].field_reviews["date"]["evidence_ids"] == ["ev-date"]
    assert imported.rows[0].field_reviews["description"]["evidence_ids"] == ["ev-description"]
    assert imported.rows[0].field_reviews["description"]["raw_text"] == "CARD SETTLEMENT"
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
    evidence = [{"evidence_id": "ev-1", "page_number": 1, "bbox": [0, 0, 10, 10],
                 "page_width_px": 100, "page_height_px": 100, "text": "100.10"}]

    with pytest.raises(StackifierImportError, match="float"):
        StackifierDocumentImportSkill().from_result(document=document, result=result, evidence_set=evidence)


def test_adapter_rejects_missing_bbox(document):
    with pytest.raises(StackifierImportError, match="missing bbox"):
        StackifierDocumentImportSkill().from_result(
            document=document,
            result={"rows": []},
            evidence_set=[{"evidence_id": "ev-1", "page_number": 1, "text": "x"}],
        )


def test_bank_statement_optional_blanks_are_preserved_but_excluded_from_review(document):
    document = replace(document, metadata={"profile": "bank_statement"})
    result = {
        "rows": [
            {
                "row_id": "transaction_0001",
                "type": "transaction",
                "status": "accepted",
                "fields": {
                    "date": {"normalized_value": "2026-02-01"},
                    "description": {"normalized_value": "CARD SETTLEMENT"},
                    "balance": {"normalized_value": "100.10", "currency": "MYR"},
                    # Reducto includes an explicit ``missing`` status for
                    # blank optional cells. The adapter must override it.
                    "debit": {"normalized_value": None, "status": "missing", "issues": ["value_missing"]},
                    "credit": {"normalized_value": None, "status": "missing", "issues": ["value_missing"]},
                    "reference": {"normalized_value": None, "status": "missing", "issues": ["value_missing"]},
                },
            }
        ]
    }

    imported = StackifierDocumentImportSkill().from_result(
        document=document, result=result, evidence_set=[]
    )
    row = imported.rows[0]

    assert row.fields["reference"] is None
    assert row.field_reviews["reference"]["status"] == "excluded"
    assert row.field_reviews["reference"]["validation_issues"] == []
    assert "value_missing" not in row.validation_issues


def test_profile_required_blank_remains_reviewable(document):
    document = replace(document, metadata={"profile": "invoice"})
    result = {
        "rows": [
            {
                "row_id": "line_item_0001",
                "type": "line_item",
                "fields": {
                    "description": {"normalized_value": "Gross Premium"},
                    "line_total": {"normalized_value": None, "issues": ["value_missing"]},
                    "discount": {"normalized_value": None, "issues": ["value_missing"]},
                },
            }
        ]
    }

    imported = StackifierDocumentImportSkill().from_result(
        document=document, result=result, evidence_set=[]
    )
    row = imported.rows[0]

    assert row.field_reviews["line_total"]["status"] == "missing"
    assert row.field_reviews["line_total"]["validation_issues"] == ["value_missing"]
    assert row.field_reviews["discount"]["status"] == "excluded"
    assert "value_missing" in row.validation_issues


def test_reducto_cancellation_after_parse_skips_extract(monkeypatch):
    import types

    calls = []

    class FakeReducto:
        def __init__(self, **_kwargs):
            self.parse = types.SimpleNamespace(run=self._parse)
            self.extract = types.SimpleNamespace(run=self._extract)

        def upload(self, **_kwargs):
            calls.append("upload")
            return "uploaded"

        def _parse(self, **_kwargs):
            calls.append("parse")
            return "parsed"

        def _extract(self, **_kwargs):
            calls.append("extract")
            return "extracted"

    reducto = types.SimpleNamespace(Reducto=FakeReducto)
    monkeypatch.setitem(sys.modules, "reducto", reducto)

    def cancellation_requested():
        return "parse" in calls

    with pytest.raises(PDFImportCancelled):
        with _bounded_reducto_client("reducto", cancel_check=cancellation_requested):
            client = reducto.Reducto(api_key="synthetic")
            client.upload(file=b"pdf", extension=".pdf")
            client.parse.run(input="uploaded")
            client.extract.run(input="parsed")

    assert calls == ["upload", "parse"]


def test_provider_missing_status_on_optional_blank_is_excluded(document):
    document = replace(document, metadata={"profile": "bank_statement"})
    imported = StackifierDocumentImportSkill().from_result(
        document=document,
        result={"rows": [{
            "row_id": "transaction_0001", "type": "transaction",
            "fields": {
                "date": {"normalized_value": "2026-02-01"},
                "description": {"normalized_value": "CARD SETTLEMENT"},
                "balance": {"normalized_value": "100.10"},
                "credit": {"normalized_value": None, "status": "missing", "issues": ["value_missing"]},
            },
        }]},
        evidence_set=[],
    )
    assert imported.rows[0].field_reviews["credit"]["status"] == "excluded"
