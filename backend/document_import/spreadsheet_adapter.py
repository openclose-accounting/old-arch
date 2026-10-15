"""Project the live tax spreadsheet row shape into canonical evidence rows."""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Mapping

from contracts.evidence import (
    CanonicalRow,
    ContractError,
    EvidenceDocument,
    EvidenceItem,
    Money,
    SourceLocator,
)


_MONEY_HINTS = (
    "amount",
    "balance",
    "credit",
    "debit",
    "gross",
    "net",
    "total",
    "tax",
    "fee",
    "value",
)


def _legacy_safe_value(value: Any, *, path: str, issues: list[str]) -> Any:
    """Normalize legacy P1 floats once, while making the loss visible."""

    if isinstance(value, float):
        issues.append(f"legacy_float_normalized:{path}")
        return Decimal(str(value))
    return value


class SpreadsheetImportSkill:
    """Adapt existing `case_all_transactions` rows without replacing their owner."""

    def from_tax_row(
        self,
        *,
        document: EvidenceDocument,
        row: Mapping[str, Any],
        currency: str | None = None,
    ) -> tuple[CanonicalRow, tuple[EvidenceItem, ...]]:
        """Map one existing P1 row and its available source-cell evidence."""
        if document.source_type != "spreadsheet":
            raise ContractError("spreadsheet adapter requires a spreadsheet document")
        file_id = str(row.get("file_id") or document.document_id)
        sheet = str(row.get("sheet") or "")
        source_row = row.get("source_row")
        if not sheet or not isinstance(source_row, int):
            raise ContractError("tax row requires sheet and integer source_row")

        issues: list[str] = []
        fields: dict[str, Any] = {}
        money_fields: dict[str, Money] = {}
        evidence: list[EvidenceItem] = []
        locators: list[SourceLocator] = []
        field_reviews: dict[str, dict[str, Any]] = {}
        cell_addrs = row.get("cell_addrs") or {}
        legacy_columns = row.get("columns") or {}
        exact_columns = row.get("canonical_columns") or legacy_columns
        for field_name, value_source in exact_columns.items():
            name = str(field_name)
            raw_value = legacy_columns.get(field_name)
            value = _legacy_safe_value(value_source, path=name, issues=issues)
            fields[name] = value
            cell = cell_addrs.get(name)
            if cell:
                locator = SourceLocator(
                    source_type="spreadsheet",
                    document_id=document.document_id,
                    sheet=sheet,
                    row=source_row,
                    cell=str(cell),
                )
                evidence_id = f"{document.document_id}:{sheet}:{cell}"
                evidence.append(
                    EvidenceItem(
                        evidence_id=evidence_id,
                        document_id=document.document_id,
                        locator=locator,
                        raw_text=None if raw_value is None else str(raw_value),
                        normalized_value=value,
                    )
                )
                locators.append(locator)
                field_evidence_ids = [evidence_id]
            else:
                field_evidence_ids = []
            field_reviews[name] = {
                "field_name": name,
                "current_value": value,
                "raw_text": None if raw_value is None else str(raw_value),
                "evidence_ids": field_evidence_ids,
                "confidence": None,
                "validation_issues": [],
                "status": "needs_review" if value is None else "unreviewed",
            }
            if currency and isinstance(value, (Decimal, int)) and any(
                hint in name.lower() for hint in _MONEY_HINTS
            ):
                money_fields[name] = Money.from_value(value, currency)

        return (
            CanonicalRow(
                row_id=str(row.get("transaction_id") or f"{file_id}:{sheet}:{source_row}"),
                document_id=document.document_id,
                fields=fields,
                money_fields=money_fields,
                source_locators=tuple(locators),
                evidence_ids=tuple(item.evidence_id for item in evidence),
                field_reviews=field_reviews,
                processing_run_id=document.processing_run_id,
                validation_issues=tuple(issues),
                review_state="unreviewed",
            ),
            tuple(evidence),
        )
