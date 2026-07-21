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

## Phase 1 — contracts + cellstore + verifier side-resolver ✅

*Goal: CLI-verify hand-written proposals for chua TIE-1/2/3. Reuses `ties.py`.*

- [x] `contracts/` — all schemas from [spec §4](./p3-recon-spec.md#4--shared-schemas-contracts):
      dispatch packet (incl. `task.targets` for non-tie dispatches, finding 4),
      outcome verdicts, findings entries (incl. `status`, finding 12), session
      shape (derived-field markers, findings 9/11), plan entries, hypothesis
      records + `hints[]` (finding 1), event envelope + the **ordering invariant**
      assert (finding 10). Sign convention documented (spec §2.2).
      Built at `backend/contracts/` (dispatch.py, outcome.py, findings.py,
      session.py, plan.py, hypothesis.py, event.py).
- [x] `cellstore.py` — open each workbook twice (`data_only` + formulas) +
      `number_format` per cell; 500-cell read cap; **ValueIndex** build pass
      (`round(value,2)` → refs), persisted + content-hash-stamped. Records the
      multi-year scoping decision in a `_scoping_decision` key (open question 1) —
      `build_value_index(scope=...)` for a full pass, `index_range(...)` for the
      recommended narrow (case-period) build.
- [x] `verifier.py` — ported `ties.py`'s instance-loop shape (day-keyed comparison,
      one_sided handling, `_MIN_CHECKED`), `_apply_tolerance` (exact + cash_rounding
      so far; typed verdicts `fee_explained`/`lag_explained`/`genuine_variance`
      deferred to Phase 3 diagnosis work), `best_offset_key` (lag diagnosis, unused
      until Phase 3). **New:** the anchor/selector/transform side-spec resolver
      (`resolve_side`, replaces measure-keyed `_resolve_side` — reads real cells via
      CellStore since reconciliation runs before categorization exists); composite
      side 0.9 bar via `Tie.composite_day_match_min` (V1); `reexecute()` hosts the
      gate's re-execution check.
- [x] `residuals.py` — `net_residuals` + correlation thresholds; `merge_day_pair`
      implements the incremental re-emission link (finding 6) — upgrades a prior
      seq rather than duplicating.
- [x] CLI: `backend/services/p3-reconciliation/tests/test_pipeline.py` verifies
      TIE-1/2/3 against the real chua workbooks — **MATCHED 28/28 (RM8,637.45) /
      224/224 / 28/28**, byte-for-byte matching `recon-SIM`'s numbers, plus the
      `A703`/`SUMMARY!J16`/`SPA!C38` label-mismatch corroboration, the `CIH!L40`
      `=#REF!` capture, a re-execution-check pass, and `net_residuals`'
      2-family→3-family upgrade-link + swap-day nets-to-zero cases. All 7 tests
      pass (`make test` runs this suite alongside the existing four).

## Phase 2 — profiler_scan + profile fixtures ✅

- [x] `profiler_scan.py` — deterministic: header/data-row detection (incl. the
      SPA two-tier-header case, which correctly skips the sub-label row), date
      axes (`stored_as`/`presents_as`/`parse_rule`/`parse_confidence`, day>12
      disambiguation), junk rows, and anomaly detectors: broken formulas
      (`#REF!` etc.), text-stored numbers, cross-period formulas (with a
      fixed-anchor-reuse signal sharper than the sim's — see design.md's
      finding-2 note), non-monotonic block dates (year typos), blank sibling
      labels. All tested against the real workbooks, not fixtures.
- [x] Profile fixtures for all four chua files, incl. the real anomalies: text
      dates (CIH, SPA — both `parse_confidence: unambiguous`), `A703`/`SUMMARY!J16`
      display-trap corroboration (documented in `semantics`), Sales-Summary
      row-38 text numbers (`T38`), `E13`/`E22` cross-period formulas (with the
      shared-anchor-row-5 signal), `A17` year typo, `B19` blank label. Built by
      `backend/services/p3-reconciliation/build_profiles.py` and persisted as
      real JSON at `cases/chua-a-2026-02/recon/case-memory/profiles/` — the
      first real (non-simulated) artifacts of the system. Semantic-mislabeling
      class documented via the annotation `semantics` block pending a
      structured home (finding 2 / open
      question 2).
- [ ] Never normalize upstream; annotation may not override a deterministic field.

## Phase 3 — agents runtime + suba_tie + findings log + wake policy ✅

*Coverage plan auto-approved at this stage. Heuristic backend replays the chua
acceptance fixture, LLM-free.*

- [x] `orchestrator.py` — built as a real, sequential single-writer driver
      (`backend/agents/orchestrator.py`) that profiles, drafts + approves the
      plan, runs every tie, commits findings/hypotheses, escalates cross-family,
      and closes the session — against the **real workbooks**, not a fixture.
      **Simplified vs. the full design:** this is a straight-line script, not
      an event-driven loop with a `sleep(2s)` poll, concurrent worker slots, or
      wall-clock timeout/crash-recovery handling — those need genuine
      concurrency (threads + real dispatch cancellation) that a heuristic,
      single-process acceptance run doesn't exercise. The **state-writing
      contract** (atomic snapshot, append-only logs, audit ordering) is real;
      the **scheduling loop** is a to-do for when real (LLM) dispatches need
      to run in parallel.
- [x] `harness.py` — the 6-exit shape implemented for a heuristic worker: gate
      schema check (`gate_schema_check`), `PARKED`/`BUDGET_EXHAUSTED` as real
      exceptions a worker raises, `INVALID_OUTCOME` on gate failure. **Not yet
      implemented:** the turn-by-turn LLM loop, the one-repair-bounce retry,
      and turn-boundary hypothesis refresh mid-run (hypotheses are folded in at
      *dispatch* time here, which is correct for a heuristic worker that runs
      to completion in one call — the turn-boundary case only matters once a
      worker spans multiple LLM turns).
- [x] `assembler.py` — `assemble_tie_packet` / `assemble_internal_consistency_packet`
      build real `DispatchPacket`s (task/context split, context attached at
      call time) persisted verbatim to `1_dispatch.json` for every real dispatch.
- [x] `suba_tie.py` — **not a tool-mediated LLM loop** (there is no model to
      mediate tools for) — it's the heuristic backend itself: deterministic
      Python functions (`diagnose_simple_tie`, `diagnose_composite_tie`,
      `discover_swap_netting_hypothesis`, `diagnose_lag_tie`, `diagnose_cross_tie`)
      that call CellStore/verifier directly, encoding the composite threshold
      (V1), budget-limited `reverse_lookup` (real `BudgetExhausted` raises),
      hypothesis discovery/application, and TAXONOMY_GAP escalation. A real
      **reverse_lookup scoping bug was caught and fixed here**: an unscoped
      lookup found a coincidental numeric match in SINOPAY's wallet columns
      (a different tender family's own accounting) and nearly mis-explained
      two genuine residuals — fixed via `excluded_sheets`, verified by
      re-running against the real numbers.
- [x] `agent_recon.py` — `draft_coverage_plan` (deterministic, from real
      per-tender column totals) and `evaluate_wake_trigger` (the wake table,
      §7.1) implemented and used for real. **The hard raw-file/CellStore ban is
      honored by construction** — `agent_recon.py` imports nothing from
      `cellstore.py` and never receives a `CellStore` instance. **Not yet
      built:** `work/recon/<seq>/` per-cycle wake artifacts — the sequential
      orchestrator doesn't have discrete "cycles" to persist yet.
- [x] `findings_log.py` — the blackboard, for real: `append_row` (tie_outcome /
      hypothesis_proposed / residual_correlation / question_for_recon /
      user_answer) and `emit_finding`/`transition_status_for` (dedup + finding
      12's status lifecycle). `residual_correlation` is emitted by
      `residuals.py:net_residuals` — code, never an LLM, exactly per design.
- [x] `session_store.py` / `memory_store.py` — `SessionStore` (atomic
      tmp+rename + history accrual), `AuditLog` (ordering invariant enforced —
      `contracts.event.check_ordering` — at every real append), `EventsInbox`,
      `ChatLog`, `HypothesisStore` (propose → support → commit at ≥2, demote),
      `NotesStore` (append + consolidate). Derived-field recompute (finding 11)
      is done in `_close_session`, not yet as a standing "refuse to persist a
      drifted snapshot" guard on every write — **partial**, tracked below.
- [x] **Acceptance — verified for real, not narrated:** running
      `python3 backend/agents/orchestrator.py` against the real chua workbooks
      writes `cases/chua-a-2026-02/recon/` and reproduces every golden number:
      the 9-entry plan, TIE-1 `MATCHED` 28/28 (RM8,637.45), TIE-2 `MATCHED`
      224/224, TIE-3 `LABEL_MISMATCH_RESOLVED` 28/28, card families
      `MATCHED_WITH_EXPLANATIONS` 25/28 each (hyp-card-swap-netting 3/3 on Feb
      6/7/16), TNG `MATCHED_WITH_EXPLANATIONS` 26/28 (hyp-alipay-lag), the
      Feb-5/11 `residual_correlation` escalation (RM1,736.00/RM2,051.00) →
      `xtie-001` `TAXONOMY_GAP`, the full PARK→ask_user→answer→re-dispatch
      chain on `SUMMARY!E22`, and findings `L40`/`E22`/`A17`/`B19`/`T38`.
      Covered by `backend/agents/tests/test_orchestrator.py` (8 tests, all
      passing) — part of `make test`.

## Phase 4 — platform-api + agent_intent/agent_chat + the recon page ✅ (partial)

- [x] `platform-api` routes — added to the existing `client-api` (grows into
      platform-api per spec) at `backend/client-api/clientapi/recon_session.py`
      + wired into `api.py`: session/plan/ties/{id}/followups/chat (GET),
      actions/chat (POST, 202 always, append-only). **Real path collision
      found and fixed:** the OLD p4-reconciliation reader already owns
      `/cases/{id}/recon/*` (pre-flip naming, e.g.
      `GET /cases/{id}/recon/ties/{tie_id}`) — including a literal Python
      function-name collision (`get_recon_session` defined twice). New routes
      live under `/cases/{id}/p3recon/*` **only until the vocabulary flip**
      retires the old ones; documented inline in `api.py` so nobody mistakes
      this for the intended final path. Not built: `422`/`409` process-lifecycle
      responses (no live-orchestrator-spawn endpoint exists yet — the
      orchestrator is still a manual `python3 orchestrator.py` run, not
      something platform-api spawns).
- [x] `agent_intent.py` / `agent_chat.py` — **built (2026-07-20)** at
      `backend/agents/agent_intent.py` / `agent_chat.py`, plus the shared LLM
      wrapper `backend/agents/llm_client.py` (OpenAI SDK — the repo's `.env`
      carries `OPENAI_API_KEY`/`OPENAI_BASE_URL`/`OPENAI_MODEL`, not Anthropic
      creds). Intent is a narrowed route set (`chat` | `recon` | `answer`),
      not the spec's full 5-way taxonomy: stage-1 deterministic fast paths
      (`question_id` → answer; button source; bare accept/decline while a
      question card is open) then one LLM call, degrading toward `chat` per
      the design invariant. agent_chat is a pure LLM reply grounded with a
      session-state digest — no tools, no drill-down reads yet.
- [x] `session_loop.py` + `recon_runtime.py` — **built (2026-07-20)**: the
      live v2 runtime the design's orchestrator loop calls for. Not the 2s
      polling loop — a synchronous drain on every POST (and self-healing on
      the GET chat poll), which for a chat-driven session fires exactly when
      it matters. `recon_runtime.py` is the successor to the legacy one-shot
      `orchestrator.py`: same case configuration, same v2 split layout
      (sessions/session-<n>/ + p3/session-<n>/ via `p3_session_dir()`), but
      event-driven. Full lifecycle verified over live HTTP: recon request →
      profiles + plan draft (presented as pending question `q-plan-1`, so
      the existing frontend QuestionCard is the plan card — zero new UI) →
      accept → 5 waves (`cycles.jsonl`/`ties.jsonl`/`findings.jsonl`/
      `hypotheses.jsonl`) → q-01 (E22, PARK-or-self-resolve) + q-02
      (cross-family, opened only when a real ≥3-family correlation exists)
      → answers re-dispatch tie-007 a2 with the answer in the packet →
      phase `closed`. Decline → re-request re-opens the plan card.
- [x] `suba_tie_ai.py` + `agent_recon.wake()` — **built (2026-07-21)**: the
      real LLM decision layer design.md §7.4 always specified — the model
      decides how to verify each tie (tool-calling loop:
      `resolve_side`/`verify_tie`/`reverse_lookup`/`read_cell`/
      `resolve_formula` → `submit_outcome` or `ask_recon_agent`) and
      `agent_recon.wake()` authors per-tie guidance from the findings tail +
      active hypotheses, both logged to the session's `llm_calls.jsonl`.
      `_run_tie`'s `worker_fn` contract changed to harness's real
      `(packet, cellstore, active_hypotheses)` signature (was a zero-arg
      closure) so the AI worker can see the packet it's deciding about.
      Covers `verify_and_diagnose` + `internal_consistency`; `tie-002`'s
      8-tender rollup, `tie-006`'s lag-hypothesis stats, and `xtie-001`'s
      cross-family correlation stay heuristic (pattern-mining across the
      pool, not a single dispatch's verdict — real follow-up work, not a
      silent gap). **Non-determinism is now real**: verdicts and whether
      tie-007 parks vary run to run; `recon_runtime.py` was hardened
      accordingly (guard cross-family dispatch on `candidates` actually
      being non-empty, handle any of PARKED/TAXONOMY_GAP/resolved-cleanly
      for tie-007, normalize malformed tool-schema residual items) rather
      than assuming the one fixed narrative a hardcoded battery guaranteed.
      Found and fixed two real concurrency bugs surfaced by real LLM calls
      taking 30-50s instead of milliseconds: `uvicorn --reload`'s default
      watch scope excludes `backend/agents/`+`backend/services/` (fixed via
      explicit `--reload-dir` flags); `session_loop`'s drain lock was
      in-process only and didn't stop a second process (a live server's 5s
      poll) from re-draining the same event mid-battery (fixed with a
      cross-process `fcntl.flock`).
- [x] Recon page — `frontend/app/case/[id]/p3recon/page.tsx` (a new route,
      deliberately separate from the existing `/case/[id]` page which reads the
      OLD `/recon/*` routes) + `frontend/components/p3recon/*`: plan status
      strip (9 color-coded entries), tie workspace (verdict badges, match/sums,
      narrative, explained/residual lists), pending-questions panel, missing-
      documents panel, findings panel. **Verified in a real browser** against
      the live dev servers (`localhost:3000` + `localhost:8000`, both already
      running with `--reload`) — every real number from the orchestrator run
      renders correctly, screenshotted and text-extracted for confirmation. A
      genuine bug was caught this way: `tie-005`'s narrative showed "bar None"
      because card-debit's composite side (`MBB!F+I`) never got
      `composite_day_match_min` set — fixed in `orchestrator.py`, reverified in
      both the test suite and the browser. **Not built:** the file pane
      (spreadsheet view) and the chat sheet (plan card / narration / Q&A /
      hints / deep-link chips) — explicitly called out as follow-up work in
      the page's own footer note, not silently dropped.

## Phase 5 — cross-tie + hardening + audit/timeline views + client-memory scaffold ✅ (partial)

- [x] `suba_crosstie.py` — built at `backend/agents/suba_crosstie.py`:
      `escalation_candidates()` wraps `residuals.net_residuals` with the
      `min_families=3` escalation gate (2-family is swap-netting's job, not
      an escalation), `run()` dispatches the cross-tie check. Wired into the
      orchestrator for real, replacing the inline call that Phase 3 used to
      unblock the acceptance fixture — same mechanism, now under its own
      named actor per design.md's suba_tie/suba_crosstie separation. Verified:
      `xtie-001` still reproduces `TAXONOMY_GAP` with RM1,736.00/RM2,051.00
      after the move.
- [ ] Hypothesis-store hardening — **not built.** `Hint.shadow_mode` and
      `consequence_played_back` exist as schema fields (Phase 1's contracts),
      but the actual V3 ceremony (present a suppressive hint's consequence
      back to the human, block on confirmation, only then suppress) and V4's
      content-hash anchor re-verification need an interactive loop the
      sequential heuristic orchestrator doesn't have — this run never
      proposed a suppressive hint to harden against. Real follow-up work.
- [x] `audit_combined.json` + **`timeline.md`** — built at
      `backend/services/p3-reconciliation/timeline.py`: `build_audit_combined`
      infers each audit entry's `work/tie/` source from its `tie_id` (entries
      don't carry an explicit path) and embeds the outcome content verbatim;
      `build_timeline_md` renders a phase-grouped walkthrough. Both regenerated
      at session close, both real — a full 14-entry timeline/combined-log
      exists for the chua run right now. **Not yet done:** serving `timeline.md`
      via platform-api (no route added this pass) — it's a file on disk, not
      yet a `GET /cases/{id}/p3recon/timeline` endpoint.
- [x] Client-memory scaffold — `memory_store.ClientMemory` at
      `backend/services/p3-reconciliation/memory_store.py`, writing
      `clients/<client_id>/memory.json` at session close. **Real, but scaffold
      exactly as scoped**: only `active` (code-committed, support ≥2)
      hypotheses are ever written — a bare proposal never reaches this file.
      What's genuinely a scaffold, not implemented: the cross-case matching/
      inheritance logic (would a hint survive `Feb'26` → `Mar'26`? does an
      inherited hint re-validate, V3?) — untestable with only one case on
      disk; needs a second real case to build against.

All of the above covered by `backend/agents/tests/test_orchestrator.py`
(now 10 tests) and exercised by the same real `python3 backend/agents/orchestrator.py`
run — nothing here is narrated, everything is re-run and re-verified.

---

## Sim-surfaced work items (fold into the phases above)

Each is a concrete schema/behavior task the simulation proved necessary. Tracked
here so none is lost; cross-referenced from the phase that owns it.

- [ ] **finding 1** — `hints[]` array in `hypotheses.json`; crash-recovery reloads it (Phase 1 contracts, Phase 3 store)
- [ ] **finding 4** — `task.targets` + `objective: internal_consistency` in the packet (Phase 1 contracts, Phase 3 assembler)
- [x] **finding 6** — `net_residuals` incremental re-emission links, never duplicates (Phase 1 residuals — `residuals.merge_day_pair`, tested)
- [x] **finding 10** — audit ordering invariant enforced for real: `session_store.AuditLog.append` calls `contracts.event.check_ordering` on every append (Phase 3)
- [~] **finding 11** — derived fields (`findings_summary`/`wake_count`/`dispatch_count`) are recomputed from `log/`+`work/` at session close, not carried as a trusted copy — but there's no standing "refuse to persist a drifted snapshot" guard on every intermediate write yet (only the final one). Real hardening, not done: Phase 5.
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

1. [x] Phase 1 — contracts first (everything imports them), then cellstore +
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
