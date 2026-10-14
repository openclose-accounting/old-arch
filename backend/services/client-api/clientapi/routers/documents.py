"""OpenClose document review boundary.

The browser never talks to the document processor directly. This router reads
the immutable PDF from `case_documents` and exposes the small, case-scoped
surface the OpenClose review UI needs: review state, page renders, evidence
crops, corrections, and CSV export.
"""

from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
from math import isfinite
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field

from contracts.evidence import DocumentReviewDecision
from store.port import NotFound

from ..deps import ActorDep, Tenant, TenantDep, require_case
from document_import.stackifier_adapter import is_optional_blank_field

router = APIRouter(tags=["documents"])


class DocumentReviewRequest(BaseModel):
    """Validated action and expected revision for one reviewed row field."""

    row_id: str = Field(min_length=1, max_length=200)
    action: Literal["accept", "reject", "correct", "defer"]
    reason: str = Field(min_length=1, max_length=2_000)
    expected_version: int = Field(default=0, ge=0)
    idempotency_key: str = Field(min_length=1, max_length=200)
    field_name: str | None = Field(default=None, max_length=200)
    corrected_value: Any = None
    evidence_id: str | None = Field(default=None, max_length=200)


def _require_fitz():
    """Load PyMuPDF at the rendering boundary with a useful API error."""
    try:
        import pymupdf as fitz  # type: ignore[import-not-found]
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise HTTPException(status_code=503, detail="PDF rendering dependency is unavailable") from exc
    return fitz


def _source(t: Tenant, case_id: str, document_id: str) -> dict[str, Any]:
    try:
        source = t.store.read("case_documents", case_id=case_id, id=document_id)
    except NotFound as exc:
        try:
            profile = t.store.read("file_profiles", case_id=case_id, id=document_id)
        except NotFound:
            raise HTTPException(status_code=404, detail="document not found") from exc
        if profile.get("source_type") == "spreadsheet":
            raise HTTPException(
                status_code=409,
                detail={"error": "unsupported_source_type", "source_type": "spreadsheet",
                        "message": "document review currently supports PDF sources"},
            )
        raise HTTPException(status_code=404, detail="document not found") from exc
    if source.get("source_type") != "pdf":
        raise HTTPException(status_code=409, detail="document review currently supports PDF sources")
    if not isinstance(source.get("content"), (bytes, bytearray)):
        raise HTTPException(status_code=500, detail="document source is not binary")
    return source


def _open_pdf(source: dict[str, Any]):
    fitz = _require_fitz()
    try:
        return fitz.open(stream=bytes(source["content"]), filetype="pdf")
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=422, detail="document is not a readable PDF") from exc


def _render_page(source: dict[str, Any], page_number: int, *, scale: float) -> tuple[bytes, float, float]:
    if page_number < 1:
        raise HTTPException(status_code=404, detail="page number must be positive")
    fitz = _require_fitz()
    pdf = _open_pdf(source)
    try:
        if page_number > pdf.page_count:
            raise HTTPException(status_code=404, detail="page does not exist")
        page = pdf.load_page(page_number - 1)
        pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
        return pixmap.tobytes("png"), float(pixmap.width), float(pixmap.height)
    finally:
        pdf.close()


def _data_uri(blob: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(blob).decode("ascii")


def _document_rows(t: Tenant, case_id: str, document_id: str) -> list[dict[str, Any]]:
    rows = []
    row_ids = t.store.list_ids("canonical_rows", case_id=case_id)
    for row in t.store.read_many("canonical_rows", row_ids, case_id=case_id):
        if row.get("document_id") == document_id:
            rows.append(row)
    return sorted(rows, key=lambda row: row.get("row_id") or "")


def _document_evidence(t: Tenant, case_id: str, document_id: str) -> list[dict[str, Any]]:
    evidence = []
    evidence_ids = t.store.list_ids("evidence_items", case_id=case_id)
    for item in t.store.read_many("evidence_items", evidence_ids, case_id=case_id):
        if item.get("document_id") == document_id:
            evidence.append(item)
    return sorted(evidence, key=lambda item: item.get("evidence_id") or "")


def _review_events(t: Tenant, case_id: str, document_id: str) -> list[dict[str, Any]]:
    events = []
    event_ids = t.store.list_ids("document_review_events", case_id=case_id)
    for event in t.store.read_many("document_review_events", event_ids, case_id=case_id):
        if event.get("document_id") == document_id:
            events.append(event)
    return sorted(events, key=lambda event: event.get("created_at") or "")


def _field_reviews(t: Tenant, case_id: str, document_id: str,
                   rows: list[dict[str, Any]], evidence: list[dict[str, Any]],
                   events: list[dict[str, Any]], profile: str | None = None) -> list[dict[str, Any]]:
    evidence_by_id = {item.get("evidence_id"): item for item in evidence}
    output = []
    for row in rows:
        payload = row.get("payload") or {}
        field_map = payload.get("field_reviews") or {}
        row_id = str(row.get("row_id") or "")
        row_type = (
            "transaction" if profile == "bank_statement"
            else "line_item" if profile == "invoice"
            else "transaction" if row_id.startswith("transaction_") else "line_item"
        )
        for field_name, raw in field_map.items():
            if not isinstance(raw, dict):
                raise HTTPException(status_code=500, detail="field review payload is invalid")
            evidence_ids = raw.get("evidence_ids") or []
            field_evidence = []
            for evidence_id in evidence_ids:
                item = evidence_by_id.get(evidence_id)
                if item is None:
                    raise HTTPException(status_code=500, detail="field evidence mapping is incomplete")
                item_payload = dict(item.get("payload") or {})
                locator = item_payload.get("locator") or {}
                item_payload["page_url"] = (
                    f"/cases/{case_id}/documents/{document_id}/pages/{locator['page']}"
                    if locator.get("page") is not None else None
                )
                item_payload["crop_url"] = (
                    f"/cases/{case_id}/documents/{document_id}/evidence/{evidence_id}/crop"
                )
                field_evidence.append(item_payload)
            history = [event for event in events
                       if event.get("row_id") == row.get("row_id")
                       and event.get("field_name") == field_name]
            current_value = (payload.get("fields") or {}).get(field_name)
            validation_issues = list(raw.get("validation_issues") or [])
            status = raw.get("status") or "needs_review"
            # Older imports persisted Reducto's `missing` label for blank
            # optional columns. Normalize that projection for the review UI;
            # the source row and its history remain untouched.
            if (
                status in {"missing", "unreviewed", "needs_review"}
                and profile
                and is_optional_blank_field(
                    profile=profile,
                    row_type=row_type,
                    field_name=str(field_name),
                    value=current_value,
                    issues=validation_issues,
                )
            ):
                status = "excluded"
                validation_issues = []
            output.append({
                "document_id": document_id,
                "row_id": row.get("row_id"),
                "field_name": field_name,
                "current_value": current_value,
                "raw_text": raw.get("raw_text"),
                "evidence_ids": list(evidence_ids),
                "evidence": field_evidence,
                "confidence": raw.get("confidence"),
                "validation_issues": validation_issues,
                "status": status,
                "review_history": history,
            })
    return output


@router.get("/cases/{case_id}/documents/{document_id}/review")
def get_document_review(case_id: str, document_id: str, t: Tenant = TenantDep):
    """Return source pages, canonical rows, evidence, and review history."""
    require_case(t, case_id)
    source = _source(t, case_id, document_id)
    try:
        evidence_document = t.store.read(
            "evidence_documents", case_id=case_id, id=document_id
        )
    except NotFound:
        evidence_document = None

    fitz = _require_fitz()
    pdf = _open_pdf(source)
    try:
        pages = []
        for page_number in range(1, pdf.page_count + 1):
            page = pdf.load_page(page_number - 1)
            thumbnail = page.get_pixmap(matrix=fitz.Matrix(0.22, 0.22), alpha=False)
            pages.append({
                "page": page_number,
                "width": float(page.rect.width),
                "height": float(page.rect.height),
                "thumbnail": _data_uri(thumbnail.tobytes("png")),
            })
    finally:
        pdf.close()

    rows = _document_rows(t, case_id, document_id)
    evidence = _document_evidence(t, case_id, document_id)
    events = _review_events(t, case_id, document_id)
    profile = str(((evidence_document or {}).get("metadata") or {}).get("profile") or "") or None
    return {
        "document": {
            "document_id": document_id,
            "filename": source.get("filename"),
            "content_hash": source.get("content_hash"),
            "byte_size": source.get("byte_size"),
            "status": (evidence_document or {}).get("status", "uploaded"),
            "metadata": (evidence_document or {}).get("metadata", {}),
        },
        "pages": pages,
        "evidence": evidence,
        "rows": rows,
        "field_reviews": _field_reviews(t, case_id, document_id, rows, evidence, events, profile),
        "review_events": events,
    }


@router.get("/cases/{case_id}/documents/{document_id}/pages/{page_number}")
def get_document_page(case_id: str, document_id: str, page_number: int,
                      t: Tenant = TenantDep):
    """Render one page of the immutable source PDF as a private PNG response."""
    require_case(t, case_id)
    blob, _, _ = _render_page(_source(t, case_id, document_id), page_number, scale=1.5)
    return Response(content=blob, media_type="image/png",
                    headers={"Cache-Control": "private, no-store"})


@router.get("/cases/{case_id}/documents/{document_id}/evidence/{evidence_id}/crop")
def get_evidence_crop(case_id: str, document_id: str, evidence_id: str,
                      t: Tenant = TenantDep):
    """Render a validated evidence bounding box from its source page."""
    require_case(t, case_id)
    source = _source(t, case_id, document_id)
    try:
        item = t.store.read("evidence_items", case_id=case_id, id=evidence_id)
    except NotFound as exc:
        raise HTTPException(status_code=404, detail="evidence item not found") from exc
    if item.get("document_id") != document_id:
        raise HTTPException(status_code=404, detail="evidence item not found")
    locator = ((item.get("payload") or {}).get("locator") or {})
    bbox = locator.get("bbox")
    page_number = locator.get("page")
    if not isinstance(bbox, list) or len(bbox) != 4 or page_number is None:
        raise HTTPException(status_code=422, detail="evidence has no crop geometry")
    if any(not isinstance(value, (int, float)) or isinstance(value, bool)
           or not isfinite(value) or value < 0 for value in bbox):
        raise HTTPException(status_code=422, detail="evidence has invalid crop geometry")

    fitz = _require_fitz()
    pdf = _open_pdf(source)
    try:
        if int(page_number) < 1 or int(page_number) > pdf.page_count:
            raise HTTPException(status_code=404, detail="evidence page does not exist")
        page = pdf.load_page(int(page_number) - 1)
        page_width = float(locator.get("page_width") or page.rect.width)
        page_height = float(locator.get("page_height") or page.rect.height)
        if page_width <= 0 or page_height <= 0:
            raise HTTPException(status_code=422, detail="evidence has invalid page dimensions")
        x0, y0, x1, y1 = (float(value) for value in bbox)
        if x1 <= x0 or y1 <= y0:
            raise HTTPException(status_code=422, detail="evidence has invalid crop geometry")
        if locator.get("coordinate_space") == "pixels":
            x0 *= page.rect.width / page_width
            x1 *= page.rect.width / page_width
            y0 *= page.rect.height / page_height
            y1 *= page.rect.height / page_height
        rect = fitz.Rect(x0, y0, x1, y1)
        rect = rect & page.rect
        if rect.is_empty or rect.width <= 0 or rect.height <= 0:
            raise HTTPException(status_code=422, detail="evidence crop is outside the page")
        padding = min(12.0, max(2.0, min(rect.width, rect.height) * 0.15))
        rect = (rect + (-padding, -padding, padding, padding)) & page.rect
        pixmap = page.get_pixmap(matrix=fitz.Matrix(2, 2), clip=rect, alpha=False)
        blob = pixmap.tobytes("png")
    finally:
        pdf.close()
    return Response(content=blob, media_type="image/png",
                    headers={"Cache-Control": "private, no-store"})


def _contains_float(value: Any) -> bool:
    if isinstance(value, float):
        return True
    if isinstance(value, dict):
        return any(_contains_float(item) for item in value.values())
    if isinstance(value, list):
        return any(_contains_float(item) for item in value)
    return False


def _row_transaction_id(case_id: str, document_id: str, row_id: str) -> str:
    return hashlib.sha256(f"{case_id}|{document_id}|{row_id}".encode()).hexdigest()[:8]


def _row_review_state(field_reviews: dict[str, dict[str, Any]]) -> str:
    statuses = [str(item.get("status") or "needs_review") for item in field_reviews.values()]
    if statuses and all(status == "accepted" for status in statuses):
        return "accepted"
    if "rejected" in statuses:
        return "rejected"
    return "needs_review"


def _project_corrected_row(t: Tenant, case_id: str, document_id: str, row_id: str,
                           fields: dict[str, Any]) -> None:
    """Keep the historical reconciliation projection aligned with the canonical row."""
    try:
        envelope = t.store.read("case_all_transactions", case_id=case_id)
    except NotFound:
        return
    transaction_id = _row_transaction_id(case_id, document_id, row_id)
    records = list(envelope.get("records") or [])
    changed = False
    file_id = None
    for record in records:
        if record.get("transaction_id") != transaction_id:
            continue
        file_id = record.get("file_id")
        record["columns"] = dict(fields)
        record["canonical_columns"] = dict(fields)
        changed = True
    if changed and file_id:
        t.store.replace_file_transactions(
            case_id=case_id,
            file_id=file_id,
            records=[record for record in records if record.get("file_id") == file_id],
            by_entity="system",
        )


@router.post("/cases/{case_id}/documents/{document_id}/review")
def review_document_row(case_id: str, document_id: str, body: DocumentReviewRequest,
                        t: Tenant = TenantDep, reviewer_id: str = ActorDep):
    """Append an idempotent review decision and update the canonical row."""
    require_case(t, case_id)
    _source(t, case_id, document_id)
    if not body.field_name:
        raise HTTPException(status_code=422, detail="field_name is required for document review actions")
    try:
        row_record = t.store.read("canonical_rows", case_id=case_id, id=body.row_id)
    except NotFound as exc:
        raise HTTPException(status_code=404, detail="canonical row not found") from exc
    if row_record.get("document_id") != document_id:
        raise HTTPException(status_code=404, detail="canonical row not found")

    existing_events = _review_events(t, case_id, document_id)
    event_key = f"{document_id}:{body.idempotency_key}"
    for event in existing_events:
        if event.get("idempotency_key") == event_key:
            if (event.get("row_id"), event.get("field_name"), event.get("action")) != (
                body.row_id, body.field_name, body.action
            ):
                raise HTTPException(status_code=409, detail="idempotency key was reused for another review action")
            return {"row": row_record, "event": event, "idempotent": True}

    payload = dict(row_record.get("payload") or {})
    current_version = int(payload.get("review_version") or 0)
    if current_version != body.expected_version:
        raise HTTPException(
            status_code=409,
            detail={"error": "review version conflict", "current_version": current_version},
        )
    fields = dict(payload.get("fields") or {})
    field_reviews = dict(payload.get("field_reviews") or {})
    try:
        evidence_document = t.store.read("evidence_documents", case_id=case_id, id=document_id)
    except NotFound:
        evidence_document = {}
    profile = str(((evidence_document or {}).get("metadata") or {}).get("profile") or "")
    row_type = (
        "transaction" if profile == "bank_statement"
        else "line_item" if profile == "invoice"
        else "transaction" if body.row_id.startswith("transaction_") else "line_item"
    )
    for field_name, raw in list(field_reviews.items()):
        if not isinstance(raw, dict):
            continue
        status = raw.get("status") or "needs_review"
        if (
            status in {"missing", "unreviewed", "needs_review"}
            and profile
            and is_optional_blank_field(
                profile=profile,
                row_type=row_type,
                field_name=str(field_name),
                value=fields.get(field_name),
                issues=list(raw.get("validation_issues") or []),
            )
        ):
            field_reviews[field_name] = {
                **raw,
                "status": "excluded",
                "validation_issues": [],
            }
    payload["field_reviews"] = field_reviews
    if body.field_name not in fields or body.field_name not in field_reviews:
        raise HTTPException(status_code=422, detail="field evidence mapping is unavailable")
    selected_field = dict(field_reviews[body.field_name])
    selected_evidence_ids = list(selected_field.get("evidence_ids") or [])
    if body.evidence_id is not None and body.evidence_id not in selected_evidence_ids:
        raise HTTPException(status_code=422, detail="evidence_id does not belong to the selected field")
    if body.action == "correct" and body.evidence_id is None:
        raise HTTPException(status_code=422, detail="evidence_id is required for a correction")
    before_value = fields[body.field_name]
    after_value = before_value
    if body.action == "correct":
        if _contains_float(body.corrected_value):
            raise HTTPException(status_code=422, detail="corrected financial values must use decimal text")
        if body.corrected_value is None:
            raise HTTPException(status_code=422, detail="corrected_value cannot be null")
        after_value = body.corrected_value
        fields[body.field_name] = after_value
        payload["fields"] = fields
        money_fields = dict(payload.get("money_fields") or {})
        if body.field_name in money_fields:
            if not isinstance(after_value, (str, int)):
                raise HTTPException(status_code=422, detail="money corrections must be decimal text")
            from decimal import Decimal, InvalidOperation  # noqa: PLC0415
            try:
                amount = format(Decimal(str(after_value)), "f")
            except (InvalidOperation, ValueError) as exc:
                raise HTTPException(status_code=422, detail="money correction is not decimal text") from exc
            money_fields[body.field_name] = {
                **dict(money_fields[body.field_name]), "amount": amount,
            }
            payload["money_fields"] = money_fields
        selected_field["current_value"] = after_value
        selected_field["status"] = "accepted"
    else:
        selected_field["status"] = {
            "accept": "accepted", "reject": "rejected", "defer": "needs_review"
        }[body.action]
        after_value = selected_field["status"]
    field_reviews[body.field_name] = selected_field
    payload["field_reviews"] = field_reviews
    payload["review_state"] = _row_review_state(field_reviews)

    event_id = "review-" + hashlib.sha256(
        f"{case_id}|{event_key}".encode()
    ).hexdigest()[:24]
    event = DocumentReviewDecision(
        event_id=event_id,
        document_id=document_id,
        row_id=body.row_id,
        action=body.action,
        reviewer_id=reviewer_id,
        reason=body.reason,
        source_version=current_version,
        idempotency_key=event_key,
        field_name=body.field_name,
        evidence_id=body.evidence_id,
        before_value=before_value,
        after_value=after_value,
    ).to_dict()
    event.update({"by_entity": "human", "by_user_id": reviewer_id})
    if not t.store.create_document_review_event(
        case_id=case_id, record=event, by_entity="human"
    ):
        return {"row": t.store.read("canonical_rows", case_id=case_id, id=body.row_id),
                "event": t.store.read("document_review_events", case_id=case_id, id=event_id),
                "idempotent": True}

    payload["review_version"] = current_version + 1
    updated_row = {**row_record, "payload": payload}
    t.store.write("canonical_rows", updated_row, case_id=case_id,
                  id=body.row_id, by_entity="human")
    if body.evidence_id:
        try:
            evidence = t.store.read("evidence_items", case_id=case_id, id=body.evidence_id)
            if evidence.get("document_id") == document_id:
                evidence_payload = dict(evidence.get("payload") or {})
                evidence_payload["review_state"] = payload["review_state"]
                t.store.write("evidence_items", {**evidence, "payload": evidence_payload},
                              case_id=case_id, id=body.evidence_id, by_entity="human")
        except NotFound:
            pass
    if body.action == "correct":
        _project_corrected_row(t, case_id, document_id, body.row_id, fields)
    return {"row": updated_row, "event": event, "idempotent": False}


@router.get("/cases/{case_id}/documents/{document_id}/export")
def export_document(case_id: str, document_id: str, t: Tenant = TenantDep):
    """Return a CSV projection of this document's current canonical rows."""
    require_case(t, case_id)
    source = _source(t, case_id, document_id)
    rows = _document_rows(t, case_id, document_id)
    field_names = sorted({
        field_name for row in rows for field_name in (row.get("payload") or {}).get("fields", {})
    })
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=["row_id", "document_id", *field_names])
    writer.writeheader()
    for row in rows:
        payload = row.get("payload") or {}
        values = payload.get("fields") or {}
        writer.writerow({"row_id": row.get("row_id"), "document_id": document_id,
                         **{name: _csv_value(values.get(name)) for name in field_names}})
    filename = (str(source.get("filename") or "document").rsplit(".", 1)[0] + "-openclose.csv")
    return {"filename": filename, "csv": output.getvalue(), "row_count": len(rows)}


def _csv_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)
