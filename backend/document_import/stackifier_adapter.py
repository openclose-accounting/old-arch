"""Adapt Stackifier's reviewed result into OpenClose canonical evidence.

Stackifier remains an independent source repository.  This adapter consumes its
server-owned result/evidence shape and delegates PDF processing back to the
existing Stackifier processor when an explicit checkout path is configured.
OpenClose owns the canonical rows after this boundary.
"""

from __future__ import annotations

import hashlib
import importlib
from math import isfinite
import sys
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping, Protocol

from contracts.evidence import (
    CanonicalRow,
    ContractError,
    EvidenceDocument,
    EvidenceItem,
    Money,
    SourceLocator,
)


class StackifierImportError(ContractError):
    """Raised when Stackifier output cannot be grounded safely."""


class PDFImportCancelled(BaseException):
    """Stop the import without letting Stackifier translate it into failure."""


_REDUCTO_CONSTRUCTOR_LOCK = threading.Lock()

# Stackifier deliberately keeps optional fields in the canonical result so the
# source shape is preserved.  They should not, however, become human review
# work when the source document legitimately leaves them blank.  These are the
# minimum fields needed to identify and reconcile the two supported document
# profiles; profile-specific additions can remain visible without blocking the
# review queue.
_REQUIRED_ROW_FIELDS_BY_PROFILE: dict[str, dict[str, set[str]]] = {
    "bank_statement": {
        "transaction": {"date", "description", "balance"},
    },
    "invoice": {
        "line_item": {"description", "line_total"},
    },
}


def is_optional_blank_field(
    *,
    profile: str,
    row_type: str,
    field_name: str,
    value: Any,
    issues: list[str] | tuple[str, ...] | None,
) -> bool:
    """Return whether a blank provider field is outside review scope."""
    if value is not None:
        return False
    required_fields = _REQUIRED_ROW_FIELDS_BY_PROFILE.get(profile, {}).get(row_type)
    if required_fields is None or field_name in required_fields:
        return False
    field_issues = {str(issue) for issue in (issues or ())}
    return not field_issues or field_issues == {"value_missing"}


@contextmanager
def _bounded_reducto_client(
    engine: str,
    *,
    cancel_check: Callable[[], bool] | None = None,
) -> Iterator[None]:
    """Give the foreign Reducto SDK a bounded timeout without editing Stackifier.

    Stackifier's reference extractor constructs ``Reducto(api_key=...)``
    internally and the SDK default read timeout is one hour. OpenClose owns
    this integration boundary, so temporarily supply our safety limit while
    Stackifier runs. The lock prevents concurrent provider calls from racing
    while the SDK constructor is wrapped.
    """
    if engine != "reducto":
        yield
        return
    try:
        import reducto  # type: ignore[import-untyped]
    except ImportError:
        yield
        return

    from contracts.config import REDUCTO_TIMEOUT_SECONDS

    original_constructor = reducto.Reducto

    def guard(call):
        def guarded(*args, **kwargs):
            if cancel_check is not None and cancel_check():
                raise PDFImportCancelled("PDF import canceled")
            result = call(*args, **kwargs)
            if cancel_check is not None and cancel_check():
                raise PDFImportCancelled("PDF import canceled")
            return result
        return guarded

    class BoundedReducto(original_constructor):
        def __init__(self, *args, **kwargs):
            kwargs.setdefault("timeout", REDUCTO_TIMEOUT_SECONDS)
            kwargs.setdefault("max_retries", 0)
            super().__init__(*args, **kwargs)
            self.upload = guard(self.upload)
            for endpoint_name in ("parse", "extract"):
                endpoint = getattr(self, endpoint_name, None)
                run = getattr(endpoint, "run", None)
                if callable(run):
                    endpoint.run = guard(run)

    with _REDUCTO_CONSTRUCTOR_LOCK:
        reducto.Reducto = BoundedReducto
        try:
            yield
        finally:
            reducto.Reducto = original_constructor


@dataclass(frozen=True)
class StackifierImportResult:
    """Stackifier's review result translated to OpenClose evidence contracts."""

    document: EvidenceDocument
    evidence: tuple[EvidenceItem, ...]
    rows: tuple[CanonicalRow, ...]
    status: str
    validation_issues: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "document": self.document.to_dict(),
            "evidence": [item.to_dict() for item in self.evidence],
            "rows": [row.to_dict() for row in self.rows],
            "status": self.status,
            "validation_issues": list(self.validation_issues),
        }


class StackifierResultStore(Protocol):
    """Minimal persistence surface required by the Stackifier processor."""

    def load_source_document(self, source_document_id: str) -> Any | None:
        """Return the saved source document, or None when it is not present."""
        ...

    def save_source_document(self, source: Any) -> Any:
        """Persist the source document and return the stored representation."""
        ...

    def load_evidence_set(self, evidence_set_id: str) -> list[Any] | None:
        """Return evidence for a saved set, or None when it is not present."""
        ...


def _as_mapping(value: Any, label: str) -> Mapping[str, Any]:
    if isinstance(value, Mapping):
        return value
    if hasattr(value, "model_dump"):
        dumped = value.model_dump(mode="json")
        if isinstance(dumped, Mapping):
            return dumped
    raise StackifierImportError(f"{label} must be a mapping or Pydantic model")


def _normalised_field_value(field: Mapping[str, Any], *, path: str) -> Any:
    value = field.get("normalized_value")
    if isinstance(value, float):
        raise StackifierImportError(f"{path} contains float authority")
    return value


def _evidence_item(document: EvidenceDocument, raw: Mapping[str, Any]) -> EvidenceItem:
    evidence_id = str(raw.get("evidence_id") or "")
    if not evidence_id:
        raise StackifierImportError("Stackifier evidence is missing evidence_id")
    page = raw.get("page_number")
    bbox = raw.get("bbox")
    if page is None:
        raise StackifierImportError(f"Stackifier evidence {evidence_id} is missing page_number")
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        raise StackifierImportError(f"Stackifier evidence {evidence_id} is missing bbox")
    if any(not isinstance(value, (int, float)) or isinstance(value, bool) or not isfinite(value)
           for value in bbox):
        raise StackifierImportError(f"Stackifier evidence {evidence_id} has invalid bbox")
    if raw.get("page_width_px") is None or raw.get("page_height_px") is None:
        raise StackifierImportError(f"Stackifier evidence {evidence_id} is missing page dimensions")
    locator = SourceLocator(
        source_type="pdf",
        document_id=document.document_id,
        page=int(page),
        bbox=tuple(float(value) for value in bbox) if bbox is not None else None,
        token_ids=tuple(str(value) for value in (raw.get("token_ids") or ())),
        coordinate_space="pixels" if bbox is not None else None,
        page_width=float(raw["page_width_px"]) if raw.get("page_width_px") else None,
        page_height=float(raw["page_height_px"]) if raw.get("page_height_px") else None,
        rotation=round(float(raw.get("rotation_degrees") or 0))
        if raw.get("rotation_degrees") is not None else None,
    )
    return EvidenceItem(
        evidence_id=evidence_id,
        document_id=document.document_id,
        locator=locator,
        raw_text=raw.get("text"),
        normalized_value=raw.get("normalized_value"),
        confidence=(str(raw.get("ocr_confidence")) if raw.get("ocr_confidence") is not None else None),
        review_state="needs_review" if raw.get("needs_review") else "unreviewed",
    )


def _optional_blank_field(
    document: EvidenceDocument,
    raw_row: Mapping[str, Any],
    field_name: str,
    value: Any,
    field: Mapping[str, Any],
) -> bool:
    """Return whether a blank field is intentionally outside review scope.

    Blank debit/credit sides, invoice discounts, and similar fields are still
    retained in ``CanonicalRow.fields``.  They are excluded only when the
    document profile explicitly defines them as optional and the provider gave
    no issue other than ``value_missing``.  A blank required field, or a blank
    field with any other provider issue, remains reviewable.
    """
    if value is not None:
        return False
    return is_optional_blank_field(
        profile=str((document.metadata or {}).get("profile") or ""),
        row_type=str(raw_row.get("type") or ""),
        field_name=field_name,
        value=value,
        issues=field.get("issues") or [],
    )
def _row(document: EvidenceDocument, raw: Mapping[str, Any], evidence: Mapping[str, EvidenceItem]) -> CanonicalRow:
    row_id = str(raw.get("row_id") or "")
    if not row_id:
        raise StackifierImportError("Stackifier row is missing row_id")
    fields: dict[str, Any] = {}
    money_fields: dict[str, Money] = {}
    evidence_ids: list[str] = []
    field_reviews: dict[str, dict[str, Any]] = {}
    issues = list(raw.get("issues") or [])
    locators: list[SourceLocator] = []
    for field_name, raw_field in (raw.get("fields") or {}).items():
        field = _as_mapping(raw_field, f"rows[{row_id}].fields.{field_name}")
        value = _normalised_field_value(field, path=f"rows[{row_id}].fields.{field_name}")
        optional_blank = _optional_blank_field(document, raw, str(field_name), value, field)
        currency = field.get("currency")
        if currency is not None and value is not None:
            money_fields[str(field_name)] = Money.from_value(value, str(currency))
        fields[str(field_name)] = value
        field_issues = [] if optional_blank else [str(issue) for issue in (field.get("issues") or [])]
        issues.extend(field_issues)
        field_evidence_ids: list[str] = []
        for evidence_id in field.get("evidence_ids") or []:
            evidence_id = str(evidence_id)
            if evidence_id not in evidence:
                raise StackifierImportError(
                    f"row {row_id} references missing Stackifier evidence {evidence_id}"
                )
            evidence_ids.append(evidence_id)
            field_evidence_ids.append(evidence_id)
            locators.append(evidence[evidence_id].locator)
        field_reviews[str(field_name)] = {
            "field_name": str(field_name),
            "current_value": value,
            "raw_text": field.get("raw_text"),
            "evidence_ids": list(dict.fromkeys(field_evidence_ids)),
            "confidence": field.get("confidence"),
            "validation_issues": list(dict.fromkeys(field_issues)),
            # Provider output often labels an intentionally blank optional
            # column as ``missing``.  That label must not leak into the
            # accountant queue: the profile already establishes that the
            # field is optional, and the blank remains visible in the row.
            "status": "excluded" if optional_blank else str(
                field.get("status") or ("missing" if value is None else "needs_review")
            ),
        }

    return CanonicalRow(
        row_id=row_id,
        document_id=document.document_id,
        fields=fields,
        money_fields=money_fields,
        source_locators=tuple(dict.fromkeys(locators)),
        evidence_ids=tuple(dict.fromkeys(evidence_ids)),
        field_reviews=field_reviews,
        processing_run_id=document.processing_run_id,
        validation_issues=tuple(dict.fromkeys(issues)),
        review_state="needs_review" if raw.get("status") != "accepted" else "accepted",
    )


def adapt_stackifier_result(
    document: EvidenceDocument,
    result: Mapping[str, Any] | Any,
    evidence_set: list[Mapping[str, Any]] | list[Any] | None = None,
) -> StackifierImportResult:
    """Convert one Stackifier result and evidence set without inventing values."""

    payload = _as_mapping(result, "Stackifier result")
    if isinstance(payload.get("result"), Mapping):
        payload = _as_mapping(payload["result"], "Stackifier result.result")
    raw_evidence = evidence_set if evidence_set is not None else payload.get("evidence")
    if raw_evidence is None:
        raise StackifierImportError("Stackifier result has no evidence set")
    items = tuple(_evidence_item(document, _as_mapping(item, "Stackifier evidence")) for item in raw_evidence)
    evidence = {item.evidence_id: item for item in items}
    rows = tuple(_row(document, _as_mapping(item, "Stackifier row"), evidence) for item in (payload.get("rows") or []))
    return StackifierImportResult(
        document=document,
        evidence=items,
        rows=rows,
        status=str(payload.get("status") or "needs_review"),
        validation_issues=tuple(str(issue) for issue in ((payload.get("validation") or {}).get("issues") or [])),
    )


@contextmanager
def _stackifier_import_path(root: Path) -> Iterator[None]:
    root = root.resolve()
    if not (root / "stackifier").is_dir():
        raise StackifierImportError(f"Stackifier checkout has no stackifier package: {root}")
    path = str(root)
    sys.path.insert(0, path)
    try:
        yield
    finally:
        try:
            sys.path.remove(path)
        except ValueError:
            pass


class StackifierDocumentImportSkill:
    """The one OpenClose entry point for Stackifier document processing."""

    def from_result(
        self,
        *,
        document: EvidenceDocument,
        result: Mapping[str, Any] | Any,
        evidence_set: list[Mapping[str, Any]] | list[Any] | None = None,
    ) -> StackifierImportResult:
        """Validate and adapt one persisted PDF result and its evidence set."""
        if document.source_type != "pdf":
            raise StackifierImportError("Stackifier adapter accepts PDF documents only")
        return adapt_stackifier_result(document, result, evidence_set)

    def process_pdf(
        self,
        *,
        pdf_path: str | Path,
        document: EvidenceDocument,
        profile: str,
        stackifier_root: str | Path,
        stackifier_store: StackifierResultStore,
        engine: str = "deterministic",
        idempotency_key: str | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> StackifierImportResult:
        """Run the existing Stackifier processor, then adapt its persisted result."""

        path = Path(pdf_path)
        if not path.is_file():
            raise StackifierImportError(f"PDF does not exist: {path}")
        if hashlib.sha256(path.read_bytes()).hexdigest() != document.content_hash:
            raise StackifierImportError("PDF content hash does not match immutable document")
        with _stackifier_import_path(Path(stackifier_root)):
            processing = importlib.import_module("stackifier.processing")
            try:
                extraction_models = importlib.import_module("stackifier.extraction_models")
                source = extraction_models.SourceDocument(
                    source_document_id=document.document_id,
                    batch_id=str(document.metadata.get("batch_id") or document.document_id),
                    original_name=document.filename,
                    sha256=document.content_hash,
                    storage_key=document.immutable_source,
                    page_count=int(document.metadata.get("page_count") or 1),
                    created_at=document.metadata.get("created_at") or datetime.now(timezone.utc).isoformat(),
                )
                if stackifier_store.load_source_document(document.document_id) is None:
                    stackifier_store.save_source_document(source)
                with _bounded_reducto_client(engine, cancel_check=cancel_check):
                    outcome = processing.process_document(
                        path,
                        source,
                        profile,
                        stackifier_store,
                        engine=engine,
                        idempotency_key=idempotency_key,
                    )
            except Exception as exc:  # translate the foreign boundary once
                raise StackifierImportError(f"Stackifier processing failed: {exc}") from exc
            result = outcome.result.model_dump(mode="json")
            raw_evidence = stackifier_store.load_evidence_set(outcome.result.evidence_set_id)
        return self.from_result(document=document, result=result, evidence_set=raw_evidence)
