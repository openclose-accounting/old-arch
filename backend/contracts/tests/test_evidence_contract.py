import sys
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from contracts.evidence import (  # noqa: E402
    CanonicalRow,
    ContractError,
    EvidenceDocument,
    EvidenceItem,
    Money,
    SourceLocator,
    WorkflowJob,
)


def test_money_is_exact_decimal_text():
    money = Money.from_value("100.10", "MYR")

    assert money.amount == Decimal("100.10")
    assert money.to_dict() == {"amount": "100.10", "currency": "MYR"}


def test_money_rejects_float_authority():
    with pytest.raises(ContractError, match="float"):
        Money.from_value(100.10, "MYR")


def test_pdf_evidence_and_row_share_document_identity():
    document = EvidenceDocument(
        document_id="doc-1",
        source_type="pdf",
        filename="statement.pdf",
        content_hash="a" * 64,
        immutable_source="case/doc-1/statement.pdf",
        processing_run_id="run-1",
    )
    evidence = EvidenceItem(
        evidence_id="ev-1",
        document_id=document.document_id,
        locator=SourceLocator(source_type="pdf", document_id=document.document_id, page=1),
        raw_text="100.10",
        normalized_value="100.10",
    )
    row = CanonicalRow(
        row_id="row-1",
        document_id=document.document_id,
        fields={"description": "Card settlement"},
        money_fields={"credit": Money.from_value("100.10", "MYR")},
        source_locators=(evidence.locator,),
        evidence_ids=(evidence.evidence_id,),
        processing_run_id=document.processing_run_id,
    )

    assert row.to_dict()["money_fields"]["credit"]["amount"] == "100.10"


def test_job_requires_idempotency_key():
    with pytest.raises(ContractError, match="idempotency"):
        WorkflowJob(job_id="job-1", kind="import", case_id="case-1", status="queued", phase="intake")


def test_job_serializes_its_restart_fields():
    job = WorkflowJob(
        job_id="job-1", kind="import", case_id="case-1", status="queued",
        phase="intake", idempotency_key="import:doc-1",
    )

    payload = job.to_dict()

    assert payload["idempotency_key"] == "import:doc-1"
    assert payload["attempt_count"] == 0
    assert payload["status"] == "queued"
