"""Adapt Stackifier's reviewed result into OpenClose canonical evidence.

Stackifier remains an independent source repository.  This adapter consumes its
server-owned result/evidence shape and delegates PDF processing back to the
existing Stackifier processor when an explicit checkout path is configured.
OpenClose owns the canonical rows after this boundary.
"""

from __future__ import annotations

import hashlib
import importlib
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Mapping, Protocol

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


@dataclass(frozen=True)
class StackifierImportResult:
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
    def load_source_document(self, source_document_id: str) -> Any | None: ...

    def save_source_document(self, source: Any) -> Any: ...

    def load_evidence_set(self, evidence_set_id: str) -> list[Any] | None: ...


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
    locator = SourceLocator(
        source_type="pdf",
        document_id=document.document_id,
        page=int(page),
        bbox=tuple(float(value) for value in bbox) if bbox is not None else None,
        token_ids=tuple(str(value) for value in (raw.get("token_ids") or ())),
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


def _row(document: EvidenceDocument, raw: Mapping[str, Any], evidence: Mapping[str, EvidenceItem]) -> CanonicalRow:
    row_id = str(raw.get("row_id") or "")
    if not row_id:
        raise StackifierImportError("Stackifier row is missing row_id")
    fields: dict[str, Any] = {}
    money_fields: dict[str, Money] = {}
    evidence_ids: list[str] = []
    issues = list(raw.get("issues") or [])
    locators: list[SourceLocator] = []
    for field_name, raw_field in (raw.get("fields") or {}).items():
        field = _as_mapping(raw_field, f"rows[{row_id}].fields.{field_name}")
        value = _normalised_field_value(field, path=f"rows[{row_id}].fields.{field_name}")
        currency = field.get("currency")
        if currency is not None and value is not None:
            money_fields[str(field_name)] = Money.from_value(value, str(currency))
        fields[str(field_name)] = value
        issues.extend(str(issue) for issue in (field.get("issues") or []))
        for evidence_id in field.get("evidence_ids") or []:
            evidence_id = str(evidence_id)
            if evidence_id not in evidence:
                raise StackifierImportError(
                    f"row {row_id} references missing Stackifier evidence {evidence_id}"
                )
            evidence_ids.append(evidence_id)
            locators.append(evidence[evidence_id].locator)

    return CanonicalRow(
        row_id=row_id,
        document_id=document.document_id,
        fields=fields,
        money_fields=money_fields,
        source_locators=tuple(dict.fromkeys(locators)),
        evidence_ids=tuple(dict.fromkeys(evidence_ids)),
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
