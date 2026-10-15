"""Shared evidence and workflow contracts for the OpenClose boundary.

The existing tax pipeline remains the source of truth for spreadsheet
reconciliation.  These small primitives give spreadsheet and document imports
one vocabulary without forcing either importer to know about the other.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from math import isfinite
from typing import Any, Literal, Mapping, Sequence


class ContractError(ValueError):
    """Raised when a canonical contract would lose evidence or precision."""


SourceType = Literal["spreadsheet", "pdf"]
ReviewState = Literal["unreviewed", "needs_review", "accepted", "rejected"]
JobStatus = Literal[
    "queued",
    "claimed",
    "running",
    "waiting_for_user",
    "succeeded",
    "retryable_failure",
    "terminal_failure",
    "canceled",
]


def _reject_floats(value: Any, *, path: str = "value") -> None:
    """Reject floats anywhere in authoritative values."""

    if isinstance(value, float):
        raise ContractError(f"{path} cannot contain floating-point authority")
    if isinstance(value, Mapping):
        for key, item in value.items():
            _reject_floats(item, path=f"{path}.{key}")
    elif isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        for index, item in enumerate(value):
            _reject_floats(item, path=f"{path}[{index}]")


def _json_value(value: Any) -> Any:
    """Convert exact domain values into JSON-safe values without rounding."""

    if isinstance(value, Money):
        return value.to_dict()
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, Mapping):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_json_value(item) for item in value]
    if isinstance(value, list):
        return [_json_value(item) for item in value]
    return value


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class Money:
    """An exact monetary value represented by decimal text and ISO currency."""

    amount: Decimal
    currency: str

    def __post_init__(self) -> None:
        if not self.currency or self.currency != self.currency.upper() or len(self.currency) != 3:
            raise ContractError("currency must be a three-letter uppercase code")
        if not self.amount.is_finite():
            raise ContractError("money amount must be finite")

    @classmethod
    def from_value(cls, value: Any, currency: str) -> "Money":
        """Parse decimal text without accepting float or null authority."""
        if isinstance(value, float):
            raise ContractError("money cannot be created from float authority")
        if value is None:
            raise ContractError("money value cannot be null")
        try:
            amount = value if isinstance(value, Decimal) else Decimal(str(value))
        except (InvalidOperation, ValueError) as exc:
            raise ContractError(f"invalid money value: {value!r}") from exc
        return cls(amount=amount, currency=currency)

    @property
    def decimal_text(self) -> str:
        """Return the exact amount without scientific notation."""
        return format(self.amount, "f")

    def to_dict(self) -> dict[str, str]:
        return {"amount": self.decimal_text, "currency": self.currency}


@dataclass(frozen=True)
class SourceLocator:
    """A stable pointer into a spreadsheet or PDF source."""

    source_type: SourceType
    document_id: str
    sheet: str | None = None
    row: int | None = None
    cell: str | None = None
    page: int | None = None
    token_ids: tuple[str, ...] = ()
    bbox: tuple[float, float, float, float] | None = None
    coordinate_space: str | None = None
    page_width: float | None = None
    page_height: float | None = None
    rotation: int | None = None

    def __post_init__(self) -> None:
        if not self.document_id:
            raise ContractError("source locator requires document_id")
        if self.source_type == "spreadsheet" and not (self.sheet or self.cell):
            raise ContractError("spreadsheet locator requires sheet or cell")
        if self.source_type == "pdf" and self.page is None:
            raise ContractError("pdf locator requires page")
        if self.row is not None and self.row < 1:
            raise ContractError("source row must be positive")
        if self.page is not None and self.page < 1:
            raise ContractError("source page must be positive")
        if self.bbox is not None and len(self.bbox) != 4:
            raise ContractError("bbox must contain four coordinates")
        if self.bbox is not None:
            if any(value < 0 for value in self.bbox):
                raise ContractError("bbox coordinates cannot be negative")
            if any(not isfinite(value) for value in self.bbox):
                raise ContractError("bbox coordinates must be finite")
            x0, y0, x1, y1 = self.bbox
            if x1 <= x0 or y1 <= y0:
                raise ContractError("bbox must have positive width and height")
            if self.page_width is not None and x1 > self.page_width:
                raise ContractError("bbox must fit within page width")
            if self.page_height is not None and y1 > self.page_height:
                raise ContractError("bbox must fit within page height")
        if self.page_width is not None and (self.page_width <= 0 or not isfinite(self.page_width)):
            raise ContractError("page width must be positive")
        if self.page_height is not None and (self.page_height <= 0 or not isfinite(self.page_height)):
            raise ContractError("page height must be positive")
        if self.rotation is not None and self.rotation % 90 != 0:
            raise ContractError("page rotation must be a multiple of 90 degrees")

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_type": self.source_type,
            "document_id": self.document_id,
            "sheet": self.sheet,
            "row": self.row,
            "cell": self.cell,
            "page": self.page,
            "token_ids": list(self.token_ids),
            "bbox": list(self.bbox) if self.bbox is not None else None,
            "coordinate_space": self.coordinate_space,
            "page_width": self.page_width,
            "page_height": self.page_height,
            "rotation": self.rotation,
        }


@dataclass(frozen=True)
class EvidenceDocument:
    """Immutable source identity and import status for one uploaded document."""

    document_id: str
    source_type: SourceType
    filename: str
    content_hash: str
    immutable_source: str
    processing_run_id: str
    status: str = "imported"
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.document_id or not self.filename or not self.content_hash:
            raise ContractError("document identity, filename, and content hash are required")
        _reject_floats(self.metadata, path="metadata")

    def to_dict(self) -> dict[str, Any]:
        return {
            "document_id": self.document_id,
            "source_type": self.source_type,
            "filename": self.filename,
            "content_hash": self.content_hash,
            "immutable_source": self.immutable_source,
            "processing_run_id": self.processing_run_id,
            "status": self.status,
            "metadata": _json_value(self.metadata),
        }


@dataclass(frozen=True)
class EvidenceItem:
    """One extracted value linked to a page, cell, or row in its source."""

    evidence_id: str
    document_id: str
    locator: SourceLocator
    raw_text: str | None = None
    normalized_value: Any = None
    confidence: str | None = None
    review_state: ReviewState = "unreviewed"

    def __post_init__(self) -> None:
        if not self.evidence_id or self.document_id != self.locator.document_id:
            raise ContractError("evidence identity and locator document must agree")
        _reject_floats(self.normalized_value, path="normalized_value")

    def to_dict(self) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "document_id": self.document_id,
            "locator": self.locator.to_dict(),
            "raw_text": self.raw_text,
            "normalized_value": _json_value(self.normalized_value),
            "confidence": self.confidence,
            "review_state": self.review_state,
        }


@dataclass(frozen=True)
class CanonicalRow:
    """A typed source row with exact money, provenance, and review state."""

    row_id: str
    document_id: str
    fields: Mapping[str, Any]
    money_fields: Mapping[str, Money] = field(default_factory=dict)
    source_locators: tuple[SourceLocator, ...] = ()
    evidence_ids: tuple[str, ...] = ()
    field_reviews: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    processing_run_id: str = ""
    validation_issues: tuple[str, ...] = ()
    review_state: ReviewState = "unreviewed"

    def __post_init__(self) -> None:
        if not self.row_id or not self.document_id:
            raise ContractError("canonical rows require row_id and document_id")
        _reject_floats(self.fields, path="fields")
        _reject_floats(self.field_reviews, path="field_reviews")
        for locator in self.source_locators:
            if locator.document_id != self.document_id:
                raise ContractError("row locator points to another document")

    def to_dict(self) -> dict[str, Any]:
        return {
            "row_id": self.row_id,
            "document_id": self.document_id,
            "fields": _json_value(self.fields),
            "money_fields": {key: value.to_dict() for key, value in self.money_fields.items()},
            "source_locators": [locator.to_dict() for locator in self.source_locators],
            "evidence_ids": list(self.evidence_ids),
            "field_reviews": _json_value(self.field_reviews),
            "processing_run_id": self.processing_run_id,
            "validation_issues": list(self.validation_issues),
            "review_state": self.review_state,
        }


@dataclass(frozen=True)
class ReviewDecision:
    """One review action tied to a row version and reviewer."""

    decision_id: str
    row_id: str
    action: Literal["accept", "reject", "correct", "defer"]
    reviewer_id: str
    reason: str
    source_version: int
    created_at: str = field(default_factory=_now)


@dataclass(frozen=True)
class DocumentReviewDecision:
    """One append-only human decision on a canonical document row.

    The original evidence remains immutable. A correction changes the current
    canonical projection and records this event, so reviewers can see both the
    before and after values without treating the model output as history.
    """

    event_id: str
    document_id: str
    row_id: str
    action: Literal["accept", "reject", "correct", "defer"]
    reviewer_id: str
    reason: str
    source_version: int
    idempotency_key: str
    field_name: str | None = None
    evidence_id: str | None = None
    before_value: Any = None
    after_value: Any = None
    created_at: str = field(default_factory=_now)

    def __post_init__(self) -> None:
        if not self.event_id or not self.document_id or not self.row_id:
            raise ContractError("document review events require document and row identity")
        if not self.reviewer_id or not self.idempotency_key:
            raise ContractError("document review events require reviewer and idempotency key")
        if self.source_version < 0:
            raise ContractError("source_version cannot be negative")
        _reject_floats(self.before_value, path="before_value")
        _reject_floats(self.after_value, path="after_value")

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "document_id": self.document_id,
            "row_id": self.row_id,
            "action": self.action,
            "reviewer_id": self.reviewer_id,
            "reason": self.reason,
            "source_version": self.source_version,
            "idempotency_key": self.idempotency_key,
            "field_name": self.field_name,
            "evidence_id": self.evidence_id,
            "before_value": _json_value(self.before_value),
            "after_value": _json_value(self.after_value),
            "created_at": self.created_at,
        }


@dataclass(frozen=True)
class WorkflowJob:
    """Durable job state, retry metadata, and idempotency identity."""

    job_id: str
    kind: str
    case_id: str
    status: JobStatus
    phase: str
    attempt_count: int = 0
    lease_owner: str | None = None
    lease_expires_at: str | None = None
    next_retry_at: str | None = None
    error_code: str | None = None
    result_reference: str | None = None
    idempotency_key: str = ""
    parameters: Mapping[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)

    def __post_init__(self) -> None:
        if self.attempt_count < 0:
            raise ContractError("attempt_count cannot be negative")
        if not self.idempotency_key:
            raise ContractError("workflow jobs require an idempotency key")
        _reject_floats(self.parameters, path="parameters")

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "kind": self.kind,
            "case_id": self.case_id,
            "status": self.status,
            "phase": self.phase,
            "attempt_count": self.attempt_count,
            "lease_owner": self.lease_owner,
            "lease_expires_at": self.lease_expires_at,
            "next_retry_at": self.next_retry_at,
            "error_code": self.error_code,
            "result_reference": self.result_reference,
            "idempotency_key": self.idempotency_key,
            "parameters": _json_value(self.parameters),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass(frozen=True)
class SignoffReport:
    """A report summary with gate checks, unresolved rows, and signature state."""

    report_id: str
    case_id: str
    status: Literal["ready", "needs_review", "blocked", "signed"]
    matched_row_count: int
    unresolved_row_count: int
    evidence_document_ids: tuple[str, ...]
    gate_checks: tuple[Mapping[str, Any], ...]
    totals: Mapping[str, Any] = field(default_factory=dict)
    unresolved_items: tuple[Mapping[str, Any], ...] = ()
    review_history: tuple[Mapping[str, Any], ...] = ()
    reviewer_id: str | None = None
    signed_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "report_id": self.report_id,
            "case_id": self.case_id,
            "status": self.status,
            "matched_row_count": self.matched_row_count,
            "unresolved_row_count": self.unresolved_row_count,
            "evidence_document_ids": list(self.evidence_document_ids),
            "gate_checks": [_json_value(item) for item in self.gate_checks],
            "totals": _json_value(self.totals),
            "unresolved_items": [_json_value(item) for item in self.unresolved_items],
            "review_history": [_json_value(item) for item in self.review_history],
            "reviewer_id": self.reviewer_id,
            "signed_at": self.signed_at,
        }
