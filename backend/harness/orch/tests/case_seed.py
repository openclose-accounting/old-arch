"""case_seed.py — a small, CURRENT-world case for the orch tests.

Replaces `store.project.run(SRC, store, CASE)` as the orch tests' fixture.

That projection read the pre-value-recon stage tree (`p3/session-N/`, ties,
`hypotheses.jsonl`) and wrote artifacts the value-recon rewrite removed from the
registry in `3bb610e` — `recon_data_definition`, `recon_data_results`,
`transaction_group`. Every write of those raised `UnknownArtifact`, so every
test that used it errored at setup and none of them ran. Worse, the shapes it
DID manage to write were the legacy ones (`append_note_accrued.pointed_at`,
`note_type`), so while it still worked it certified orch readers against a
shape no live writer produces — see `tools_read._appended_to_ids`.

This writes the live shapes, through the live writers where one exists
(`JsonReconRepo` for relationships, runs, matches and working notes), so a
reader that drifts from what production writes fails here instead of passing.

What is in it, and why each piece is there:

  case_manifest        Bucket 1 — what was uploaded; the reset test needs it to exist
  file-001, file-002   the two sides of relationship-001, prepped (p1 done)
  file-004             carries SUMMARY!E22, the cell the profiler flagged
  relationship-001     approved (plan-01 confirmed), one finished run
  recon-001, -002      two matches on it — a `recon` ref resolves to a MATCH
  q-01, q-02           answered and open, both asked by the orchestrator
  note-001             the profiler's E22 correction, appended to that CELL
  wn-001               a hypothesis working note with a residual gap
"""

from __future__ import annotations

from store.recon_repo import JsonReconRepo

SESSION = "session-1"
REL = "relationship-001"
CELL_E22 = "file-004!SUMMARY!E22"

PARAMS = {
    "columns": {}, "sum-and-compare": {"field": "amount", "delta-type": "absolute",
                                        "delta-range": 0.01},
    "match-exactly": [], "space-nearest": [15, 30, 50],
    "max-days-before": [3, 7, 14], "max-days-after": [3, 7, 14], "batch-size": 20,
}

_FILES = {
    "file-001": ("hlb-feb.xlsx", ["Statement"], ["Credit", "Debit"]),
    "file-002": ("invoices.xlsx", ["Sheet1"], ["Total"]),
    "file-004": ("summary.xlsx", ["SUMMARY"], ["E"]),
}


def _match(lhs_id: str, rhs_id: str, amount: float) -> dict:
    return {
        "file_relationship_id": REL, "reason": "exact",
        "arithmetic_done": {"lhs_total": amount, "rhs_total": amount, "delta": 0.0},
        "evidence": ["amount"], "confidence": "high",
        "runner_up": {"ids": ["t-none"], "why": "no other candidate in range"},
        "review": "accepted", "run": 1, "by_entity": "system",
        "members": [{"transaction_id": lhs_id, "side": "lhs"},
                   {"transaction_id": rhs_id, "side": "rhs"}],
    }


def seed_case(store, case_id: str) -> None:
    """Write the case into `store` (a `JsonStore`). Deterministic."""
    # Bucket 1 — what was uploaded. A real case always has it, and one test
    # (`test_reset_levels_are_nested`) exists to prove no reset level reaches it,
    # which it can only prove if there is something there to survive.
    store.ingest_raw("case_manifest", {
        "case_id": case_id,
        "files": [{"file": name, "file_id": fid} for fid, (name, _, _) in _FILES.items()],
    }, case_id=case_id)

    store.write("case_metadata", {
        "name": "Chua A — February", "mode": "accounting", "registry_version": "v1",
        "measures": [], "period_start": "2026-02-01", "period_end": "2026-02-28",
    }, case_id=case_id, by_entity="system")

    for fid, (name, sheets, money) in _FILES.items():
        store.write("file_profiles", {
            "file_id": fid, "key": fid, "filename": name,
            "content_hash": f"sha256:{fid}", "outlet": None,
            "uploaded_at": "2026-02-28T09:00:00Z", "sheets": sheets,
            # `file_profiles_j_columns` is a LIST of {column, column_header, measure}.
            "money_columns": money,
            "columns": [{"column": c, "column_header": c, "measure": None} for c in money],
            # "prepped" is `p1_3_result_id is not None` (`tools_read._prepped_file_ids`),
            # the same signal the UI uses — a file with no p1 output is invisible.
            "p1_1_fidelity_id": f"fid-{fid[-3:]}", "p1_2_schema_id": f"sch-{fid[-3:]}",
            "p1_3_result_id": f"res-{fid[-3:]}",
        }, case_id=case_id, by_entity="system", id=fid)

    store.write("case_all_transactions", {"records": [
        {"transaction_id": "t-a1", "file_id": "file-001", "sheet": "Statement",
         "source_row": 9, "columns": {"Date": "2026-02-03", "Credit": 500.0},
         "cell_addrs": {}, "note": None, "edit_log": []},
        {"transaction_id": "t-a2", "file_id": "file-001", "sheet": "Statement",
         "source_row": 10, "columns": {"Date": "2026-02-05", "Credit": 120.0},
         "cell_addrs": {}, "note": None, "edit_log": []},
        {"transaction_id": "t-b1", "file_id": "file-002", "sheet": "Sheet1",
         "source_row": 2, "columns": {"Invoice Date": "2026-02-03", "Total": 500.0},
         "cell_addrs": {}, "note": None, "edit_log": []},
        {"transaction_id": "t-b2", "file_id": "file-002", "sheet": "Sheet1",
         "source_row": 3, "columns": {"Invoice Date": "2026-02-05", "Total": 120.0},
         "cell_addrs": {}, "note": None, "edit_log": []},
    ]}, case_id=case_id, by_entity="system")

    repo = JsonReconRepo(store.root)
    rel_id = repo.create_relationship(case_id, {
        "relationship_type": "value",
        "lhs": [{"file_id": "file-001", "sheets": ["Statement"]}],
        "rhs": [{"file_id": "file-002", "sheets": ["Sheet1"]}],
        "params": PARAMS, "by_entity": "system",
    })
    assert rel_id == REL, rel_id
    run = repo.open_run(case_id, REL, session_id=SESSION, by_entity="system")
    repo.make_match(case_id, _match("t-a1", "t-b1", 500.0))     # recon-001
    repo.make_match(case_id, _match("t-a2", "t-b2", 120.0))     # recon-002
    repo.close_run(case_id, REL, run, {"exit": "accepted", "checks": []})

    store.write("recon_plan", {
        "id": "plan-01", "file_relationship_id": REL, "proposal": None,
        "about": "bank statement <-> invoices", "phase": "confirmed",
    }, case_id=case_id, by_entity="agent-recon", id="plan-01")

    store.write("questions", {
        "id": "q-01", "kind": "fact", "status": "answered",
        "question": "Is the HLB statement the operating account?",
        "proposal": None, "session_id": SESSION, "asked_at": None,
        "answer": {"text": "yes", "answered_at": "2026-02-28T10:00:00Z",
                   "by_entity": "human"},
        "blocks": [{"ref_type": "file-relationship", "ref_id": REL}], "raised_by": None,
    }, case_id=case_id, by_entity="orchestrator", id="q-01")
    store.write("questions", {
        "id": "q-02", "kind": "fact", "status": "open",
        "question": "Is SUMMARY!E22 a real check or a copy-paste bug?",
        "proposal": None, "session_id": SESSION, "asked_at": None, "answer": None,
        "blocks": [{"ref_type": "file-relationship", "ref_id": REL}], "raised_by": None,
    }, case_id=case_id, by_entity="orchestrator", id="q-02")

    # The LIVE append-note shape: `appended_to` is a list of references and the
    # kind is `type`. Written with the same keys `recon_adapter._append_note` uses.
    store.append("append_note_accrued", {
        "append_note_id": "note-001", "session_id": SESSION,
        "appended_to": [{"ref_type": "cell", "ref_id": CELL_E22}],
        "type": "correction",
        "message": "SUMMARY!E22 is a hardcoded value where a formula is expected",
        "empirical_evidence": [], "status": "current",
    }, case_id=case_id, by_entity="profiler", id="note-001", session=SESSION)

    repo.add_case_state_working_note(
        case_id, note_type="hypothesis",
        pointed_id=[{"ref_type": "file-relationship", "ref_id": REL}],
        content={"hypothesis": "HLB settles invoices on the same day",
                 "findings": ["2 of 2 rows match on the invoice date"],
                 "residual_gap": "only two rows seen so far"},
        by_entity="agent-recon-001", session=SESSION)
