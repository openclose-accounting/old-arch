"""test_parity.py — the same harness turn, on files and on Postgres.

This is the test the whole two-adapter design exists to make possible, and the
one that earns it. `test_store.py` and `test_pg_store.py` each prove an adapter
against its own expectations; neither can catch the failure that actually
matters, which is the two adapters quietly disagreeing about what the harness
wrote. A `handled` flag with no column, an assistant turn carrying prose the
schema forbids, a `seq` that means insertion order on one side and a stored
integer on the other — every one of those passes both suites and breaks the
first time a real organization is switched over.

So: drive one scripted turn through `orch.run.trigger` against a `JsonStore`
and a `PgStore` seeded identically, then compare what came out.

The comparison is deliberately asymmetric, because the two representations are:

- A **row has every column**, including the ones holding null. A **document
  omits** what it does not carry. So the assertion is that the document is a
  SUBSET of the row and every shared field agrees.
- A row also carries its **scoping columns** (`case_id`, `session_id`,
  `thread`); the document leaves those implicit in its path. So a column the
  document lacks is only allowed to be null, or one of those three.
- **Timestamps** are wall-clock on both sides and differ by milliseconds.
  Presence is asserted, value cannot be.
- **Key order** is not preserved by `jsonb`. Comparison is by content.

Anything else that differs is a real divergence and should fail here. Six did
on the first run — see the C0/C2 notes in `json_store.py`, `state.py`,
`closeout.py`, `layout.py` and this file's sibling migration.
"""

from __future__ import annotations

import datetime as _dt
import json
import sys
from decimal import Decimal
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "harness"))

pytest.importorskip("psycopg")

from orch import intent, run as R  # noqa: E402
from store.json_store import JsonStore  # noqa: E402
from store.layout import spec_for  # noqa: E402
from store.pg_store import PgStore  # noqa: E402
from store.port import NotFound  # noqa: E402

CASE = "case-parity"
USER = "usr-001"

# What one scripted turn touches. Not every artifact in the registry — an
# artifact the turn never writes is empty on both sides and proves nothing.
COMPARED = [
    ("turns", {"session": R.SESSION}),
    ("session_metadata", {"session": R.SESSION}),
    ("questions", {}),
    ("orch_submitTo_user", {}),
]

VOLATILE = {"created_at", "updated_at", "handled_at", "asked_at"}

# Implicit in a document's PATH, explicit as a row's columns. A column the
# document lacks is allowed to be one of these — or null, and nothing else.
IMPLIED_BY_PATH = {"case_id", "session_id", "thread"}

# The converse: `JsonStore` stamps provenance on EVERY non-Bucket-1 write,
# while the schema carries it only on the tables that declared the column —
# `session_metadata`, for one, has neither. Not a bug in either adapter: the
# file store cannot know which tables have the column, and inventing one in
# Postgres to match would be a column nothing reads.
STAMPED_ON_DISK_ONLY = {"by_entity", "by_user_id"}


def _assert_same(js_value, pg_value, where: str) -> None:
    """The document must be a subset of the row, agreeing everywhere they meet."""
    if js_value is None or pg_value is None:
        assert js_value == pg_value, f"{where}: present on one store only"
        return
    if isinstance(js_value, list):
        assert len(js_value) == len(pg_value), f"{where}: different row counts"
        for i, (j, p) in enumerate(zip(js_value, pg_value)):
            _assert_same(j, p, f"{where}[{i}]")
        return

    for key, expected in js_value.items():
        if key not in pg_value:
            assert key in STAMPED_ON_DISK_ONLY, \
                f"{where}: {key!r} is on disk and has no column"
            continue
        assert pg_value[key] == expected, f"{where}: {key!r} differs"

    unexplained = {k: v for k, v in pg_value.items()
                   if k not in js_value and v is not None and k not in IMPLIED_BY_PATH}
    assert not unexplained, f"{where}: row has values the document does not: {unexplained}"


def _norm(value):
    """Content, with wall-clock and key order taken out."""
    if isinstance(value, dict):
        return {k: _norm(v) for k, v in sorted(value.items()) if k not in VOLATILE}
    if isinstance(value, (list, tuple)):
        return [_norm(v) for v in value]
    if isinstance(value, (_dt.datetime, _dt.date)):
        return "<timestamp>"
    if isinstance(value, Decimal):
        return float(value)
    return value


def _snapshot(store) -> dict:
    """Every compared artifact, read back through the port."""
    out: dict[str, object] = {}
    for name, scope in COMPARED:
        spec = spec_for(name)
        if spec.kind == "record":
            out[name] = [_norm(store.read(name, case_id=CASE, id=i, **scope))
                         for i in store.list_ids(name, case_id=CASE, **scope)]
            continue
        try:
            out[name] = _norm(store.read(name, case_id=CASE, **scope))
        except NotFound:
            out[name] = None
    return out


# ------------------------------------------------------------------ seeding --

def _seed(store) -> None:
    """The same case on both sides, written through the port.

    Minimal on purpose: the full projection's parity is `project.py`'s own
    business, and seeding 4993 transactions here would make this test about
    the projection instead of about the turn.
    """
    store.ingest_raw("users", {"user_id": USER, "clerk_user_id": "user_2parity"},
                     case_id=CASE, id=USER)
    store.write("case_metadata", {
        "case_id": CASE, "name": "Case One", "mode": "accounting", "registry_version": "v1",
        "measures": [],
        "catalogue_version": "none", "tolerance_policies": {}, "tie_types": [],
        "period_start": "2026-01-01", "period_end": "2026-01-31",
    }, case_id=CASE, by_entity="system")
    for fid in ("file-001", "file-002"):
        store.write("file_profiles", {
            "file_id": fid, "key": fid, "filename": f"{fid}.xlsx",
            "content_hash": fid, "uploaded_at": "2026-01-01T00:00:00Z",
            "sheets": ["Sheet1"], "money_columns": [], "columns": [],
        }, case_id=CASE, id=fid, by_entity="system")


@pytest.fixture()
def stores(tmp_path, pool):
    js = JsonStore(tmp_path / "sandbox")
    pg = PgStore(pool)
    for s in (js, pg):
        _seed(s)
    return js, pg


def _tool(name, args):
    return {"id": f"c-{name}", "type": "function",
            "function": {"name": name, "arguments": json.dumps(args)}}


class _Scripted:
    """A complete minimal run: orient, plan, resolve, draft. Deterministic, so
    the only differences between the two runs come from the STORE."""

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
            return {"role": "assistant", "content": "Planning.",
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
                        "resolved_by": [{"ref_type": "file", "ref_id": "file-001"}]})]}
        return {"role": "assistant", "content": "Drafting.",
                "tool_calls": [_tool("submit_to_critic", {
                    "draft_reply": "The card family ties for February.",
                    "claims": [{"text": "the cards tie",
                                "evidence": [{"ref_type": "file", "ref_id": "file-001"}]}]})]}


@pytest.fixture()
def scripted(monkeypatch):
    from orch import closeout, loop
    stub = _Scripted()
    for mod in (R, intent, loop, closeout):
        monkeypatch.setattr(mod.llm_client, "complete_with_tools", stub)
    monkeypatch.setattr(R.llm_client, "complete",
                        lambda *args, **kwargs: "Reconcile Card Family")
    return stub


def _run_turn(store) -> dict:
    turn_id = R.write_turn(store, CASE, text="reconcile the card family",
                           by_user_id=USER)
    return R.trigger(store, CASE, turn_id, worker=None)


# -------------------------------------------------------------------- tests --

def test_one_turn_produces_the_same_artifacts_on_both_stores(stores, scripted):
    js, pg = stores

    js_out = _run_turn(js)
    scripted.n = 0                     # same script, same starting point
    pg_out = _run_turn(pg)

    assert js_out["reply"] == pg_out["reply"] == "reply-001"
    assert js_out["thread"] == pg_out["thread"]
    assert js_out["verdict"] == pg_out["verdict"]

    js_snap, pg_snap = _snapshot(js), _snapshot(pg)
    for artifact, _ in COMPARED:
        _assert_same(js_snap[artifact], pg_snap[artifact], artifact)


def test_the_turn_is_claimed_identically_on_both_stores(stores, scripted):
    js, pg = stores
    _run_turn(js)
    scripted.n = 0
    _run_turn(pg)

    for store in (js, pg):
        turn = store.read("turns", case_id=CASE, session=R.SESSION)[0]
        assert turn["handled_by"] == "turn-001"
        assert turn["handled_at"] is not None
        assert R._is_handled(store, CASE, "turn-001")


def test_the_assistant_turn_carries_a_reference_not_prose(stores, scripted):
    """The shape `turns_shape` enforces. The file store has no constraint to
    catch it, so without this the two only disagree in production."""
    js, pg = stores
    _run_turn(js)
    scripted.n = 0
    _run_turn(pg)

    for store in (js, pg):
        assistant = [t for t in store.read("turns", case_id=CASE, session=R.SESSION)
                     if t["type"] == "assistant"]
        assert len(assistant) == 1
        assert assistant[0]["reply_id"] == "reply-001"
        assert assistant[0].get("text") is None


def test_reset_leaves_both_stores_in_the_same_state(stores, scripted):
    js, pg = stores
    _run_turn(js)
    scripted.n = 0
    _run_turn(pg)

    for store in (js, pg):
        store.reset(case_id=CASE, level="session")

    js_snap, pg_snap = _snapshot(js), _snapshot(pg)
    for artifact, _ in COMPARED:
        _assert_same(js_snap[artifact], pg_snap[artifact], artifact)
    assert js_snap["turns"] == []
    assert js_snap["session_metadata"] is None, "the session row goes with the reset"
    for store in (js, pg):
        assert store.read("case_metadata", case_id=CASE)["case_id"] == CASE
        assert store.list_ids("recon_data", case_id=CASE) == []


def test_orch_state_round_trips_through_both_stores(stores, scripted):
    """`save` then `load` — the path a RESUMED thread takes. A single turn
    never reads its own state back, so the rename of `session`/`answers_turn`
    to `session_id`/`thread` would otherwise only break on the second message.
    """
    from orch import state as S

    js, pg = stores
    _run_turn(js)
    scripted.n = 0
    _run_turn(pg)

    loaded = {}
    for label, store in (("json", js), ("pg", pg)):
        assert S.exists(store, CASE, R.SESSION, "turn-001")
        st = S.load(store, CASE, R.SESSION, "turn-001")
        assert st.case_id == CASE
        assert st.session == R.SESSION
        assert st.answers_turn == "turn-001"
        loaded[label] = _norm(st.as_dict())

    assert loaded["json"] == loaded["pg"], "a resumed thread must see the same state"
