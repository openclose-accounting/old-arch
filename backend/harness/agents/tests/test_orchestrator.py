"""Phase 3 acceptance test (docs/p3-recon/p3-recon-task.md Phase 3):
running the heuristic-backend orchestrator against the real chua-a-2026-02
case must reproduce the golden numbers from
cases/chua-a-2026-02/recon-SIM/SIMULATION_REPORT.md — not a fixture, the
real workbooks, run end-to-end through contracts + services + agents built
in Phases 1-3.

Run: `python3 -m pytest backend/harness/agents/tests/test_orchestrator.py -q`
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "services" / "p3-reconciliation"))
sys.path.insert(0, str(ROOT / "backend" / "harness" / "agents"))

RECON_ROOT = ROOT / "cases" / "chua-a-2026-02" / "recon"


def _run_orchestrator():
    if RECON_ROOT.exists():
        shutil.rmtree(RECON_ROOT)
    from orchestrator import Orchestrator
    Orchestrator().run()


def _findings():
    path = RECON_ROOT / "log" / "findings_log.jsonl"
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()]


def _outcome(tie_id: str, attempt: str = "a1") -> dict:
    return json.loads((RECON_ROOT / "work" / "tie" / tie_id / attempt / "3_outcome.json").read_text())


def test_orchestrator_runs_and_writes_full_tree():
    _run_orchestrator()
    for rel in ("log/audit_log.jsonl", "log/events_inbox.jsonl", "log/chat.jsonl",
               "log/findings_log.jsonl", "log/session_history.jsonl", "log/hypotheses_history.jsonl",
               "log/notes_history.jsonl", "snapshot/session.json", "snapshot/hypotheses.json",
               "snapshot/notes.md", "case-memory/coverage_plan.json"):
        assert (RECON_ROOT / rel).exists(), f"missing {rel}"


def test_baseline_ties_match_golden_numbers():
    o1 = _outcome("tie-001")
    assert o1["verdict"] == "MATCHED"
    assert o1["match"] == "28/28"
    assert o1["lhs_sum"] == 8637.45
    assert o1["rhs_sum"] == 8637.45

    o3 = _outcome("tie-003")
    assert o3["verdict"] == "LABEL_MISMATCH_RESOLVED"
    assert o3["match"] == "28/28"

    findings = _findings()
    tie2 = next(f for f in findings if f.get("proposal") == "tie-002")
    assert tie2["match"] == "224/224"


def test_card_family_composite_threshold_and_swap_netting():
    o4 = _outcome("tie-004")
    o5 = _outcome("tie-005")
    assert o4["verdict"] == "MATCHED_WITH_EXPLANATIONS"
    assert o4["match"] == "25/28"
    assert o5["verdict"] == "MATCHED_WITH_EXPLANATIONS"
    assert o5["match"] == "25/28"

    # Swap-netting explains exactly Feb 6/7/16 on both sides.
    swap_days_credit = {e["day"] for e in o4["explained"] if e["explained_by"] == "hyp-card-swap-netting"}
    swap_days_debit = {e["day"] for e in o5["explained"] if e["explained_by"] == "hyp-card-swap-netting"}
    assert swap_days_credit == swap_days_debit == {"2026-02-06", "2026-02-07", "2026-02-16"}

    # Feb 5/11/18 (credit) and Feb 5/11/14 (debit) are real, unexplained residuals.
    assert {r["day"] for r in o4["residuals"]} == {"2026-02-05", "2026-02-11", "2026-02-18"}
    assert {r["day"] for r in o5["residuals"]} == {"2026-02-05", "2026-02-11", "2026-02-14"}

    hyp = json.loads((RECON_ROOT / "snapshot" / "hypotheses.json").read_text())
    swap_hyp = next(h for h in hyp["hypotheses"] if h["id"] == "hyp-card-swap-netting")
    assert swap_hyp["status"] == "active"
    assert swap_hyp["support_history"][-1]["support"] == "3/3"


def test_tng_alipay_lag_hypothesis():
    findings = _findings()
    tie6 = next(f for f in findings if f.get("proposal") == "tie-006")
    assert tie6["verdict"] == "MATCHED_WITH_EXPLANATIONS"
    assert tie6["match"] == "26/28"

    hyp = json.loads((RECON_ROOT / "snapshot" / "hypotheses.json").read_text())
    lag_hyp = next(h for h in hyp["hypotheses"] if h["id"] == "hyp-alipay-lag")
    assert lag_hyp["status"] == "active"
    assert lag_hyp["support_history"][-1]["support"] == "26/28"


def test_cross_family_escalation_matches_design_worked_example():
    """design.md §8's own worked JSONL example (Feb 5/11, RM1,736.00/
    RM2,051.00) reproduced with real numbers, exactly as the simulation did."""
    findings = _findings()
    correlations = [f for f in findings if f.get("type") == "residual_correlation"]
    assert len(correlations) == 2
    by_day = {c["days"][0]: c for c in correlations}
    assert set(by_day["2026-02-05"]["families"]) == {"card-credit", "card-debit", "wallet"}
    assert round(abs(sum(by_day["2026-02-05"]["totals"])), 2) == 1736.0
    assert round(abs(sum(by_day["2026-02-11"]["totals"])), 2) == 2051.0
    assert all(not c["nets_to_zero"] for c in correlations)

    xtie = _outcome("xtie-001")
    assert xtie["verdict"] == "TAXONOMY_GAP"
    assert "scoped_question" in xtie


def test_park_question_answer_redispatch_chain():
    """The full Q&A lifecycle (design.md §8): ask -> PARK -> agent_recon
    ask_user -> answer -> user_answer finding -> re-dispatch with the
    answer inside its packet."""
    tie7_a1 = _outcome("tie-007", "a1")
    assert tie7_a1["verdict"] == "PARKED"
    assert "question" in tie7_a1

    dispatch_a2 = json.loads((RECON_ROOT / "work" / "tie" / "tie-007" / "a2" / "1_dispatch.json").read_text())
    assert dispatch_a2["answers"][0]["question_id"] == "q-01"

    tie7_a2 = _outcome("tie-007", "a2")
    assert tie7_a2["verdict"] == "STRUCTURAL_MISPARSE_RESOLVED"

    session = json.loads((RECON_ROOT / "snapshot" / "session.json").read_text())
    pq_by_id = {q["question_id"]: q for q in session["pending_questions"]}
    assert pq_by_id["q-01"]["status"] == "answered"
    assert pq_by_id["q-01"]["origin"] == "tie-007"
    # plan-04/05/06's open exception must reference the CROSS-TIE question
    # (q-02), not the unrelated E22 question (q-01) — the provenance chain
    # a real audit trail depends on.
    assert session["plan_status"]["plan-04"]["exception"]["question_id"] == "q-02"
    assert session["plan_status"]["plan-06"]["exception"]["question_id"] == "q-02"


def test_non_tie_findings_all_four_present():
    findings = _findings()
    by_key = {tuple(f["dedup_key"]): f for f in findings if f.get("type") == "finding"}
    cih_file = "chua-a-CASH-IN-HAND-REPORT-(PAV)-022026.xlsx"
    ccr_file = "chua-a-CREDIT-CARD-RECONCILITION-2026-CBSB.xlsx"
    ss_file = "chua-a-Sales-Summary-Feb'26.xlsx"

    assert (cih_file, "L40", "broken_formula") in by_key
    assert (ccr_file, "E22", "suspect_cross_period_formula") in by_key
    assert (ccr_file, "A17", "block_date_year_typo") in by_key
    assert (ccr_file, "B19", "blank_row_label") in by_key
    assert (ss_file, "T38", "text_stored_number") in by_key


def test_audit_combined_and_timeline_generated():
    """design.md finding 14: audit_combined.json + timeline.md as
    first-class derived artifacts, regenerated from log/audit_log.jsonl."""
    combined = json.loads((RECON_ROOT / "audit_combined.json").read_text())
    assert len(combined) == 14
    outcome_entries = {e["seq"]: e for e in combined if e["what"] == "outcome"}
    assert outcome_entries[5]["content"]["verdict"] == "MATCHED"
    assert outcome_entries[5]["source"] == "work/tie/tie-001/a1/3_outcome.json"

    timeline = (RECON_ROOT / "timeline.md").read_text()
    assert "Session started" in timeline
    assert "Session closed" in timeline
    assert "seq 1" in timeline and "seq 14" in timeline


def test_client_memory_scaffold_writes_active_hypotheses_only():
    """design.md's later-phase client-memory scaffold: only code-committed
    (active) hypotheses are eligible, never a bare proposal."""
    memory_path = ROOT / "clients" / "chua-a" / "memory.json"
    assert memory_path.exists()
    memory = json.loads(memory_path.read_text())
    assert memory["client_id"] == "chua-a"
    hint_ids = {h["statement"] for h in memory["hints"]}
    assert any("mis-keyed at the terminal" in s for s in hint_ids)
    assert any("processing lag" in s for s in hint_ids)
    assert all(h["support"] for h in memory["hints"])  # every entry keeps its provenance


def test_session_closed_all_plan_entries_terminal():
    session = json.loads((RECON_ROOT / "snapshot" / "session.json").read_text())
    assert session["phase"] == "closed"
    assert len(session["plan_status"]) == 9
    for entry_id, entry in session["plan_status"].items():
        assert entry["status"] != "proposed", f"{entry_id} never reached a terminal state"
    assert len(session["confirmed"]) == 7  # tie-001..tie-007 (xtie is separate, not a plan proposal)


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
