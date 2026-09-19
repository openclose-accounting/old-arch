from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from signoff.report import build_signoff_report  # noqa: E402
from store.json_store import JsonStore  # noqa: E402


class _ReadModel:
    def get_relationships(self, case_id):
        return {"relationships": [{"id": "rel-1", "matched": 2,
                                    "unmatched": {"lhs": 0, "rhs": 0}}]}

    def list_questions(self, case_id, status=None):
        questions = [{"id": "q-1", "kind": "match_review", "status": "closed",
                      "answer": "accepted"}]
        return [] if status == "open" else questions


def test_signoff_contains_totals_unresolved_items_and_review_history(tmp_path):
    store = JsonStore(tmp_path / "store")
    case = "case-1"
    store.write("evidence_documents", {"document_id": "doc-1", "source_type": "pdf",
                                        "filename": "statement.pdf", "content_hash": "a" * 64,
                                        "immutable_source": "case_documents:case-1:doc-1",
                                        "processing_run_id": "run-1", "status": "accepted",
                                        "metadata": {}}, case_id=case, id="doc-1",
                by_entity="system")
    store.write("canonical_rows", {"row_id": "row-1", "document_id": "doc-1",
                                   "payload": {"review_state": "needs_review",
                                               "evidence_ids": ["ev-1"],
                                               "validation_issues": [],
                                               "money_fields": {"credit": {
                                                   "amount": "100.10", "currency": "MYR"}}}},
                case_id=case, id="row-1", by_entity="system")

    report = build_signoff_report(store, _ReadModel(), case_id=case)

    assert report["status"] == "needs_review"
    assert report["totals"]["money"]["credit:MYR"] == "100.10"
    assert report["unresolved_items"][0]["evidence_ids"] == ["ev-1"]
    assert report["review_history"][0]["question_id"] == "q-1"
