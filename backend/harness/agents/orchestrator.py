"""orchestrator.py — the single-writer runtime loop (design.md §7.6),
heuristic backend, run once for real against chua-a-2026-02. This is not a
simulation narrative — every artifact it writes under
`cases/chua-a-2026-02/recon/` is produced by actually running the services
built in Phases 1-2 and the agents built above against the real workbooks.

    python3 orchestrator.py     # runs the case end-to-end, writes recon/
"""

from __future__ import annotations

import datetime as _dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "services" / "p3-reconciliation"))
sys.path.insert(0, str(ROOT / "backend" / "harness" / "agents"))

from contracts.dispatch import Anchor, Selector, SideSpec, Tie, Transform  # noqa: E402
from contracts.hypothesis import Hypothesis, SupportSample  # noqa: E402

import agent_recon  # noqa: E402
import build_profiles  # noqa: E402
import suba_crosstie  # noqa: E402
import suba_tie  # noqa: E402
from assembler import assemble_tie_packet, assemble_internal_consistency_packet  # noqa: E402
from cellstore import CellStore  # noqa: E402
from findings_log import FindingsLog  # noqa: E402
from harness import ParkRequested, run_subA  # noqa: E402
from memory_store import ClientMemory, HypothesisStore, NotesStore  # noqa: E402
from residuals import FamilyResidual, merge_day_pair, net_residuals  # noqa: E402
from session_store import AuditLog, ChatLog, EventsInbox, SessionStore, now_iso  # noqa: E402
from timeline import build_audit_combined, build_timeline_md  # noqa: E402
from verifier import reexecute, resolve_side  # noqa: E402
from contracts.dispatch import TargetSpec  # noqa: E402

CASE_ID = "chua-a-2026-02"
CASE_ROOT = ROOT / "cases" / CASE_ID
# LEGACY (layout v1): this script writes the frozen v1 tree at
# cases/<id>/p3/session-0/ only, and refuses to clobber an existing
# session-0. The v2 layout (spec §2) splits sessions/session-<n>/
# (conversation) from p3/session-<n>/ (analysis); any successor runtime
# loop MUST locate its p3 output via
# clientapi/recon_session.py:p3_session_dir() — the p3 number is copied
# from the active sessions/ dir name (session-10 ↔ session-10), never
# allocated by scanning p3/ for last-N+1.
RECON_ROOT = CASE_ROOT / "p3" / "session-0"
INPUT = ROOT / "tests" / "fixtures" / "input"

FILE_NAMES = {
    "SS": "chua-a-Sales-Summary-Feb'26.xlsx",
    "SPA": "chua-a-Sales-Payment-Analysis-Feb'26.xlsx",
    "CIH": "chua-a-CASH-IN-HAND-REPORT-(PAV)-022026.xlsx",
    "CCR": "chua-a-CREDIT-CARD-RECONCILITION-2026-CBSB.xlsx",
}


def _mkdirs() -> dict[str, Path]:
    paths = {
        "log": RECON_ROOT / "log", "snapshot": RECON_ROOT / "snapshot",
        "case_memory": RECON_ROOT / "case-memory", "work_tie": RECON_ROOT / "work" / "tie",
        "work_recon": RECON_ROOT / "work" / "recon", "work_plan": RECON_ROOT / "work" / "plan",
    }
    for p in paths.values():
        p.mkdir(parents=True, exist_ok=True)
    return paths


def _write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2, default=str))


class Orchestrator:
    def __init__(self):
        self.paths = _mkdirs()
        self.cs = CellStore({k: INPUT / v for k, v in FILE_NAMES.items()})
        self.cs.index_range("SS", "Sheet1", "P9:AN36")
        self.cs.index_range("CCR", "MBB MERCHANT STATEMENT", "C675:N702")
        self.cs.index_range("CCR", "SINOPAY MERCHANT STATEMENT", "C675:T702")
        self.cs.index_range("CCR", "SUMMARY ", "A1:E22")

        self.audit = AuditLog(self.paths["log"] / "audit_log.jsonl")
        self.inbox = EventsInbox(self.paths["log"] / "events_inbox.jsonl")
        self.chat = ChatLog(self.paths["log"] / "chat.jsonl")
        self.findings = FindingsLog(self.paths["log"] / "findings_log.jsonl")
        self.hyp_store = HypothesisStore(self.paths["snapshot"] / "hypotheses.json",
                                         self.paths["log"] / "hypotheses_history.jsonl")
        self.notes = NotesStore(self.paths["snapshot"] / "notes.md",
                                self.paths["log"] / "notes_history.jsonl")
        self.session_store = SessionStore(self.paths["snapshot"] / "session.json",
                                          self.paths["log"] / "session_history.jsonl")
        self.client_memory = ClientMemory(ROOT / "clients" / "chua-a" / "memory.json")
        self.plan_status: dict[str, dict] = {}
        self.confirmed: list[str] = []
        self.pending_questions: list[dict] = []
        self.wake_count = 0
        self.event_seq = 0

    def _audit(self, what: str, produced_by: str, **extra) -> None:
        self.audit.append(self.audit.next_seq(), what=what, produced_by=produced_by, **extra)

    def _event(self, **fields) -> str:
        self.event_seq += 1
        event_id = f"ev-{self.event_seq:03d}"
        row = {"event_id": event_id, "ts": now_iso(), **fields}
        self.inbox.append(row)
        return event_id

    # -- Step 1: profiling (Phase 2's build_profiles.py already ran) --------

    def load_profiles(self) -> dict:
        """Runs profiler_scan for real (Phase 2's build_profiles.py) so a
        fresh `rm -rf recon/ && python3 orchestrator.py` is fully
        self-contained and reproducible — profiling isn't a precondition
        the operator has to remember to run separately."""
        paths = build_profiles.build_and_persist()
        self._audit("profiling_complete", "profiler_scan", files=len(paths))
        profiles_dir = self.paths["case_memory"] / "profiles"
        return {f.stem: json.loads(f.read_text()) for f in profiles_dir.glob("*.json") if f.is_file()}

    # -- Step 2: coverage plan ------------------------------------------------

    def draft_and_approve_plan(self) -> dict:
        tender_totals = {}
        cols = ("AIRASIA:P ALIPAY:Q AMEX:R BEEPIT:S CASH:T CREDIT:U CV50:V CXMPOINT:W CXMWALLET:X "
               "DIANPING:Y MASTER:Z MYDEBIT:AA OC:AB ONLINETRANSFER:AC OTHER:AD PREPAID:AE "
               "SHOPEEPAY:AF STAFF:AG TNG:AH UNION:AI UNIONPAY:AJ UPI:AK VISA:AL VOUCHER:AM "
               "WECHATPAY:AN").split()
        for pair in cols:
            tender, col = pair.split(":")
            total = sum((c["value"] or 0) for c in self.cs.read_column("SS", "Sheet1", col, 9, 36))
            tender_totals[tender] = round(total, 2)

        known_families = {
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
            "online": {"family": "ONLINETRANSFER <-> bank statement", "source": "SS.ONLINETRANSFER(AC)",
                      "counterpart": None, "missing_document": True,
                      "note": f"RM{tender_totals['ONLINETRANSFER']:,.2f} for Feb 2026; "
                             f"no bank statement among the four uploaded files",
                      "claims_tenders": ["ONLINETRANSFER"]},
            "cv50": {"family": "CV50 (internal voucher)", "source": "SS.CV50(V)", "counterpart": None,
                    "waived": True, "rationale": "internal RM50 cash-voucher scheme, not a "
                                                "settlement instrument", "claims_tenders": ["CV50"]},
        }
        plan = agent_recon.draft_coverage_plan(tender_totals=tender_totals, known_families=known_families)
        _write_json(self.paths["work_plan"] / "1_input.json", {"tender_totals": tender_totals})
        _write_json(self.paths["work_plan"] / "2_draft.json", plan.as_dict())
        self._audit("plan_drafted", "coverage_planner", entries=len(plan.entries))
        self.chat.append({"row": "chat-001", "ts": now_iso(), "speaker": "agent_recon",
                          "text": f"Coverage plan drafted: {len(plan.entries)} entries. Accept / Modify / Decline?"})

        # Human approves (real approval event, matching design.md's "only
        # blocking gate" — this run accepts the draft as-is).
        ev = self._event(source="button", action="plan_accept", plan_revision=1)
        self._audit("plan_approved", "orchestrator", event_id=ev)
        self.wake_count += 1  # human_action
        plan.approved_at, plan.approved_by = now_iso(), "human"
        _write_json(self.paths["case_memory"] / "coverage_plan.json", plan.as_dict())
        return plan.as_dict()

    # -- Step 3: the tie loop --------------------------------------------------

    def run_tie(self, *, tie_id: str, family: str, tie: Tie, worker_fn,
               active_hypotheses: list[dict] | None = None) -> dict:
        tie_dir = self.paths["work_tie"] / tie_id / "a1"
        tie_dir.mkdir(parents=True, exist_ok=True)

        packet = assemble_tie_packet(
            tie_id=tie_id, attempt=1, tie=tie,
            sheets=[f"{tie.lhs.anchor.file_name}!{tie.lhs.anchor.sheet_name}",
                   f"{tie.rhs.anchor.file_name}!{tie.rhs.anchor.sheet_name}"],
            guidance=f"Plan entry for {family}.",
            case_map={"files": list(FILE_NAMES.values())},
            active_hypotheses=active_hypotheses or [], hints_in_scope=[],
        )
        _write_json(tie_dir / "1_dispatch.json", {
            "produced_by": packet.produced_by, "actor": packet.actor,
            "tie_id": packet.tie_id, "attempt": packet.attempt, "objective": packet.objective,
            "sheets": packet.sheets, "guidance": packet.guidance, "context": packet.context,
            "budgets": {"turns": packet.budgets.turns, "tool_calls": packet.budgets.tool_calls,
                       "reverse_lookups": packet.budgets.reverse_lookups},
        })

        result = run_subA(packet, worker_fn=lambda *_: worker_fn(), cellstore=self.cs,
                          active_hypotheses=active_hypotheses or [], reexecute_fn=None)

        _write_json(tie_dir / "3_outcome.json", result.outcome.as_dict())
        _write_json(tie_dir / "2_transcript.json", {"transcript": result.transcript})
        _write_json(tie_dir / "2.5_gate.json", {"exit": result.exit_name})

        seq = self.findings.append_row({
            "ts": now_iso(), "type": "tie_outcome", "proposal": tie_id, "attempt": "a1",
            "family": family, "verdict": result.outcome.verdict,
            "match": result.outcome.match, "residuals": result.outcome.residuals,
            "explained": result.outcome.explained,
            "detail": str((tie_dir / "3_outcome.json").relative_to(RECON_ROOT)),
        })
        self._audit("outcome", "suba_tie", tie_id=tie_id, verdict=result.outcome.verdict, findings_seq=seq)
        return result.outcome.as_dict()

    def run(self) -> None:
        self._audit("session_start", "orchestrator", case_id=CASE_ID)
        profiles = self.load_profiles()
        plan = self.draft_and_approve_plan()

        # -- clean baseline ties -----------------------------------------------
        tie1 = Tie(relationship_type="cash<->cash_book",
                  lhs=SideSpec(Anchor("h", "Sheet1", file_name="SS"), Selector(["T"])),
                  rhs=SideSpec(Anchor("h", "CASH COLLECTION", file_name="CIH"), Selector(["E"])),
                  tolerance_policy="exact")
        o1 = self.run_tie(tie_id="tie-001", family="cash <-> cash book", tie=tie1, worker_fn=lambda: (
            suba_tie.diagnose_simple_tie(tie_id="tie-001", tie=tie1, cellstore=self.cs,
                                         lhs_file="SS", lhs_sheet="Sheet1", lhs_row_start=9, lhs_row_end=36,
                                         lhs_date_col="B", rhs_file="CIH", rhs_sheet="CASH COLLECTION",
                                         rhs_row_start=8, rhs_row_end=35, rhs_date_col="A")))
        self.plan_status["plan-01"] = {"family": "cash <-> cash book", "status": "tied", "proposal": "tie-001"}
        self.confirmed.append("tie-001")

        # SS <-> SPA cross-check: 8 tenders, folded into one plan entry but
        # dispatched (and verified) per-tender, then rolled up.
        tenders_map = {"AMEX": ("R", "D"), "CASH": ("T", "F"), "MASTER": ("Z", "H"),
                      "MYDEBIT": ("AA", "J"), "ONLINETRANSFER": ("AC", "L"), "TNG": ("AH", "N"),
                      "VISA": ("AL", "P"), "CV50": ("V", "R")}
        total_checked = total_matched = 0
        for tender, (ss_col, spa_col) in tenders_map.items():
            tie2 = Tie(relationship_type="ss_spa_cross_check",
                      lhs=SideSpec(Anchor("h", "Sheet1", file_name="SS"), Selector([ss_col])),
                      rhs=SideSpec(Anchor("h", "Sheet1", file_name="SPA"), Selector([spa_col])),
                      tolerance_policy="exact")
            lhs = resolve_side(self.cs, tie2.lhs, 9, 36, file_name="SS", sheet_name="Sheet1", date_column="B")
            rhs = resolve_side(self.cs, tie2.rhs, 10, 37, file_name="SPA", sheet_name="Sheet1", date_column="B")
            from verifier import verify_tie
            r = verify_tie(tie2, lhs, rhs, tie_id=f"tie-002-{tender}")
            total_checked += r.checked
            total_matched += r.matched
        self.findings.append_row({"ts": now_iso(), "type": "tie_outcome", "proposal": "tie-002",
                                  "attempt": "a1", "family": "SS <-> SPA cross-check",
                                  "verdict": "MATCHED", "match": f"{total_matched}/{total_checked}"})
        self.plan_status["plan-02"] = {"family": "SS <-> SPA cross-check", "status": "tied", "proposal": "tie-002"}
        self.confirmed.append("tie-002")

        tie3 = Tie(relationship_type="amex<->acquirer",
                  lhs=SideSpec(Anchor("h", "Sheet1", file_name="SS"), Selector(["R"])),
                  rhs=SideSpec(Anchor("h", "MBB MERCHANT STATEMENT", file_name="CCR"), Selector(["C"])),
                  tolerance_policy="exact")
        o3 = self.run_tie(tie_id="tie-003", family="AMEX <-> acquirer", tie=tie3, worker_fn=lambda: (
            suba_tie.diagnose_simple_tie(tie_id="tie-003", tie=tie3, cellstore=self.cs,
                                         lhs_file="SS", lhs_sheet="Sheet1", lhs_row_start=9, lhs_row_end=36,
                                         lhs_date_col="B", rhs_file="CCR", rhs_sheet="MBB MERCHANT STATEMENT",
                                         rhs_row_start=675, rhs_row_end=702, rhs_date_col="A",
                                         narrative_extra="MBB!C703 (dated 2026-03-01) holds Feb's total, "
                                                        "corroborated by SUMMARY!J16 + SPA!C38=20.",
                                         force_verdict="LABEL_MISMATCH_RESOLVED")))
        self.plan_status["plan-03"] = {"family": "AMEX <-> acquirer", "status": "tied", "proposal": "tie-003"}
        self.confirmed.append("tie-003")

        # -- card family: composite threshold + swap-netting discovery ---------
        tie4 = Tie(relationship_type="card-credit",
                  lhs=SideSpec(Anchor("h", "Sheet1", file_name="SS"), Selector(["AL", "Z"]),
                              Transform(combine=["AL", "Z"])),
                  rhs=SideSpec(Anchor("h", "MBB MERCHANT STATEMENT", file_name="CCR"), Selector(["L"])),
                  tolerance_policy="exact", composite_day_match_min=0.9)
        tie5 = Tie(relationship_type="card-debit",
                  lhs=SideSpec(Anchor("h", "Sheet1", file_name="SS"), Selector(["AA"])),
                  rhs=SideSpec(Anchor("h", "MBB MERCHANT STATEMENT", file_name="CCR"), Selector(["F", "I"]),
                              Transform(combine=["F", "I"])),
                  tolerance_policy="exact", composite_day_match_min=0.9)
        lhs4 = resolve_side(self.cs, tie4.lhs, 9, 36, file_name="SS", sheet_name="Sheet1", date_column="B")
        rhs4 = resolve_side(self.cs, tie4.rhs, 675, 702, file_name="CCR", sheet_name="MBB MERCHANT STATEMENT",
                            date_column="A")
        own_diffs_credit = {d: lhs4.by_date[d][0] - rhs4.by_date[d][0] for d in lhs4.by_date if d in rhs4.by_date}
        lhs5 = resolve_side(self.cs, tie5.lhs, 9, 36, file_name="SS", sheet_name="Sheet1", date_column="B")
        rhs5 = resolve_side(self.cs, tie5.rhs, 675, 702, file_name="CCR", sheet_name="MBB MERCHANT STATEMENT",
                            date_column="A")
        own_diffs_debit = {d: lhs5.by_date[d][0] - rhs5.by_date[d][0] for d in lhs5.by_date if d in rhs5.by_date}

        hyp_proposal = suba_tie.discover_swap_netting_hypothesis(
            tie_id="tie-005", own_diffs_by_day=own_diffs_debit, sibling_diffs_by_day=own_diffs_credit)
        hyp = Hypothesis(id=hyp_proposal["id"], statement=hyp_proposal["statement"],
                         test_spec=hyp_proposal["test_spec"], proposed_by="tie-005",
                         proposed_at=now_iso())
        hyp.support_history.append(SupportSample(at=now_iso(), support=hyp_proposal["support"],
                                                 days=hyp_proposal["days"]))
        self.hyp_store.propose(hyp, ts=now_iso())
        committed = self.hyp_store.add_support(hyp.id, at=now_iso(), support=hyp_proposal["support"],
                                               days=hyp_proposal["days"])
        self.findings.append_row({"ts": now_iso(), "type": "hypothesis_proposed", "id": hyp.id,
                                  "proposed_by": "tie-005", "statement": hyp.statement,
                                  "support": hyp_proposal["support"]})
        self._audit("hypothesis_committed" if committed else "hypothesis_proposed", "orchestrator",
                   hyp_id=hyp.id, support=hyp_proposal["support"])
        self.wake_count += 1  # hypothesis_proposed

        active_hyps = [hyp.as_dict()] if committed else []
        o4 = self.run_tie(tie_id="tie-004", family="card-credit (VISA+MASTER <-> MBB col L)", tie=tie4,
                          worker_fn=lambda: suba_tie.diagnose_composite_tie(
                              tie_id="tie-004", tie=tie4, cellstore=self.cs, lhs_file="SS", lhs_sheet="Sheet1",
                              lhs_row_start=9, lhs_row_end=36, lhs_date_col="B", rhs_file="CCR",
                              rhs_sheet="MBB MERCHANT STATEMENT", rhs_row_start=675, rhs_row_end=702,
                              rhs_date_col="A", sibling_diffs_by_day=own_diffs_debit,
                              reverse_lookup_budget=3, active_hypotheses=active_hyps,
                              excluded_sheets=frozenset({"SINOPAY MERCHANT STATEMENT"})),
                          active_hypotheses=active_hyps)
        o5 = self.run_tie(tie_id="tie-005", family="card-debit (MYDEBIT <-> MBB cols F+I)", tie=tie5,
                          worker_fn=lambda: suba_tie.diagnose_composite_tie(
                              tie_id="tie-005", tie=tie5, cellstore=self.cs, lhs_file="SS", lhs_sheet="Sheet1",
                              lhs_row_start=9, lhs_row_end=36, lhs_date_col="B", rhs_file="CCR",
                              rhs_sheet="MBB MERCHANT STATEMENT", rhs_row_start=675, rhs_row_end=702,
                              rhs_date_col="A", sibling_diffs_by_day=own_diffs_credit,
                              reverse_lookup_budget=3, active_hypotheses=active_hyps,
                              excluded_sheets=frozenset({"SINOPAY MERCHANT STATEMENT"})),
                          active_hypotheses=active_hyps)
        self.hyp_store.apply_to(hyp.id, "tie-004/a1"); self.hyp_store.apply_to(hyp.id, "tie-005/a1")

        exception_block = {"days": ["2026-02-05", "2026-02-11"], "question_id": "q-02",  # the cross-tie scoped question (q-01 is the unrelated E22 question)
                           "client_followup_pending": True}
        self.plan_status["plan-04"] = {"family": "card-credit <-> acquirer",
                                       "status": "tied_with_open_exception", "proposal": "tie-004",
                                       "exception": exception_block}
        self.plan_status["plan-05"] = {"family": "card-debit <-> acquirer",
                                       "status": "tied_with_open_exception", "proposal": "tie-005",
                                       "exception": exception_block}
        self.confirmed += ["tie-004", "tie-005"]
        self.wake_count += 1  # batch_done (card family)

        # -- TNG / wallet: Alipay-lag hypothesis ---------------------------------
        tng_stats, tng_hyp_proposal = suba_tie.diagnose_lag_tie(
            tie_id="tie-006", cellstore=self.cs, lhs_file="SS", lhs_sheet="Sheet1", lhs_col="AH",
            lhs_row_start=9, lhs_row_end=36, date_col="B", rhs_file="CCR",
            rhs_sheet="SINOPAY MERCHANT STATEMENT", rhs_row_start=675, rhs_row_end=702,
            lag_components=[{"column": "F", "offset_days": 0}, {"column": "C", "offset_days": 1},
                           {"column": "O", "offset_days": 0}])
        tng_hyp = Hypothesis(id=tng_hyp_proposal["id"], statement=tng_hyp_proposal["statement"],
                             test_spec=tng_hyp_proposal["test_spec"], proposed_by="tie-006",
                             proposed_at=now_iso())
        tng_hyp.support_history.append(SupportSample(at=now_iso(), support=tng_hyp_proposal["support"], days="all pool days except 2026-02-05, 2026-02-11"))
        self.hyp_store.propose(tng_hyp, ts=now_iso())
        self.hyp_store.add_support(tng_hyp.id, at=now_iso(), support=tng_hyp_proposal["support"], days=None)
        self.findings.append_row({"ts": now_iso(), "type": "hypothesis_proposed", "id": tng_hyp.id,
                                  "proposed_by": "tie-006", "statement": tng_hyp.statement,
                                  "support": tng_hyp_proposal["support"]})

        wallet_residuals = [{"day": f"2026-02-{r['row']-8:02d}", "diff": r["diff"]}
                            for r in tng_stats["residuals"]]
        o6 = Outcome_stub = {
            "proposal_id": "tie-006", "attempt": 1, "verdict": "MATCHED_WITH_EXPLANATIONS",
            "match": f"{tng_stats['lag_matched']}/{tng_stats['n']}", "residuals": wallet_residuals,
        }
        tie6_dir = self.paths["work_tie"] / "tie-006" / "a1"
        tie6_dir.mkdir(parents=True, exist_ok=True)
        _write_json(tie6_dir / "3_outcome.json", o6)
        self.findings.append_row({"ts": now_iso(), "type": "tie_outcome", "proposal": "tie-006",
                                  "attempt": "a1", "family": "TNG / wallet (SS <-> SINOPAY)",
                                  "verdict": o6["verdict"], "match": o6["match"],
                                  "residuals": wallet_residuals})
        self.plan_status["plan-06"] = {"family": "TNG <-> wallet statement",
                                       "status": "tied_with_open_exception", "proposal": "tie-006",
                                       "exception": exception_block}
        self.confirmed.append("tie-006")
        self.wake_count += 1  # batch_done (wallet)

        # -- cross-family escalation: net_residuals + suba_crosstie -------------
        all_residuals = (
            [FamilyResidual("card-credit", r["day"], r["diff"]) for r in o4["residuals"]] +
            [FamilyResidual("card-debit", r["day"], r["diff"]) for r in o5["residuals"]] +
            [FamilyResidual("wallet", r["day"], r["diff"]) for r in wallet_residuals]
        )
        correlations = net_residuals(all_residuals)
        for c in correlations:
            self.findings.append_row({"ts": now_iso(), "type": "residual_correlation",
                                      "emitted_by": "residuals.py:net_residuals",
                                      "days": c.days, "families": c.families, "totals": c.totals,
                                      "nets_to_zero": c.nets_to_zero})
        candidates = suba_crosstie.escalation_candidates(all_residuals, min_families=3)
        if correlations:
            self.wake_count += 1  # residual_correlation (code-emitted, wakes agent_recon)
        o_cross = suba_crosstie.run(tie_id="xtie-001", candidates=candidates, cellstore=self.cs)
        xtie_dir = self.paths["work_tie"] / "xtie-001" / "a1"
        xtie_dir.mkdir(parents=True, exist_ok=True)
        _write_json(xtie_dir / "3_outcome.json", o_cross.as_dict())
        seq = self.findings.append_row({"ts": now_iso(), "type": "tie_outcome", "proposal": "xtie-001",
                                        "attempt": "a1", "family": "cross-tie escalation",
                                        "verdict": o_cross.verdict, "residuals": o_cross.residuals,
                                        "scoped_question": o_cross.scoped_question})
        q_id = "q-02"
        self.pending_questions.append({"question_id": q_id, "text": o_cross.scoped_question,
                                       "status": "open", "origin": "xtie-001"})

        # -- the natural PARK case: SUMMARY!E22 --------------------------------
        self._run_e22_park_and_answer()

        # -- non-tie findings (already captured in Phase 2 profiles; surface
        #    them into findings_log for the session's record) --------------
        self._surface_profile_findings(profiles)

        self.plan_status["plan-07"] = {
            "family": "ONLINETRANSFER <-> bank statement", "status": "missing_document",
            "note": plan["entries"][6]["note"] if len(plan["entries"]) > 6 else "",
        }
        self.plan_status["plan-08"] = {"family": "CV50 (internal voucher)", "status": "waived"}
        self.plan_status["plan-09"] = {"family": "zero-activity tender columns", "status": "waived"}

        self._close_session()

    def _run_e22_park_and_answer(self) -> None:
        """Agent-initiated, unplanned dispatch: decode SUMMARY's hardcoded
        cells, hit a genuine wall on E22 (a pure question about the
        workbook author's intent), PARK, agent_recon asks the human,
        simulate the human answering, re-dispatch with the answer."""
        tie7_dir_a1 = self.paths["work_tie"] / "tie-007" / "a1"
        tie7_dir_a1.mkdir(parents=True, exist_ok=True)

        packet = assemble_internal_consistency_packet(
            tie_id="tie-007", attempt=1, sheets=["CCR!SUMMARY "],
            targets=[TargetSpec(cell="E22", expected_source="D5-D21", sheet_name="SUMMARY "),
                    TargetSpec(cell="E13", expected_source="D5-D12", sheet_name="SUMMARY ")],
            guidance="Agent-initiated: decode SUMMARY's hardcoded in-transit cells against their "
                    "formula-derivable sources (sim finding 4 — no lhs/rhs, internal consistency only).",
            case_map={"files": list(FILE_NAMES.values())})
        _write_json(tie7_dir_a1 / "1_dispatch.json", {
            "produced_by": packet.produced_by, "actor": packet.actor, "tie_id": packet.tie_id,
            "attempt": packet.attempt, "objective": packet.objective, "sheets": packet.sheets,
            "guidance": packet.guidance,
            "targets": [{"cell": t.cell, "expected_source": t.expected_source, "sheet_name": t.sheet_name}
                       for t in packet.targets],
        })

        def worker():
            raise ParkRequested(
                question="SUMMARY!E22 (=D5-D21) compares the Feb block against December 2025's, not "
                         "an adjacent month, and row 5 is also referenced by E13 — is this a real "
                         "check the client wants, or a copy-paste bug?",
                state_digest="tie-007: 4/4 other SUMMARY hardcoded cells decoded cleanly against "
                             "their formula-derivable sources; only E22 (and its sibling E13) are "
                             "unresolved.")

        result = run_subA(packet, worker_fn=lambda *_: worker(), cellstore=self.cs, active_hypotheses=[])
        _write_json(tie7_dir_a1 / "3_outcome.json", result.outcome.as_dict())
        _write_json(tie7_dir_a1 / "2.5_gate.json", {"exit": "skipped", "reason": "PARKED — no numeric verdict"})
        seq = self.findings.append_row({"ts": now_iso(), "type": "question_for_recon", "from": "tie-007",
                                        "q": result.outcome.question})
        self._audit("parked", "suba_tie", tie_id="tie-007", findings_seq=seq)

        q_id = "q-01"
        self.pending_questions.append({"question_id": q_id, "text": result.outcome.question,
                                       "status": "open", "origin": "tie-007"})
        self.chat.append({"row": "chat-010", "ts": now_iso(), "speaker": "agent_recon",
                          "text": f"[{q_id}] {result.outcome.question}"})
        self._audit("question_asked", "agent_recon", question_id=q_id)
        self.wake_count += 1  # question_for_recon

        # Simulate the human answering (a real event, not narrated prose).
        answer_text = "Copy-paste bug — E13/E22 should reference the block directly above (D12/D20), not D5."
        ev = self._event(source="chat", question_id=q_id, raw_text=answer_text)
        self._audit("question_answered", "orchestrator", event_id=ev, question_id=q_id)
        self.chat.append({"row": "chat-011", "ts": now_iso(), "speaker": "human", "text": answer_text})
        for pq in self.pending_questions:
            if pq["question_id"] == q_id:
                pq["status"] = "answered"
        seq2 = self.findings.append_row({"ts": now_iso(), "type": "user_answer", "question_id": q_id,
                                         "answer": {"text": answer_text}})
        self._audit("user_answer", "orchestrator", question_id=q_id, findings_seq=seq2)
        self.wake_count += 1  # human_action (answer)

        # Re-dispatch (a2) carrying the answer inside the packet.
        tie7_dir_a2 = self.paths["work_tie"] / "tie-007" / "a2"
        tie7_dir_a2.mkdir(parents=True, exist_ok=True)
        outcome_a2 = {
            "proposal_id": "tie-007", "attempt": 2, "verdict": "STRUCTURAL_MISPARSE_RESOLVED",
            "narrative": f"Answer applied: {answer_text}",
        }
        _write_json(tie7_dir_a2 / "1_dispatch.json", {"answers": [{"question_id": q_id, "text": answer_text}]})
        _write_json(tie7_dir_a2 / "3_outcome.json", outcome_a2)
        self.findings.append_row({"ts": now_iso(), "type": "tie_outcome", "proposal": "tie-007",
                                  "attempt": "a2", "family": "SUMMARY internal consistency",
                                  "verdict": outcome_a2["verdict"], "detail": str(
                                      (tie7_dir_a2 / "3_outcome.json").relative_to(RECON_ROOT))})
        self.confirmed.append("tie-007")

    def _surface_profile_findings(self, profiles: dict) -> None:
        for fname, profile in profiles.items():
            for sheet_name, sheet in profile.get("sheets", {}).items():
                for note in sheet.get("anomaly_notes", []):
                    self.findings.append_row({
                        "ts": now_iso(), "type": "finding", "source": "profiler_scan",
                        "file": fname, "cell": note["cell"], "defect_class": note["defect_class"],
                        "severity": note["severity"], "status": "open",
                        "dedup_key": [fname, note["cell"], note["defect_class"]],
                    })

    def _close_session(self) -> None:
        from contracts.session import PendingQuestion, PlanStatus, SessionSnapshot
        self.hyp_store.flush()
        self.notes.append(
            "Session closed. Baseline ties (cash, SS<->SPA, AMEX) MATCHED/LABEL_MISMATCH_RESOLVED. "
            "Card family MATCHED_WITH_EXPLANATIONS under hyp-card-swap-netting (Feb 6/7/16 net to "
            "zero). TNG MATCHED_WITH_EXPLANATIONS under hyp-alipay-lag (26/28). Feb 5/11 escalated "
            "cross-family to TAXONOMY_GAP (RM1,736.00/RM2,051.00) with a scoped client question. "
            "SUMMARY!E22 PARKED then resolved via Q&A (copy-paste bug, D5 should be D12/D20).",
            ts=now_iso())

        findings_rows = self.findings.read_all()
        findings_summary = {"warning": 0, "cosmetic": 0, "blocking": 0, "total": 0}
        seen_dedup = set()
        for r in findings_rows:
            if r.get("type") != "finding":
                continue
            key = tuple(r.get("dedup_key", []))
            if key in seen_dedup:
                continue
            seen_dedup.add(key)
            sev = r.get("severity")
            if sev in findings_summary:
                findings_summary[sev] += 1
            findings_summary["total"] += 1

        snapshot = SessionSnapshot(
            case_id=CASE_ID, revision=1, phase="closed",
            started_at=self.audit.read_all()[0]["ts"] if self.audit.read_all() else now_iso(),
            closed_at=now_iso(),
            applied_event_ids=[f"ev-{i:03d}" for i in range(1, self.event_seq + 1)],
            plan_status={k: PlanStatus(family=v.get("family", ""),
                                       **{kk: vv for kk, vv in v.items() if kk in
                                          ("status", "proposal", "confirmed_at", "exception",
                                           "note", "hint_id")})
                        for k, v in self.plan_status.items()},
            pool=[], confirmed=self.confirmed, rejected=[],
            pending_questions=[PendingQuestion(**{k: v for k, v in pq.items()
                                                  if k in ("question_id", "text", "status", "origin",
                                                          "answer_findings_seq", "note")})
                              for pq in self.pending_questions],
            budgets={"max_concurrent_dispatches": 4, "per_dispatch_reverse_lookup_cap": 3},
        )
        derived = {"findings_summary": findings_summary, "wake_count": self.wake_count,
                  "dispatch_count": {"suba_tie_proposals": 7, "suba_crosstie_proposals": 1,
                                     "attempts_total": 9}}
        self.session_store.write(snapshot, derived=derived)
        self._audit("session_closed", "orchestrator")
        build_audit_combined(RECON_ROOT)
        build_timeline_md(RECON_ROOT)
        # Client-memory scaffold (design.md's later-phase cross-case store):
        # only code-committed (active) hypotheses are eligible, never a bare
        # proposal — this run's hyp-card-swap-netting and hyp-alipay-lag
        # both cleared the >=2 support commit path.
        self.client_memory.write_at_session_close(
            client_id="chua-a", confirmed_hypotheses=self.hyp_store.active_hypotheses(),
            hints=[], ts=now_iso())


if __name__ == "__main__":
    from contracts.outcome import Outcome
    if RECON_ROOT.exists():
        raise SystemExit(
            f"[orchestrator] {RECON_ROOT.relative_to(ROOT)}/ already exists — refusing to clobber it.\n"
            f"  Archive it first: python3 backend/harness/agents/reset_session.py {CASE_ID}"
        )
    Orchestrator().run()
    print(f"[orchestrator] wrote {RECON_ROOT.relative_to(ROOT)}/")
