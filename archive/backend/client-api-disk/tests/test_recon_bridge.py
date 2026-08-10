"""Route-level tests for `/cases/{id}/recon/*` as backed by recon_bridge.py
(the NEW agent-task.md harness) — replaces the route coverage that used to
live in test_recon_session.py before the rewire (see that file's docstring).

Hermetic for the same reason test_recon_session.py's v2_root fixture was:
GET routes run against a real projection (`backend.store.project.run`, pure/
no-LLM, into a tmp sandbox/) so assertions are against real shapes, not
hand-typed fixtures that can drift from what the harness actually produces.
POST routes (which drive a real, possibly minutes-long, real-money LLM turn
in production) are mocked at `recon_bridge._drive_turn` — the seam that
exists specifically so tests never have to cross it for real.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "backend"))

from clientapi import api as api_module  # noqa: E402
from clientapi import recon_bridge  # noqa: E402
from clientapi.api import app  # noqa: E402
from store import project  # noqa: E402
from store.json_store import JsonStore  # noqa: E402

client = TestClient(app)

CASE = "chua-a-2026-02"
SRC = ROOT / "tests" / "fixtures" / "cases" / CASE


@pytest.fixture(scope="module")
def _projected(tmp_path_factory):
    """One real (non-LLM) projection, reused read-only across every GET test
    in this module — same rationale as test_entry.py's module-scoped `base`."""
    root = tmp_path_factory.mktemp("bridge-root")
    (root / "cases" / CASE).mkdir(parents=True)  # satisfies api.py's _case_dir()
    store = JsonStore(root / "sandbox")
    project.run(SRC, store, CASE)
    return root


@pytest.fixture()
def bridge_root(_projected, monkeypatch):
    # recon_bridge resolves its sandbox/ off the REPO root and api.py resolves
    # case dirs off the CASES root; this tmp tree stands in for both, so both
    # seams get patched. The bridge no longer touches find_cases_root at all —
    # it reads case readiness through the port — so only api.py's is patched.
    monkeypatch.setattr(recon_bridge, "find_repo_root", lambda: _projected)
    monkeypatch.setattr(api_module, "find_cases_root", lambda: _projected)
    return _projected


@pytest.fixture()
def fresh_root(tmp_path, monkeypatch):
    """Own, function-scoped projection — for tests that MUTATE state (new-
    session, direct store writes), which must not leak into the shared
    module-scoped `_projected` other tests in this file read from."""
    (tmp_path / "cases" / CASE).mkdir(parents=True)
    store = JsonStore(tmp_path / "sandbox")
    project.run(SRC, store, CASE)
    monkeypatch.setattr(recon_bridge, "find_repo_root", lambda: tmp_path)
    monkeypatch.setattr(api_module, "find_cases_root", lambda: tmp_path)
    return tmp_path


def test_get_recon_session(bridge_root):
    resp = client.get(f"/cases/{CASE}/recon/session")
    assert resp.status_code == 200
    data = resp.json()
    assert data["case_id"] == CASE
    assert set(data["plan_status"]) == {
        "recon-001", "recon-003", "recon-004", "recon-005", "recon-006",
        "recon-007", "recon-x01",
    }
    assert {q["question_id"] for q in data["pending_questions"]} >= {"q-01", "q-02"}


def test_get_recon_session_404_for_unknown_case(bridge_root):
    assert client.get("/cases/nonexistent-case-xyz/recon/session").status_code == 404


def test_get_recon_plan(bridge_root):
    resp = client.get(f"/cases/{CASE}/recon/plan")
    assert resp.status_code == 200
    entries = {e["id"]: e for e in resp.json()["entries"]}
    assert entries["recon-001"]["status"] == "tied"
    assert entries["recon-001"]["family"] == "cash <-> cash book"


def test_get_recon_tie(bridge_root):
    resp = client.get(f"/cases/{CASE}/recon/ties/recon-004")
    assert resp.status_code == 200
    data = resp.json()
    assert data["proposal_id"] == "recon-004"
    assert data["outcome"]["verdict"] == "MATCHED_WITH_EXPLANATIONS"
    assert "match" in data["outcome"]  # renamed back from the store's `matched`
    assert data["dispatch"]["sheets"]


def test_get_recon_tie_404_for_unknown_proposal(bridge_root):
    assert client.get(f"/cases/{CASE}/recon/ties/recon-999").status_code == 404


def test_get_recon_followups(bridge_root):
    resp = client.get(f"/cases/{CASE}/recon/followups")
    assert resp.status_code == 200
    data = resp.json()
    assert {q["question_id"] for q in data["escalations"]} <= {
        q["question_id"] for q in client.get(f"/cases/{CASE}/recon/session").json()["pending_questions"]
    }
    assert len(data["findings"]) >= 1


def test_get_recon_chat_projects_turns(bridge_root):
    resp = client.get(f"/cases/{CASE}/recon/chat")
    assert resp.status_code == 200
    assert resp.json()["rows"] == []  # no turns written in the fresh projection


def test_post_recon_chat_drives_the_harness_not_a_real_call(bridge_root, monkeypatch):
    """The route's own contract (202 always, event forwarded) — NOT the
    harness's correctness, which is exercised for real elsewhere
    (backend/harness/orch/tests/test_acceptance.py). `_drive_turn` is the mock seam
    precisely so this never has to make a real, minutes-long LLM call."""
    calls = []
    monkeypatch.setattr(recon_bridge, "_drive_turn",
                        lambda case_id, **kw: calls.append((case_id, kw)) or {"reply": "reply-001"})
    resp = client.post(f"/cases/{CASE}/recon/chat",
                       json={"event_id": "ev-9", "raw_text": "hello", "ts": "T1"})
    assert resp.status_code == 202
    assert calls == [(CASE, {"text": "hello", "client_event_id": "ev-9", "explicit_question_id": None})]


def test_post_recon_chat_with_question_id_passes_it_through(bridge_root, monkeypatch):
    calls = []
    monkeypatch.setattr(recon_bridge, "_drive_turn",
                        lambda case_id, **kw: calls.append(kw) or {})
    client.post(f"/cases/{CASE}/recon/chat",
               json={"event_id": "ev-10", "ts": "T1", "question_id": "q-02", "raw_text": "yes"})
    assert calls[0]["explicit_question_id"] == "q-02"


def test_post_recon_action_drives_the_harness_not_a_real_call(bridge_root, monkeypatch):
    calls = []
    monkeypatch.setattr(recon_bridge, "_drive_turn",
                        lambda case_id, **kw: calls.append(kw) or {})
    resp = client.post(f"/cases/{CASE}/recon/actions",
                       json={"event_id": "ev-1", "ts": "T1", "action": "confirm"})
    assert resp.status_code == 202
    assert calls[0]["text"] == "confirm"


def test_post_new_session_resets_conversation_only(fresh_root):
    root = fresh_root / "sandbox" / "cases" / CASE
    (root / "b4-session").mkdir(parents=True, exist_ok=True)
    (root / "b4-session" / "marker.txt").write_text("x")
    assert (root / "b2-derived").is_dir()

    resp = client.post(f"/cases/{CASE}/recon/new-session")
    assert resp.status_code == 201
    assert not (root / "b4-session" / "marker.txt").exists()
    assert (root / "b2-derived").is_dir(), "case-level recon truth must survive a New chat"


def test_new_chat_hides_old_questions_but_workspace_keeps_them(fresh_root):
    """A still-open question raised before "New chat" shouldn't re-announce
    itself as a fresh card the instant the new chat opens (recon_bridge's own
    fix for exactly this) — but plan_status (Workspace) is computed from the
    FULL, unfiltered question list regardless, since it's real case truth,
    not conversation state."""
    before = client.get(f"/cases/{CASE}/recon/session").json()
    assert any(q["question_id"] == "q-02" for q in before["pending_questions"])
    plan_status_before = before["plan_status"]["recon-x01"]["status"]

    resp = client.post(f"/cases/{CASE}/recon/new-session")
    assert resp.status_code == 201

    after = client.get(f"/cases/{CASE}/recon/session").json()
    assert not any(q["question_id"] == "q-02" for q in after["pending_questions"])
    # plan_status linkage is untouched by the chat-facing filter
    assert after["plan_status"]["recon-x01"]["status"] == plan_status_before


def test_questions_raised_after_new_chat_still_show(fresh_root):
    """The filter is a floor (created_at >= epoch), not a blanket hide — a
    question the orch raises IN the new conversation must still render."""
    client.post(f"/cases/{CASE}/recon/new-session")
    store = recon_bridge._store()
    store.write("questions", {
        "id": "q-99", "text": "fresh one", "status": "open", "kind": "fact", "blocks": [],
    }, case_id=CASE, by_entity="orchestrator", id="q-99")

    after = client.get(f"/cases/{CASE}/recon/session").json()
    assert any(q["question_id"] == "q-99" for q in after["pending_questions"])


def test_chat_resolves_an_assistant_reply_reference(fresh_root):
    """An assistant turn carries `reply_id` and no text (`turns_shape`), so the
    rail has to resolve the prose from `orch_submitTo_user`. Without this the
    agent's messages render blank."""
    store = recon_bridge._store()
    store.write("orch_submitTo_user", {
        "id": "reply-001", "reply_id": "reply-001",
        "reply": "The card family ties for February.", "references": [],
    }, case_id=CASE, by_entity="orchestrator", id="reply-001")
    store.append("turns", {"turn_id": "turn-001", "type": "assistant",
                           "reply_id": "reply-001"},
                 case_id=CASE, by_entity="orchestrator", session=recon_bridge.SESSION)

    rows = client.get(f"/cases/{CASE}/recon/chat").json()["rows"]
    assert [r["speaker"] for r in rows] == ["agent"]
    assert rows[0]["text"] == "The card family ties for February."
    assert rows[0]["pending"] is False, "an assistant turn is output, never pending"


def test_chat_marks_an_unclaimed_user_turn_pending(fresh_root):
    store = recon_bridge._store()
    store.append("turns", {"turn_id": "turn-001", "type": "user", "text": "hello"},
                 case_id=CASE, by_entity="human", session=recon_bridge.SESSION)

    rows = client.get(f"/cases/{CASE}/recon/chat").json()["rows"]
    assert rows[0] == {"speaker": "user", "text": "hello", "ts": rows[0]["ts"],
                       "event_id": "turn-001", "pending": True}

    store.claim_turn(case_id=CASE, session=recon_bridge.SESSION,
                     turn_id="turn-001", by_thread="turn-001")
    assert client.get(f"/cases/{CASE}/recon/chat").json()["rows"][0]["pending"] is False
