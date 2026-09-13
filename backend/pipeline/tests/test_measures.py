"""test_measures.py — measure assignment (§6 step 1) and the inventory it
feeds (§6 step 2).

On a JsonStore and against the REAL chua-a-2026-02 patterns, with the model
call — and only the model call — replaced by a scripted `complete_fn`. There
is no API key in a test run and there must be no second, mock code path in the
module itself, so the seam is a parameter: what these tests exercise is the
real prompt assembly, the real validator and the real re-prompt.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

from pipeline import measures as M  # noqa: E402
from store import project  # noqa: E402
from store.json_store import JsonStore  # noqa: E402

CASE = "chua-a-2026-02"
SRC = ROOT / "tests" / "fixtures" / "cases" / CASE


@pytest.fixture()
def store(tmp_path):
    s = JsonStore(tmp_path)
    project.run(SRC, s, CASE)
    payload = json.loads((SRC / "p2a2" / "5_folded_shape.json").read_text())
    s.write("p2a2_5_folded_shape", {"id": "fs5-001", "payload": payload},
            case_id=CASE, by_entity="system")
    return s


class Scripted:
    """A model that answers from a rule, and records what it was asked."""

    def __init__(self, answer):
        self.answer = answer
        self.seen = []

    def __call__(self, messages, tools, *, case_id, actor, max_tokens=0):
        payload = json.loads(messages[-1]["content"])
        self.seen.append(payload)
        assignments = self.answer(payload, len(self.seen))
        return {"role": "assistant", "content": None, "tool_calls": [
            {"id": f"c{len(self.seen)}", "type": "function",
             "function": {"name": "assign_measures",
                          "arguments": json.dumps({"assignments": assignments})}}]}


def _label(payload, _turn=1, measure="sales.net"):
    """Answer every pattern in the batch with one valid measure."""
    return [{"pattern_id": p["pattern_id"], "measure": measure,
             "flag_type": None, "flag_description": None}
            for p in payload["patterns"]]


# ------------------------------------------------------------------ the ask


def test_the_call_sees_labels_and_nothing_else(store):
    """The quarantine, at the one place a new field could start travelling to
    a model. A pattern carries `member_ids` (28 transaction ids on a daily
    column) and nothing else that could be a value or a cell — but the guard
    is the whitelist, not the current shape of the artifact."""
    llm = Scripted(_label)
    M.assign_measures(store, case_id=CASE, complete_fn=llm, batch_size=200)

    assert llm.seen, "no call was made"
    for payload in llm.seen:
        for pattern in payload["patterns"]:
            assert set(pattern) == set(M._PATTERN_FIELDS)
        text = json.dumps(payload)
        assert "member_ids" not in text
        assert "source_cell" not in text


def test_every_pattern_is_asked_about_once(store):
    llm = Scripted(_label)
    report = M.assign_measures(store, case_id=CASE, complete_fn=llm, batch_size=40)

    asked = [p["pattern_id"] for payload in llm.seen for p in payload["patterns"]]
    assert len(asked) == len(set(asked)) == report["patterns"] == 352
    assert len(llm.seen) == 9, "352 patterns at 40 per call"
    # The registry travels with every batch — the vocabulary is the point.
    assert {m["path"] for m in llm.seen[0]["measures"]} >= {"sales.net", "clearing.cash"}


def test_assignments_are_labelled_but_not_persisted(store):
    """`notes/todo.md` T3 (D1) retired the per-transaction stamp along with
    `pattern_id`/`measure` on the new row shape (`rows.py`) — see the module
    note above where `apply_assignments` used to sit in `measures.py`.
    `assign_measures` still labels every pattern; it just writes nowhere."""
    before = store.read("case_all_transactions", case_id=CASE)["records"]

    llm = Scripted(lambda payload, turn: [
        {"pattern_id": p["pattern_id"],
         "measure": "clearing.card.visa" if "VISA" in p["template"] else "sales.net",
         "flag_type": "subtotal" if p["template"].startswith("Subtotal") else None,
         "flag_description": None}
        for p in payload["patterns"]])
    report = M.assign_measures(store, case_id=CASE, complete_fn=llm, batch_size=400)

    assert report["assigned"] == 352 and not report["rejected"]
    labelled = {a["pattern_id"]: a["measure"] for a in report["assignments"]}
    assert set(labelled.values()) == {"clearing.card.visa", "sales.net"}

    after = store.read("case_all_transactions", case_id=CASE)["records"]
    assert after == before, "assign_measures must not write case_all_transactions"


# ----------------------------------------------------------- the validator


def test_a_measure_outside_the_registry_is_rejected(store):
    """The whole value of a canonical vocabulary is that membership is
    decidable. `clearing.card.grab` is plausible, well-formed, and not in this
    case's registry — so it does not get stored."""
    def answer(payload, turn):
        if turn == 1:
            return [{"pattern_id": p["pattern_id"], "measure": "clearing.card.grab"}
                    for p in payload["patterns"]]
        return _label(payload, turn)

    llm = Scripted(answer)
    report = M.assign_measures(store, case_id=CASE, complete_fn=llm, batch_size=400)

    # Two calls: the proposal, then the itemised re-prompt.
    assert len(llm.seen) == 2
    errors = llm.seen[1]["previous_attempt_errors"]
    assert errors and all("registry" in e["error"] for e in errors)
    assert report["assigned"] == 352 and not report["rejected"]
    assert {a["measure"] for a in report["assignments"]} == {"sales.net"}


def test_a_pattern_left_unanswered_comes_back_in_the_re_prompt(store):
    """G1's rule, kept: silence about a measure is not allowed."""
    def answer(payload, turn):
        rows = _label(payload, turn)
        return rows[:-1] if turn == 1 else rows

    llm = Scripted(answer)
    report = M.assign_measures(store, case_id=CASE, complete_fn=llm, batch_size=400)

    assert len(llm.seen[1]["patterns_you_did_not_answer"]) == 1
    assert report["assigned"] == 352 and not report["rejected"]


def test_still_invalid_after_one_reprompt_is_dropped_not_stored(store):
    """One re-prompt, then it is a reported gap. A validator that keeps
    arguing with a model is a refinement loop, not a gate."""
    llm = Scripted(lambda payload, turn: [
        {"pattern_id": p["pattern_id"], "measure": "not.a.registry.path"}
        for p in payload["patterns"]])
    report = M.assign_measures(store, case_id=CASE, complete_fn=llm, batch_size=400)

    assert len(llm.seen) == 2, "exactly one re-prompt"
    assert report["assigned"] == 0
    assert len(report["rejected"]) == 352
    assert report["assignments"] == []


def test_unassignable_needs_a_reason(store):
    """`measure: null` with no flag is not an answer — it is the silence the
    prompt forbids, dressed as one."""
    accepted, rejected = M.validate_assignments(
        [{"pattern_id": "p1", "measure": None},
         {"pattern_id": "p2", "measure": None, "flag_type": "ambiguous",
          "flag_description": "could be tax or a charge"},
         {"pattern_id": "p3", "measure": "sales.net", "flag_type": "made_up"},
         {"pattern_id": "nope", "measure": "sales.net"}],
        batch_ids={"p1", "p2", "p3"}, known={"sales.net"})

    assert [a["pattern_id"] for a in accepted] == ["p2"]
    assert [(r["pattern_id"], "flag_type" in r or "batch" in r["error"])
            for r in rejected] == [("p1", False), ("p3", True), ("nope", True)]


def test_a_case_with_no_patterns_is_not_an_error(tmp_path):
    """A case projected from a legacy tree has no Bucket 7 rows at all."""
    store = JsonStore(tmp_path)
    project.run(SRC, store, CASE)
    report = M.assign_measures(store, case_id=CASE, complete_fn=_never_called,
                               batch_size=40)
    assert report == {"patterns": 0, "assigned": 0, "unassigned": 0, "rejected": [],
                      "flagged": [], "assignments": []}


def _never_called(*a, **k):
    raise AssertionError("no patterns — there was nothing to ask about")


# ------------------------------------------------------------- the inventory


def test_inventory_is_a_shape_not_data(store):
    """What the planner gets to see: which measures each file reports, at what
    grain, over what periods and outlets. No values, ever.

    `case_measure_inventory` reads whatever `measure` a transaction carries.
    `assign_measures` no longer sets it (`notes/todo.md` T3 — see the module
    note above where `apply_assignments` used to sit in `measures.py`), so
    this stamps it directly, the same VISA-vs-not split the scripted model
    used to answer with (`source_infile_path` is the field the old
    integration test itself relied on to prove that split held), to exercise
    the inventory's own shape independent of how a measure gets assigned.
    """
    doc = store.read("case_all_transactions", case_id=CASE)
    for r in doc["records"]:
        r["measure"] = ("clearing.card.visa"
                        if "VISA" in (r.get("source_infile_path") or "").upper()
                        else "sales.net")
    store.write("case_all_transactions", doc, case_id=CASE, by_entity="system")

    inventory = M.case_measure_inventory(store, CASE)
    assert inventory
    visa = {e["source_file_name"]: e for e in inventory
            if e["measure"] == "clearing.card.visa"}
    # Per FILE, which is the point: the same measure reported by two sources is
    # exactly the pair a tie is proposed over.
    assert len(visa) == 2
    ss = visa["chua-a-Sales-Summary-Feb'26.xlsx"]
    assert ss["dim_coverage"] == {"period_min": "2026-02-01", "period_max": "2026-02-28",
                                  "grains": ["day"], "n_instances": 28}
    assert ss["outlets"] == ["PAV"] and ss["outlet_ever_null"] is False
    # …and the coverage is real, not assumed: SPA carries no VISA row on Feb 1,
    # and the inventory says so rather than claiming a full month.
    assert visa["chua-a-Sales-Payment-Analysis-Feb'26.xlsx"]["dim_coverage"]["period_min"] \
        == "2026-02-02"
    assert not {"value", "source_cell", "values"} & set(ss)


def test_rollups_and_counts_stay_out_of_the_inventory():
    """A side built from a column AND its own subtotal is double the truth.
    `stats.*` is G1's own exclusion — a count ties to nothing."""
    records = [
        {"source_file_name": "a.xlsx", "measure": "sales.net", "flag_type": None,
         "dims": {"period": "2026-02-01", "grain": "day", "outlet": "PAV"}},
        {"source_file_name": "a.xlsx", "measure": "sales.net", "flag_type": "subtotal",
         "dims": {"period": "2026-02", "grain": "month", "outlet": "PAV"}},
        {"source_file_name": "a.xlsx", "measure": "stats.trans_count", "flag_type": None,
         "dims": {"period": "2026-02-01", "grain": "day", "outlet": "PAV"}},
        {"source_file_name": "a.xlsx", "measure": None, "flag_type": None,
         "dims": {"period": "2026-02-01", "grain": "day", "outlet": "PAV"}},
    ]
    inventory = M.build_measure_inventory(records)
    assert [e["measure"] for e in inventory] == ["sales.net"]
    assert inventory[0]["count"] == 1
    assert inventory[0]["dim_coverage"]["grains"] == ["day"]


def test_inventory_records_a_null_outlet_rather_than_hiding_it():
    """G1's `outlet_ever_null`: a side with no outlet cannot be aligned on
    outlet, and the planner is told so rather than proposing an alignment that
    will be rejected."""
    records = [
        {"source_file_name": "b.xlsx", "measure": "clearing.cash", "flag_type": None,
         "dims": {"period": "2026-02-01", "grain": "day", "outlet": None}},
        {"source_file_name": "b.xlsx", "measure": "clearing.cash", "flag_type": None,
         "dims": {"period": "2026-02-02", "grain": "day", "outlet": "PAV"}},
    ]
    entry = M.build_measure_inventory(records)[0]
    assert entry["outlets"] == ["PAV"]
    assert entry["outlet_ever_null"] is True
