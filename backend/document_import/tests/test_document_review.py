from __future__ import annotations

import hashlib
import pytest

import fitz

from clientapi.routers.documents import (
    DocumentReviewRequest,
    export_document,
    get_document_page,
    get_document_review,
    review_document_row,
)
from store.json_store import JsonStore
from clientapi.deps import Tenant


def _tenant(store: JsonStore) -> Tenant:
    return Tenant(organization_id="org-1", ref=None, store=store, read=None)


def _fixture(tmp_path):
    pdf = fitz.open()
    page = pdf.new_page()
    page.insert_text((72, 72), "2026-02-01 CARD SETTLEMENT 100.10")
    content = pdf.tobytes()
    pdf.close()
    store = JsonStore(tmp_path / "case-store")
    store.write("case_metadata", {"case_id": "case-1"}, case_id="case-1", by_entity="system")
    store.ingest_raw(
        "case_documents",
        {
            "document_id": "doc-1", "filename": "statement.pdf", "source_type": "pdf",
            "content_hash": hashlib.sha256(content).hexdigest(), "byte_size": len(content),
            "uploaded_at": "2026-09-20T00:00:00+00:00", "content": content,
        },
        case_id="case-1", id="doc-1",
    )
    store.write(
        "evidence_documents",
        {"document_id": "doc-1", "source_type": "pdf", "filename": "statement.pdf",
         "content_hash": "x", "immutable_source": "case_documents:case-1:doc-1",
         "processing_run_id": "run-1", "status": "needs_review", "metadata": {}},
        case_id="case-1", id="doc-1", by_entity="system",
    )
    store.write(
        "evidence_items",
        {"evidence_id": "ev-1", "document_id": "doc-1", "payload": {
            "evidence_id": "ev-1", "document_id": "doc-1", "locator": {
                "source_type": "pdf", "document_id": "doc-1", "page": 1,
                "token_ids": [], "bbox": [60.0, 55.0, 240.0, 85.0],
                "coordinate_space": "points", "page_width": 595.0, "page_height": 842.0,
            }, "raw_text": "CARD SETTLEMENT 100.10", "review_state": "unreviewed",
        }},
        case_id="case-1", id="ev-1", by_entity="system",
    )
    store.write(
        "canonical_rows",
        {"row_id": "row-1", "document_id": "doc-1", "payload": {
            "row_id": "row-1", "document_id": "doc-1", "fields": {
                "date": "2026-02-01", "credit": "100.10",
            }, "money_fields": {"credit": {"amount": "100.10", "currency": "MYR"}},
             "evidence_ids": ["ev-1"], "field_reviews": {
                 "date": {"field_name": "date", "current_value": "2026-02-01",
                          "raw_text": "2026-02-01", "evidence_ids": ["ev-1"],
                          "confidence": None, "validation_issues": [], "status": "needs_review"},
                 "credit": {"field_name": "credit", "current_value": "100.10",
                            "raw_text": "100.10", "evidence_ids": ["ev-1"],
                            "confidence": None, "validation_issues": [], "status": "needs_review"},
             }, "review_state": "needs_review", "review_version": 0,
        }},
        case_id="case-1", id="row-1", by_entity="system",
    )
    return store


def test_document_review_renders_pages_and_records_idempotent_correction(tmp_path):
    store = _fixture(tmp_path)
    tenant = _tenant(store)

    review = get_document_review("case-1", "doc-1", tenant)
    assert review["pages"][0]["thumbnail"].startswith("data:image/png;base64,")
    assert review["rows"][0]["payload"]["review_version"] == 0

    response = review_document_row(
        "case-1", "doc-1",
        DocumentReviewRequest(
            row_id="row-1", action="correct", field_name="credit",
            corrected_value="100.20", reason="Corrected against bank image",
            expected_version=0, idempotency_key="correction-1", evidence_id="ev-1",
        ),
        tenant,
        reviewer_id="usr-001",
    )
    assert response["row"]["payload"]["fields"]["credit"] == "100.20"
    assert response["row"]["payload"]["money_fields"]["credit"]["amount"] == "100.20"
    assert response["row"]["payload"]["review_version"] == 1

    duplicate = review_document_row(
        "case-1", "doc-1",
        DocumentReviewRequest(
            row_id="row-1", action="correct", field_name="credit",
            corrected_value="100.20", reason="Corrected against bank image",
            expected_version=0, idempotency_key="correction-1", evidence_id="ev-1",
        ),
        tenant,
        reviewer_id="usr-001",
    )
    assert duplicate["idempotent"] is True
    assert len(store.list_ids("document_review_events", case_id="case-1")) == 1


def test_document_review_page_and_csv_are_openclose_owned(tmp_path):
    store = _fixture(tmp_path)
    tenant = _tenant(store)
    page = get_document_page("case-1", "doc-1", 1, tenant)
    assert page.media_type == "image/png"
    export = export_document("case-1", "doc-1", tenant)
    assert export["filename"] == "statement-openclose.csv"
    assert "100.10" in export["csv"]


def test_document_review_exposes_selected_field_evidence_and_history(tmp_path):
    store = _fixture(tmp_path)
    review = get_document_review("case-1", "doc-1", _tenant(store))
    field = next(item for item in review["field_reviews"] if item["field_name"] == "credit")

    assert field["current_value"] == "100.10"
    assert field["raw_text"] == "100.10"
    assert field["evidence_ids"] == ["ev-1"]
    assert field["evidence"][0]["locator"]["page"] == 1
    assert field["evidence"][0]["crop_url"].endswith("/evidence/ev-1/crop")
    assert field["review_history"] == []


@pytest.mark.parametrize(
    ("action", "expected_field_status", "expected_row_status"),
    [("accept", "accepted", "needs_review"),
     ("defer", "needs_review", "needs_review"),
     ("reject", "rejected", "rejected")],
)
def test_document_review_actions_have_distinct_field_states(
    tmp_path, action, expected_field_status, expected_row_status,
):
    store = _fixture(tmp_path)
    response = review_document_row(
        "case-1", "doc-1",
        DocumentReviewRequest(
            row_id="row-1", action=action, field_name="credit", evidence_id="ev-1",
            reason="reviewed", expected_version=0, idempotency_key=f"{action}-1",
        ),
        _tenant(store), reviewer_id="usr-001",
    )

    payload = response["row"]["payload"]
    assert payload["field_reviews"]["credit"]["status"] == expected_field_status
    assert payload["field_reviews"]["date"]["status"] == "needs_review"
    assert payload["review_state"] == expected_row_status
    assert response["event"]["action"] == action


def test_document_review_rejects_stale_version_and_idempotency_reuse(tmp_path):
    store = _fixture(tmp_path)
    tenant = _tenant(store)
    request = DocumentReviewRequest(
        row_id="row-1", action="accept", field_name="credit", evidence_id="ev-1",
        reason="reviewed", expected_version=0, idempotency_key="same-key",
    )
    review_document_row("case-1", "doc-1", request, tenant, reviewer_id="usr-001")
    assert review_document_row("case-1", "doc-1", request, tenant, reviewer_id="usr-001")["idempotent"] is True
    with pytest.raises(Exception) as stale:
        review_document_row(
            "case-1", "doc-1",
            request.model_copy(update={"idempotency_key": "new-key"}), tenant, reviewer_id="usr-001",
        )
    assert getattr(stale.value, "status_code", None) == 409
    with pytest.raises(Exception) as reused:
        review_document_row(
            "case-1", "doc-1",
            request.model_copy(update={"action": "reject"}), tenant, reviewer_id="usr-001",
        )
    assert getattr(reused.value, "status_code", None) == 409


def test_document_review_rejects_invalid_bbox(tmp_path):
    store = _fixture(tmp_path)
    store.write(
        "evidence_items",
        {"evidence_id": "ev-bad", "document_id": "doc-1", "payload": {
            "evidence_id": "ev-bad", "document_id": "doc-1", "locator": {
                "source_type": "pdf", "document_id": "doc-1", "page": 1,
                "bbox": [float("nan"), 1, 2, 3],
            },
        }}, case_id="case-1", id="ev-bad", by_entity="system",
    )
    from clientapi.routers.documents import get_evidence_crop
    with pytest.raises(Exception) as failure:
        get_evidence_crop("case-1", "doc-1", "ev-bad", _tenant(store))
    assert getattr(failure.value, "status_code", None) == 422


def test_spreadsheet_source_is_explicitly_unsupported_by_pdf_review(tmp_path):
    store = JsonStore(tmp_path / "case-store")
    store.write("case_metadata", {"case_id": "case-1"}, case_id="case-1", by_entity="system")
    store.write(
        "file_profiles",
        {"file_id": "sheet-1", "filename": "sales.xlsx", "source_type": "spreadsheet",
         "processing_status": "imported", "sheets": ["Sales"], "money_columns": [],
         "columns": [], "uploaded_at": "now"},
        case_id="case-1", id="sheet-1", by_entity="system",
    )
    with pytest.raises(Exception) as failure:
        get_document_review("case-1", "sheet-1", _tenant(store))
    assert getattr(failure.value, "status_code", None) == 409
    assert failure.value.detail["source_type"] == "spreadsheet"


def test_existing_optional_blank_status_is_normalized_for_review_view(tmp_path):
    store = _fixture(tmp_path)
    store.write(
        "evidence_documents",
        {"document_id": "doc-1", "source_type": "pdf", "filename": "statement.pdf",
         "content_hash": "x", "immutable_source": "case_documents:case-1:doc-1",
         "processing_run_id": "run-1", "status": "needs_review",
         "metadata": {"profile": "bank_statement"}},
        case_id="case-1", id="doc-1", by_entity="system",
    )
    row = store.read("canonical_rows", case_id="case-1", id="row-1")
    row["payload"]["fields"]["debit"] = None
    row["payload"]["field_reviews"]["debit"] = {
        "field_name": "debit", "current_value": None, "raw_text": None,
        "evidence_ids": [], "validation_issues": ["value_missing"], "status": "missing",
    }
    store.write("canonical_rows", row, case_id="case-1", id="row-1", by_entity="system")

    review = get_document_review("case-1", "doc-1", _tenant(store))
    debit = next(item for item in review["field_reviews"] if item["field_name"] == "debit")
    assert debit["status"] == "excluded"
    assert debit["validation_issues"] == []
