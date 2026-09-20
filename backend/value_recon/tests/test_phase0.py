"""test_phase0.py — propose a relationship, propose a plan, approve it.

Run: `python3 -m pytest backend/value_recon/tests/test_phase0.py -q`

Parametrised over both stores/repos like `test_recon_repo.py` for the pure
`phase0` functions; the `run.py` wiring test (verdict off the turn ->
`approve` -> a real `file_relationship`) runs once, against `JsonStore` —
it drives the real `run.trigger()`, not a reimplementation of its answer
branch, which is the point of it.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "harness"))
sys.path.insert(0, str(ROOT / "backend" / "harness" / "agents"))

psycopg = pytest.importorskip("psycopg")

from store.json_store import JsonStore  # noqa: E402
from store.pg_store import PgStore  # noqa: E402
from store.port import NotFound  # noqa: E402
from store.recon_repo import JsonReconRepo, PgReconRepo  # noqa: E402
from value_recon import phase0  # noqa: E402

CASE = "case-01"

LHS = [{"file_id": "file-001", "sheets": ["Sheet1"]}]
RHS = [{"file_id": "file-002", "sheets": ["Sheet1"]}]
TXNS = [
    {"transaction_id": "aaaaaaaa", "file_id": "file-001", "sheet": "Sheet1",
     "source_row": 2, "columns": {"Amount": 100, "Date": "2026-01-01"},
     "note": None, "edit_log": []},
    {"transaction_id": "bbbbbbbb", "file_id": "file-002", "sheet": "Sheet1",
     "source_row": 2, "columns": {"Total": 100, "Invoice Date": "2026-01-01"},
     "note": None, "edit_log": []},
]
PARAMS = {
    "columns": {"amount": {"file-001": "Amount", "file-002": "Total"},
               "date": {"file-001": "Date", "file-002": "Invoice Date"}},
    "sum-and-compare": {"field": "amount", "delta-type": "absolute", "delta-range": 0.01},
    "match-exactly": [], "match-within-delta": {"date": {"delta-type": "days", "delta-range": 1}},
    "space-nearest": [5, 10, 15], "max-days-before": [1, 2, 3], "max-days-after": [1, 2, 3],
    "batch-size": 20,
}
CASE_METADATA = {
    "name": "Case One", "mode": "accounting", "registry_version": "v1",
    "measures": [], "period_start": "2026-01-01", "period_end": "2026-01-31",
    "catalogue_version": "none", "tolerance_policies": {}, "tie_types": [],
}


def _seed_pg_files(pg: PgStore) -> None:
    for fid in ("file-001", "file-002"):
        pg.write("file_profiles", {
            "file_id": fid, "key": fid, "filename": f"{fid}.xlsx", "content_hash": "h",
            "uploaded_at": "2026-01-01T00:00:00Z",
            "sheets": ["Sheet1"], "money_columns": [], "columns": [],
        }, case_id=CASE, by_entity="system")


@pytest.fixture(params=["json", "pg"])
def env(request, tmp_path):
    """`(store, repo)` — a case with two files and matching transactions."""
    if request.param == "json":
        store = JsonStore(tmp_path)
        store.write("case_metadata", CASE_METADATA, case_id=CASE, by_entity="system")
        for fid in ("file-001", "file-002"):
            store.write("file_profiles", {
                "file_id": fid, "key": fid, "filename": f"{fid}.xlsx", "content_hash": "h",
                "sheets": ["Sheet1"], "money_columns": [], "columns": [],
            }, case_id=CASE, id=fid, by_entity="system")
        store.write("case_all_transactions", {"records": TXNS}, case_id=CASE,
                    by_entity="system")
        return store, JsonReconRepo(tmp_path)

    pool = request.getfixturevalue("pool")
    pg = PgStore(pool)
    pg.write("case_metadata", CASE_METADATA, case_id=CASE, by_entity="system")
    _seed_pg_files(pg)
    pg.write("case_all_transactions", {"records": TXNS}, case_id=CASE, by_entity="system")
    return pg, PgReconRepo(pool)


def _propose(store, **overrides):
    kwargs = dict(about="statement vs invoices", relationship_type="value",
                 lhs=LHS, rhs=RHS, params=PARAMS, by_entity="agent-recon")
    kwargs.update(overrides)
    return phase0.propose_relationship(store, CASE, **kwargs)


# --------------------------------------------------------- propose_relationship --

def test_propose_relationship_mints_sequential_plan_ids(env):
    store, _ = env
    r1 = _propose(store)
    r2 = _propose(store)
    assert r1["plan_id"] == "plan-01"
    assert r2["plan_id"] == "plan-02"

    plan = store.read("recon_plan", case_id=CASE, id="plan-01")
    assert plan["phase"] == "proposed"
    assert plan["file_relationship_id"] is None
    assert plan["proposal"] == {"relationship_type": "value", "lhs": LHS, "rhs": RHS,
                                "params": PARAMS}


def test_propose_relationship_refuses_an_unknown_file(env):
    store, _ = env
    bad_rhs = [{"file_id": "file-099", "sheets": ["Sheet1"]}]
    out = _propose(store, rhs=bad_rhs)
    assert "refused" in out and "file-099" in out["refused"]


def test_propose_relationship_refuses_an_empty_side(env):
    store, _ = env
    out = _propose(store, rhs=[])
    assert out == {"refused": "rhs is empty"}


def test_propose_relationship_refuses_unsupported_relationship_type(env):
    store, _ = env
    out = _propose(store, relationship_type="value-reconciliation")
    assert out == {"refused": "relationship_type must be 'value'; it is the only supported "
                   "relationship type"}
    assert store.list_ids("recon_plan", case_id=CASE) == []


def test_propose_relationship_refuses_a_singular_sheet_key(env):
    store, _ = env
    out = _propose(store, lhs=[{"file_id": "file-001", "sheet": "Sheet1"}])
    assert "refused" in out and "must name one or more sheets" in out["refused"]
    assert store.list_ids("recon_plan", case_id=CASE) == []


def test_propose_relationship_returns_every_validate_params_error(env):
    store, _ = env
    bad_params = dict(PARAMS)
    bad_params["show-only"] = ["not-a-real-field"]
    out = _propose(store, params=bad_params)
    assert "refused" in out and isinstance(out["refused"], list) and out["refused"]


# ------------------------------------------------------------------- propose_plan --

def test_propose_plan_opens_one_card(env):
    store, _ = env
    plan_id = _propose(store)["plan_id"]
    out = phase0.propose_plan(store, CASE, summary="Match them", session="session-1",
                              steps=[{"plan_id": plan_id, "why": "why not"}],
                              by_entity="agent-recon")
    assert out["status"] == "awaiting_approval"
    q = store.read("questions", case_id=CASE, id=out["question_id"])
    assert q["kind"] == "plan_approval"
    assert q["proposal"]["steps"] == [
        {"plan_id": plan_id, "about": "statement vs invoices", "why": "why not"}]
    assert q["blocks"] == [{"ref_type": "recon-plan", "ref_id": plan_id}]


def test_propose_plan_refuses_an_unknown_plan_id(env):
    store, _ = env
    out = phase0.propose_plan(store, CASE, summary="x", session="session-1",
                              steps=[{"plan_id": "plan-99", "why": "?"}],
                              by_entity="agent-recon")
    assert "refused" in out


def test_re_proposing_the_same_open_plan_does_not_open_a_second_card(env):
    store, _ = env
    plan_id = _propose(store)["plan_id"]
    steps = [{"plan_id": plan_id, "why": "why not"}]
    first = phase0.propose_plan(store, CASE, summary="Match them", session="session-1",
                                steps=steps, by_entity="agent-recon")
    second = phase0.propose_plan(store, CASE, summary="Match them (reworded)",
                                 session="session-1", steps=steps, by_entity="agent-recon")
    assert second["question_id"] == first["question_id"]
    assert len(store.list_ids("questions", case_id=CASE)) == 1


def test_a_second_plan_does_not_open_a_card_while_one_is_still_open(env):
    """"One open card at a time" holds even for a DIFFERENT plan — proposing
    again is telling the model to stop and wait, not to queue a second ask."""
    store, _ = env
    p1 = _propose(store)["plan_id"]
    p2 = _propose(store, about="a different pair")["plan_id"]
    first = phase0.propose_plan(store, CASE, summary="one", session="session-1",
                                steps=[{"plan_id": p1, "why": "a"}], by_entity="agent-recon")
    second = phase0.propose_plan(store, CASE, summary="two", session="session-1",
                                 steps=[{"plan_id": p2, "why": "b"}], by_entity="agent-recon")
    assert second["status"] == "awaiting_approval"
    assert second["question_id"] == first["question_id"]
    assert len(store.list_ids("questions", case_id=CASE)) == 1


def test_a_revised_plan_opens_a_fresh_card_once_the_first_is_answered(env):
    store, _ = env
    p1 = _propose(store)["plan_id"]
    first = phase0.propose_plan(store, CASE, summary="one", session="session-1",
                                steps=[{"plan_id": p1, "why": "a"}], by_entity="agent-recon")

    q = store.read("questions", case_id=CASE, id=first["question_id"])
    store.write("questions", {**q, "status": "answered", "answer": {
        "text": "run the debit half first", "answered_at": "2026-01-01T00:00:00+00:00",
        "by_entity": "human", "verdict": "amended"}},
        case_id=CASE, by_entity="human", id=first["question_id"])

    p2 = _propose(store, about="a different pair")["plan_id"]
    second = phase0.propose_plan(store, CASE, summary="two", session="session-1",
                                 steps=[{"plan_id": p2, "why": "b"}], by_entity="agent-recon")
    assert second["question_id"] != first["question_id"]


# ---------------------------------------------------------------------- approve --

def test_approve_writes_the_relationship_and_confirms_the_plan(env):
    store, repo = env
    plan_id = _propose(store)["plan_id"]
    qid = phase0.propose_plan(store, CASE, summary="Match them", session="session-1",
                              steps=[{"plan_id": plan_id, "why": "why not"}],
                              by_entity="agent-recon")["question_id"]

    out = phase0.approve(store, repo, CASE, qid, "usr-001")
    rel_id = out["created"][0]["file_relationship_id"]

    rel = repo.get_relationship(CASE, rel_id)
    assert rel["params"] == PARAMS
    assert rel["lhs"] == LHS and rel["rhs"] == RHS

    plan = store.read("recon_plan", case_id=CASE, id=plan_id)
    assert plan["phase"] == "confirmed"
    assert plan["proposal"] is None
    assert plan["file_relationship_id"] == rel_id


def test_approve_is_idempotent(env):
    store, repo = env
    plan_id = _propose(store)["plan_id"]
    qid = phase0.propose_plan(store, CASE, summary="Match them", session="session-1",
                              steps=[{"plan_id": plan_id, "why": "why not"}],
                              by_entity="agent-recon")["question_id"]
    first = phase0.approve(store, repo, CASE, qid, "usr-001")
    second = phase0.approve(store, repo, CASE, qid, "usr-001")
    assert first["created"] == second["created"]


def test_approve_normalizes_legacy_singular_sheet_entries(env):
    """Historical proposals remain approvable after the side-shape migration."""
    store, repo = env
    plan_id = _propose(store)["plan_id"]
    plan = store.read("recon_plan", case_id=CASE, id=plan_id)
    plan["proposal"]["lhs"] = [{"file_id": "file-001", "sheet": "Sheet1"}]
    plan["proposal"]["rhs"] = [{"file_id": "file-002", "sheet": "Sheet1"}]
    store.write("recon_plan", plan, case_id=CASE, id=plan_id, by_entity="agent-recon")
    qid = phase0.propose_plan(store, CASE, summary="Match them", session="session-1",
                              steps=[{"plan_id": plan_id, "why": "legacy fixture"}],
                              by_entity="agent-recon")["question_id"]

    out = phase0.approve(store, repo, CASE, qid, "usr-001")
    rel = repo.get_relationship(CASE, out["created"][0]["file_relationship_id"])
    assert rel["lhs"] == LHS and rel["rhs"] == RHS


# --------------------------------------------------------- the run.py wiring --

def _no_model_past_the_answer_branch(monkeypatch, R):
    """What these tests assert — the answer branch's writes — all happens inside
    `run.trigger()` BEFORE `drive()`. They used to call the real `trigger()` with
    no stub and swallow whatever `drive()` raised; it raised only because the
    model call failed. That was two REAL model calls per test (the session
    titler, then the orch loop): ~80s of 429 backoff each with no credits, real
    spend and a real orch round with them. The blanket `except` would also have
    hidden a genuine error in the answer branch itself. Stub both, so `trigger()`
    runs the real answer branch and nothing after it can fail or bill."""
    monkeypatch.setattr(R.llm_client, "complete", lambda *a, **k: "Test session")
    monkeypatch.setattr(R, "drive", lambda *a, **k: {"rounds": 0})


def test_a_scripted_approved_answer_turn_drives_approval_through_run_py(tmp_path, monkeypatch):
    """Not a reimplementation of the answer branch — this calls the real
    `run.trigger()`, and asserts on the answer branch's own writes, which land
    before `drive()` runs."""
    from orch import run as R  # noqa: PLC0415 — needs backend/harness on sys.path
    _no_model_past_the_answer_branch(monkeypatch, R)

    store = JsonStore(tmp_path)
    store.write("case_metadata", CASE_METADATA, case_id=CASE, by_entity="system")
    for fid in ("file-001", "file-002"):
        store.write("file_profiles", {
            "file_id": fid, "key": fid, "filename": f"{fid}.xlsx", "content_hash": "h",
            "sheets": ["Sheet1"], "money_columns": [], "columns": [],
        }, case_id=CASE, id=fid, by_entity="system")
    store.write("case_all_transactions", {"records": TXNS}, case_id=CASE, by_entity="system")

    plan_id = _propose(store)["plan_id"]
    qid = phase0.propose_plan(store, CASE, summary="Match them", session=R.SESSION,
                              steps=[{"plan_id": plan_id, "why": "why not"}],
                              by_entity="agent-recon")["question_id"]

    R.ensure_session(store, CASE, session=R.SESSION)
    turn_id = R.write_turn(store, CASE, text="Approved — run this plan.", session=R.SESSION,
                           extra={"answers_question": qid,
                                  "payload": {"verdict": "approved"}})

    R.trigger(store, CASE, turn_id, session=R.SESSION, explicit_question_id=qid,
             worker=None, debug_dir=None)

    q = store.read("questions", case_id=CASE, id=qid)
    assert q["answer"]["verdict"] == "approved"

    plan = store.read("recon_plan", case_id=CASE, id=plan_id)
    assert plan["phase"] == "confirmed"
    assert plan["proposal"] is None
    rel_id = plan["file_relationship_id"]
    assert rel_id is not None

    rel = store.read("file_relationship", case_id=CASE, id=rel_id)
    assert rel["params"] == PARAMS


def test_an_amended_answer_never_calls_approve(tmp_path, monkeypatch):
    """The other branch of D4 — `amended` is just the answer text the
    proposing model reads; the plan stays `proposed`."""
    from orch import run as R  # noqa: PLC0415
    _no_model_past_the_answer_branch(monkeypatch, R)

    store = JsonStore(tmp_path)
    store.write("case_metadata", CASE_METADATA, case_id=CASE, by_entity="system")
    for fid in ("file-001", "file-002"):
        store.write("file_profiles", {
            "file_id": fid, "key": fid, "filename": f"{fid}.xlsx", "content_hash": "h",
            "sheets": ["Sheet1"], "money_columns": [], "columns": [],
        }, case_id=CASE, id=fid, by_entity="system")
    store.write("case_all_transactions", {"records": TXNS}, case_id=CASE, by_entity="system")

    plan_id = _propose(store)["plan_id"]
    qid = phase0.propose_plan(store, CASE, summary="Match them", session=R.SESSION,
                              steps=[{"plan_id": plan_id, "why": "why not"}],
                              by_entity="agent-recon")["question_id"]

    R.ensure_session(store, CASE, session=R.SESSION)
    turn_id = R.write_turn(store, CASE, text="Run the debit half first.", session=R.SESSION,
                           extra={"answers_question": qid,
                                  "payload": {"verdict": "amended"}})
    R.trigger(store, CASE, turn_id, session=R.SESSION, explicit_question_id=qid,
             worker=None, debug_dir=None)

    q = store.read("questions", case_id=CASE, id=qid)
    assert q["answer"]["verdict"] == "amended"
    plan = store.read("recon_plan", case_id=CASE, id=plan_id)
    assert plan["phase"] == "proposed"
    assert plan["file_relationship_id"] is None
