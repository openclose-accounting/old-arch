import hashlib
import sys
from pathlib import Path

import pytest

fitz = pytest.importorskip("fitz")

ROOT = Path(__file__).resolve().parents[4]
STACKIFIER_ROOT = ROOT / "stackifier-the-wrapper"
if not (STACKIFIER_ROOT / "stackifier").is_dir():
    pytest.skip("Stackifier checkout is not available", allow_module_level=True)
sys.path.insert(0, str(STACKIFIER_ROOT))

from stackifier.result_store import ResultStore  # noqa: E402

sys.path.insert(0, str(ROOT / "tax-agentic-overhaul" / "backend"))
from contracts.evidence import EvidenceDocument  # noqa: E402
from document_import.stackifier_adapter import StackifierDocumentImportSkill  # noqa: E402


def test_stackifier_processor_flows_into_openclose_rows(tmp_path):
    pdf_path = tmp_path / "statement.pdf"
    pdf = fitz.open()
    page = pdf.new_page()
    page.insert_text((72, 72), "2026-02-01 CARD SETTLEMENT RM 100.10 RM 100.10")
    pdf.save(pdf_path)
    pdf.close()
    content = pdf_path.read_bytes()
    document = EvidenceDocument(
        document_id="doc-process",
        source_type="pdf",
        filename=pdf_path.name,
        content_hash=hashlib.sha256(content).hexdigest(),
        immutable_source=str(pdf_path),
        processing_run_id="run-process",
        metadata={
            "batch_id": "batch-process",
            "page_count": 1,
            "created_at": "2026-09-19T00:00:00+00:00",
        },
    )

    imported = StackifierDocumentImportSkill().process_pdf(
        pdf_path=pdf_path,
        document=document,
        profile="bank_statement",
        stackifier_root=STACKIFIER_ROOT,
        stackifier_store=ResultStore(tmp_path / "stackifier.sqlite"),
        engine="deterministic",
    )

    assert imported.status == "accepted"
    assert imported.rows
    assert imported.rows[0].money_fields["credit"].decimal_text == "100.10"
    assert imported.rows[0].evidence_ids
