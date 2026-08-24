"""test_session_title.py — auto-naming a session off its first real turn.

`_maybe_title_session` is tested directly (unit, no LLM, no full drive loop)
and through `trigger()` end-to-end (using the same `chua-a-2026-02` fixture +
`ScriptedOrch` stub `test_entry.py` uses for a full round trip), because the
gate that matters — "pleasantry never spends a call, real query does, and
never twice" — lives partly in `trigger()`'s call site and partly inside the
function itself.

Run: `python3 -m pytest backend/harness/orch/tests/test_session_title.py -q`
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "harness"))

from orch import intent, run as R  # noqa: E402
from store import project  # noqa: E402
from store.json_store import JsonStore  # noqa: E402

CASE = "chua-a-2026-02"
SRC = ROOT / "tests" / "fixtures" / "cases" / CASE


@pytest.fixture(scope="module")
def base(tmp_path_factory):
    s = JsonStore(tmp_path_factory.mktemp("sandbox"))
    project.run(SRC, s, CASE)
    return s


@pytest.fixture()
def store(base, tmp_path):
    import shutil
    s = JsonStore(tmp_path)
    shutil.copytree(base.root / "cases", s.root / "cases")
    # `_maybe_title_session` reads `session_metadata`, which `write_turn`
    # creates lazily via `ensure_session` — the "via trigger" tests below get
    # it that way, but the direct-unit tests call `_maybe_title_session`
    # without ever writing a turn first, so it is seeded here for both.
    R.ensure_session(s, CASE, session=R.SESSION)
    return s


def _tool(name, args):
    return {"id": f"c-{name}", "type": "function",
            "function": {"name": name, "arguments": json.dumps(args)}}


class ScriptedOrch:
    """The same minimal orient/plan/resolve/draft script `test_entry.py`
    uses — this file cares about `trigger()`'s title side effect, not about
    exercising a different orch trajectory."""

    def __init__(self):
        self.n = 0

    def __call__(self, messages, tools, *, case_id, actor, max_tokens=2048):
        if actor == "orchestrator":
            self.n += 1
        if actor == "intent-classifier":
            return {"role": "assistant", "content": "routing",
                    "tool_calls": [_tool("classify", {"intent": "new_query",
                                                      "confidence": "high"})]}
        if actor == "critic":
            return {"role": "assistant", "content": "checked",
                    "tool_calls": [_tool("critique", {"passed": True, "reason": "ok"})]}
        if self.n == 1:
            return {"role": "assistant", "content": "Planning the work.",
                    "tool_calls": [_tool("set_objectives",
                                         {"objectives": [{"text": "reconcile the cards"}]})]}
        if self.n == 2:
            return {"role": "assistant", "content": "Adding a gap.",
                    "tool_calls": [_tool("amend_gaps", {"add": [
                        {"objective_id": "obj-01", "description": "card family tie"}]})]}
        if self.n == 3:
            return {"role": "assistant", "content": "recon-004 settles it.",
                    "tool_calls": [_tool("update_gap", {
                        "gap_id": "gap-01", "status": "resolved",
                        "resolved_by": [{"ref_type": "recon", "ref_id": "recon-004"}]})]}
        return {"role": "assistant", "content": "Drafting.",
                "tool_calls": [_tool("submit_to_critic", {
                    "draft_reply": "The card family ties for February except Feb 5 and Feb 11.",
                    "claims": [{"text": "the cards tie except Feb 5/11",
                                "evidence": [{"ref_type": "recon", "ref_id": "recon-004"}]}]})]}


@pytest.fixture()
def scripted(monkeypatch):
    stub = ScriptedOrch()
    monkeypatch.setattr(R.llm_client, "complete_with_tools", stub)
    monkeypatch.setattr(intent.llm_client, "complete_with_tools", stub)
    from orch import closeout, loop
    monkeypatch.setattr(loop.llm_client, "complete_with_tools", stub)
    monkeypatch.setattr(closeout.llm_client, "complete_with_tools", stub)
    return stub


# --------------------------------------------------- _maybe_title_session --

def test_generates_and_writes_a_title(store, monkeypatch):
    seen = {}

    def fake_complete(system, user, *, case_id, actor, max_tokens=1024):
        seen["system"] = system
        seen["user"] = user
        seen["actor"] = actor
        return "February Card Reconciliation"

    monkeypatch.setattr(R.llm_client, "complete", fake_complete)
    R._maybe_title_session(store, CASE, R.SESSION, "reconcile the card family for February")

    assert seen["user"] == "reconcile the card family for February"
    assert seen["actor"] == "title-generator"
    row = store.read("session_metadata", case_id=CASE, session=R.SESSION)
    assert row["title"] == "February Card Reconciliation"


def test_strips_quotes_and_whitespace(store, monkeypatch):
    monkeypatch.setattr(R.llm_client, "complete",
                        lambda *a, **kw: '  "February Card Reconciliation"  ')
    R._maybe_title_session(store, CASE, R.SESSION, "reconcile the cards")
    row = store.read("session_metadata", case_id=CASE, session=R.SESSION)
    assert row["title"] == "February Card Reconciliation"


def test_never_fires_twice(store, monkeypatch):
    calls = {"n": 0}

    def fake_complete(*a, **kw):
        calls["n"] += 1
        return f"Title {calls['n']}"

    monkeypatch.setattr(R.llm_client, "complete", fake_complete)
    R._maybe_title_session(store, CASE, R.SESSION, "first real question")
    R._maybe_title_session(store, CASE, R.SESSION, "a second, unrelated question")

    assert calls["n"] == 1, "the second call must be a no-op once the title moved off default"
    row = store.read("session_metadata", case_id=CASE, session=R.SESSION)
    assert row["title"] == "Title 1"


def test_never_overwrites_a_title_someone_set_on_purpose(store, monkeypatch):
    """Whether that title came from a user's explicit rename or from this
    function's own earlier run — either way, once it is off the defaults it
    is off limits."""
    store.write("session_metadata",
                {**store.read("session_metadata", case_id=CASE, session=R.SESSION),
                 "title": "My renamed chat"},
                case_id=CASE, by_entity="system", session=R.SESSION)

    def fail_if_called(*a, **kw):
        raise AssertionError("must not call the model for an already-named session")

    monkeypatch.setattr(R.llm_client, "complete", fail_if_called)
    R._maybe_title_session(store, CASE, R.SESSION, "another question")
    row = store.read("session_metadata", case_id=CASE, session=R.SESSION)
    assert row["title"] == "My renamed chat"


def test_a_broken_model_call_leaves_the_default_title_in_place(store, monkeypatch):
    def boom(*a, **kw):
        raise RuntimeError("openai call failed: rate limited")

    monkeypatch.setattr(R.llm_client, "complete", boom)
    R._maybe_title_session(store, CASE, R.SESSION, "reconcile the cards")  # must not raise
    row = store.read("session_metadata", case_id=CASE, session=R.SESSION)
    assert row["title"] in R._DEFAULT_TITLES


def test_empty_model_output_leaves_the_default_title_in_place(store, monkeypatch):
    monkeypatch.setattr(R.llm_client, "complete", lambda *a, **kw: "   ")
    R._maybe_title_session(store, CASE, R.SESSION, "reconcile the cards")
    row = store.read("session_metadata", case_id=CASE, session=R.SESSION)
    assert row["title"] in R._DEFAULT_TITLES


# ------------------------------------------------------------- via trigger --

def test_pleasantry_turn_never_renames(store, scripted, monkeypatch):
    def fail_if_called(*a, **kw):
        raise AssertionError("a greeting must not spend a title call")

    monkeypatch.setattr(R.llm_client, "complete", fail_if_called)
    turn_id = R.write_turn(store, CASE, text="hi")
    out = R.trigger(store, CASE, turn_id)
    assert out["routing"] == "pleasantry"
    row = store.read("session_metadata", case_id=CASE, session=R.SESSION)
    assert row["title"] in R._DEFAULT_TITLES


def test_real_query_renames_the_session_end_to_end(store, scripted, monkeypatch):
    monkeypatch.setattr(R.llm_client, "complete",
                        lambda *a, **kw: "February Card Reconciliation")
    turn_id = R.write_turn(store, CASE, text="reconcile the card family for February")
    R.trigger(store, CASE, turn_id)
    row = store.read("session_metadata", case_id=CASE, session=R.SESSION)
    assert row["title"] == "February Card Reconciliation"
