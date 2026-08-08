"""Tests for `recon_session.py`'s own functions — the layout-v2 module
(docs/p3-recon/p3-recon-spec.md §2): sessions/session-<n>/ (conversation) +
p3/session-<n>/ (analysis, lazy). Hermetic — every test builds its own v2
tree in tmp_path; nothing reads or mutates the real cases/ dir (the on-disk
session-0 trees are frozen v1 history the v2 reader doesn't touch).

NOTE: the `/cases/{id}/recon/*` HTTP routes no longer call this module —
api.py now backs them with recon_bridge.py (the new agent-task.md harness,
see its module docstring). Route-level coverage for those lives in
test_recon_bridge.py, hermetic against the NEW harness instead. What
remains here are direct calls into recon_session_module's own functions,
which still exist and still work in isolation even though nothing in the
current request path calls them."""

import json

import pytest
from fastapi.testclient import TestClient

from clientapi import api as api_module
from clientapi import recon_session as recon_session_module
from clientapi.api import app

client = TestClient(app)

CASE = "chua-a-2026-02"


def _jsonl(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))


def _build_v2_case(root, *, with_p3=True):
    """A used v2 session-0: two handled turns, one pending inbox event, and
    (optionally) a p3 tree with an approved plan, two waves, and findings."""
    case = root / "cases" / CASE
    (case / "case.json").parent.mkdir(parents=True, exist_ok=True)
    (case / "case.json").write_text("{}")

    s = case / "sessions" / "session-0"
    _jsonl(s / "inbox.jsonl", [
        {"event_id": "ev-1", "ts": "T1", "raw_text": "start", "source": "chat"},
        {"event_id": "ev-2", "ts": "T3", "raw_text": "why did this tie?", "source": "chat"},
        {"event_id": "ev-3", "ts": "T5", "raw_text": "still there?", "source": "chat"},
    ])
    _jsonl(s / "turns.jsonl", [
        {"event_id": "ev-1", "ts": "T1", "user": {"text": "start"},
         "intent": {"route": "p3"}, "reply": {"ts": "T2", "text": "profiling now"}},
        {"event_id": "ev-2", "ts": "T3", "user": {"text": "why did this tie?"},
         "intent": {"route": "chat"}, "reply": {"ts": "T4", "text": "because totals matched"}},
    ])
    _jsonl(s / "audit.jsonl", [{"seq": 1, "actor": "orchestrator", "what": "state_commit"}])
    _jsonl(s / "session.jsonl", [
        {"case_id": CASE, "revision": 0, "phase": "profiling", "plan_status": {},
         "pending_questions": [], "confirmed": [], "rejected": []},
        {"case_id": CASE, "revision": 7, "phase": "running",
         "plan_status": {"plan-01": {"status": "tied"},
                         "plan-04": {"status": "tied_with_open_exception"}},
         "pending_questions": [{"question_id": "q-01", "text": "cash?", "status": "open"},
                               {"question_id": "q-02", "text": "done", "status": "answered"}],
         "confirmed": ["tie-001"], "rejected": []},
    ])

    if not with_p3:
        return case

    p3 = case / "p3" / "session-0"
    p3.mkdir(parents=True)
    (p3 / "plan.json").write_text(json.dumps({
        "entries": [
            {"id": "plan-01", "family": "cash <-> cash book", "status": "tied", "tie_id": "tie-001"},
            {"id": "plan-02", "family": "card", "status": "missing_document"},
            {"id": "plan-04", "family": "card-credit <-> acquirer",
             "status": "tied_with_open_exception", "tie_id": "tie-004"},
        ],
    }))
    _jsonl(p3 / "ties.jsonl", [
        {"wave": 1, "cycle": 1, "ts": "T2", "attempts": [
            {"tie_id": "tie-001", "attempt": 1,
             "dispatch": {"sheets": ["SS!Sheet1"]},
             "gate": {"ok": True},
             "outcome": {"verdict": "MATCHED", "match": "28/28"}},
            {"tie_id": "tie-002", "attempt": 1, "dispatch": {},
             "outcome": {"verdict": "PARKED"}},
        ]},
        {"wave": 2, "cycle": 2, "ts": "T4", "attempts": [
            {"tie_id": "tie-002", "attempt": 2, "dispatch": {"sheets": ["CCR!MBB"]},
             "outcome": {"verdict": "MATCHED_WITH_EXPLANATIONS", "match": "26/28"}},
        ]},
    ])
    _jsonl(p3 / "findings.jsonl", [
        {"seq": 1, "type": "finding", "severity": "cosmetic", "defect_class": "format"},
        {"seq": 2, "type": "finding", "severity": "warning", "defect_class": "broken_formula"},
        {"seq": 3, "type": "finding", "severity": "blocking", "defect_class": "sum_mismatch"},
    ])
    return case


@pytest.fixture
def v2_root(tmp_path, monkeypatch):
    _build_v2_case(tmp_path)
    monkeypatch.setattr(recon_session_module, "find_cases_root", lambda: tmp_path)
    monkeypatch.setattr(api_module, "find_cases_root", lambda: tmp_path)
    return tmp_path


def test_new_session_is_blank_slate_not_a_clone(v2_root):
    """"New chat": sessions/session-1/ carries NOTHING forward, and no
    p3/session-1/ exists until the orchestrator routes something there."""
    result = recon_session_module.create_new_session(CASE)
    assert result == {"session": "session-1", "previous": "session-0", "created": True}

    new_dir = v2_root / "cases" / CASE / "sessions" / "session-1"
    assert (new_dir / "turns.jsonl").read_text() == ""
    assert (new_dir / "inbox.jsonl").read_text() == ""
    state_rows = [json.loads(l) for l in (new_dir / "session.jsonl").read_text().splitlines()]
    assert len(state_rows) == 1
    assert state_rows[0]["plan_status"] == {}
    assert not (v2_root / "cases" / CASE / "p3" / "session-1").exists()

    # session-0 itself is untouched
    old = v2_root / "cases" / CASE / "sessions" / "session-0"
    assert old.exists()
    assert (old / "turns.jsonl").read_text() != ""


def test_p3_dir_pairs_with_active_session_number(tmp_path, monkeypatch):
    """The p3 dir number is COPIED from the active conversation dir's name —
    sessions/session-10 ↔ p3/session-10 — never allocated by scanning p3/
    for last-N+1. Stray p3 dirs (frozen v1 session-0, crashed-run leftovers,
    even a rogue HIGHER number) must not shift where reads point."""
    case = tmp_path / "cases" / CASE
    case.mkdir(parents=True)
    (case / "case.json").write_text("{}")
    monkeypatch.setattr(recon_session_module, "find_cases_root", lambda: tmp_path)

    # active conversation is session-10; p3/ contains strays 0, 3 and 11
    recon_session_module._write_blank_session(case / "sessions" / "session-10", CASE)
    for stray in ("session-0", "session-3", "session-11"):
        (case / "p3" / stray).mkdir(parents=True)
        (case / "p3" / stray / "findings.jsonl").write_text(
            json.dumps({"seq": 1, "severity": "blocking", "from": stray}) + "\n")

    assert recon_session_module.p3_session_dir(CASE).name == "session-10"
    # no p3/session-10 exists -> reads see an empty analysis, not a stray's
    assert recon_session_module.get_findings(CASE) == []

    _jsonl(case / "p3" / "session-10" / "findings.jsonl",
           [{"seq": 1, "severity": "warning", "from": "session-10"}])
    assert [f["from"] for f in recon_session_module.get_findings(CASE)] == ["session-10"]


def test_new_session_stays_on_blank_session(v2_root):
    """Clicking "New chat" twice in a row without using the first one
    doesn't mint session-2 — it stays on the still-blank session-1."""
    recon_session_module.create_new_session(CASE)
    result = recon_session_module.create_new_session(CASE)
    assert result == {"session": "session-1", "previous": "session-1", "created": False}
    assert not (v2_root / "cases" / CASE / "sessions" / "session-2").exists()
