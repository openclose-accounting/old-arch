"""recon_runtime.py — the live v2 recon runtime: what actually runs when
agent_intent routes an event to recon. This is the successor to the legacy
one-shot orchestrator.py (v1 layout, frozen session-0): same case
configuration, same underlying verification/hypothesis/cross-tie logic
(verifier.py/suba_tie.py/suba_crosstie.py/suba_tie_ai.py — all untouched),
but event-driven and writing the v2 split layout (spec §2) — conversation in
cases/<id>/sessions/session-<n>/, analysis in cases/<id>/p3/session-<n>/
located via clientapi's p3_session_dir().

Design addendum (2026-07-22, "agent_recon becomes a full tool-calling
loop") — the real behavior change this module implements: the old
`_Battery` class was a single bespoke, linear script hardcoding tie-001
through tie-007 + xtie-001 for this one case, dispatched in a fixed order
inside `accept_plan()`. That's gone. In its place:

  - TIE_CATALOG below is the one new piece the design docs don't specify —
    a lookup from tie_id to its real Tie/TargetSpec (the cell/sheet/column
    coordinates), extracted verbatim from the old `_Battery` so the numbers
    don't change. It's what makes a *generic* `subA_tie(tie_id, ...)`
    dispatch tool possible instead of a bespoke per-tie script.
  - `_ToolContext` implements the eight tools agent_recon.py's loop calls
    (tie_data/get_plan_status/get_findings_digest/get_open_questions/
    amend_plan/subA_tie/ask_user/reply) — injected into
    `agent_recon.run_loop()` as plain callables, so agent_recon.py itself
    never imports CellStore/harness/DispatchPacket (the raw-file ban holds
    by construction, same trick the heuristic `wake()`/`draft_coverage_plan`
    always used).
  - `handle()` collapses to: a deterministic bootstrap (profiling + the
    tender-claiming plan draft — unaffected by this redesign, still
    LLM-free) the first time a case is touched, then ONE call into
    agent_recon's loop for every event after that — no more
    start_recon/accept_plan/decline_plan/answer_question ladder, no more
    hardcoded q-plan-1/q-01/q-02 (question ids are minted dynamically by
    the `ask_user` tool now).
  - `phase` is retired — `contracts.session.aggregate_status()` computes a
    read-time open/caught-up badge from plan-entry statuses instead.

Single-writer preserved: only this module (via session_loop's drain) writes
session.jsonl / turns.jsonl / audit.jsonl / the p3 tree; platform-api still
only appends inbox.jsonl.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "services" / "p3-reconciliation"))
sys.path.insert(0, str(ROOT / "backend" / "harness" / "agents"))
sys.path.insert(0, str(ROOT / "backend" / "services" / "client-api"))

from contracts.dispatch import Anchor, Selector, SideSpec, TargetSpec, Tie, Transform  # noqa: E402
from contracts.outcome import VERDICT_REQUIRED_FIELDS  # noqa: E402
from contracts.plan import CoveragePlan, PlanEntry  # noqa: E402
from contracts.session import aggregate_status  # noqa: E402

import agent_recon  # noqa: E402
import build_profiles  # noqa: E402
import suba_crosstie  # noqa: E402
import suba_tie  # noqa: E402
import suba_tie_ai  # noqa: E402
from assembler import assemble_internal_consistency_packet, assemble_tie_packet  # noqa: E402
from cellstore import CellStore  # noqa: E402
from findings_log import FindingsLog  # noqa: E402
from harness import NOT_APPLICABLE, run_subA  # noqa: E402
from residuals import FamilyResidual, net_residuals  # noqa: E402
from session_store import now_iso  # noqa: E402
from verifier import reexecute as verifier_reexecute  # noqa: E402
from verifier import resolve_side, verify_tie  # noqa: E402

from pipeline.db_runner import fetch_workbook, list_workbooks  # noqa: E402

from legacy_session import _session_dir, p3_session_dir  # noqa: E402

CASE_ID = "chua-a-2026-02"
FILE_NAMES = {
    "SS": "chua-a-Sales-Summary-Feb'26.xlsx",
    "SPA": "chua-a-Sales-Payment-Analysis-Feb'26.xlsx",
    "CIH": "chua-a-CASH-IN-HAND-REPORT-(PAV)-022026.xlsx",
    "CCR": "chua-a-CREDIT-CARD-RECONCILITION-2026-CBSB.xlsx",
}


# ---------------------------------------------------------------- file layer

def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()]


def _append_jsonl(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(json.dumps(row, default=str) + "\n")


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, default=str))


def _write_tie_stage(work_tie_dir: Path, tie_id: str, round_no: int, stage: str,
                      dispatched_to: str, payload: dict) -> None:
    """Persists one stage of one dispatch round into the tie's single
    combined `work/tie/<tie_id>.json` file — a JSON array of round entries,
    round-major. Re-writing an existing round (crash-recovery replay, or a
    tool call that re-derives the same round) updates just that round's
    entry in place."""
    path = work_tie_dir / f"{tie_id}.json"
    rounds = json.loads(path.read_text()) if path.exists() else []
    entry = next((r for r in rounds if r.get("round") == round_no), None)
    if entry is None:
        entry = {"round": round_no, "dispatched_to": dispatched_to}
        rounds.append(entry)
    entry["dispatched_to"] = dispatched_to
    entry[stage] = payload
    rounds.sort(key=lambda r: r["round"])
    _write_json(path, rounds)


def _gate_detail(result) -> dict:
    """Expands harness.run_subA's terse exit_name into what the gate
    actually checked and why, derived from the HarnessResult transcript it
    already produces."""
    proposed = next((t["proposed_outcome"] for t in result.transcript if "proposed_outcome" in t), None)
    detail = {"gate_function": "agents.harness.run_subA (design.md sec 7.4's mediated exit loop)",
              "exit": result.exit_name, "exit_code": result.exit_code, "checks": []}
    if proposed is None:
        detail["checks"].append({
            "check": "schema", "result": "skipped",
            "note": f"worker exited via {result.exit_name!r} before proposing an outcome — the "
                    "gate's schema check only runs once a worker returns a proposed outcome"})
        return detail

    verdict = proposed["verdict"]
    rejected = any(t.get("exit") == "gate_rejected" for t in result.transcript)
    schema_check = {
        "check": "schema",
        "description": "verdict-conditional required fields present (contracts/outcome.py VERDICT_REQUIRED_FIELDS)",
        "verdict_checked": verdict,
        "required_fields": list(VERDICT_REQUIRED_FIELDS.get(verdict, ())),
        "result": "fail" if rejected else "pass"}
    if rejected:
        schema_check["errors"] = next(t["errors"] for t in result.transcript if t.get("exit") == "gate_rejected")
    detail["checks"].append(schema_check)

    numeric_verdicts = ("MATCHED", "MATCHED_WITH_EXPLANATIONS", "LABEL_MISMATCH_RESOLVED",
                        "STRUCTURAL_MISPARSE_RESOLVED")
    if not rejected and verdict in numeric_verdicts:
        detail["checks"].append({
            "check": "reexecution",
            "description": "re-run reported numbers against source cells (harness.py's reexecute_fn), "
                            "numeric verdicts only",
            # R-56: this used to read "not_configured" because recon_runtime
            # passed reexecute_fn=None and the check had never once executed.
            # It is wired now — kinds with a Tie get verifier.reexecute, kinds
            # without get the explicit NOT_APPLICABLE sentinel — so reaching
            # this branch un-rejected means the numbers were re-derived from
            # the source cells and agreed.
            "result": "pass",
            "note": "re-executed against source cells via verifier.reexecute"})
    return detail


def _gate_not_run(reason: str) -> dict:
    """For outcomes a deterministic heuristic builds directly (tie-002,
    tie-006, xtie-001) without ever calling harness.run_subA."""
    return {"gate_function": "agents.harness.run_subA (design.md sec 7.4's mediated exit loop)",
            "exit": "not_gated", "exit_code": None, "checks": [], "note": reason}


def _session_state(case_id: str) -> dict:
    rows = _read_jsonl(_session_dir(case_id) / "session.jsonl")
    return rows[-1] if rows else {}


def _commit_session(case_id: str, **updates) -> dict:
    """Append a new state row = last row + updates, revision+1 (spec §4.4:
    session.jsonl is state revisions, last row = current)."""
    state = _session_state(case_id)
    state.update(updates)
    state["revision"] = state.get("revision", 0) + 1
    _append_jsonl(_session_dir(case_id) / "session.jsonl", state)
    return state


def _audit(case_id: str, what: str, produced_by: str, **extra) -> None:
    path = _session_dir(case_id) / "audit.jsonl"
    rows = _read_jsonl(path)
    seq = (rows[-1]["seq"] + 1) if rows else 1
    _append_jsonl(path, {"seq": seq, "ts": now_iso(), "what": what,
                         "produced_by": produced_by, **extra})


def _next_attempt(p3dir: Path, tie_id: str) -> int:
    """Generalizes what used to be _Battery's hardcoded attempt=1 / a2's
    hardcoded attempt=2 literals: read however many rounds already exist for
    this tie and dispatch the next one."""
    path = p3dir / "work" / "tie" / f"{tie_id}.json"
    if not path.exists():
        return 1
    rounds = json.loads(path.read_text())
    return (max((r.get("round", 0) for r in rounds), default=0) + 1) if rounds else 1


def _latest_outcome(p3dir: Path, tie_id: str) -> dict | None:
    path = p3dir / "work" / "tie" / f"{tie_id}.json"
    if not path.exists():
        return None
    rounds = json.loads(path.read_text())
    return rounds[-1].get("3_outcome") if rounds else None


def _entry_for_tie(plan: CoveragePlan, tie_id: str) -> PlanEntry | None:
    return next((e for e in plan.entries if e.tie_id == tie_id), None)


# ---------------------------------------------------------------- digest

def session_digest(case_id: str) -> dict:
    """What agent_intent/agent_chat get to see: the open/caught-up
    aggregate, open questions, whether recon has started. Never raw
    analysis files. `phase` is retired (2026-07-22) — nothing routes on
    this anymore, including `handle()` itself."""
    state = _session_state(case_id)
    open_qs = [q for q in state.get("pending_questions", []) if q.get("status") == "open"]
    p3dir = p3_session_dir(case_id)
    plan_path = p3dir / "plan.json"
    plan_entries = json.loads(plan_path.read_text()).get("entries", []) if plan_path.exists() else []
    return {
        "status": aggregate_status(plan_status={e["id"]: e for e in plan_entries},
                                   pending_questions=state.get("pending_questions", [])),
        "recon_started": plan_path.exists(),
        "open_questions": [{"question_id": q["question_id"], "text": q.get("text", "")}
                           for q in open_qs],
        "confirmed": state.get("confirmed", []),
        "findings_summary": state.get("findings_summary", {}),
    }


# ---------------------------------------------------------------- deterministic bootstrap

def _cellstore(store, case_id: str = CASE_ID) -> CellStore:
    """The workbooks, out of `case_workbooks` — never off disk.

    This used to read `tests/fixtures/input/*.xlsx` directly, which made the
    recon runtime depend on a checkout rather than on the case it was handed.
    The bytes now come through the port, so this works identically against
    Postgres and against a JsonStore root (`case_workbooks` is Bucket 1 in both,
    `b1-raw/input/{id}` on disk).

    Matched by FILENAME rather than by `file_profiles.key`: `file_profiles` is
    empty on a freshly seeded organization — nothing mints it yet
    (`dashboard.md` P-01) — so keying off it would break on exactly the cases
    this is meant to run against. `case_workbooks.filename` is written by
    `put_workbook` at upload and is always there.
    """
    by_filename = {v: k for k, v in FILE_NAMES.items()}
    blobs: dict[str, bytes] = {}
    for file_id in list_workbooks(store, case_id=case_id):
        filename, blob = fetch_workbook(store, case_id=case_id, file_id=file_id)
        key = by_filename.get(filename)
        if key is not None:
            blobs[key] = blob

    missing = sorted(set(FILE_NAMES) - set(blobs))
    if missing:
        # Loudly, and here. A CellStore built without SS fails later inside
        # `index_range` with a KeyError that says nothing about the real cause.
        raise FileNotFoundError(
            f"case {case_id!r} is missing workbooks {missing} in case_workbooks; "
            f"upload them with pipeline.db_runner.put_workbook()"
        )

    cs = CellStore(blobs)
    cs.index_range("SS", "Sheet1", "P9:AN36")
    cs.index_range("CCR", "MBB MERCHANT STATEMENT", "C675:N702")
    cs.index_range("CCR", "SINOPAY MERCHANT STATEMENT", "C675:T702")
    cs.index_range("CCR", "SUMMARY ", "A1:E22")
    return cs


def _tender_totals(cs: CellStore) -> dict[str, float]:
    cols = ("AIRASIA:P ALIPAY:Q AMEX:R BEEPIT:S CASH:T CREDIT:U CV50:V CXMPOINT:W CXMWALLET:X "
            "DIANPING:Y MASTER:Z MYDEBIT:AA OC:AB ONLINETRANSFER:AC OTHER:AD PREPAID:AE "
            "SHOPEEPAY:AF STAFF:AG TNG:AH UNION:AI UNIONPAY:AJ UPI:AK VISA:AL VOUCHER:AM "
            "WECHATPAY:AN").split()
    totals = {}
    for pair in cols:
        tender, col = pair.split(":")
        total = sum((c["value"] or 0) for c in cs.read_column("SS", "Sheet1", col, 9, 36))
        totals[tender] = round(total, 2)
    return totals


def _known_families(tender_totals: dict[str, float]) -> dict[str, dict]:
    """The tie catalogue's prior — which counterpart each tender family
    expects, plus (2026-07-22) which tie_id in TIE_CATALOG a confirmed
    entry dispatches to."""
    return {
        "cash": {"family": "cash <-> cash book", "source": "SS.CASH(T)",
                 "counterpart": "CIH.CASHIER(E)", "claims_tenders": ["CASH"], "tie_id": "tie-001"},
        "ss_spa": {"family": "SS <-> SPA cross-check", "source": "SS (8 tenders)",
                   "counterpart": "SPA", "tie_id": "tie-002",
                   "claims_tenders": ["AMEX", "CASH", "MASTER", "MYDEBIT", "ONLINETRANSFER",
                                      "TNG", "VISA", "CV50"]},
        "amex": {"family": "AMEX <-> acquirer", "source": "SS.AMEX(R)",
                 "counterpart": "CCR/MBB!C", "claims_tenders": ["AMEX"], "tie_id": "tie-003"},
        "card_credit": {"family": "card-credit <-> acquirer", "source": "SS.VISA(AL)+MASTER(Z)",
                        "counterpart": "CCR/MBB!L", "claims_tenders": ["VISA", "MASTER"],
                        "tie_id": "tie-004"},
        "card_debit": {"family": "card-debit <-> acquirer", "source": "SS.MYDEBIT(AA)",
                       "counterpart": "CCR/MBB!F+I", "claims_tenders": ["MYDEBIT"], "tie_id": "tie-005"},
        "tng": {"family": "TNG <-> wallet statement", "source": "SS.TNG(AH)",
                "counterpart": "CCR/SINOPAY", "claims_tenders": ["TNG"], "tie_id": "tie-006"},
        "online": {"family": "ONLINETRANSFER <-> bank statement",
                   "source": "SS.ONLINETRANSFER(AC)", "counterpart": None,
                   "missing_document": True,
                   "note": f"RM{tender_totals['ONLINETRANSFER']:,.2f} for Feb 2026; "
                           f"no bank statement among the four uploaded files",
                   "claims_tenders": ["ONLINETRANSFER"]},
        "cv50": {"family": "CV50 (internal voucher)", "source": "SS.CV50(V)", "counterpart": None,
                 "waived": True, "rationale": "internal RM50 cash-voucher scheme, not a "
                                              "settlement instrument", "claims_tenders": ["CV50"]},
    }


def _bootstrap(case_id: str, store) -> None:
    """Profiling + plan draft (design addendum: "keep the two existing
    deterministic bootstraps exactly as deterministic as they are today,
    explicitly not folded into agent_recon's tool loop"). Runs once, the
    first time a case has never been touched.

    `store` is threaded in purely to reach the workbooks: they live in
    `case_workbooks` now, not in the checkout. Everything else this function
    writes still goes to the legacy p3 tree — that is what makes this the
    legacy path."""
    p3dir = p3_session_dir(case_id)
    profile_paths = build_profiles.build_and_persist()
    profiles_dir = p3dir / "profiles"
    profiles_dir.mkdir(parents=True, exist_ok=True)
    for src in profile_paths.values():
        shutil.copy2(src, profiles_dir / src.name)
    _audit(case_id, "profiling_complete", "profiler_scan", files=len(profile_paths))

    cs = _cellstore(store, case_id)
    tender_totals = _tender_totals(cs)
    plan = agent_recon.draft_coverage_plan(tender_totals=tender_totals,
                                           known_families=_known_families(tender_totals))
    # SUMMARY's hardcoded in-transit cells (E13/E22) aren't a tender-claiming
    # concern — draft_coverage_plan's post-check only covers SS columns — so
    # this entry is appended directly, same "loud, never silent" spirit.
    plan.entries.append(PlanEntry(
        id=f"plan-{len(plan.entries) + 1:02d}", family="SUMMARY internal consistency",
        source="CCR/SUMMARY!E13,E22", counterpart=None, status="proposed",
        rationale="agent-initiated: decode hardcoded in-transit cells against their "
                  "formula-derivable sources", tie_id="tie-007"))
    _write_json(p3dir / "plan.json", plan.as_dict())
    _write_json(p3dir / "input.json", {"tender_totals": tender_totals})
    _audit(case_id, "plan_drafted", "coverage_planner", entries=len(plan.entries))


# ---------------------------------------------------------------- tie catalogue
# The one piece the design docs don't specify: a lookup from tie_id to its
# real Tie/TargetSpec, extracted verbatim from the old _Battery script so the
# acceptance numbers don't change. This is what makes subA_tie generic.

def _build_tie_catalog() -> dict:
    tie1 = Tie(relationship_type="cash<->cash_book",
               lhs=SideSpec(Anchor("h", "Sheet1", file_name="SS"),
                           Selector(["T"], row_start=9, row_end=36, date_column="B")),
               rhs=SideSpec(Anchor("h", "CASH COLLECTION", file_name="CIH"),
                           Selector(["E"], row_start=8, row_end=35, date_column="A")))
    tie3 = Tie(relationship_type="amex<->acquirer",
               lhs=SideSpec(Anchor("h", "Sheet1", file_name="SS"),
                           Selector(["R"], row_start=9, row_end=36, date_column="B")),
               rhs=SideSpec(Anchor("h", "MBB MERCHANT STATEMENT", file_name="CCR"),
                            Selector(["C"], row_start=675, row_end=702, date_column="A")))
    tie4 = Tie(relationship_type="card-credit",
               lhs=SideSpec(Anchor("h", "Sheet1", file_name="SS"),
                           Selector(["AL", "Z"], row_start=9, row_end=36, date_column="B"),
                           Transform(combine=["AL", "Z"])),
               rhs=SideSpec(Anchor("h", "MBB MERCHANT STATEMENT", file_name="CCR"),
                            Selector(["L"], row_start=675, row_end=702, date_column="A")),
               composite_day_match_min=0.9)
    tie5 = Tie(relationship_type="card-debit",
               lhs=SideSpec(Anchor("h", "Sheet1", file_name="SS"),
                           Selector(["AA"], row_start=9, row_end=36, date_column="B")),
               rhs=SideSpec(Anchor("h", "MBB MERCHANT STATEMENT", file_name="CCR"),
                            Selector(["F", "I"], row_start=675, row_end=702, date_column="A"),
                            Transform(combine=["F", "I"])),
               composite_day_match_min=0.9)
    return {
        "tie-001": {"kind": "ai_simple", "family": "cash <-> cash book", "tie": tie1,
                    "sheets": ["SS!Sheet1", "CIH!CASH COLLECTION"]},
        "tie-002": {"kind": "per_tender", "family": "SS <-> SPA cross-check",
                    "sheets": ["SS!Sheet1", "SPA!Sheet1"]},
        "tie-003": {"kind": "ai_simple", "family": "AMEX <-> acquirer", "tie": tie3,
                    "sheets": ["SS!Sheet1", "CCR!MBB MERCHANT STATEMENT"],
                    "guidance_hint": (" Note: MBB!C703 (dated 2026-03-01) holds Feb's total, "
                                     "corroborated by SUMMARY!J16 + SPA!C38=20 — a label/date "
                                     "shift, not a real mismatch, once you find it via "
                                     "reverse_lookup or by noting the sums already agree.")},
        "tie-004": {"kind": "ai_composite_paired", "family": "card-credit <-> acquirer", "tie": tie4,
                    "pair": "tie-005", "sheets": ["SS!Sheet1", "CCR!MBB MERCHANT STATEMENT"],
                    "family_group": "card_wallet"},
        "tie-005": {"kind": "ai_composite_paired", "family": "card-debit <-> acquirer", "tie": tie5,
                    "pair": "tie-004", "sheets": ["SS!Sheet1", "CCR!MBB MERCHANT STATEMENT"],
                    "family_group": "card_wallet"},
        "tie-006": {"kind": "lag", "family": "TNG / wallet (SS <-> SINOPAY)",
                    "sheets": ["SS!Sheet1", "CCR!SINOPAY MERCHANT STATEMENT"],
                    "family_group": "card_wallet"},
        "tie-007": {"kind": "internal_consistency", "family": "SUMMARY internal consistency",
                    "sheets": ["CCR!SUMMARY "],
                    "targets": [("E22", "D5-D21", "SUMMARY "), ("E13", "D5-D12", "SUMMARY ")]},
    }


TIE_CATALOG = _build_tie_catalog()

_CROSS_FAMILY_TIES = {"tie-004": "card-credit", "tie-005": "card-debit", "tie-006": "wallet"}


# ---------------------------------------------------------------- tool implementations

class _ToolContext:
    """Implements the eight tools agent_recon.run_loop() calls, injected as
    plain callables — agent_recon.py itself never imports CellStore/harness/
    DispatchPacket, this class is the only thing here that does."""

    def __init__(self, case_id: str, store):
        self.case_id = case_id
        self.store = store
        self.p3dir = p3_session_dir(case_id)
        self.findings = FindingsLog(self.p3dir / "findings.jsonl")
        self._cellstore_cache: CellStore | None = None
        self._pending_origins: list[str] = []

    # -- shared plumbing ---------------------------------------------------

    def _cs(self) -> CellStore:
        if self._cellstore_cache is None:
            self._cellstore_cache = _cellstore(self.store, self.case_id)
        return self._cellstore_cache

    def _plan(self) -> CoveragePlan:
        path = self.p3dir / "plan.json"
        return CoveragePlan.from_dict(json.loads(path.read_text())) if path.exists() else CoveragePlan()

    def _plan_write(self, plan: CoveragePlan) -> None:
        _write_json(self.p3dir / "plan.json", plan.as_dict())

    def _pending_questions(self) -> list[dict]:
        return _session_state(self.case_id).get("pending_questions", [])

    def _active_hypotheses(self) -> list[dict]:
        rows = _read_jsonl(self.p3dir / "hypotheses.jsonl")
        merged: dict[str, dict] = {}
        for r in rows:
            hid = r.get("id")
            if hid is not None:
                merged.setdefault(hid, {}).update(r)
        return [h for h in merged.values() if h.get("status") == "active"]

    def _reexecute_fn(self, catalog):
        """R-56: the gate's re-execution check, finally wired.

        Returns a callable the harness runs on numeric verdicts — it re-resolves
        both sides from the source cells and diffs the fresh numbers against
        what the worker claimed. Kinds with no `Tie` object (per-tender, lag,
        internal-consistency) have nothing to re-execute and get the explicit
        NOT_APPLICABLE sentinel rather than a silent None.

        ⚠️ This path had never executed before this change, so the first runs
        against a known-good case may surface INVALID_OUTCOME. That is the
        check working, not the adapter failing.
        """
        tie = catalog.get("tie")
        if tie is None:
            return NOT_APPLICABLE

        def _run(outcome):
            class _Claimed:
                tie_id = outcome.proposal_id
                lhs_sum = outcome.lhs_sum or 0.0
                rhs_sum = outcome.rhs_sum or 0.0

                def match_str(self):
                    return outcome.match

            cs = self._cs()
            lhs = resolve_side(cs, tie.lhs, tie.lhs.selector.row_start,
                               tie.lhs.selector.row_end,
                               file_name=tie.lhs.anchor.file_name,
                               sheet_name=tie.lhs.anchor.sheet_name,
                               date_column=tie.lhs.selector.date_column)
            rhs = resolve_side(cs, tie.rhs, tie.rhs.selector.row_start,
                               tie.rhs.selector.row_end,
                               file_name=tie.rhs.anchor.file_name,
                               sheet_name=tie.rhs.anchor.sheet_name,
                               date_column=tie.rhs.selector.date_column)
            return verifier_reexecute(tie, lhs, rhs, _Claimed())

        return _run

    def _ai_worker(self):
        return lambda p, cs, h: suba_tie_ai.diagnose_tie_llm(p, cs, h, case_id=self.case_id)

    def _wake_guidance(self, tie_id: str, family: str) -> str:
        guidance_map = agent_recon.wake(batch=[{"tie_id": tie_id, "family": family}],
                                        findings_tail=self.findings.read_all(),
                                        active_hypotheses=self._active_hypotheses(),
                                        case_id=self.case_id)
        return guidance_map.get(tie_id, "")

    def _mark_confirmed_tie(self, tie_id: str) -> None:
        state = _session_state(self.case_id)
        confirmed = state.get("confirmed", [])
        if tie_id not in confirmed:
            _commit_session(self.case_id, confirmed=confirmed + [tie_id])

    # -- read tools ---------------------------------------------------------

    def tie_data(self, *, tie_id: str | None = None, family: str | None = None,
                sheet: str | None = None, status: str | None = None,
                verdict: str | None = None, query: str | None = None,
                include_history: bool = False) -> dict:
        plan = self._plan()
        entries = [e for e in plan.entries if e.tie_id]
        if tie_id:
            entries = [e for e in entries if e.tie_id == tie_id]
        if family:
            entries = [e for e in entries if family.lower() in e.family.lower()]
        if sheet:
            matching = {tid for tid, c in TIE_CATALOG.items()
                       if any(sheet in s for s in c.get("sheets", []))}
            entries = [e for e in entries if e.tie_id in matching]
        if status:
            entries = [e for e in entries if e.status == status]
        if query and not any((tie_id, family, sheet, status)):
            ql = query.lower()
            entries = [e for e in entries if ql in e.family.lower() or ql in (e.tie_id or "").lower()]

        rows = []
        for e in entries:
            outcome = _latest_outcome(self.p3dir, e.tie_id)
            if verdict and (not outcome or outcome.get("verdict") != verdict):
                continue
            row = {"tie_id": e.tie_id, "plan_id": e.id, "family": e.family, "status": e.status,
                  "latest_verdict": outcome.get("verdict") if outcome else None,
                  "related_hypotheses": [h["id"] for h in self._active_hypotheses()],
                  "related_questions": [q["question_id"] for q in self._pending_questions()
                                        if q.get("origin") == e.tie_id]}
            if include_history:
                path = self.p3dir / "work" / "tie" / f"{e.tie_id}.json"
                row["history"] = json.loads(path.read_text()) if path.exists() else []
            rows.append(row)
        return {"ties": rows}

    def get_plan_status(self, *, family: str | None = None) -> dict:
        entries = self._plan().entries
        if family:
            entries = [e for e in entries if family.lower() in e.family.lower()]
        return {"entries": [e.as_dict() for e in entries]}

    def get_findings_digest(self, *, types: list[str] | None = None,
                            since_seq: int | None = None) -> dict:
        rows = self.findings.read_all()
        if since_seq is not None:
            rows = [r for r in rows if r.get("seq", 0) > since_seq]
        if types:
            rows = [r for r in rows if r.get("type") in types]
        return {"findings": rows[-40:]}

    def get_open_questions(self) -> dict:
        return {"questions": [q for q in self._pending_questions() if q.get("status") == "open"]}

    # -- mid-loop actions -----------------------------------------------------

    def amend_plan(self, *, entries: list[dict]) -> dict:
        plan = self._plan()
        results = []
        for spec in entries:
            op = spec.get("op")
            if op == "add":
                new_id = f"plan-{len(plan.entries) + 1:02d}"
                plan.entries.append(PlanEntry(
                    id=new_id, family=spec.get("family", ""), source=spec.get("source", ""),
                    counterpart=spec.get("counterpart"), status="proposed",
                    rationale=spec.get("rationale"), tie_id=spec.get("tie_id")))
                results.append({"id": new_id, "op": op, "ok": True})
                continue

            eid = spec.get("id")
            e = plan.get(eid) if eid else None
            if e is None:
                results.append({"id": eid, "op": op, "ok": False, "error": "no such plan entry"})
                continue
            if op == "confirm":
                if e.status != "proposed":
                    results.append({"id": eid, "op": op, "ok": False,
                                   "error": f"status is {e.status!r}, not 'proposed'"})
                    continue
                e.status = "confirmed"
                results.append({"id": eid, "op": op, "ok": True})
            elif op == "edit":
                if e.status != "proposed":
                    results.append({"id": eid, "op": op, "ok": False,
                                   "error": f"status is {e.status!r} — only 'proposed' entries are editable"})
                    continue
                for k in ("family", "source", "counterpart", "rationale", "tie_id"):
                    if spec.get(k) is not None:
                        setattr(e, k, spec[k])
                results.append({"id": eid, "op": op, "ok": True})
            elif op == "remove":
                if e.status != "proposed":
                    results.append({"id": eid, "op": op, "ok": False,
                                   "error": f"status is {e.status!r} — only 'proposed' entries removable"})
                    continue
                plan.entries.remove(e)
                results.append({"id": eid, "op": op, "ok": True})
            elif op == "resolve_exception":
                if e.status != "tied_with_open_exception":
                    results.append({"id": eid, "op": op, "ok": False,
                                   "error": f"status is {e.status!r}, not 'tied_with_open_exception'"})
                    continue
                e.status = "tied"
                e.exception = {**(e.exception or {}), "client_followup_pending": False,
                              "resolution": spec.get("note", "")}
                results.append({"id": eid, "op": op, "ok": True})
            else:
                results.append({"id": eid, "op": op, "ok": False, "error": f"unknown op {op!r}"})
        self._plan_write(plan)
        return {"results": results}

    def subA_tie(self, *, tie_id: str, guidance: str, answers: list[dict] | None = None) -> dict:
        catalog = TIE_CATALOG.get(tie_id)
        if catalog is None:
            return {"error": f"unknown tie_id {tie_id!r} — known ties: {sorted(TIE_CATALOG)}"}

        plan = self._plan()
        entry = _entry_for_tie(plan, tie_id)
        work_tie_dir = self.p3dir / "work" / "tie"
        existing = (work_tie_dir / f"{tie_id}.json").exists()
        attempt = _next_attempt(self.p3dir, tie_id)

        if not existing:
            if entry is None:
                return {"error": f"{tie_id} has no linked plan entry — amend_plan to add one first"}
            if entry.status != "confirmed":
                return {"error": f"{entry.id} ({tie_id}) is {entry.status!r}, not 'confirmed' — "
                                 "confirm it with amend_plan before a first dispatch"}

        kind = catalog["kind"]
        if kind == "ai_simple":
            outcome, note = self._dispatch_ai_simple(tie_id, catalog, attempt, guidance, answers)
        elif kind == "ai_composite_paired":
            self._ensure_swap_netting_hypothesis()
            outcome, note = self._dispatch_ai_simple(tie_id, catalog, attempt, guidance, answers)
        elif kind == "per_tender":
            outcome, note = self._dispatch_per_tender(tie_id, attempt)
        elif kind == "lag":
            outcome, note = self._dispatch_lag(tie_id, attempt)
        elif kind == "internal_consistency":
            outcome, note = self._dispatch_internal_consistency(tie_id, catalog, attempt, guidance, answers)
        else:
            return {"error": f"unhandled catalogue kind {kind!r}"}

        if entry is not None:
            plan = self._plan()
            e = plan.get(entry.id)
            if e is not None:
                e.status = "confirmed" if note else "tied"
                self._plan_write(plan)
                if e.status == "tied":
                    self._mark_confirmed_tie(tie_id)

        result = {"tie_id": tie_id, "attempt": attempt, "verdict": outcome.get("verdict"),
                  "match": outcome.get("match"), "narrative": outcome.get("narrative")}
        if note:
            result["needs_human"] = note
            self._pending_origins.append(tie_id)

        if catalog.get("family_group") == "card_wallet":
            alert = self._check_cross_family_escalation()
            if alert:
                result["cross_family_alert"] = alert
                self._pending_origins.append("xtie-001")
        return result

    def ask_user(self, *, text: str, options: list[str] | None = None) -> dict:
        state = _session_state(self.case_id)
        qid = f"q-{state.get('next_question_seq', 0) + 1}"
        # `_pending_origins` accumulates across every subA_tie call this
        # turn (never reset by an unrelated dispatch that produced no note)
        # so the origin recorded here is whichever tie/escalation actually
        # needed a human, not just whatever was dispatched last.
        origin = self._pending_origins.pop() if self._pending_origins else "agent_recon"
        qs = state.get("pending_questions", []) + [
            {"question_id": qid, "text": text, "status": "open", "origin": origin}]
        _commit_session(self.case_id, pending_questions=qs, next_question_seq=state.get("next_question_seq", 0) + 1)
        _audit(self.case_id, "question_asked", "agent_recon", question_id=qid)
        if origin == "xtie-001":
            plan = self._plan()
            changed = False
            for e in plan.entries:
                if e.exception and e.exception.get("question_id") is None:
                    e.exception["question_id"] = qid
                    changed = True
            if changed:
                self._plan_write(plan)
        return {"question_id": qid}

    def reply(self, *, text: str) -> dict:
        return {"ok": True}

    # -- dispatch kinds (private) --------------------------------------------

    def _dispatch_ai_simple(self, tie_id, catalog, attempt, guidance, answers):
        active_hyps = self._active_hypotheses()
        full_guidance = " ".join(s for s in [
            guidance, catalog.get("guidance_hint", ""),
            self._wake_guidance(tie_id, catalog["family"])] if s)
        packet = assemble_tie_packet(tie_id=tie_id, attempt=attempt, tie=catalog["tie"],
                                     sheets=catalog["sheets"], guidance=full_guidance,
                                     case_map={"files": list(FILE_NAMES.values())},
                                     active_hypotheses=active_hyps, hints_in_scope=[],
                                     answers=answers or [])
        dispatch = {"tie_id": packet.tie_id, "attempt": packet.attempt, "objective": packet.objective,
                   "sheets": packet.sheets, "guidance": packet.guidance, "answers": packet.answers,
                   "context": packet.context, "budgets": {"turns": packet.budgets.turns,
                   "tool_calls": packet.budgets.tool_calls, "reverse_lookups": packet.budgets.reverse_lookups}}
        result = run_subA(packet, worker_fn=self._ai_worker(), cellstore=self._cs(),
                          active_hypotheses=active_hyps,
                          reexecute_fn=self._reexecute_fn(catalog))
        outcome = result.outcome.as_dict()
        dispatched_to = outcome.get("produced_by", "suba_tie")
        work_tie_dir = self.p3dir / "work" / "tie"
        _write_tie_stage(work_tie_dir, tie_id, attempt, "1_dispatch", dispatched_to, dispatch)
        _write_tie_stage(work_tie_dir, tie_id, attempt, "3_outcome", dispatched_to, outcome)
        _write_tie_stage(work_tie_dir, tie_id, attempt, "2.5_gate", dispatched_to, _gate_detail(result))
        seq = self.findings.append_row({"ts": now_iso(), "type": "tie_outcome", "proposal": tie_id,
                                        "attempt": f"a{attempt}", "family": catalog["family"],
                                        "verdict": outcome["verdict"], "match": outcome.get("match"),
                                        "residuals": outcome.get("residuals", []),
                                        "explained": outcome.get("explained", []),
                                        "detail": f"work/tie/{tie_id}.json#round={attempt}.3_outcome"})
        _audit(self.case_id, "outcome", dispatched_to, tie_id=tie_id, verdict=outcome["verdict"], findings_seq=seq)

        note = None
        if outcome["verdict"] == "PARKED" or outcome.get("question"):
            note = outcome.get("question") or "parked — needs a human question"
        elif outcome["verdict"] == "TAXONOMY_GAP" or outcome.get("scoped_question"):
            note = outcome.get("scoped_question")
        return outcome, note

    def _ensure_swap_netting_hypothesis(self) -> None:
        if any(r.get("type") == "hypothesis_proposed" and r.get("id") == "hyp-card-swap-netting"
              for r in self.findings.read_all()):
            return
        cs = self._cs()
        tie4, tie5 = TIE_CATALOG["tie-004"]["tie"], TIE_CATALOG["tie-005"]["tie"]
        lhs4 = resolve_side(cs, tie4.lhs, 9, 36, file_name="SS", sheet_name="Sheet1", date_column="B")
        rhs4 = resolve_side(cs, tie4.rhs, 675, 702, file_name="CCR",
                            sheet_name="MBB MERCHANT STATEMENT", date_column="A")
        diffs_credit = {d: lhs4.by_date[d][0] - rhs4.by_date[d][0] for d in lhs4.by_date if d in rhs4.by_date}
        lhs5 = resolve_side(cs, tie5.lhs, 9, 36, file_name="SS", sheet_name="Sheet1", date_column="B")
        rhs5 = resolve_side(cs, tie5.rhs, 675, 702, file_name="CCR",
                            sheet_name="MBB MERCHANT STATEMENT", date_column="A")
        diffs_debit = {d: lhs5.by_date[d][0] - rhs5.by_date[d][0] for d in lhs5.by_date if d in rhs5.by_date}
        hyp = suba_tie.discover_swap_netting_hypothesis(
            tie_id="tie-005", own_diffs_by_day=diffs_debit, sibling_diffs_by_day=diffs_credit)
        self.findings.append_row({"ts": now_iso(), "type": "hypothesis_proposed", "id": hyp["id"],
                                  "proposed_by": "tie-005", "statement": hyp["statement"],
                                  "support": hyp["support"]})
        _append_jsonl(self.p3dir / "hypotheses.jsonl",
                      {"ts": now_iso(), **hyp, "status": "pending", "event": "proposed"})
        _append_jsonl(self.p3dir / "hypotheses.jsonl",
                      {"ts": now_iso(), "id": hyp["id"], "status": "active", "event": "committed",
                       "support": hyp["support"]})
        _audit(self.case_id, "hypothesis_committed", "orchestrator", hyp_id=hyp["id"], support=hyp["support"])

    def _dispatch_per_tender(self, tie_id, attempt):
        cs = self._cs()
        tenders_map = {"AMEX": ("R", "D"), "CASH": ("T", "F"), "MASTER": ("Z", "H"),
                      "MYDEBIT": ("AA", "J"), "ONLINETRANSFER": ("AC", "L"),
                      "TNG": ("AH", "N"), "VISA": ("AL", "P"), "CV50": ("V", "R")}
        total_checked = total_matched = 0
        for tender, (ss_col, spa_col) in tenders_map.items():
            tie2 = Tie(relationship_type="ss_spa_cross_check",
                       lhs=SideSpec(Anchor("h", "Sheet1", file_name="SS"), Selector([ss_col])),
                       rhs=SideSpec(Anchor("h", "Sheet1", file_name="SPA"), Selector([spa_col])))
            lhs = resolve_side(cs, tie2.lhs, 9, 36, file_name="SS", sheet_name="Sheet1", date_column="B")
            rhs = resolve_side(cs, tie2.rhs, 10, 37, file_name="SPA", sheet_name="Sheet1", date_column="B")
            r = verify_tie(tie2, lhs, rhs, tie_id=f"{tie_id}-{tender}")
            total_checked += r.checked
            total_matched += r.matched
        outcome = {"proposal_id": tie_id, "attempt": attempt, "verdict": "MATCHED",
                  "match": f"{total_matched}/{total_checked}", "produced_by": "suba_tie"}
        work_tie_dir = self.p3dir / "work" / "tie"
        _write_tie_stage(work_tie_dir, tie_id, attempt, "3_outcome", "suba_tie", outcome)
        _write_tie_stage(work_tie_dir, tie_id, attempt, "2.5_gate", "suba_tie",
                         _gate_not_run("per-tender deterministic loop — never goes through harness.run_subA"))
        self.findings.append_row({"ts": now_iso(), "type": "tie_outcome", "proposal": tie_id,
                                  "attempt": f"a{attempt}", "family": "SS <-> SPA cross-check",
                                  "verdict": "MATCHED", "match": outcome["match"],
                                  "detail": f"work/tie/{tie_id}.json#round={attempt}.3_outcome"})
        return outcome, None

    def _dispatch_lag(self, tie_id, attempt):
        cs = self._cs()
        tng_stats, tng_hyp = suba_tie.diagnose_lag_tie(
            tie_id=tie_id, cellstore=cs, lhs_file="SS", lhs_sheet="Sheet1", lhs_col="AH",
            lhs_row_start=9, lhs_row_end=36, date_col="B", rhs_file="CCR",
            rhs_sheet="SINOPAY MERCHANT STATEMENT", rhs_row_start=675, rhs_row_end=702,
            lag_components=[{"column": "F", "offset_days": 0}, {"column": "C", "offset_days": 1},
                            {"column": "O", "offset_days": 0}])
        if not any(r.get("type") == "hypothesis_proposed" and r.get("id") == tng_hyp["id"]
                  for r in self.findings.read_all()):
            self.findings.append_row({"ts": now_iso(), "type": "hypothesis_proposed", "id": tng_hyp["id"],
                                      "proposed_by": tie_id, "statement": tng_hyp["statement"],
                                      "support": tng_hyp["support"]})
            _append_jsonl(self.p3dir / "hypotheses.jsonl",
                         {"ts": now_iso(), **tng_hyp, "status": "pending", "event": "proposed"})
            _append_jsonl(self.p3dir / "hypotheses.jsonl",
                         {"ts": now_iso(), "id": tng_hyp["id"], "status": "active", "event": "committed",
                          "support": tng_hyp["support"]})
        wallet_residuals = [{"day": f"2026-02-{r['row'] - 8:02d}", "diff": r["diff"]}
                            for r in tng_stats["residuals"]]
        outcome = {"proposal_id": tie_id, "attempt": attempt, "verdict": "MATCHED_WITH_EXPLANATIONS",
                  "match": f"{tng_stats['lag_matched']}/{tng_stats['n']}", "residuals": wallet_residuals,
                  "produced_by": "suba_tie"}
        work_tie_dir = self.p3dir / "work" / "tie"
        _write_tie_stage(work_tie_dir, tie_id, attempt, "3_outcome", "suba_tie", outcome)
        _write_tie_stage(work_tie_dir, tie_id, attempt, "2.5_gate", "suba_tie",
                         _gate_not_run("suba_tie.diagnose_lag_tie built this outcome directly — no gate to report"))
        self.findings.append_row({"ts": now_iso(), "type": "tie_outcome", "proposal": tie_id,
                                  "attempt": f"a{attempt}", "family": "TNG / wallet (SS <-> SINOPAY)",
                                  "verdict": outcome["verdict"], "match": outcome["match"],
                                  "residuals": wallet_residuals,
                                  "detail": f"work/tie/{tie_id}.json#round={attempt}.3_outcome"})
        return outcome, None

    def _dispatch_internal_consistency(self, tie_id, catalog, attempt, guidance, answers):
        targets = [TargetSpec(cell=c, expected_source=s, sheet_name=sh) for c, s, sh in catalog["targets"]]
        full_guidance = guidance or ("Decode SUMMARY's hardcoded in-transit cells against their "
                                     "formula-derivable sources.")
        packet = assemble_internal_consistency_packet(
            tie_id=tie_id, attempt=attempt, sheets=catalog["sheets"], targets=targets,
            guidance=full_guidance, case_map={"files": list(FILE_NAMES.values())}, answers=answers or [])
        dispatch = {"tie_id": packet.tie_id, "attempt": packet.attempt, "objective": packet.objective,
                   "sheets": packet.sheets, "guidance": packet.guidance, "answers": packet.answers,
                   "targets": [{"cell": t.cell, "expected_source": t.expected_source, "sheet_name": t.sheet_name}
                              for t in packet.targets]}
        result = run_subA(packet, worker_fn=self._ai_worker(), cellstore=self._cs(),
                      active_hypotheses=[], reexecute_fn=NOT_APPLICABLE)
        outcome_obj = result.outcome
        outcome = outcome_obj.as_dict()
        dispatched_to = outcome.get("produced_by", "suba_tie")
        work_tie_dir = self.p3dir / "work" / "tie"
        _write_tie_stage(work_tie_dir, tie_id, attempt, "1_dispatch", dispatched_to, dispatch)
        _write_tie_stage(work_tie_dir, tie_id, attempt, "3_outcome", dispatched_to, outcome)
        _write_tie_stage(work_tie_dir, tie_id, attempt, "2.5_gate", dispatched_to, _gate_detail(result))

        note = outcome_obj.question or outcome_obj.scoped_question
        if note is None and outcome_obj.verdict not in (
                "MATCHED", "MATCHED_WITH_EXPLANATIONS", "LABEL_MISMATCH_RESOLVED", "STRUCTURAL_MISPARSE_RESOLVED"):
            note = (f"{tie_id} came back {outcome_obj.verdict} without a specific question — "
                   f"{outcome_obj.recommendation or outcome_obj.narrative or 'needs manual review'}")
        if note:
            seq = self.findings.append_row({"ts": now_iso(), "type": "question_for_recon",
                                            "from": tie_id, "q": note})
            _audit(self.case_id, "parked", dispatched_to, tie_id=tie_id, findings_seq=seq)
        else:
            self.findings.append_row({"ts": now_iso(), "type": "tie_outcome", "proposal": tie_id,
                                      "attempt": f"a{attempt}", "family": catalog["family"],
                                      "verdict": outcome_obj.verdict,
                                      "detail": f"work/tie/{tie_id}.json#round={attempt}.3_outcome"})
        return outcome, note

    def _check_cross_family_escalation(self) -> dict | None:
        """Mirrors the old _Battery's inline cross-family logic exactly —
        still code, never an LLM (residuals.py:net_residuals) — just
        triggered generically after any card/wallet dispatch instead of at
        a fixed point in a linear script."""
        all_residuals = []
        for tid, fam in _CROSS_FAMILY_TIES.items():
            outcome = _latest_outcome(self.p3dir, tid)
            if outcome:
                for r in outcome.get("residuals", []):
                    all_residuals.append(FamilyResidual(fam, r["day"], r["diff"]))
        if not all_residuals:
            return None

        correlations = net_residuals(all_residuals)
        existing = [r for r in self.findings.read_all() if r.get("type") == "residual_correlation"]
        seen_day_sets = {tuple(sorted(r.get("days", []))) for r in existing}
        new_corrs = [c for c in correlations if tuple(sorted(c.days)) not in seen_day_sets]
        for c in new_corrs:
            self.findings.append_row({"ts": now_iso(), "type": "residual_correlation",
                                      "emitted_by": "residuals.py:net_residuals",
                                      "days": c.days, "families": c.families,
                                      "totals": c.totals, "nets_to_zero": c.nets_to_zero})
        if not new_corrs:
            return None

        candidates = suba_crosstie.escalation_candidates(all_residuals, min_families=3)
        if not candidates or _latest_outcome(self.p3dir, "xtie-001") is not None:
            return None

        o_cross = suba_crosstie.run(tie_id="xtie-001", candidates=candidates, cellstore=self._cs())
        outcome_cross = o_cross.as_dict()
        dispatched_to_cross = outcome_cross.get("produced_by", "suba_tie")
        work_tie_dir = self.p3dir / "work" / "tie"
        _write_tie_stage(work_tie_dir, "xtie-001", 1, "3_outcome", dispatched_to_cross, outcome_cross)
        _write_tie_stage(work_tie_dir, "xtie-001", 1, "2.5_gate", dispatched_to_cross,
                         _gate_not_run("suba_crosstie.run built this outcome directly — no gate to report"))
        self.findings.append_row({"ts": now_iso(), "type": "tie_outcome", "proposal": "xtie-001",
                                  "attempt": "a1", "family": "cross-tie escalation",
                                  "verdict": o_cross.verdict, "residuals": o_cross.residuals,
                                  "scoped_question": o_cross.scoped_question,
                                  "detail": "work/tie/xtie-001.json#round=1.3_outcome"})
        if not o_cross.scoped_question:
            return None

        plan = self._plan()
        exception_block = {"days": sorted({r["day"] for r in o_cross.residuals}),
                           "client_followup_pending": True}
        for e in plan.entries:
            if e.tie_id in _CROSS_FAMILY_TIES:
                e.status = "tied_with_open_exception"
                e.exception = dict(exception_block)
        self._plan_write(plan)
        return {"scoped_question": o_cross.scoped_question, "days": exception_block["days"]}

    def as_tools(self) -> dict:
        return {
            "tie_data": self.tie_data, "get_plan_status": self.get_plan_status,
            "get_findings_digest": self.get_findings_digest, "get_open_questions": self.get_open_questions,
            "amend_plan": self.amend_plan, "subA_tie": self.subA_tie,
            "ask_user": self.ask_user, "reply": self.reply,
        }


# ---------------------------------------------------------------- entry point

def handle(case_id: str, event: dict, route: str, store=None) -> dict:
    """session_loop's single entry point for recon-routed events. Collapses
    the old start_recon/accept_plan/decline_plan/answer_question ladder
    (design addendum, 2026-07-22): a deterministic bootstrap the first time,
    then one call into agent_recon's tool-calling loop for everything after,
    including what used to be the separately-fast-pathed answer route."""
    if store is None:
        # No silent disk fallback. This path used to read the workbooks out of
        # `tests/fixtures/input/`, which made a recon depend on the checkout it
        # happened to run in; the bytes are in `case_workbooks` now and the
        # caller has to say which store holds them.
        raise ValueError(
            "recon_runtime.handle needs a store: workbooks come from "
            "case_workbooks, not from the filesystem")

    p3dir = p3_session_dir(case_id)
    if not (p3dir / "plan.json").exists():
        _bootstrap(case_id, store)
        user_text = ("A coverage plan has just been drafted for this case. Call get_plan_status, "
                    "then present it to the user via ask_user for confirmation, listing each "
                    "entry's id, family, and status, ending with something like \"Confirm all, "
                    "or tell me what to change.\"")
    else:
        qid = event.get("question_id")
        state = _session_state(case_id)
        open_qs = [q for q in state.get("pending_questions", []) if q.get("status") == "open"]
        if qid is None and len(open_qs) == 1 and event.get("raw_text"):
            # Free-text with no explicit question_id (typed in the chat box
            # rather than answered via a QuestionCard's button) — same
            # convenience the old hardcoded ladder gave q-plan-1/q-01/q-02:
            # with exactly one card open, the reply can only be about it.
            qid = open_qs[0]["question_id"]
        if qid:
            qs = state.get("pending_questions", [])
            for q in qs:
                if q["question_id"] == qid and q.get("status") == "open":
                    q["status"] = "answered"
            _commit_session(case_id, pending_questions=qs)
            user_text = f"(answering question {qid}) {event.get('raw_text') or ''}"
        elif event.get("source") == "button":
            user_text = f"[button action={event.get('action')}]"
        else:
            user_text = event.get("raw_text") or ""

    ctx = _ToolContext(case_id, store)
    result = agent_recon.run_loop(case_id=case_id, user_text=user_text, tools=ctx.as_tools())
    return {"text": result["text"], "speaker": "agent_recon"}
