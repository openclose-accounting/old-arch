"""Tests for the NEW p3-recon session routes (docs/p3-recon/p3-recon-spec.md
§6), against the real cases/chua-a-2026-02/p3/session-0/ tree written by
backend/agents/orchestrator.py. Run the orchestrator first if this file
under cases/ is missing (`python3 backend/agents/orchestrator.py`)."""

import json
import shutil

from fastapi.testclient import TestClient

from clientapi import recon_session as recon_session_module
from clientapi.api import app

client = TestClient(app)


def test_get_recon_session():
    resp = client.get("/cases/chua-a-2026-02/recon/session")
    assert resp.status_code == 200
    data = resp.json()
    assert data["phase"] == "closed"
    assert data["case_id"] == "chua-a-2026-02"
    assert "token" in data
    assert len(data["plan_status"]) == 9


def test_get_recon_session_404_for_unknown_case():
    resp = client.get("/cases/nonexistent-case-xyz/recon/session")
    assert resp.status_code == 404


def test_get_recon_plan():
    resp = client.get("/cases/chua-a-2026-02/recon/plan")
    assert resp.status_code == 200
    entries = resp.json()["entries"]
    assert len(entries) == 9
    assert entries[0]["family"] == "cash <-> cash book"


def test_get_recon_tie_outcome():
    resp = client.get("/cases/chua-a-2026-02/recon/ties/tie-001")
    assert resp.status_code == 200
    data = resp.json()
    assert data["outcome"]["verdict"] == "MATCHED"
    assert data["outcome"]["match"] == "28/28"


def test_get_recon_tie_404_for_unknown_proposal():
    resp = client.get("/cases/chua-a-2026-02/recon/ties/tie-999")
    assert resp.status_code == 404


def test_get_recon_followups_surfaces_escalation_and_missing_doc():
    resp = client.get("/cases/chua-a-2026-02/recon/followups")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["missing_documents"]) == 1
    assert len(data["open_exceptions"]) == 3  # plan-04/05/06
    assert any(f["defect_class"] == "broken_formula" for f in data["findings"])


def test_get_recon_chat_empty_ok():
    resp = client.get("/cases/chua-a-2026-02/recon/chat")
    assert resp.status_code == 200
    assert "rows" in resp.json()


def test_post_recon_action_returns_202_and_appends_event():
    resp = client.post("/cases/chua-a-2026-02/recon/actions",
                       json={"action": "confirm", "proposal": "tie-001"})
    assert resp.status_code == 202
    assert resp.json()["accepted"] is True


def test_post_recon_chat_returns_202():
    resp = client.post("/cases/chua-a-2026-02/recon/chat",
                       json={"focused_entity": "plan-01", "raw_text": "why did this tie?"})
    assert resp.status_code == 202


def test_new_session_is_blank_slate_not_a_clone(tmp_path, chua_dir, monkeypatch):
    """"New chat": session-<N+1>/ carries NOTHING forward — no plan, no
    ties, no case-memory. Isolated in tmp_path — never touches the real
    case dir."""
    case_p3 = tmp_path / "cases" / "chua-a-2026-02" / "p3"
    case_p3.mkdir(parents=True)
    shutil.copytree(chua_dir / "p3" / "session-0", case_p3 / "session-0")
    monkeypatch.setattr(recon_session_module, "find_cases_root", lambda: tmp_path)

    result = recon_session_module.create_new_session("chua-a-2026-02")
    assert result == {"session": "session-1", "previous": "session-0", "created": True}

    new_dir = case_p3 / "session-1"
    assert (new_dir / "log" / "chat.jsonl").read_text() == ""
    assert (new_dir / "log" / "events_inbox.jsonl").read_text() == ""

    session = json.loads((new_dir / "snapshot" / "session.json").read_text())
    assert session["plan_status"] == {}
    assert session["confirmed"] == []
    assert session["phase"] == "profiling"

    plan = json.loads((new_dir / "case-memory" / "coverage_plan.json").read_text())
    assert plan["entries"] == []

    # session-0 itself is untouched
    assert (case_p3 / "session-0" / "log" / "chat.jsonl").read_text() != ""
    old_session = json.loads((case_p3 / "session-0" / "snapshot" / "session.json").read_text())
    assert len(old_session["plan_status"]) == 9


def test_new_session_stays_on_blank_session(tmp_path, monkeypatch):
    """Clicking "New chat" twice in a row without using the first one
    doesn't mint session-2 — it stays on the still-blank session-1."""
    case_p3 = tmp_path / "cases" / "chua-a-2026-02" / "p3"
    case_p3.mkdir(parents=True)
    monkeypatch.setattr(recon_session_module, "find_cases_root", lambda: tmp_path)

    recon_session_module._write_blank_session(case_p3 / "session-1", "chua-a-2026-02")
    (tmp_path / "cases" / "chua-a-2026-02" / "p3" / "session-0").mkdir()
    recon_session_module._write_blank_session(case_p3 / "session-0", "chua-a-2026-02")

    result = recon_session_module.create_new_session("chua-a-2026-02")
    assert result == {"session": "session-1", "previous": "session-1", "created": False}
    assert not (case_p3 / "session-2").exists()
