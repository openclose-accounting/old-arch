"""Build a code-derived, evidence-backed case sign-off report."""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from contracts.evidence import SignoffReport


def build_signoff_report(store, read, *, case_id: str, report_id: str = "signoff-current") -> dict:
    """Compute, persist, and return one report from current evidence and gates."""
    document_ids = store.list_ids("evidence_documents", case_id=case_id)
    row_ids = store.list_ids("canonical_rows", case_id=case_id)
    rows = [store.read("canonical_rows", case_id=case_id, id=row_id) for row_id in row_ids]
    unresolved_rows = sum(
        1 for item in rows
        if (item.get("payload") or {}).get("review_state") != "accepted"
    )
    relationships = (read.get_relationships(case_id) or {}).get("relationships") or []
    matched = sum(int(item.get("matched") or 0) for item in relationships)
    recon_unresolved = sum(
        int((item.get("unmatched") or {}).get("lhs") or 0)
        + int((item.get("unmatched") or {}).get("rhs") or 0)
        for item in relationships
    )
    open_questions = read.list_questions(case_id, status="open")
    unresolved_items = [
        {
            "kind": "canonical_row",
            "row_id": row_id,
            "document_id": item.get("document_id"),
            "review_state": (item.get("payload") or {}).get("review_state"),
            "evidence_ids": (item.get("payload") or {}).get("evidence_ids") or [],
            "validation_issues": (item.get("payload") or {}).get("validation_issues") or [],
        }
        for row_id, item in zip(row_ids, rows)
        if (item.get("payload") or {}).get("review_state") != "accepted"
    ]
    for relationship in relationships:
        unmatched = relationship.get("unmatched") or {}
        if unmatched.get("lhs") or unmatched.get("rhs"):
            unresolved_items.append({
                "kind": "reconciliation_residual",
                "relationship_id": relationship.get("id"),
                "unmatched": unmatched,
            })
    money_totals: dict[str, Decimal] = defaultdict(Decimal)
    for item in rows:
        for field_name, money in ((item.get("payload") or {}).get("money_fields") or {}).items():
            if isinstance(money, dict) and money.get("currency") and money.get("amount") is not None:
                key = f"{field_name}:{money['currency']}"
                money_totals[key] += Decimal(str(money["amount"]))
    gates = [
        {"check": "canonical_evidence", "result": "pass" if document_ids else "skipped",
         "note": f"{len(document_ids)} evidence documents"},
        {"check": "open_questions", "result": "pass" if not open_questions else "blocked",
         "note": f"{len(open_questions)} open question(s)"},
        {"check": "unresolved_rows", "result": "pass" if not unresolved_rows else "needs_review",
         "note": f"{unresolved_rows} canonical row(s) need review"},
        {"check": "reconciliation_residuals", "result": "pass" if not recon_unresolved else "needs_review",
         "note": f"{recon_unresolved} unmatched reconciliation row(s)"},
    ]
    blocked = bool(open_questions)
    needs_review = unresolved_rows > 0 or recon_unresolved > 0
    status = "blocked" if blocked else ("needs_review" if needs_review else "ready")
    report = SignoffReport(
        report_id=report_id,
        case_id=case_id,
        status=status,
        matched_row_count=matched,
        unresolved_row_count=unresolved_rows + recon_unresolved,
        evidence_document_ids=tuple(document_ids),
        gate_checks=tuple(gates),
        totals={
            "canonical_row_count": len(rows),
            "matched_row_count": matched,
            "reconciliation_residual_count": recon_unresolved,
            "money": {key: format(value, "f") for key, value in money_totals.items()},
        },
        unresolved_items=tuple(unresolved_items),
        review_history=tuple({
            "question_id": item.get("id"),
            "kind": item.get("kind"),
            "status": item.get("status"),
            "answer": item.get("answer"),
        } for item in read.list_questions(case_id)),
    )
    payload = report.to_dict()
    payload["export"] = {
        "format": "openclose-signoff-v1",
        "canonical_row_ids": row_ids,
        "reconciliation_relationship_ids": [item.get("id") for item in relationships],
    }
    store.write(
        "signoff_reports", {"report_id": report_id, "status": status, "payload": payload},
        case_id=case_id, id=report_id, by_entity="system",
    )
    return payload
