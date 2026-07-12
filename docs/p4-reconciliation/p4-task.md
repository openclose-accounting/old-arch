# Task — p4 Reconciliation (two LLM roles, everything else deterministic)

Implementation tracker for the p4 backend. Scope: consume p3's filled
`case_all_transactions.json`, verify the case's numbers agree across files,
isolate and explain every discrepancy, and emit `recon_report.json` (client
questions + coverage) for human review and p5's posting gate. Two LLM roles —
the Recon Planner (§3, one session per case, no tools) and Sub-R (§6, one
session per exception cluster, five read-only tools) — wrapped in
deterministic validation; §1/§2/§4/§5/§7 are pure code.

Design references: [`p4-spec.md`](./p4-spec.md), [`p4-design.md`](./p4-design.md).
Upstream producer: [`p3`](../p3-categorization/p3-task.md) — real output for
both cases is already committed (`cases/<case_id>/p3/6_case_all_transactions.json`),
so §1/§2 are buildable today; the chua **golden numbers** need the
review-complete precondition below.
Seed code: `backend/p3-categorization/categorize/` — harness loop, agent
backends, env, and the registry-loading pattern port; see the design's
[porting map](./p4-design.md#what-ports-from-p3-what-changes).

**Status: not started.** No `backend/p4-reconciliation/` exists yet; no
`input/tie_catalogue/` fixture exists yet.

## Layout

```
backend/p4-reconciliation/
  run.py                       # CLI entry: case dir → recon_report
  recon/
    models.py                  # Fact, Edge, TieInstance, TieResult, Exception,
                               # Cluster, OutcomeEntry                     [new]
    facts.py                   # §1 assemble_facts: select + tag           [new]
    graph.py                   # §2 formula/heuristic/LLM passes + the
                               # verification gate + node_role write-back  [new]
    catalogue.py               # §3 load input/tie_catalogue/<version>     [pattern from p3 registry.py]
    planner.py                 # §3 inventory + Recon Planner session +
                               # static validation                        [new; thin wrapper on agent.py]
    ties.py                    # §4 align/diff/score/classify + retry loop [new]
    walk.py                    # §5 descent                                [new]
    detectors.py               # §5 detector battery + auto-explain        [new]
    orchestrator.py            # §6 one packet per cluster (R-n)           [rewrite, smaller]
    harness.py                 # §6 assemble/validate/ledger/cap/persist
                               # + tool registration & mediation           [port from p3, re-key + tools]
    agent.py                   # §6/§3 ai | openai | heuristic backends
                               # + tool-call turn loop                     [port + extend]
    env.py                     # .env key loading                          [port as-is]
    operator.py                # §7 report merge + flag write-backs        [rewrite around report]
    pipeline.py                # run() compose + persist stage files       [new]
  tests/
    test_pipeline.py
```

Persistence root: **`cases/<case_id>/p4/`** (shared `cases/` tree with
p2a2/p3; `N_*` = §N's output; every LLM session gets `1_dispatch.json`,
`2_transcript.json`, `2.1_llm_in.json`, `2.2_llm_out.json`, `3_report.json`
— exact file list in the design's
[phase outputs](./p4-design.md#phase-outputs-on-disk)).
Catalogue config: `input/tie_catalogue/1.0.json` (to be created — see
preconditions).

## How to run locally (target)

```bash
cd backend/p4-reconciliation
python run.py ../../cases/chua-a-2026-02 --backend heuristic   # keyless
python run.py ../../cases/chua-a-2026-02 --backend ai          # real Planner + Sub-R
```

Also reachable from the repo root:
`python run.py --process p4 --case chua-a-2026-02 --backend heuristic`.

---

## ⓪ Preconditions

- [ ] **`input/tie_catalogue/1.0.json`** — the six standard tie types
      (completeness, cash_custody, balance_roll, banking, settlement,
      aggregation) with lhs/rhs measure expressions and default tolerance
      policies + parameters (exact 0.01; cash_rounding RM0.05×n; lag_window
      k=3; lag_and_fee 0–3.5%). Same discipline as `input/registry/`:
      checked in, versioned, never generated. This closes p4-spec open
      question 4.
- [ ] **Review-complete chua case for the golden run.** Committed
      `cases/chua-a-2026-02/p3/6_case_all_transactions.json` currently has
      `review_complete: false` with 1,169 flagged records (562 conflict /
      393 other / 214 requires_more_information). p4 runs regardless (flags
      → `usable: false`), but the golden numbers (cash_custody 28/28,
      completeness 22+6) need the cash/tender/settlement measures resolved:
      either a real `ai`/`openai` p3 re-run + §6 `review_action()` pass, or
      scripted review actions over the known patterns. Track which route was
      taken here.
- [ ] **mike-a needs nothing** — its committed p3 output is the degenerate
      regression as-is (one file, no `dims.period`, no cross-file ties).

## §1 — Fact Table Assembly (pure code)

- [ ] `assemble_facts(case, case_all_transactions)`: one fact per record,
      all provenance/measure/dims/pattern_id/value fields copied verbatim —
      values never computed, ids never re-minted
- [ ] `usable` derivation exactly per the design's
      [table](./p4-design.md#1--selection-not-a-join-usable-is-a-derived-verdict):
      unresolved p3 flag → `false ("p3_flag:<type>")`; `value: null` →
      `false ("null_value")` (1,513 such records in chua — must not crash or
      fail loud); measure-null clean skips **kept** as §2 aggregate candidates
- [ ] `in_period` derived from `case.json.period` (1,754 out-of-period
      records in chua — kept, tagged)
- [ ] Fail loud: non-null non-numeric value on a monetary measure
      (registry `kind` lookup)
- [ ] `node_role: null` on every fact — §2 is the sole later writer of that
      one field
- [ ] Stats: facts / unusable (by reason) / out-of-period / per source ×
      measure counts
- [ ] Persist `1_fact_table.json`

## §2 — Derivation Graph Builder (code; LLM proposer verify-gated)

- [ ] Formula pass: filter p2a2 `5_formula_edges.json` to this source,
      carry through with `origin: "formula"` — **no formula parsing in p4**.
      Note: both committed cases have zero formula edges, so this pass is a
      structural no-op on all current fixtures; build it anyway (trivial) and
      test it with a hand-written edges fixture
- [ ] Heuristic pass: aggregate candidates (measure-null skips, Total/BAL
      label patterns) → proposed children = sibling facts in same shape
      group / dim instance; `balance_roll` proposals on bf/cf label pairs
      incl. the `bf[d+1] = cf[d]` day links
- [ ] **Verification gate** (the trust boundary): every candidate edge from
      any pass must pass `|Σ children − parent| ≤ 0.01` across **every** dim
      instance, `usable` facts only; fail → `rejected_edges` with
      max_residual, origin recorded; pass → kept with residual
- [ ] Balance-roll boundary rule: first-day `bf` links to nothing without
      generating a failure
- [ ] Roles & roots: parents → `node_role: "aggregate"` written back into
      fact_table, rest `"leaf"`; no-parent nodes → `roots`; unverified
      aggregate candidates → `unplaced`
- [ ] LLM proposer — **deferred to step 8 of the build order**: labels-only
      packet from `5_case_shape.json`, candidates straight into the same
      gate. Wire the seam (`build_graph(..., llm=None)`) now so adding it
      later changes no contract
- [ ] Persist `2_derivation_graph_<source_file_name>.json` per source

## §3 — Tie Planning (LLM: Recon Planner)

- [ ] `catalogue.py`: load by version from `input/tie_catalogue/`, validate
      file shape, unknown version → loud error at case start before any LLM
      call; `as_prompt_text()`
- [ ] Measure inventory (code): per (source_file, measure) — dim coverage
      (true coverage incl. out-of-period), grain, count, outlet,
      has_aggregates. **Asserted: contains no values**
- [ ] Planner session (thin wrapper on `agent.py`, no harness): packet =
      case pass-throughs + derived `outlets` + inventory + catalogue +
      client/user notes; runs once per case
- [ ] Output contract: `tie_instances` (tie_id, tie_type, lhs/rhs
      {source, measure, agg}, align_on, tolerance, rationale) +
      **required** `unmatched_measures` — every inventoried measure accounted
      for, silence is a validation error
- [ ] Static validation (code): measures/sources exist in inventory;
      align_on dims present on **both** sides — null-outlet facts (CBSB)
      count as absent; tolerance policy is a known catalogue name. Violations
      → one re-prompt with the specific errors, then drop + log
- [ ] Heuristic backend: canned tie plan covering the chua fixtures (and an
      empty plan for single-file cases) so the full pipeline runs keyless
- [ ] Persist `3_run/*` (dispatch, transcript, raw llm_in/llm_out per turn)
      + `3_tie_plan.json`

## §4 — Tie Confirmation (pure code)

- [ ] Resolve sides: fact_table filter (source, measure, `usable`,
      `node_role: "leaf"`, `in_period`); apply `agg`
      (`sum_over_period` day→month)
- [ ] Align on align_on dim tuples; one-side-only tuples → `one_sided`
- [ ] Tolerance policies as pure functions parameterized from the catalogue:
      `exact`, `cash_rounding`, `lag_window` (try 0, ±1…±k, keep + record
      best offset; may cross period bounds), `lag_and_fee` (fitted rate,
      stability required)
- [ ] Per-instance status `match` / `within_tolerance` (+`explained_by`) /
      `mismatch`; `lhs_ids`/`rhs_ids` on every instance (§5/§6 depend on them)
- [ ] Score + classify: confirmed (≥0.8, ≥3 checked) / rejected (<0.8) /
      insufficient (<3 → coverage, never re-planned)
- [ ] Retry loop owned by `confirm_ties()`: rejected → §3 planner **once**
      with scores + 3 sample diffs; second rejection final
- [ ] Persist `4_tie_results.json`

## §5 — Backward Walk + Detectors (pure code)

- [ ] Descent: mismatched aggregate instances replaced by graph children,
      re-compared at finer grain, recursed to minimal divergent leaf set +
      residual; structurally unaligned sides descend independently and
      re-align on dims per level; matching parents prune subtrees
- [ ] Detector battery, each → {hit, evidence string, confidence}:
      `rounding`, `single_amount`, `duplicate_sign`, `transposition` (÷9),
      `lag_shift`, `subset_sum` (≤3), `fee_fit` (stable 0–3.5%)
- [ ] Auto-explain policy: exactly one high-confidence hit →
      `auto_explained` (skips §6, logged for review); else
      `needs_interpretation`
- [ ] Clustering by (tie_id, detector-signature) → `clusters[]` for §6
      dispatch
- [ ] Persist `5_exceptions.json`

## §6 — Sub-R harness + tools (port from p3)

- [ ] Orchestrator: one packet per cluster; `sub_agent_id: R-n` ascending
      per case, never reused; packet = case pass-throughs + outlets + full
      exception objects + tie context + coverage context (§3
      unmatched_measures)
- [ ] Port harness loop, re-keyed to **exception_ids**:
  - [ ] validate outcome entries: key ∈ dispatched cluster; `resolution:
        "explained" | null`; `flag_type` null iff explained, else ∈
        {conflict, requires_more_information, other}; `client_question`
        non-null iff `requires_more_information`; invalid → rejected back
        with the specific error
  - [ ] completion check vs the harness's own exception ledger; missing ids
        → re-prompt exactly those
  - [ ] turn cap → force-flag leftovers `{resolution: null, flag_type:
        "other", flag_description: "turn cap hit"}` — ledger always closes
- [ ] **New: tool registration + mediation** — `get_tie_results(tie_id)`,
      `drill(transaction_id)`, `find_amount(amount, tol, dims_scope)`,
      `compare(lhsspec, rhsspec, align_on)`, `get_fact(transaction_id)`;
      all read-only, all deterministic, all case-scoped, arguments validated
      before execution, every call logged into the transcript
- [ ] **New: evidence validation** — each outcome's `evidence` entries
      checked against the harness's own tool-call log
- [ ] Extend `agent.py` with a tool-call turn loop (ai / openai); keep
      `agent_fn` hook + a heuristic backend (scripted tool use + outcomes
      for the fixtures) so tests stay keyless
- [ ] Run persistence per session: `1_dispatch.json`, `2_transcript.json`,
      `2.1_llm_in.json` / `2.2_llm_out.json` (raw wire, pre-validation),
      `3_report.json`
- [ ] Persist aggregated `6_outcome_maps.json`

## §7 — Operator → recon_report (pure code, sole writer)

- [ ] Merge: tie summaries (without full instance arrays) + auto_explained
      (resolution `"explained"`, explained_by = detector) + Sub-R outcomes
- [ ] Client questions deduplicated, each with `from_exceptions`
      back-references
- [ ] Coverage section: §3 unmatched_measures + §4 insufficient /
      final-rejected + §2 unplaced + §1 unusable (by reason)
- [ ] Summary block incl. `needs_human` (p5's gate)
- [ ] Flag write-backs: copy `p3/6_case_all_transactions.json` →
      `p4/7_case_all_transactions.json`, append
      flag_type/flag_description/edit_log (`by: "agent:R-n"` or
      `"operator:p4"`) to implicated records — **p3's artifact stays
      byte-identical; values and measures never touched**
- [ ] Persist `7_recon_report.json` + `7_case_all_transactions.json`

## Pipeline + CLI

- [ ] `pipeline.run()` composing §1→§7, each stage persisted before the
      next, re-runnable from any stage's persisted output
- [ ] `run.py` CLI: case dir + `--backend` (+ `--delay` respected on both
      LLM roles, matching p1/p3's rate-limit convention)
- [ ] Root `run.py` / `run-config.txt`: add `p4` stage (case-keyed, chains
      after `p3`); `Makefile` test/install/clean targets extended

## Tests (`backend="heuristic"` / `agent_fn`, no API key)

- [ ] Every design edge case
      ([design list](./p4-design.md#edge-cases-test-fixtures)) — one test each
- [ ] Prompt purity: planner packet contains no values (inventory asserted
      value-free); Sub-R sees values only via tool results, never in the
      dispatch packet
- [ ] Formula pass exercised against a hand-written formula_edges fixture
      (real cases have zero edges)
- [ ] Verification-gate parity: identical bad edge from heuristic and LLM
      proposer rejected identically
- [ ] Retry-loop bounds: §4→§3 exactly once; §6 re-prompt capped
- [ ] Immutability: full p4 run leaves every p2a2/p3 artifact byte-identical
- [ ] mike-a degenerate golden: empty tie plan + full unmatched_measures,
      coverage-only report, no crash
- [ ] chua golden (post precondition): cash_custody 28/28 confirmed,
      completeness 22 match + 6 within_tolerance (cash_rounding), CBSB
      settlement exception → exactly one client question; wrong-pairing
      canary (CASH ↔ bank MBB) scores ~0 and dies after one re-plan

---

## Suggested order

(Tracks the spec's [build sequence](./p4-spec.md#build-sequence), with the
catalogue fixture pulled forward.)

1. `input/tie_catalogue/1.0.json` + `catalogue.py` loader — §3 validation
   and §4 tolerances both hang off it
2. §1 `facts.py` — buildable today against the committed chua/mike-a p3
   output; the null-value / in_period / usable policies are the first real
   decisions
3. §2 formula + heuristic passes + verification gate (no LLM) — chua's
   8-tenders→Total 28/28 and the cash-in-hand balance roll are the
   acceptance checks
4. §4 `ties.py` with a **hand-written tie plan** (skip §3) — proves the
   executor + tolerances against chua's known relationships before any LLM
   exists
5. §5 descent + detectors — still fully deterministic, testable off §4's
   output
6. §3 Recon Planner — last of the core, because §4 already makes wrong
   proposals cheap
7. §6 Sub-R: port harness, add tools + evidence validation, extend agent.py
   with the tool loop; §7 Operator closes the run
8. §2 LLM proposer — promoted from "if ever needed": with zero formulas in
   all real files, expect the heuristic pass to miss some totals on the next
   client
9. Preconditions' review-complete chua pass → golden both cases → root
   run.py / run-config / Makefile wiring

## Scope fence (do NOT build here)

- No value edits — recon report + append-only flags only
- No auto re-categorization — suspected p3 errors are flags routed to p3
  review; `measure` is never written in p4
- No bulk values into any prompt — planner gets a value-free inventory;
  Sub-R gets scoped read-only tools
- No unverified derivation edges — arithmetic confirms or the edge dies,
  regardless of origin
- No catalogue growth by agents — gaps surface as unmatched_measures;
  humans version `input/tie_catalogue/`
- No posting (p5), no UI build, no cross-case memory, no PDF/bank-feed
  ingestion (p1's job)
