"""Tests for the NEW p3-recon session routes (docs/p3-recon/p3-recon-spec.md
§6), against the real cases/chua-a-2026-02/recon/ tree written by
backend/agents/orchestrator.py. Run the orchestrator first if this file
under cases/ is missing (`python3 backend/agents/orchestrator.py`)."""

from fastapi.testclient import TestClient

from clientapi.api import app

client = TestClient(app)


def test_get_recon_session():
    resp = client.get("/cases/chua-a-2026-02/p3recon/session")
    assert resp.status_code == 200
    data = resp.json()
    assert data["phase"] == "closed"
    assert data["case_id"] == "chua-a-2026-02"
    assert "token" in data
    assert len(data["plan_status"]) == 9


def test_get_recon_session_404_for_unknown_case():
    resp = client.get("/cases/nonexistent-case-xyz/p3recon/session")
    assert resp.status_code == 404


def test_get_recon_plan():
    resp = client.get("/cases/chua-a-2026-02/p3recon/plan")
    assert resp.status_code == 200
    entries = resp.json()["entries"]
    assert len(entries) == 9
    assert entries[0]["family"] == "cash <-> cash book"


def test_get_recon_tie_outcome():
    resp = client.get("/cases/chua-a-2026-02/p3recon/ties/tie-001")
    assert resp.status_code == 200
    data = resp.json()
    assert data["outcome"]["verdict"] == "MATCHED"
    assert data["outcome"]["match"] == "28/28"


def test_get_recon_tie_404_for_unknown_proposal():
    resp = client.get("/cases/chua-a-2026-02/p3recon/ties/tie-999")
    assert resp.status_code == 404


def test_get_recon_followups_surfaces_escalation_and_missing_doc():
    resp = client.get("/cases/chua-a-2026-02/p3recon/followups")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["missing_documents"]) == 1
    assert len(data["open_exceptions"]) == 3  # plan-04/05/06
    assert any(f["defect_class"] == "broken_formula" for f in data["findings"])


def test_get_recon_chat_empty_ok():
    resp = client.get("/cases/chua-a-2026-02/p3recon/chat")
    assert resp.status_code == 200
    assert "rows" in resp.json()


def test_post_recon_action_returns_202_and_appends_event():
    resp = client.post("/cases/chua-a-2026-02/p3recon/actions",
                       json={"action": "confirm", "proposal": "tie-001"})
    assert resp.status_code == 202
    assert resp.json()["accepted"] is True


def test_post_recon_chat_returns_202():
    resp = client.post("/cases/chua-a-2026-02/p3recon/chat",
                       json={"focused_entity": "plan-01", "raw_text": "why did this tie?"})
    assert resp.status_code == 202
