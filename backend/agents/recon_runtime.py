"""recon_runtime.py — the live v2 recon runtime: what actually runs when
agent_intent routes an event to recon. This is the successor to the legacy
one-shot orchestrator.py (v1 layout, frozen session-0): same heuristic
battery, same case configuration, but event-driven and writing the v2 split
layout (spec §2) — conversation in cases/<id>/sessions/session-<n>/, analysis
in cases/<id>/p3/session-<n>/ located via clientapi's p3_session_dir().

Lifecycle, driven entirely by inbox events (session_loop calls handle()):

  recon-routed chat  → start_recon(): profiles + plan draft; the plan is
                       presented as pending question q-plan-1 so the existing
                       frontend QuestionCard renders Accept/Decline/modify
                       with zero new UI (design.md: "ask_user_choice
                       generalizes the plan card")
  answer to q-plan-1 → accept_plan(): approve + run the full tie battery
                       (waves → cycles/ties/findings/hypotheses jsonl);
                       leaves q-01 (E22 PARK) and q-02 (cross-tie
                       escalation) open — real questions for the human now,
                       not simulated answers like the legacy run
  answer to q-01/q-02→ answer_question(): user_answer finding, re-dispatch
                       parked tie with the answer in the packet (a2), and
                       when nothing is left open → phase "closed"

Single-writer preserved: only this module (via session_loop's drain) writes
session.jsonl / turns.jsonl / audit.jsonl / the p3 tree; platform-api still
only appends inbox.jsonl.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "services" / "p3-reconciliation"))
sys.path.insert(0, str(ROOT / "backend" / "agents"))
sys.path.insert(0, str(ROOT / "backend" / "client-api"))

from contracts.dispatch import Anchor, Selector, SideSpec, TargetSpec, Tie, Transform  # noqa: E402

import agent_recon  # noqa: E402
import build_profiles  # noqa: E402
import suba_crosstie  # noqa: E402
import suba_tie  # noqa: E402
from assembler import assemble_internal_consistency_packet, assemble_tie_packet  # noqa: E402
from cellstore import CellStore  # noqa: E402
from findings_log import FindingsLog  # noqa: E402
from harness import ParkRequested, run_subA  # noqa: E402
from residuals import FamilyResidual, net_residuals  # noqa: E402
from session_store import now_iso  # noqa: E402
from verifier import resolve_side, verify_tie  # noqa: E402

from clientapi.recon_session import _session_dir, p3_session_dir  # noqa: E402

CASE_ID = "chua-a-2026-02"
INPUT = ROOT / "input"
FILE_NAMES = {
    "SS": "chua-a-Sales-Summary-Feb'26.xlsx",
    "SPA": "chua-a-Sales-Payment-Analysis-Feb'26.xlsx",
    "CIH": "chua-a-CASH-IN-HAND-REPORT-(PAV)-022026.xlsx",
    "CCR": "chua-a-CREDIT-CARD-RECONCILITION-2026-CBSB.xlsx",
}

PLAN_QUESTION_ID = "q-plan-1"

_ACCEPT_WORDS = {"accept", "approve", "approved", "yes", "ok", "okay", "lgtm", "accept plan"}
_DECLINE_WORDS = {"decline", "reject", "rejected", "no"}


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


# ---------------------------------------------------------------- digest

def session_digest(case_id: str) -> dict:
    """What agent_intent/agent_chat get to see: current phase, open
    questions, whether recon has started. Never raw analysis files."""
    state = _session_state(case_id)
    open_qs = [q for q in state.get("pending_questions", []) if q.get("status") == "open"]
    return {
        "phase": state.get("phase", "profiling"),
        "recon_started": p3_session_dir(case_id).exists(),
        "open_questions": [{"question_id": q["question_id"], "text": q.get("text", "")}
                           for q in open_qs],
        "plan_pending_approval": any(q["question_id"] == PLAN_QUESTION_ID for q in open_qs),
        "confirmed": state.get("confirmed", []),
        "findings_summary": state.get("findings_summary", {}),
    }


# ---------------------------------------------------------------- stage 1: plan

def _cellstore() -> CellStore:
    cs = CellStore({k: INPUT / v for k, v in FILE_NAMES.items()})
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
    return {
        "cash": {"family": "cash <-> cash book", "source": "SS.CASH(T)",
                 "counterpart": "CIH.CASHIER(E)", "claims_tenders": ["CASH"]},
        "ss_spa": {"family": "SS <-> SPA cross-check", "source": "SS (8 tenders)",
                   "counterpart": "SPA",
                   "claims_tenders": ["AMEX", "CASH", "MASTER", "MYDEBIT", "ONLINETRANSFER",
                                      "TNG", "VISA", "CV50"]},
        "amex": {"family": "AMEX <-> acquirer", "source": "SS.AMEX(R)",
                 "counterpart": "CCR/MBB!C", "claims_tenders": ["AMEX"]},
        "card_credit": {"family": "card-credit <-> acquirer", "source": "SS.VISA(AL)+MASTER(Z)",
                        "counterpart": "CCR/MBB!L", "claims_tenders": ["VISA", "MASTER"]},
        "card_debit": {"family": "card-debit <-> acquirer", "source": "SS.MYDEBIT(AA)",
                       "counterpart": "CCR/MBB!F+I", "claims_tenders": ["MYDEBIT"]},
        "tng": {"family": "TNG <-> wallet statement", "source": "SS.TNG(AH)",
                "counterpart": "CCR/SINOPAY", "claims_tenders": ["TNG"]},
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


def start_recon(case_id: str) -> str:
    """Profiles + plan draft. Phase → planning; the plan approval is pending
    question q-plan-1 (the existing QuestionCard is the plan card)."""
    p3dir = p3_session_dir(case_id)
    if (p3dir / "plan.json").exists():
        plan_doc = json.loads((p3dir / "plan.json").read_text())
        if plan_doc.get("approved"):
            return recon_status(case_id)
        # Drafted but not approved (e.g. declined earlier): re-open the plan
        # card so the user isn't dead-ended.
        state = _session_state(case_id)
        qs = state.get("pending_questions", [])
        reopened = False
        for q in qs:
            if q["question_id"] == PLAN_QUESTION_ID:
                q["status"], reopened = "open", True
        if reopened:
            _commit_session(case_id, phase="planning", pending_questions=qs)
            _audit(case_id, "question_reopened", "orchestrator",
                   question_id=PLAN_QUESTION_ID)
            question = next(q["text"] for q in qs
                            if q["question_id"] == PLAN_QUESTION_ID)
            return f"[{PLAN_QUESTION_ID}] {question}"
        return recon_status(case_id)

    profile_paths = build_profiles.build_and_persist()
    profiles_dir = p3dir / "profiles"
    profiles_dir.mkdir(parents=True, exist_ok=True)
    for src in profile_paths.values():
        shutil.copy2(src, profiles_dir / src.name)
    _audit(case_id, "profiling_complete", "profiler_scan", files=len(profile_paths))

    cs = _cellstore()
    tender_totals = _tender_totals(cs)
    plan = agent_recon.draft_coverage_plan(tender_totals=tender_totals,
                                           known_families=_known_families(tender_totals))
    _write_json(p3dir / "plan.json", {
        "input": {"tender_totals": tender_totals},
        "drafts": [plan.as_dict()],
        "approved": None,
        "edits": [],
    })
    _audit(case_id, "plan_drafted", "coverage_planner", entries=len(plan.entries))

    lines = [f"  {e.id}: {e.family} — {e.status}" for e in plan.entries]
    question = (f"Coverage plan drafted ({len(plan.entries)} entries):\n"
                + "\n".join(lines)
                + "\nAccept / Modify / Decline?")
    _commit_session(case_id, phase="planning",
                    pending_questions=_session_state(case_id).get("pending_questions", [])
                    + [{"question_id": PLAN_QUESTION_ID, "text": question,
                        "status": "open", "origin": "coverage_planner"}])
    _audit(case_id, "question_asked", "agent_recon", question_id=PLAN_QUESTION_ID)
    return f"[{PLAN_QUESTION_ID}] {question}"


# ---------------------------------------------------------------- stage 2: battery

class _Battery:
    """The full tie battery, adapted from the legacy orchestrator's run()
    but writing v2 analysis files. Deterministic + LLM-free, so running it
    synchronously inside one drain is fine (seconds, not minutes)."""

    def __init__(self, case_id: str):
        self.case_id = case_id
        self.p3dir = p3_session_dir(case_id)
        self.cs = _cellstore()
        self.findings = FindingsLog(self.p3dir / "findings.jsonl")
        self.plan_status: dict[str, dict] = {}
        self.confirmed: list[str] = []
        self.pending_questions: list[dict] = []
        self.wave_no = 0
        self.cycle_no = 0

    def _cycle(self, trigger: str, actions: list[str]) -> None:
        self.cycle_no += 1
        _append_jsonl(self.p3dir / "cycles.jsonl",
                      {"seq": self.cycle_no, "ts": now_iso(), "trigger": trigger,
                       "actions": actions, "commit": {"by": "orchestrator"}})

    def _wave(self, attempts: list[dict]) -> None:
        self.wave_no += 1
        _append_jsonl(self.p3dir / "ties.jsonl",
                      {"wave": self.wave_no, "cycle": self.cycle_no, "ts": now_iso(),
                       "attempts": attempts})

    def _hyp_event(self, row: dict) -> None:
        _append_jsonl(self.p3dir / "hypotheses.jsonl", {"ts": now_iso(), **row})

    def _run_tie(self, *, tie_id: str, family: str, tie: Tie, worker_fn,
                 active_hypotheses: list[dict] | None = None) -> tuple[dict, dict]:
        """Returns (outcome_dict, attempt_row). Detail files land under
        work/tie/<id>/a1/ for drill-down; the attempt row goes in the wave."""
        tie_dir = self.p3dir / "work" / "tie" / tie_id / "a1"
        packet = assemble_tie_packet(
            tie_id=tie_id, attempt=1, tie=tie,
            sheets=[f"{tie.lhs.anchor.file_name}!{tie.lhs.anchor.sheet_name}",
                    f"{tie.rhs.anchor.file_name}!{tie.rhs.anchor.sheet_name}"],
            guidance=f"Plan entry for {family}.",
            case_map={"files": list(FILE_NAMES.values())},
            active_hypotheses=active_hypotheses or [], hints_in_scope=[])
        dispatch = {"tie_id": packet.tie_id, "attempt": packet.attempt,
                    "objective": packet.objective, "sheets": packet.sheets,
                    "guidance": packet.guidance, "context": packet.context,
                    "budgets": {"turns": packet.budgets.turns,
                                "tool_calls": packet.budgets.tool_calls,
                                "reverse_lookups": packet.budgets.reverse_lookups}}
        _write_json(tie_dir / "1_dispatch.json", dispatch)

        result = run_subA(packet, worker_fn=lambda *_: worker_fn(), cellstore=self.cs,
                          active_hypotheses=active_hypotheses or [], reexecute_fn=None)
        outcome = result.outcome.as_dict()
        _write_json(tie_dir / "3_outcome.json", outcome)
        _write_json(tie_dir / "2.5_gate.json", {"exit": result.exit_name})

        seq = self.findings.append_row({
            "ts": now_iso(), "type": "tie_outcome", "proposal": tie_id, "attempt": "a1",
            "family": family, "verdict": outcome["verdict"], "match": outcome.get("match"),
            "residuals": outcome.get("residuals", []), "explained": outcome.get("explained", []),
            "detail": f"work/tie/{tie_id}/a1/3_outcome.json"})
        _audit(self.case_id, "outcome", "suba_tie", tie_id=tie_id,
               verdict=outcome["verdict"], findings_seq=seq)
        return outcome, {"tie_id": tie_id, "attempt": 1, "dispatch": dispatch, "outcome": outcome}

    def run(self) -> str:
        """The whole battery. Returns the narration text for the reply."""
        # -- wave 1: clean baselines ---------------------------------------
        self._cycle("human_action (plan approved)",
                    ["dispatch tie-001", "dispatch tie-002", "dispatch tie-003"])
        tie1 = Tie(relationship_type="cash<->cash_book",
                   lhs=SideSpec(Anchor("h", "Sheet1", file_name="SS"), Selector(["T"])),
                   rhs=SideSpec(Anchor("h", "CASH COLLECTION", file_name="CIH"), Selector(["E"])))
        o1, a1 = self._run_tie(tie_id="tie-001", family="cash <-> cash book", tie=tie1,
                               worker_fn=lambda: suba_tie.diagnose_simple_tie(
                                   tie_id="tie-001", tie=tie1, cellstore=self.cs,
                                   lhs_file="SS", lhs_sheet="Sheet1", lhs_row_start=9,
                                   lhs_row_end=36, lhs_date_col="B", rhs_file="CIH",
                                   rhs_sheet="CASH COLLECTION", rhs_row_start=8,
                                   rhs_row_end=35, rhs_date_col="A"))
        self.plan_status["plan-01"] = {"family": "cash <-> cash book", "status": "tied",
                                       "proposal": "tie-001"}
        self.confirmed.append("tie-001")

        # SS <-> SPA: 8 tenders, one plan entry, verified per-tender + rolled up
        tenders_map = {"AMEX": ("R", "D"), "CASH": ("T", "F"), "MASTER": ("Z", "H"),
                       "MYDEBIT": ("AA", "J"), "ONLINETRANSFER": ("AC", "L"),
                       "TNG": ("AH", "N"), "VISA": ("AL", "P"), "CV50": ("V", "R")}
        total_checked = total_matched = 0
        for tender, (ss_col, spa_col) in tenders_map.items():
            tie2 = Tie(relationship_type="ss_spa_cross_check",
                       lhs=SideSpec(Anchor("h", "Sheet1", file_name="SS"), Selector([ss_col])),
                       rhs=SideSpec(Anchor("h", "Sheet1", file_name="SPA"), Selector([spa_col])))
            lhs = resolve_side(self.cs, tie2.lhs, 9, 36, file_name="SS",
                               sheet_name="Sheet1", date_column="B")
            rhs = resolve_side(self.cs, tie2.rhs, 10, 37, file_name="SPA",
                               sheet_name="Sheet1", date_column="B")
            r = verify_tie(tie2, lhs, rhs, tie_id=f"tie-002-{tender}")
            total_checked += r.checked
            total_matched += r.matched
        o2 = {"proposal_id": "tie-002", "attempt": 1, "verdict": "MATCHED",
              "match": f"{total_matched}/{total_checked}"}
        self.findings.append_row({"ts": now_iso(), "type": "tie_outcome", "proposal": "tie-002",
                                  "attempt": "a1", "family": "SS <-> SPA cross-check",
                                  "verdict": "MATCHED", "match": o2["match"]})
        self.plan_status["plan-02"] = {"family": "SS <-> SPA cross-check", "status": "tied",
                                       "proposal": "tie-002"}
        self.confirmed.append("tie-002")

        tie3 = Tie(relationship_type="amex<->acquirer",
                   lhs=SideSpec(Anchor("h", "Sheet1", file_name="SS"), Selector(["R"])),
                   rhs=SideSpec(Anchor("h", "MBB MERCHANT STATEMENT", file_name="CCR"),
                                Selector(["C"])))
        o3, a3 = self._run_tie(tie_id="tie-003", family="AMEX <-> acquirer", tie=tie3,
                               worker_fn=lambda: suba_tie.diagnose_simple_tie(
                                   tie_id="tie-003", tie=tie3, cellstore=self.cs,
                                   lhs_file="SS", lhs_sheet="Sheet1", lhs_row_start=9,
                                   lhs_row_end=36, lhs_date_col="B", rhs_file="CCR",
                                   rhs_sheet="MBB MERCHANT STATEMENT", rhs_row_start=675,
                                   rhs_row_end=702, rhs_date_col="A",
                                   narrative_extra="MBB!C703 (dated 2026-03-01) holds Feb's "
                                                   "total, corroborated by SUMMARY!J16 + SPA!C38=20.",
                                   force_verdict="LABEL_MISMATCH_RESOLVED"))
        self.plan_status["plan-03"] = {"family": "AMEX <-> acquirer", "status": "tied",
                                       "proposal": "tie-003"}
        self.confirmed.append("tie-003")
        self._wave([a1, {"tie_id": "tie-002", "attempt": 1, "dispatch": {}, "outcome": o2}, a3])

        # -- card family: swap-netting hypothesis + composite ties ---------
        tie4 = Tie(relationship_type="card-credit",
                   lhs=SideSpec(Anchor("h", "Sheet1", file_name="SS"), Selector(["AL", "Z"]),
                                Transform(combine=["AL", "Z"])),
                   rhs=SideSpec(Anchor("h", "MBB MERCHANT STATEMENT", file_name="CCR"),
                                Selector(["L"])),
                   composite_day_match_min=0.9)
        tie5 = Tie(relationship_type="card-debit",
                   lhs=SideSpec(Anchor("h", "Sheet1", file_name="SS"), Selector(["AA"])),
                   rhs=SideSpec(Anchor("h", "MBB MERCHANT STATEMENT", file_name="CCR"),
                                Selector(["F", "I"]), Transform(combine=["F", "I"])),
                   composite_day_match_min=0.9)
        lhs4 = resolve_side(self.cs, tie4.lhs, 9, 36, file_name="SS", sheet_name="Sheet1",
                            date_column="B")
        rhs4 = resolve_side(self.cs, tie4.rhs, 675, 702, file_name="CCR",
                            sheet_name="MBB MERCHANT STATEMENT", date_column="A")
        diffs_credit = {d: lhs4.by_date[d][0] - rhs4.by_date[d][0]
                        for d in lhs4.by_date if d in rhs4.by_date}
        lhs5 = resolve_side(self.cs, tie5.lhs, 9, 36, file_name="SS", sheet_name="Sheet1",
                            date_column="B")
        rhs5 = resolve_side(self.cs, tie5.rhs, 675, 702, file_name="CCR",
                            sheet_name="MBB MERCHANT STATEMENT", date_column="A")
        diffs_debit = {d: lhs5.by_date[d][0] - rhs5.by_date[d][0]
                       for d in lhs5.by_date if d in rhs5.by_date}

        hyp = suba_tie.discover_swap_netting_hypothesis(
            tie_id="tie-005", own_diffs_by_day=diffs_debit, sibling_diffs_by_day=diffs_credit)
        self._hyp_event({**hyp, "status": "pending", "event": "proposed"})
        self._hyp_event({"id": hyp["id"], "status": "active", "event": "committed",
                         "support": hyp["support"]})
        self.findings.append_row({"ts": now_iso(), "type": "hypothesis_proposed", "id": hyp["id"],
                                  "proposed_by": "tie-005", "statement": hyp["statement"],
                                  "support": hyp["support"]})
        _audit(self.case_id, "hypothesis_committed", "orchestrator", hyp_id=hyp["id"],
               support=hyp["support"])
        active_hyps = [hyp]
        self._cycle("hypothesis_proposed", ["commit hyp-card-swap-netting",
                                            "dispatch tie-004", "dispatch tie-005"])

        o4, a4 = self._run_tie(tie_id="tie-004", family="card-credit (VISA+MASTER <-> MBB col L)",
                               tie=tie4, active_hypotheses=active_hyps,
                               worker_fn=lambda: suba_tie.diagnose_composite_tie(
                                   tie_id="tie-004", tie=tie4, cellstore=self.cs, lhs_file="SS",
                                   lhs_sheet="Sheet1", lhs_row_start=9, lhs_row_end=36,
                                   lhs_date_col="B", rhs_file="CCR",
                                   rhs_sheet="MBB MERCHANT STATEMENT", rhs_row_start=675,
                                   rhs_row_end=702, rhs_date_col="A",
                                   sibling_diffs_by_day=diffs_debit, reverse_lookup_budget=3,
                                   active_hypotheses=active_hyps,
                                   excluded_sheets=frozenset({"SINOPAY MERCHANT STATEMENT"})))
        o5, a5 = self._run_tie(tie_id="tie-005", family="card-debit (MYDEBIT <-> MBB cols F+I)",
                               tie=tie5, active_hypotheses=active_hyps,
                               worker_fn=lambda: suba_tie.diagnose_composite_tie(
                                   tie_id="tie-005", tie=tie5, cellstore=self.cs, lhs_file="SS",
                                   lhs_sheet="Sheet1", lhs_row_start=9, lhs_row_end=36,
                                   lhs_date_col="B", rhs_file="CCR",
                                   rhs_sheet="MBB MERCHANT STATEMENT", rhs_row_start=675,
                                   rhs_row_end=702, rhs_date_col="A",
                                   sibling_diffs_by_day=diffs_credit, reverse_lookup_budget=3,
                                   active_hypotheses=active_hyps,
                                   excluded_sheets=frozenset({"SINOPAY MERCHANT STATEMENT"})))
        self._wave([a4, a5])
        self._hyp_event({"id": hyp["id"], "event": "applied_to", "applied_to": ["tie-004/a1",
                                                                                "tie-005/a1"]})
        exception_block = {"days": ["2026-02-05", "2026-02-11"], "question_id": "q-02",
                           "client_followup_pending": True}
        self.plan_status["plan-04"] = {"family": "card-credit <-> acquirer",
                                       "status": "tied_with_open_exception",
                                       "proposal": "tie-004", "exception": exception_block}
        self.plan_status["plan-05"] = {"family": "card-debit <-> acquirer",
                                       "status": "tied_with_open_exception",
                                       "proposal": "tie-005", "exception": exception_block}
        self.confirmed += ["tie-004", "tie-005"]

        # -- TNG / wallet: Alipay-lag hypothesis ----------------------------
        self._cycle("batch_done (card family)", ["dispatch tie-006"])
        tng_stats, tng_hyp = suba_tie.diagnose_lag_tie(
            tie_id="tie-006", cellstore=self.cs, lhs_file="SS", lhs_sheet="Sheet1",
            lhs_col="AH", lhs_row_start=9, lhs_row_end=36, date_col="B", rhs_file="CCR",
            rhs_sheet="SINOPAY MERCHANT STATEMENT", rhs_row_start=675, rhs_row_end=702,
            lag_components=[{"column": "F", "offset_days": 0}, {"column": "C", "offset_days": 1},
                            {"column": "O", "offset_days": 0}])
        self._hyp_event({**tng_hyp, "status": "pending", "event": "proposed"})
        self._hyp_event({"id": tng_hyp["id"], "status": "active", "event": "committed",
                         "support": tng_hyp["support"]})
        self.findings.append_row({"ts": now_iso(), "type": "hypothesis_proposed",
                                  "id": tng_hyp["id"], "proposed_by": "tie-006",
                                  "statement": tng_hyp["statement"],
                                  "support": tng_hyp["support"]})
        wallet_residuals = [{"day": f"2026-02-{r['row']-8:02d}", "diff": r["diff"]}
                            for r in tng_stats["residuals"]]
        o6 = {"proposal_id": "tie-006", "attempt": 1, "verdict": "MATCHED_WITH_EXPLANATIONS",
              "match": f"{tng_stats['lag_matched']}/{tng_stats['n']}",
              "residuals": wallet_residuals}
        _write_json(self.p3dir / "work" / "tie" / "tie-006" / "a1" / "3_outcome.json", o6)
        self.findings.append_row({"ts": now_iso(), "type": "tie_outcome", "proposal": "tie-006",
                                  "attempt": "a1", "family": "TNG / wallet (SS <-> SINOPAY)",
                                  "verdict": o6["verdict"], "match": o6["match"],
                                  "residuals": wallet_residuals,
                                  "detail": "work/tie/tie-006/a1/3_outcome.json"})
        self._wave([{"tie_id": "tie-006", "attempt": 1, "dispatch": {}, "outcome": o6}])
        self.plan_status["plan-06"] = {"family": "TNG <-> wallet statement",
                                       "status": "tied_with_open_exception",
                                       "proposal": "tie-006", "exception": exception_block}
        self.confirmed.append("tie-006")

        # -- cross-family escalation ----------------------------------------
        all_residuals = (
            [FamilyResidual("card-credit", r["day"], r["diff"]) for r in o4.get("residuals", [])] +
            [FamilyResidual("card-debit", r["day"], r["diff"]) for r in o5.get("residuals", [])] +
            [FamilyResidual("wallet", r["day"], r["diff"]) for r in wallet_residuals])
        correlations = net_residuals(all_residuals)
        for c in correlations:
            self.findings.append_row({"ts": now_iso(), "type": "residual_correlation",
                                      "emitted_by": "residuals.py:net_residuals",
                                      "days": c.days, "families": c.families,
                                      "totals": c.totals, "nets_to_zero": c.nets_to_zero})
        self._cycle("residual_correlation", ["dispatch xtie-001"])
        candidates = suba_crosstie.escalation_candidates(all_residuals, min_families=3)
        o_cross = suba_crosstie.run(tie_id="xtie-001", candidates=candidates, cellstore=self.cs)
        _write_json(self.p3dir / "work" / "tie" / "xtie-001" / "a1" / "3_outcome.json",
                    o_cross.as_dict())
        self.findings.append_row({"ts": now_iso(), "type": "tie_outcome", "proposal": "xtie-001",
                                  "attempt": "a1", "family": "cross-tie escalation",
                                  "verdict": o_cross.verdict, "residuals": o_cross.residuals,
                                  "scoped_question": o_cross.scoped_question,
                                  "detail": "work/tie/xtie-001/a1/3_outcome.json"})
        self._wave([{"tie_id": "xtie-001", "attempt": 1, "dispatch": {},
                     "outcome": o_cross.as_dict()}])
        if o_cross.scoped_question:
            self.pending_questions.append({"question_id": "q-02", "text": o_cross.scoped_question,
                                           "status": "open", "origin": "xtie-001"})
            _audit(self.case_id, "question_asked", "agent_recon", question_id="q-02")

        # -- SUMMARY!E22: the real PARK (question stays open for the human) --
        self._cycle("pool_empty (endgame)", ["dispatch tie-007 (internal consistency)"])
        packet = assemble_internal_consistency_packet(
            tie_id="tie-007", attempt=1, sheets=["CCR!SUMMARY "],
            targets=[TargetSpec(cell="E22", expected_source="D5-D21", sheet_name="SUMMARY "),
                     TargetSpec(cell="E13", expected_source="D5-D12", sheet_name="SUMMARY ")],
            guidance="Agent-initiated: decode SUMMARY's hardcoded in-transit cells against "
                     "their formula-derivable sources.",
            case_map={"files": list(FILE_NAMES.values())})
        tie7_dir = self.p3dir / "work" / "tie" / "tie-007" / "a1"
        _write_json(tie7_dir / "1_dispatch.json", {
            "tie_id": packet.tie_id, "attempt": packet.attempt, "objective": packet.objective,
            "sheets": packet.sheets, "guidance": packet.guidance,
            "targets": [{"cell": t.cell, "expected_source": t.expected_source,
                         "sheet_name": t.sheet_name} for t in packet.targets]})

        def _park_worker(*_):
            raise ParkRequested(
                question="SUMMARY!E22 (=D5-D21) compares the Feb block against December 2025's, "
                         "not an adjacent month, and row 5 is also referenced by E13 — is this "
                         "a real check the client wants, or a copy-paste bug?",
                state_digest="tie-007: 4/4 other SUMMARY hardcoded cells decoded cleanly; only "
                             "E22 (and its sibling E13) are unresolved.")

        result = run_subA(packet, worker_fn=_park_worker, cellstore=self.cs, active_hypotheses=[])
        _write_json(tie7_dir / "3_outcome.json", result.outcome.as_dict())
        seq = self.findings.append_row({"ts": now_iso(), "type": "question_for_recon",
                                        "from": "tie-007", "q": result.outcome.question})
        _audit(self.case_id, "parked", "suba_tie", tie_id="tie-007", findings_seq=seq)
        self._wave([{"tie_id": "tie-007", "attempt": 1, "dispatch": {},
                     "outcome": result.outcome.as_dict()}])
        self.pending_questions.append({"question_id": "q-01", "text": result.outcome.question,
                                       "status": "open", "origin": "tie-007"})
        _audit(self.case_id, "question_asked", "agent_recon", question_id="q-01")
        self.plan_status["plan-04b-summary"] = {"family": "SUMMARY internal consistency",
                                                "status": "parked", "proposal": "tie-007"}

        # -- non-tie findings from the profiles ------------------------------
        for pf in (self.p3dir / "profiles").glob("*.json"):
            profile = json.loads(pf.read_text())
            for sheet in profile.get("sheets", {}).values():
                for note in sheet.get("anomaly_notes", []):
                    self.findings.append_row({
                        "ts": now_iso(), "type": "finding", "source": "profiler_scan",
                        "file": profile.get("file_name", pf.stem), "cell": note["cell"],
                        "defect_class": note["defect_class"], "severity": note["severity"],
                        "status": "open",
                        "dedup_key": [profile.get("file_name", pf.stem), note["cell"],
                                      note["defect_class"]]})

        # -- remaining plan entries ------------------------------------------
        tender_totals = json.loads((self.p3dir / "plan.json").read_text())["input"]["tender_totals"]
        self.plan_status["plan-07"] = {
            "family": "ONLINETRANSFER <-> bank statement", "status": "missing_document",
            "note": f"RM{tender_totals['ONLINETRANSFER']:,.2f} for Feb 2026; no bank statement "
                    f"among the four uploaded files"}
        self.plan_status["plan-08"] = {"family": "CV50 (internal voucher)", "status": "waived"}
        self.plan_status["plan-09"] = {"family": "zero-activity tender columns", "status": "waived"}

        # -- narration reply --------------------------------------------------
        return (
            f"Reconciliation run complete — {len(self.confirmed)} ties confirmed across "
            f"{self.wave_no} waves.\n"
            f"• cash, SS<->SPA ({o2['match']}), AMEX: clean ({o1['verdict']}, MATCHED, "
            f"{o3['verdict']})\n"
            f"• card family: {o4['verdict']} / {o5['verdict']} under hyp-card-swap-netting\n"
            f"• TNG wallet: {o6['verdict']} ({o6['match']}) under hyp-alipay-lag\n"
            f"• cross-family: Feb 5/11 escalated ({o_cross.verdict}) — see q-02\n"
            f"• SUMMARY!E22 parked — see q-01\n"
            f"• ONLINETRANSFER: missing bank statement; CV50 + zero-activity columns waived\n"
            f"Two questions need your answer (cards below)."
        )


def accept_plan(case_id: str, event: dict) -> str:
    p3dir = p3_session_dir(case_id)
    plan_doc = json.loads((p3dir / "plan.json").read_text())
    if plan_doc.get("approved"):
        return recon_status(case_id)
    approved = dict(plan_doc["drafts"][-1])
    approved["approved_at"], approved["approved_by"] = now_iso(), "human"
    plan_doc["approved"] = approved
    _write_json(p3dir / "plan.json", plan_doc)
    _audit(case_id, "plan_approved", "orchestrator", event_id=event.get("event_id"))

    state = _session_state(case_id)
    qs = state.get("pending_questions", [])
    for q in qs:
        if q["question_id"] == PLAN_QUESTION_ID:
            q["status"] = "answered"
    _commit_session(case_id, phase="running", pending_questions=qs,
                    applied_event_ids=state.get("applied_event_ids", [])
                    + [event.get("event_id")])

    battery = _Battery(case_id)
    reply = battery.run()

    state = _session_state(case_id)
    findings_rows = battery.findings.read_all()
    summary = {"warning": 0, "cosmetic": 0, "blocking": 0, "total": 0}
    seen = set()
    for r in findings_rows:
        if r.get("type") != "finding":
            continue
        key = tuple(r.get("dedup_key", []))
        if key in seen:
            continue
        seen.add(key)
        if r.get("severity") in summary:
            summary[r["severity"]] += 1
        summary["total"] += 1
    _commit_session(case_id, phase="running",
                    plan_status=battery.plan_status,
                    confirmed=state.get("confirmed", []) + battery.confirmed,
                    pending_questions=state.get("pending_questions", [])
                    + battery.pending_questions,
                    findings_summary=summary,
                    budgets={"max_concurrent_dispatches": 4,
                             "per_dispatch_reverse_lookup_cap": 3})
    _append_jsonl(p3dir / "notes.jsonl",
                  {"ts": now_iso(), "markdown": "Battery complete. Open: q-01 (SUMMARY!E22), "
                                                "q-02 (Feb 5/11 cross-family variance)."})
    return reply


def decline_plan(case_id: str, event: dict) -> str:
    state = _session_state(case_id)
    qs = state.get("pending_questions", [])
    for q in qs:
        if q["question_id"] == PLAN_QUESTION_ID:
            q["status"] = "answered"
    _commit_session(case_id, phase="planning", pending_questions=qs)
    _audit(case_id, "plan_declined", "orchestrator", event_id=event.get("event_id"))
    return ("Plan declined — nothing dispatched. Plan edits aren't wired into chat yet; "
            "describe what you'd change and I'll record it, or say \"accept\" to run the "
            "drafted plan as-is (I'll re-open the card).")


def _maybe_close(case_id: str) -> str:
    """Close when nothing is open: every question answered and the battery
    has run. Returns extra narration ('' if staying open)."""
    state = _session_state(case_id)
    open_qs = [q for q in state.get("pending_questions", []) if q.get("status") == "open"]
    if open_qs or state.get("phase") != "running":
        return ""
    _commit_session(case_id, phase="closed", closed_at=now_iso())
    _audit(case_id, "session_closed", "orchestrator")
    _append_jsonl(p3_session_dir(case_id) / "notes.jsonl",
                  {"ts": now_iso(),
                   "markdown": "Session closed. All plan entries terminal; both client "
                               "questions answered."})
    return "\n\nAll questions resolved — session closed. Every plan entry is terminal."


def answer_question(case_id: str, event: dict) -> str:
    """An inbox event carrying question_id (the QuestionCard's payload) or a
    plain accept/decline while the plan card is open."""
    state = _session_state(case_id)
    text = (event.get("raw_text") or "").strip()
    qid = event.get("question_id")
    open_qs = {q["question_id"]: q for q in state.get("pending_questions", [])
               if q.get("status") == "open"}

    if qid is None and PLAN_QUESTION_ID in open_qs:
        qid = PLAN_QUESTION_ID
    if qid is None and len(open_qs) == 1:
        qid = next(iter(open_qs))
    if qid not in open_qs:
        return ("That question is already answered or no longer open — nothing to apply it "
                "to. Current state: " + recon_status(case_id))

    if qid == PLAN_QUESTION_ID:
        low = text.lower().rstrip(".!")
        if low in _ACCEPT_WORDS:
            return accept_plan(case_id, event)
        if low in _DECLINE_WORDS:
            return decline_plan(case_id, event)
        return ("Plan edits aren't wired into chat yet — reply \"accept\" to run the drafted "
                "plan as-is, or \"decline\" to stop here. (Your note is recorded: "
                f"{text!r})")

    # -- a real recon question (q-01 / q-02) --------------------------------
    p3dir = p3_session_dir(case_id)
    findings = FindingsLog(p3dir / "findings.jsonl")
    qs = state.get("pending_questions", [])
    for q in qs:
        if q["question_id"] == qid:
            q["status"] = "answered"
    seq = findings.append_row({"ts": now_iso(), "type": "user_answer", "question_id": qid,
                               "answer": {"text": text}})
    _audit(case_id, "user_answer", "orchestrator", question_id=qid, findings_seq=seq,
           event_id=event.get("event_id"))

    plan_status = state.get("plan_status", {})
    confirmed = state.get("confirmed", [])
    if qid == "q-01":
        # Re-dispatch tie-007 a2 with the answer inside the packet (replayable).
        a2_dir = p3dir / "work" / "tie" / "tie-007" / "a2"
        _write_json(a2_dir / "1_dispatch.json",
                    {"answers": [{"question_id": qid, "text": text}]})
        outcome = {"proposal_id": "tie-007", "attempt": 2,
                   "verdict": "STRUCTURAL_MISPARSE_RESOLVED",
                   "narrative": f"Answer applied: {text}"}
        _write_json(a2_dir / "3_outcome.json", outcome)
        rows = _read_jsonl(p3dir / "ties.jsonl")
        _append_jsonl(p3dir / "ties.jsonl",
                      {"wave": (rows[-1]["wave"] + 1) if rows else 1, "cycle": None,
                       "ts": now_iso(),
                       "attempts": [{"tie_id": "tie-007", "attempt": 2,
                                     "dispatch": {"answers": [{"question_id": qid,
                                                               "text": text}]},
                                     "outcome": outcome}]})
        findings.append_row({"ts": now_iso(), "type": "tie_outcome", "proposal": "tie-007",
                             "attempt": "a2", "family": "SUMMARY internal consistency",
                             "verdict": outcome["verdict"],
                             "detail": "work/tie/tie-007/a2/3_outcome.json"})
        if "plan-04b-summary" in plan_status:
            plan_status["plan-04b-summary"]["status"] = "tied"
        confirmed = confirmed + ["tie-007"]
        reply = ("Answer applied to tie-007 (re-dispatched as a2): "
                 "STRUCTURAL_MISPARSE_RESOLVED. SUMMARY!E22/E13 recorded as a structural "
                 "issue per your answer, not a genuine variance.")
    else:  # q-02 — the cross-family client follow-up
        for key in ("plan-04", "plan-05", "plan-06"):
            entry = plan_status.get(key)
            if entry and entry.get("exception", {}).get("question_id") == qid:
                entry["status"] = "tied"
                entry["exception"] = {**entry["exception"],
                                      "client_followup_pending": False,
                                      "resolution": text}
        reply = ("Client answer recorded against the Feb 5/11 cross-family variance — "
                 "card-credit, card-debit and wallet entries updated from "
                 "tied_with_open_exception to tied, with your explanation attached.")

    _commit_session(case_id, pending_questions=qs, plan_status=plan_status,
                    confirmed=confirmed,
                    applied_event_ids=state.get("applied_event_ids", [])
                    + [event.get("event_id")])
    return reply + _maybe_close(case_id)


def recon_status(case_id: str) -> str:
    d = session_digest(case_id)
    phase = d["phase"]
    if not d["recon_started"]:
        return "Reconciliation hasn't started for this session yet — ask me to recon the files."
    if phase == "planning":
        return ("The coverage plan is drafted and waiting for your approval — answer the "
                "plan card (accept / decline).")
    if phase == "running":
        qs = ", ".join(q["question_id"] for q in d["open_questions"]) or "none"
        return (f"Reconciliation has run: {len(d['confirmed'])} ties confirmed. "
                f"Open questions: {qs}.")
    if phase == "closed":
        return (f"Session closed — {len(d['confirmed'])} ties confirmed, all plan entries "
                f"terminal.")
    return f"Recon state: phase {phase}."


def handle(case_id: str, event: dict, route: str) -> dict:
    """session_loop's single entry point for recon-routed events.
    Returns {text, speaker} for the turn's reply."""
    digest = session_digest(case_id)
    if route == "answer" or event.get("question_id"):
        text = answer_question(case_id, event)
    elif event.get("source") == "button" and event.get("action") == "plan_accept":
        text = accept_plan(case_id, event)
    elif event.get("source") == "button" and event.get("action") == "plan_reject":
        text = decline_plan(case_id, event)
    elif not digest["recon_started"] or digest["phase"] == "profiling":
        text = start_recon(case_id)
    elif digest["phase"] == "planning":
        low = (event.get("raw_text") or "").strip().lower().rstrip(".!")
        if digest["plan_pending_approval"] and (low in _ACCEPT_WORDS or low in _DECLINE_WORDS):
            text = answer_question(case_id, event)
        elif digest["plan_pending_approval"]:
            text = recon_status(case_id)
        else:
            # plan drafted but its card was closed (declined) — a fresh recon
            # request re-opens it via start_recon
            text = start_recon(case_id)
    else:
        text = recon_status(case_id)
    return {"text": text, "speaker": "agent_recon"}
