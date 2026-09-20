"""worker.py's `run_loop` — the poll loop factored out so `clientapi.api`'s
lifespan can run it in a background thread instead of a separate process.
Every one of these fakes `drain_case` (already tested via `trigger`/`claim_turn`
elsewhere); what is under test here is the LOOP: who it asks for tenants, how
it stops, and that one bad pass cannot kill it.

Run: `python3 -m pytest backend/harness/orch/tests/test_worker.py -q`
"""

from __future__ import annotations

import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "harness"))

import orch.worker as W  # noqa: E402
from store.json_store import JsonStore  # noqa: E402


class _FakeRead:
    def __init__(self, cases: list[str]):
        self._cases = cases

    def list_cases(self):
        return [{"case_id": c} for c in self._cases]


class _FakeRouter:
    """Enough of `Router` for `run_loop`: `store_for`/`read_model_for` return
    a per-organization fake, `list_active_organizations` is what
    `organizations=None` is supposed to reach for.
    """

    def __init__(self, org_cases: dict[str, list[str]]):
        self._org_cases = org_cases
        self.discover_calls = 0

    def list_active_organizations(self):
        self.discover_calls += 1
        return sorted(self._org_cases)

    def store_for(self, organization_id: str):
        return f"store:{organization_id}"

    def read_model_for(self, organization_id: str):
        return _FakeRead(self._org_cases[organization_id])


def _drained(monkeypatch):
    """Patches `worker.drain_case` to record every (store, case_id) pair it
    was asked to drain, instead of touching a database."""
    calls: list[tuple] = []

    def fake_drain_case(store, read, case_id, *, verbose=True, no_recon=False):
        calls.append((store, case_id, no_recon))
        return 0

    monkeypatch.setattr(W, "drain_case", fake_drain_case)
    return calls


def test_pending_turn_does_not_replay_waiting_for_user_run(tmp_path):
    store = JsonStore(tmp_path)
    store.append(
        "turns",
        {"turn_id": "turn-001", "type": "user", "text": "reconcile",
         "handled_by": "turn-001", "handled_at": "2020-01-01T00:00:00+00:00"},
        case_id="case-001", by_entity="human", session="session-1",
    )
    store.write(
        "questions",
        {"id": "q-01", "session_id": "session-1", "question": "Approve?",
         "kind": "decision", "status": "open", "blocks": []},
        case_id="case-001", by_entity="orchestrator",
    )

    class Read:
        @staticmethod
        def list_questions(case_id, status=None):
            return [store.read("questions", case_id=case_id, id=qid)
                    for qid in store.list_ids("questions", case_id=case_id)]

    assert W.pending_turns(store, Read(), "case-001", "session-1") == []


def test_pending_turn_does_not_replay_completed_resumed_thread(tmp_path):
    store = JsonStore(tmp_path)
    store.append(
        "turns",
        {"turn_id": "turn-002", "type": "user", "text": "yes",
         "handled_by": "turn-001", "handled_at": "2020-01-01T00:00:00+00:00"},
        case_id="case-001", by_entity="human", session="session-1",
    )
    store.append(
        "turns",
        {"turn_id": "turn-003", "type": "assistant", "reply_id": "reply-001",
         "created_at": "2020-01-01T00:01:00+00:00"},
        case_id="case-001", by_entity="orchestrator", session="session-1",
    )
    store.write(
        "orch_submitTo_user",
        {"reply_id": "reply-001", "answers_turn": "turn-001",
         "reply": "done", "references": [],
         "created_at": "2020-01-01T00:01:00+00:00"},
        case_id="case-001", by_entity="orchestrator",
    )

    class Read:
        @staticmethod
        def list_questions(case_id, status=None):
            return []

    assert W.pending_turns(store, Read(), "case-001", "session-1") == []


def test_organizations_none_discovers_every_active_tenant(monkeypatch):
    """The embedded caller's shape: nothing names a tenant up front, so the
    loop has to ask the control plane for every one, each pass."""
    calls = _drained(monkeypatch)
    router = _FakeRouter({"org-a": ["case-1"], "org-b": ["case-2", "case-3"]})

    W.run_loop(router, organizations=None, case=None, interval=0.01,
              no_recon=False, once=True, verbose=False)

    assert router.discover_calls == 1
    assert sorted(c[1] for c in calls) == ["case-1", "case-2", "case-3"]
    assert {c[0] for c in calls} == {"store:org-a", "store:org-b"}


def test_explicit_organizations_skips_discovery(monkeypatch):
    """The CLI's shape: `--organization` names one tenant, so a typo cannot
    silently drain a different one — `list_active_organizations` must not be
    consulted at all when the caller already named who to drain."""
    calls = _drained(monkeypatch)
    router = _FakeRouter({"org-a": ["case-1"], "org-b": ["case-2"]})

    W.run_loop(router, organizations=["org-a"], case=None, interval=0.01,
              no_recon=False, once=True, verbose=False)

    assert router.discover_calls == 0
    assert [c[1] for c in calls] == ["case-1"]


def test_case_filter_narrows_to_one_case_per_organization(monkeypatch):
    calls = _drained(monkeypatch)
    router = _FakeRouter({"org-a": ["case-1", "case-2"]})

    W.run_loop(router, organizations=["org-a"], case="case-2", interval=0.01,
              no_recon=False, once=True, verbose=False)

    assert [c[1] for c in calls] == ["case-2"]


def test_no_recon_reaches_drain_case(monkeypatch):
    calls = _drained(monkeypatch)
    router = _FakeRouter({"org-a": ["case-1"]})

    W.run_loop(router, organizations=["org-a"], case=None, interval=0.01,
              no_recon=True, once=True, verbose=False)

    assert calls[0][2] is True


def test_once_returns_after_a_single_pass(monkeypatch):
    """`once=True` must not touch `stop_event` at all — proof it is a
    single-pass mode, not "stop after the first interval"."""
    _drained(monkeypatch)
    router = _FakeRouter({"org-a": ["case-1"]})
    stop_event = threading.Event()

    W.run_loop(router, organizations=["org-a"], case=None, interval=999,
              no_recon=False, once=True, stop_event=stop_event, verbose=False)

    assert not stop_event.is_set()


def test_stop_event_ends_the_loop_without_waiting_out_the_interval():
    """The whole reason `stop_event` exists: an embedded caller shutting down
    must not block for a stray `interval` seconds. A long interval that never
    elapses proves this returns via the event, not via a timeout."""
    router = _FakeRouter({"org-a": []})
    stop_event = threading.Event()
    stop_event.set()  # already stopped before the first pass

    done = threading.Event()

    def run():
        W.run_loop(router, organizations=["org-a"], case=None, interval=999,
                  no_recon=False, stop_event=stop_event, verbose=False)
        done.set()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    assert done.wait(timeout=2), "run_loop did not return promptly on a pre-set stop_event"
    thread.join(timeout=1)


def test_a_bad_pass_does_not_kill_the_loop(monkeypatch, capsys):
    """Mirrors the top-level try/except's own reasoning (R-37, one level up):
    a transient failure enumerating tenants or cases must not stop future
    passes from being attempted."""
    attempts = {"n": 0}

    class _FlakyRouter(_FakeRouter):
        def list_active_organizations(self):
            attempts["n"] += 1
            if attempts["n"] == 1:
                raise RuntimeError("simulated control-plane hiccup")
            return super().list_active_organizations()

    calls = _drained(monkeypatch)
    router = _FlakyRouter({"org-a": ["case-1"]})
    stop_event = threading.Event()

    def stop_after_second_pass(*_a, **_k):
        if attempts["n"] >= 2:
            stop_event.set()
        return 0

    monkeypatch.setattr(W, "drain_case", lambda *a, **k: (
        calls.append((a[0], a[2], k.get("no_recon"))), stop_after_second_pass())[-1])

    W.run_loop(router, organizations=None, case=None, interval=0.01,
              no_recon=False, stop_event=stop_event, verbose=True)

    assert attempts["n"] >= 2, "the loop must have retried after the first pass failed"
    assert calls, "the second, successful pass must still have drained something"
