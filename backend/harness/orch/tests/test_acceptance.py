"""⑩.3 acceptance — the real end-to-end run, real OpenAI, real recon adapter.

Marked `acceptance`: excluded from `make test`, run deliberately via
`make test-acceptance` because it costs real spend and can take several
minutes (an orch round per LLM decision, plus one recon dispatch's own
tool-calling loop per assigned task).

Assertion philosophy, per ⑩.3 itself: **assert on the manifest, never on the
prose.** A real recon worker is not perfectly reproducible run to run
(p3-recon-spec.md's own "Runtime status" notes: verdict can legitimately
land on MATCHED vs MATCHED_WITH_EXPLANATIONS vs GENUINE_VARIANCE on identical
inputs). `sandbox/golden/chua-a-2026-02/expected_manifest.json` is written as
structural checks for exactly that reason, not a literal manifest to diff.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "harness"))
sys.path.insert(0, str(ROOT / "backend" / "harness" / "agents"))

from orch import run as R  # noqa: E402
from store import project  # noqa: E402
from store.json_store import JsonStore  # noqa: E402
from store.refs import Reference, resolve  # noqa: E402

CASE = "chua-a-2026-02"
SRC = ROOT / "tests" / "fixtures" / "cases" / CASE
GOLDEN = ROOT / "tests" / "fixtures" / "golden" / CASE / "expected_manifest.json"

pytestmark = pytest.mark.acceptance


@pytest.fixture()
def store(tmp_path):
    """A fresh, isolated copy — the acceptance run must not touch (or
    depend on prior mutation of) the shared sandbox/ a developer is using
    for manual/frontend testing."""
    s = JsonStore(tmp_path)
    project.run(SRC, s, CASE)
    return s


def _expected() -> dict:
    return json.loads(GOLDEN.read_text())


def _all_recon_ids(store) -> list[str]:
    return store.list_ids("recon_data_definition", case_id=CASE)


def test_golden_expected_manifest_exists():
    assert GOLDEN.exists(), "sandbox/golden/chua-a-2026-02/expected_manifest.json must be committed"
    exp = _expected()
    assert exp["case_id"] == CASE


def test_every_recon_reaches_a_verdict(store):
    """Independent of what any single turn touches — every recon the case
    projects must have at least one result. True from the projection alone,
    but worth asserting here too since ⑩.3 lists it as part of the target."""
    exp = _expected()
    ids = _all_recon_ids(store)
    assert set(exp["all_recons_must_reach_a_verdict"]) <= set(ids)
    for rid in exp["all_recons_must_reach_a_verdict"]:
        results = store.read("recon_data_results", case_id=CASE, id=rid)
        assert results, f"{rid} has no result"


def test_golden_case_manifest(store):
    """The real, full run: turn -> orch loop -> real recon dispatch as
    needed -> gate -> close-out. One LLM-driven pass, asserted against the
    manifest per ⑩.3."""
    exp = _expected()
    turn_id = R.write_turn(store, CASE, text="reconcile the card family for February")
    out = R.trigger(store, CASE, turn_id, worker=_live_worker(store))

    assert out["verdict"] not in exp["verdict_must_not_be"], (
        "goal_met on this case means ⑦ has the original bug — q-02 is open and "
        "SUMMARY!E22 is a live defect, so nothing here is actually fully resolved"
    )
    assert out["verdict"] in exp["verdict_one_of"]

    manifest = out["manifest"]
    assert len(manifest["flags"]) >= exp["flags"]["min_count"], (
        f"expected >= {exp['flags']['min_count']} flags (E22/L40/T38-family defects), got 0"
    )

    resolver = _resolver_for(store)
    # evidence[] and flags[] are raw {ref_type, ref_id[, text]} References;
    # require_user_action[]/remaining_require_user_action[] carry
    # {gap, description[, question]} (gate.py) — the gap id is orch-state
    # internal (not a Reference), only a linked question is checked here.
    for item in manifest["evidence"] + manifest["flags"]:
        ref = {"ref_type": item["ref_type"], "ref_id": item["ref_id"]}
        assert resolver(ref) is not None, f"unresolvable reference in manifest: {ref}"
    for item in manifest["require_user_action"] + manifest["remaining_require_user_action"]:
        if item.get("question"):
            ref = {"ref_type": "question", "ref_id": item["question"]}
            assert resolver(ref) is not None, f"unresolvable question reference: {ref}"


def _resolver_for(store):
    def _r(ref: dict):
        try:
            return resolve(Reference(ref["ref_type"], ref["ref_id"]), store=store,
                           ctx={"case_id": CASE, "session": R.SESSION})
        except Exception:
            return None

    return _r


def _live_worker(store):
    """`live_worker(store, case_id)` — it takes the store because the CellStore
    is built from `case_workbooks`. This was calling it with one argument,
    which is a TypeError the moment the test runs; it needs real OpenAI spend,
    so nothing in `make test` ever reached the line."""
    import recon_adapter

    return recon_adapter.live_worker(store, CASE)
