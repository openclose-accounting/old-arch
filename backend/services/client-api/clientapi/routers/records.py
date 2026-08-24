"""records.py — individual records the overlays resolve a Reference into.

Mirrors `frontend/lib/api/records.ts`. Transactions and the audit trail sit in
one module because they are the same thing from the UI's side: "show me the
record behind this chip".
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Response

from ..deps import Tenant, TenantDep, require_case

router = APIRouter(tags=["records"])


@router.get("/cases/{case_id}/transactions/{transaction_id}")
def get_transaction(
    case_id: str, transaction_id: str, response: Response, t: Tenant = TenantDep
):
    """One transaction plus the notes appended to it.

    `measure` comes back null on every row today — `file_profiles.columns[]` is
    what assigns it and that is not built (`dashboard.md` `P-01`). Returned as
    null rather than omitted: the column exists and is genuinely unknown, which
    is a different statement than "this record has no measure".
    """
    require_case(t, case_id)
    row = t.read.get_transaction(case_id, transaction_id)
    if row is None:
        response.status_code = 404
        return {"detail": f"no such transaction: {transaction_id!r}"}
    return row


@router.get("/cases/{case_id}/transactions")
def list_transactions(
    case_id: str, source_file_name: str | None = None, t: Tenant = TenantDep
):
    """Every transaction, optionally narrowed to one file — the Case Data view's
    transaction list. `source_file_name` rather than `file_id`: `case_all_transactions`
    carries the raw filename (see `list_transactions`'s docstring), which is what
    `file_profiles.filename` already gives the caller — no lookup needed.
    """
    require_case(t, case_id)
    return {"transactions": t.read.list_transactions(case_id, source_file_name)}


@router.get("/cases/{case_id}/audit")
def audit_trail(
    case_id: str,
    ref_type: str | None = None,
    ref_id: str | None = None,
    t: Tenant = TenantDep,
):
    """The `audit_trail` view, optionally narrowed to one record.

    `database.md` decides there is no separate audit event log: every record
    already carries `created_at` + `by_entity` and is append-only, so the trail is
    a union view over those columns. This reads it and adds nothing.
    """
    if (ref_type is None) != (ref_id is None):
        raise HTTPException(
            status_code=422,
            detail="ref_type and ref_id must be given together",
        )
    require_case(t, case_id)
    return {"entries": t.read.audit_trail(case_id, ref_type, ref_id)}
