"""Agent/accountant view boundary.

Reconciliation code may read authoritative values internally. The model view
receives identifiers, dates, labels, and categorical tool outcomes instead of
source amounts, sums, deltas, or full numeric columns.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
import re
from typing import Any, Mapping


_NUMERIC_KEYS = frozenset({
    "amount", "sum", "delta", "target", "lhs_total", "rhs_total", "total",
    "credit", "debit", "balance", "price", "fee", "tax", "gross", "net",
    "quantity", "value", "arithmetic-done", "arithmetic_done",
    "delta_range", "space_nearest", "max_days_before", "max_days_after",
    "batch_size", "strike",
})
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:[T ].*)?$")


def _numeric_key(key: str) -> bool:
    lowered = key.lower().replace("-", "_")
    normalized = {item.replace("-", "_") for item in _NUMERIC_KEYS}
    return lowered in normalized or any(
        token in lowered for token in ("amount", "balance", "total", "debit", "credit", "fee", "tax")
    )


def _redacted_numeric(value: Any) -> dict[str, Any]:
    return {"present": value is not None, "kind": "numeric", "authority": "code_only"}


def _looks_numeric(value: Any) -> bool:
    if isinstance(value, bool) or value is None:
        return False
    if isinstance(value, (int, float, Decimal)):
        return True
    if not isinstance(value, str) or _ISO_DATE.match(value.strip()):
        return False
    text = value.strip().replace(",", "")
    if not text:
        return False
    try:
        Decimal(text)
    except InvalidOperation:
        return False
    return True


def _redact_columns(value: Mapping[str, Any]) -> dict[str, Any]:
    """Redact values even when a workbook header is not money-shaped.

    Spreadsheet headers are user-controlled (for example, VISA or Net sales),
    so key-name heuristics alone cannot protect numeric cell values. Dates and
    descriptive text remain useful context; numeric cell authority does not.
    """
    return {
        str(name): _redacted_numeric(item) if _looks_numeric(item)
        else redact_for_agent(item, key=str(name))
        for name, item in value.items()
    }


def redact_for_agent(value: Any, *, key: str = "") -> Any:
    """Remove authoritative numeric values while retaining useful structure."""

    if key.lower().replace("-", "_") in {"columns", "canonical_columns", "fields"}:
        if isinstance(value, Mapping):
            return _redact_columns(value)
    if _numeric_key(key):
        return _redacted_numeric(value)
    if isinstance(value, Mapping):
        return {str(k): redact_for_agent(v, key=str(k)) for k, v in value.items()}
    if isinstance(value, list):
        return [redact_for_agent(item, key=key) for item in value]
    if isinstance(value, tuple):
        return [redact_for_agent(item, key=key) for item in value]
    return value


def tool_result_for_agent(tool_name: str, result: Mapping[str, Any]) -> dict[str, Any]:
    """Return the model-visible result for one mediated tool call."""

    if not isinstance(result, Mapping):
        return {"error": "tool returned a non-object result"}
    if any(key in result for key in ("error", "refused")):
        return redact_for_agent(dict(result))
    if tool_name == "test-sum":
        within = bool(result.get("within"))
        return {
            "within_tolerance": within,
            "comparison": "exact" if result.get("delta") == 0 else ("within_tolerance" if within else "outside_tolerance"),
            "authority": "code_only",
        }
    if tool_name == "make-match":
        out = {key: value for key, value in result.items() if key not in {"arithmetic-done", "arithmetic_done"}}
        if "id" in out:
            out["validated_by_code"] = True
        return redact_for_agent(out)
    return redact_for_agent(dict(result))


def payload_for_agent(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Redact a batch or orchestration payload before model serialization."""

    return redact_for_agent(dict(payload))
