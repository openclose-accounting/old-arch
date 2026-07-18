# Task — p3-recon Reconciliation (the agent session)

Implementation tracker for the p3 reconciliation system. Scope is a **live,
event-driven, human-in-the-loop session**: profile the case, gate a coverage plan,
run parallel mediated tie-workers, net residuals in code, escalate cross-family,
take human steering throughout, and close when every plan entry is terminal.

Nothing here is implemented yet — the design exists only as docs, validated by the
hand-run simulation. **Every box below is unchecked**; check them as code lands.

Design references: [`p3-recon-spec.md`](./p3-recon-spec.md) (the contract),
[`p3-recon-design.md`](./p3-recon-design.md) (how it gels),
[`notes/design.md`](../../notes/design.md) (the source consolidation), and the
worked run in [`recon-SIM/`](../../cases/chua-a-2026-02/recon-SIM/) +
[`SIMULATION_REPORT.md`](../../cases/chua-a-2026-02/recon-SIM/SIMULATION_REPORT.md).
Upstream: [`p2a2`](../p2a2-case-prep/p2a2-spec.md). Downstream: p4 (deferred).
Seed code: the archived [`p4-reconciliation`](../archive/p4-reconciliation/p4-spec.md)
(`ties.py` internals + the Sub-R harness pattern — reused, not extended).

## Layout

```
backend/
  contracts/                      # shared schemas + validation (spec §4) — built FIRST
    dispatch.py  outcome.py  findings.py  session.py  plan.py  hypothesis.py  event.py
  services/p3-reconciliation/
    cellstore.py                  # values + formulas + number_format + ValueIndex reverse-lookup
    verifier.py                   # instance loop + tolerance + the new side-spec resolver + gate re-exec
    residuals.py                  # net_residuals + correlation thresholds + incremental re-emission
    profiler_scan.py              # deterministic profile builder
    session_store.py  findings_log.py  memory_store.py   # single-writer file stores
  agents/
    orchestrator.py  harness.py  assembler.py            # runtime — stage-agnostic
    p3-reconciliation/                                   # definitions only
      agent_recon.py  agent_chat.py  agent_intent.py
      suba_tie.py  suba_crosstie.py
  platform-api/                   # FastAPI door + inbox appends + process lifecycle (grows from client-api)
frontend/                         # Next.js + shadcn — the three-pane recon page (grows the existing app)
cases/  clients/                  # shared state trees (the recon/ session tree lives here)
```

Session tree per case: **`cases/<case_id>/recon/`** with the four-tier layout
(`log/` `snapshot/` `case-memory/` `work/`) from [spec §2](./p3-recon-spec.md#2--the-session-artifact-set-storage-layout).

## How to run locally (target)

```bash
# background prep (once per file content, hash-keyed):
#   upload → clients/<id>/files/ + manifest.json → P1 caches under prep/p1/<sha256>/
# the session (standalone, no frontend):
make recon case=chua-a-2026-02
#   assembles case.json from the selection, runs P2a2, spawns the orchestrator (single writer)
# frontend path: POST /cases → same spawn, driven from the recon page
```

`run.py`/`run-config.txt`/Makefile still drive p1/p2 per-file; `make recon` is the
new case-scoped session entrypoint.

---

## ⓪ Preconditions (migration + fixtures)

- [ ] **The pN vocabulary flip (the landmine).** Current repo is the *reverse* of
      the locked vocabulary: `backend/p3-categorization/`, `backend/p4-reconciliation/`,
      per-case `cases/<id>/p3|p4/`. One **atomic** move; the two numberings must
      never coexist in live code paths. Concretely: old `p4-reconciliation/recon/`
      lifts — `ties.py` → `services/p3-reconciliation/verifier.py`, `models.py` →
      `contracts/`, `harness.py`/`agent.py` patterns → `agents/`; old
      `p3-categorization` archives; `client-api` grows into `platform-api`. The
      session dir is `recon/`, never `p3/`, to stay unambiguous across the flip.
- [ ] **p2a2 artifacts present** for the case (`cases/<id>/p2a2/5_*`). Real for
      chua-a-2026-02 today.
- [ ] **p1 cache** treated as `status: done` for all four chua files (the physical
      `clients/<id>/files/` repo + hash-keyed ledger aren't migrated yet — proceed
      as if the ledger says done; do not build the repo structure to start).
- [ ] **Acceptance fixture = the chua run.** Phase 3's heuristic backend must
      replay [`recon-SIM/`](../../cases/chua-a-2026-02/recon-SIM/): 9-entry plan,
      the five hard ties, both hypotheses, the Feb-5/11 escalation, and the four
      findings. Numbers are the golden values.

## Phase 1 — contracts + cellstore + verifier side-resolver

*Goal: CLI-verify hand-written proposals for chua TIE-1/2/3. Reuses `ties.py`.*

- [ ] `contracts/` — all schemas from [spec §4](./p3-recon-spec.md#4--shared-schemas-contracts):
      dispatch packet (incl. `task.targets` for non-tie dispatches, finding 4),
      outcome verdicts, findings entries (incl. `status`, finding 12), session
      shape (derived-field markers, findings 9/11), plan entries, hypothesis
      records + `hints[]` (finding 1), event envelope + the **ordering invariant**
      assert (finding 10). Sign convention documented (spec §2.2).
- [ ] `cellstore.py` — open each workbook twice (`data_only` + formulas) +
      `number_format` per cell; 500-cell read cap; **ValueIndex** build pass
      (`round(value,2)` → refs), persisted + content-hash-stamped. Record the
      multi-year scoping decision in a `_scoping_decision` key (open question 1).
- [ ] `verifier.py` — port `ties.py` internals (`_execute` instance loop,
      `_apply_tolerance`, `_best_offset_key`, `_MIN_CHECKED/_CONFIRM_SCORE`).
      **New:** the anchor/selector/transform side-spec resolver (replaces measure-keyed
      `_resolve_side`); typed verdicts (`explained_rounding` needs a named cell,
      `fee_explained`, `lag_explained`, `genuine_variance`, V6); transient
      normalization refusing `ambiguous`; every resolved address into `cell_refs`.
      Composite-side 0.9 bar (V1). Also host the gate's re-execution check.
- [ ] `residuals.py` — `net_residuals` + correlation thresholds; incremental
      re-emission links the prior seq, never duplicates (finding 6).
- [ ] CLI: verify hand-written TIE-1/2/3 proposals against the real workbooks →
      MATCHED 28/28 / 224/224 / 28/28, numbers matching the sim.

## Phase 2 — profiler_scan + profile fixtures

- [ ] `profiler_scan.py` — deterministic: header rows, date axes, `stored_as` vs
      `presents_as`, parse rules with day>12 disambiguation, `parse_confidence`,
      junk/total rows, anomaly notes. `warning` findings for `ambiguous` parse
      rules and for `L40`/`E22`-class defects.
- [ ] Profile fixtures for all four chua files, incl. the real anomalies: text
      dates (CIH, SPA), `A703` display trap, Sales-Summary row-38 text numbers,
      `E22` cross-period formula. Semantic-mislabeling class documented via the
      annotation `semantics` block pending a structured home (finding 2 / open
      question 2).
- [ ] Never normalize upstream; annotation may not override a deterministic field.

## Phase 3 — agents runtime + suba_tie + findings log + wake policy

*Coverage plan auto-approved at this stage. Heuristic backend replays the chua
acceptance fixture, LLM-free.*

- [ ] `orchestrator.py` — the single-writer loop (design *Orchestrator loop*):
      drain → cancellations → commit workers (+ auto `net_residuals`) → wake
      evaluation → schedule (≤4 slots, wall-clock timeouts) → atomic snapshot +
      audit fsync → termination check. Crash recovery: replay snapshot + inbox
      (idempotent event ids); in-flight dispatches re-run with attempt suffixes.
- [ ] `harness.py` — the 6-exit mediated loop (design: *the workers*): turn-0 test_spec
      prework; one repair bounce; PARK/BUDGET_EXHAUSTED/timeout forced exits;
      turn-boundary hypothesis refresh; `ai|openai|heuristic` backends (heuristic
      keeps the suite LLM-free).
- [ ] `assembler.py` — task/context split; attaches context at **launch** time
      (folds in post-wake hypothesis commits); every packet → `1_dispatch.json`.
- [ ] `suba_tie.py` — the closed tool list (`read_cells`, `resolve_formula`,
      `reverse_lookup` ≤3, `verify_tie`, `test_hypothesis`, `propose_hypothesis`,
      `emit_finding`, `ask_recon_agent`, `budget_status`); no `ask_user`/`subA_tie`/
      `net_residuals`/writes.
- [ ] `agent_recon.py` — wake policy table (immediate/batch-done/pool-empty; no
      debounced middle class); closed tool list; the **hard raw-file/CellStore
      ban**; cycle output → `work/recon/<seq>/`.
- [ ] `findings_log.py` + the blackboard: worker returns → orchestrator commits a
      digest → agent_recon cursor-reads the tail. `residual_correlation` emitted by
      **code**, never an LLM.
- [ ] `session_store.py` / `memory_store.py` — atomic snapshot (tmp+rename) +
      `*_history.jsonl` accrual; hypotheses lifecycle (pending → active ≥2 →
      demoted, demotion re-queues); notes append + consolidate; derived-field
      recompute-and-compare on write (finding 11).
- [ ] **Acceptance:** heuristic replay of the chua fixture reproduces the 9-entry
      plan, TIE-1/2/3 MATCHED, card families MATCHED_WITH_EXPLANATIONS (3 swap
      days) + Feb-5/11 escalations via `residual_correlation`, TNG 26/28 under
      hyp-alipay-lag, findings L40/E22/A17/B19.

## Phase 4 — platform-api + agent_intent/agent_chat + the recon page

- [ ] `platform-api` (grow `client-api`) — the routes in
      [spec §6](./p3-recon-spec.md#6--platform-api--ui-contract); **202 always** on
      `POST /actions` and `/chat`; never writes session state; process lifecycle +
      inbox appends only; `422` lists unprepped, `409` if a session is live.
- [ ] `agent_intent.py` — stage-1 deterministic fast paths (buttons; scoped verbs;
      any `question_id` match → immediate wake) + stage-2 cheap classification;
      degrade toward answering, never acting. Resolve the mixed-content
      hint-playback seam per finding 5 (agent_recon plays back when the surrounding
      message was fast-pathed).
- [ ] `agent_chat.py` — reply-only (cannot mutate state); action proposals through
      the same validation as buttons; hint capture into V3 taxonomy with
      consequence playback; deterministic-template narration.
- [ ] Recon page (Next.js + shadcn): file pane (v1 from p1 `4_clean.json`; upgrade
      to CellStore grid when cross-highlighting matters), workspace (plan strip +
      streaming tie cards with day-grid strip / per-day drill / verdict footer /
      one-click confirm / "needs me" filter), chat sheet (plan card, narration,
      Q&A, hints, deep-link chips). Poll on freshness tokens.

## Phase 5 — cross-tie + hardening + audit/timeline views + client-memory scaffold

- [ ] `suba_crosstie.py` — the mandatory cross-tie stage; gets `net_residuals` +
      every family's residuals + full case map; `TAXONOMY_GAP` (successful escalation
      with `scoped_question`), distinct from PARK.
- [ ] Hypothesis-store hardening: V3 suppression ceremony + shadow mode; anchor
      re-verify by content hash (V4); demotion re-queues prior auto-resolutions.
- [ ] `audit_combined.json` (derived) + **`timeline.md`** as a first-class derived
      artifact served by platform-api (finding 14); relies on the ordering
      invariant (finding 10).
- [ ] Client-memory scaffold (`clients/<id>/memory.json`, human-confirmed only;
      inherited hints re-validate). Later phase — scaffold only.

---

## Sim-surfaced work items (fold into the phases above)

Each is a concrete schema/behavior task the simulation proved necessary. Tracked
here so none is lost; cross-referenced from the phase that owns it.

- [ ] **finding 1** — `hints[]` array in `hypotheses.json`; crash-recovery reloads it (Phase 1 contracts, Phase 3 store)
- [ ] **finding 4** — `task.targets` + `objective: internal_consistency` in the packet (Phase 1 contracts, Phase 3 assembler)
- [ ] **finding 6** — `net_residuals` incremental re-emission links, never duplicates (Phase 1 residuals)
- [ ] **finding 10** — audit ordering invariant assert at append (Phase 1 contracts, Phase 3 store)
- [ ] **finding 11** — derived-field recompute-and-compare, refuse drifted snapshot (Phase 3 store)
- [ ] **finding 12** — `finding.status` lifecycle field, updated via the commit path (Phase 1 contracts, Phase 3)
- [ ] **finding 13** — `2.5_gate.json` always present with a `skipped` marker on PARK (Phase 3 harness)
- [ ] **finding 14** — `timeline.md` generated from the audit log, served fresh (Phase 5)

Open questions (need a policy decision, not just a schema — see [spec Open questions](./p3-recon-spec.md#open-questions)):
- [ ] **OQ 1 / finding 3** — value_index build scope for multi-year recurring statements
- [ ] **OQ 2 / finding 2** — structured anomaly-note home for semantic mislabeling
- [ ] **OQ 3 / finding 7** — day-grid UI for a swap explained by a hypothesis defined on another card
- [ ] **OQ 4 / finding 8** — three-way post-check classification (claimed / zero-activity / genuinely-unclaimed)

## Tests

Fixtures: the chua case (all four files, real p1/p2a2 outputs) + the `recon-SIM/`
golden numbers. Heuristic backend everywhere — no network in the suite.

- [ ] Every design edge case (design [Edge cases](./p3-recon-design.md#edge-cases-test-fixtures)) — one test each
- [ ] Verifier golden: TIE-1/2/3/4/5/6 + the cross-tie, numbers matching the sim
- [ ] Harness: all six exits reachable; the turn-boundary refresh reaches an in-flight `a2`
- [ ] Orchestrator: crash-replay is idempotent; attempt-suffixed re-run; single-writer never double-writes
- [ ] Wake policy: every trigger fires; coalesced multi-trigger → one follow-up wake; PARKED counts terminal for batch-done
- [ ] Q&A chain end-to-end; mixed-content fast-path + V3 hint ceremony
- [ ] Ordering invariant holds under same-instant commits (the sim hit two)

## Suggested order

1. [ ] Phase 1 — contracts first (everything imports them), then cellstore +
   verifier; CLI-verify the three clean ties. Identity of the whole system is the
   verifier being trustworthy.
2. [ ] Phase 2 — profiler + fixtures; unblocks plan drafting.
3. [ ] Phase 3 — the runtime; heuristic acceptance replay is the milestone.
4. [ ] Phase 4 — API + intent/chat + UI; the human loop.
5. [ ] Phase 5 — cross-tie + hardening + timeline + memory scaffold.

## Scope fence (do NOT build here)

- **No p4 categorization / journal entries / posting** — p3 stops at terminal ties.
- **No LLM computing a number or writing a state file** — permanent invariant; the
  verifier, residuals, and stores are LLM-free by design.
- **No backend-to-backend HTTP** — platform-api and the orchestrator meet at files.
- **No cross-case memory** beyond the Phase-5 scaffold.
- **No SSE / push** — polling on freshness tokens first.
- **No listing-shaped source files** — the fold assumes report-shaped files
  ([general-ard.md](../general-ard.md) §3); a row-per-transaction record model is a
  phase-level change, out of scope this iteration.
