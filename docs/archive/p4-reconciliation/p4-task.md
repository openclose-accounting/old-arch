# Task — p4 Reconciliation (two LLM roles, everything else deterministic)

Implementation tracker for the p4 backend. Scope: consume p3's filled
`case_all_transactions.json`, verify the case's numbers agree across files,
isolate and explain every discrepancy, and emit `recon_report.json` (client
questions + coverage) for human review and p5's posting gate. Two LLM roles —
the Recon Planner (§3, one session per case, no tools) and Sub-R (§6, one
session per exception cluster, five read-only tools) — wrapped in
deterministic validation; §1/§2/§4/§5/§7 are pure code.

Design references: [`p4-spec.md`](./p4-spec.md), [`p4-design.md`](./p4-design.md)
(see its [audit addendum](./p4-design.md#post-implementation-audit--real-bugs-found-and-fixed)
for the five real bugs found and fixed after the first pass — read that
before trusting any earlier run's numbers).
Upstream producer: [`p3`](../p3-categorization/p3-task.md) — real output for
both cases is committed (`cases/<case_id>/p3/6_case_all_transactions.json`).
Seed code: `backend/p3-categorization/categorize/` — harness loop, agent
backends, env, and the registry-loading pattern port; see the design's
[porting map](./p4-design.md#what-ports-from-p3-what-changes).

**Status: implemented and passing against the real chua-a-2026-02 /
mike-a-2024 p3 output.** `backend/p4-reconciliation/` is built end to end
(§0–§7), wired into the root `run.py`/`run-config.txt`/`Makefile`, and
covered by 56 passing pytest cases (`backend="heuristic"`/`agent_fn`, no API
key). `input/tie_catalogue/1.0.json` exists and is checked in. Remaining
gaps are called out inline below.

## Layout

```
backend/p4-reconciliation/
  run.py                       # CLI entry: case dir → recon_report
  recon/
    models.py                  # Fact, Edge, TieSide, TieInstance, TieResult,
                               # TieInstanceResult, DetectorHit, Exception_,
                               # Cluster, SubRDispatchPacket, OutcomeEntry
    facts.py                   # §1 assemble_facts: select + tag
    graph.py                   # §2 formula + row-total + balance-roll
                               # passes + the verification gate +
                               # node_role write-back (LLM proposer stubbed)
    catalogue.py                # §0 load input/tie_catalogue/<version>
    planner.py                  # §3 inventory + Recon Planner (heuristic +
                               # real ai/openai backends) + static
                               # validation + one-shot re-prompt
    ties.py                     # §4 align/diff/score/classify + retry loop
    walk.py                     # §5 descent (see design note: leaf-first
                               # tie execution already satisfies most of
                               # what "descent" means) + clustering
    detectors.py                 # §5 detector battery + auto-explain
    orchestrator.py             # §6 one packet per cluster (R-n)
    harness.py                  # §6 assemble/validate/ledger/cap/persist
                               # + tool mediation
    tools.py                    # §6 the five read-only case-scoped tools
    agent.py                    # §3/§6 ai | openai | heuristic backends
                               # + tool-call turn loop for Sub-R
    env.py                       # .env key loading (ported as-is from p3)
    operator.py                  # §7 report merge + flag write-backs
    pipeline.py                  # run()/run_and_persist() + Sub-R session loop
  tests/
    test_pipeline.py            # 56 tests
```

Persistence root: **`cases/<case_id>/p4/`** (shared `cases/` tree with
p2a2/p3; `N_*` = §N's output — exact file list in the design's
[phase outputs](./p4-design.md#phase-outputs-on-disk)).
Catalogue config: `input/tie_catalogue/1.0.json` — six tie types
(completeness, cash_custody, balance_roll, banking, settlement, aggregation)
+ four tolerance policies (exact, cash_rounding, lag_window, lag_and_fee).

## How to run locally

```bash
cd backend/p4-reconciliation
python run.py ../../cases/chua-a-2026-02 --backend heuristic   # keyless, verified working
python run.py ../../cases/chua-a-2026-02 --backend openai      # real Planner + Sub-R — see note below
```

Also reachable from the repo root:
`python run.py --process p4 --case chua-a-2026-02 --backend heuristic`.

**Note on live backend runs:** `ai`/`openai` backends are fully implemented
for both the Recon Planner (§3, single-shot JSON) and Sub-R (§6, multi-turn
tool-use loop) — see `agent.py` and `planner.py`. They were **not exercised
against a live API in this build session**: the sandbox's own auto-mode
classifier blocked the `--backend openai` call as a potential data-
exfiltration risk (case data to `api.ilmu.ai`, not an allowlisted
destination), independent of in-chat confirmation that the key works. This
needs to be run manually outside that sandbox constraint (or with the
destination allowlisted) before the `ai`/`openai` paths are considered
verified — matches p3's own precedent ("not yet exercised" with a working
implementation).

---

## ⓪ Preconditions

- [x] **`input/tie_catalogue/1.0.json`** — six tie types + four tolerance
      policies, checked in, versioned like `input/registry/`. Closes p4-spec
      open question 4.
- [ ] **Review-complete chua case for idealized "golden" numbers.**
      Committed `cases/chua-a-2026-02/p3/6_case_all_transactions.json` still
      has `review_complete: false` (1,169 flagged records). **Deliberately
      not pursued** — the audit (below) showed the engine already produces
      an honest, correct report against the data as committed (2 confirmed
      ties verified by hand, 1 genuine flagged gap, 3 correctly-rejected
      pairings, 5 correctly-insufficient self-ties), and the rejected
      pairings are themselves genuine p3-categorization findings (Sales-
      Summary double-counting `clearing.*`, no `bank.settlements.*` ever
      assigned) that a review-complete pass wouldn't change — they're
      measure-pairing problems, not flag-resolution problems. Manufacturing
      the spec's fictional "28/28, 22+6" numbers via a review pass would
      produce a nicer-looking fixture, not a more correct one. Revisit if a
      real `ai`/`openai` p3 re-run ever lands.
- [x] **mike-a needs nothing** — its committed p3 output is the degenerate
      regression as-is (one file, `period_coverage: 0.0`, no cross-file
      ties) and runs clean: empty tie plan, all 7 measures in
      `unmatched_measures`, coverage-only report, no crash.

## §1 — Fact Table Assembly (pure code) ✅

- [x] `assemble_facts(case, case_all_transactions)`: one fact per record, all
      provenance/measure/dims/pattern_id/value fields copied verbatim
- [x] `usable` derivation: unresolved p3 flag → `false ("p3_flag:<type>")`;
      `value: null` → `false ("null_value")`; measure-null clean skips
      **kept** as §2 aggregate candidates
- [x] `in_period` derived from `case.json.period` (string-lexical ISO
      comparison, month-grain rolled to year-month)
- [x] Fail loud: non-null non-numeric value on a monetary measure (via an
      optional injected `registry` with `kind_of()` — no hard registry
      dependency in facts.py itself)
- [x] `node_role: None` on every fact — §2's `apply_node_roles()` is the
      sole later writer
- [x] Stats: facts / unusable (by reason) / out_of_period / per
      source×measure counts
- [x] Persist `1_fact_table.json`

## §2 — Derivation Graph Builder (code; LLM proposer stubbed) ✅

- [x] Formula pass: filters p2a2 `5_formula_edges.json` to the source,
      carries through `origin: "formula"`, never gated (ground truth).
      Confirmed both real cases have zero formula edges (structural no-op on
      real fixtures) — tested against a hand-written formula_edges fixture
- [x] Row-total heuristic pass: null-measure + total-label facts, verified
      against Σ(other row facts, excluding `stats.*` count measures) —
      **atomic per pattern across every day instance** (any one bad day
      rejects the whole pattern), one `Edge` emitted per instance on success
      so §5 can drill by specific date (see graph.py's module docstring for
      why: the spec's own example shows a single concrete parent id, which
      only makes sense at instance grain)
- [x] Balance-roll heuristic pass, measure-name driven (`<family>.balance_cf`
      / `<family>.balance_bf`, generic to any prefix): same-day identity
      `cf = bf + receipts - deposits - petty` + the `bf[d+1] = cf[d]` day
      link. Verified against chua's real CASH-IN-HAND file (all-null in
      practice — correctly `unplaced`, not a false positive)
- [x] Verification gate: `|Σ(signed children) − parent| ≤ 0.01` across every
      **usable** instance; any failing instance rejects the whole pattern
      into `rejected_edges`
- [x] Roles & roots: edge parents → `node_role: "aggregate"`, rest `"leaf"`;
      no-parent aggregates → `roots`; unverified candidates → `unplaced`
- [ ] LLM proposer — **deferred, seam wired** (`build_graph(..., llm=None)`
      raises `NotImplementedError` if passed a non-None `llm`). Real cases
      show heuristic-pass gaps (Payment-Analysis's Total column extracted as
      unlabeled `col_X` placeholders, not a `Total`-keyword cell) — this is
      genuinely likely to be needed on the next client, not hypothetical
- [x] Persist `2_derivation_graph_<source_file_name>.json` per source

## §3 — Tie Planning (LLM: Recon Planner) ✅

- [x] `catalogue.py`: load by version, validate shape, unknown version →
      loud `CatalogueError` before any call; `as_prompt_text()`
- [x] Measure inventory (code, no values): per (source, measure) — dim
      coverage (grains, period_min/max), outlets, count. `stats.*` excluded
      entirely (count-kind measures are never reconciliation candidates)
- [x] Heuristic backend: **not a hardcoded fixture table** (unlike p3's
      label-keyword heuristic) — mechanically matches the catalogue's
      measure-prefix templates against the real inventory, so it produces a
      genuine plan for any case, including mike-a's empty-inventory-pairing
      case (`tie_instances: []`, 7/7 unmatched)
- [x] Real `ai` (Anthropic tool-free single call) and `openai`
      (OpenAI-compatible, `response_format: json_object`) backends
      implemented — **not yet exercised live**, see the run-note above
- [x] Output contract: `tie_instances` (tie_id, tie_type, lhs/rhs
      `{source_file_name, measures: [...], agg, period_shift_days}`,
      align_on, tolerance, rationale) + **required** `unmatched_measures`.
      **Deviation from spec's shown shape:** `measures` is always a list
      (not a bare `measure` string) so one shape covers both a single
      measure and completeness's multi-measure sum — documented in
      `models.py`'s `TieSide` docstring
- [x] Static validation: measures/sources exist in inventory; `align_on`
      dims present on both sides (null-outlet counts as absent — the CBSB
      rule); tolerance policy known. `plan_and_validate()` does the one-shot
      re-prompt with the specific errors for `ai`/`openai` backends
      (heuristic backend is deterministic — a retry would reproduce
      identical output, so it's skipped for that backend only)
- [x] Persist `3_run/*` (dispatch, transcript, raw llm_in/llm_out per turn)
      + `3_tie_plan.json`

## §4 — Tie Confirmation (pure code) ✅

- [x] Resolve sides: `(source, measure ∈ measures, usable, node_role=="leaf",
      in_period)`; `agg="sum_over_period"` rolls day facts up to month
      before grouping
- [x] Alignment is **lhs-anchored for lag policies** (a real bug caught
      during build: exact-key intersection can't find an offset match if
      the same calendar key isn't present on both sides — fixed by
      searching the rhs series within the offset window per lhs key, then
      emitting unclaimed rhs keys as their own `one_sided` instances)
- [x] Tolerance policies: `exact`, `cash_rounding` (`0.05 × max(lhs_ids,
      rhs_ids count)`, floor 1), `lag_window` (best-offset search within
      ±k, offset recorded), `lag_and_fee` (best offset, then implied fee
      rate 0–3.5%)
- [x] `period_shift_days` on a `TieSide` implements the catalogue's
      `next(rhs)` semantics generically (shifts lhs's own period forward)
- [x] Score + classify: confirmed (≥0.8, ≥3 checked) / rejected (<0.8) /
      insufficient (<3, never re-planned)
- [x] Retry loop owned by `confirm_ties()`: rejected → `replan_fn` once with
      scores + 3 sample diffs. **Bug found and fixed:** a rejected tie with
      no replacement offered was silently dropped from the final results
      instead of surviving as the terminal (still-rejected) outcome —
      coverage must never lose track of an attempted tie
- [x] Persist `4_tie_results.json`

## §5 — Backward Walk + Detectors (pure code) ✅

- [x] **Critical bug found and fixed:** `walk_and_detect` originally
      processed every tie's mismatched instances regardless of the tie's
      own status. On real chua data this meant 231/232 exceptions (99.6%)
      were noise generated from three *rejected* (wrong-hypothesis)
      pairings, including one spuriously `auto_explained`. Fixed: only
      **confirmed** ties feed §5 — p4-spec.md §4 is explicit that a low
      score means "the pairing was wrong," not "genuine findings."
      Rejected/insufficient ties surface once, at the tie level, in §7's
      coverage — never as per-instance exceptions
- [x] Descent: leaf-first tie execution (§4 only ever compares
      `node_role=="leaf"` facts) means a tie instance's `lhs_ids`/`rhs_ids`
      are already the finest grain resolvable — `_descend()` still consults
      §2's graph defensively (for a future tie type that might compare at
      aggregate grain) but is a documented no-op today
- [x] **Bug found and fixed:** a one-sided exception's `diff` was coerced
      to `0.0` (no counterpart exists, so there's no diff), which made the
      downstream `find_amount(0.0)` tool match any unrelated near-zero
      fact and falsely mark the gap "explained." `diff` is now
      `Optional[float]`, `None` flows through untouched
- [x] Detector battery: `rounding` (high), `single_amount` (high),
      `duplicate_sign` (medium), `transposition` (÷9, low — a genuinely
      weak heuristic, kept low-confidence so it can never solo-trigger
      auto-explain), `subset_sum` (≤3, medium), `fee_fit` (medium — a
      single instance can't itself verify rate *stability*, honestly
      reflected in its own evidence string). `lag_shift` is not a separate
      §5 detector: it's already the job of §4's `lag_window`/`lag_and_fee`
      tolerance policies — a mismatch that reaches §5 already failed that
      search
- [x] Auto-explain: exactly one high-confidence hit → `auto_explained`
- [x] Clustering by (tie_id, sorted detector-signature)
- [x] Persist `5_exceptions.json`

## §6 — Sub-R harness + tools (ported from p3) ✅

- [x] Orchestrator: one packet per §5 cluster (auto_explained exceptions
      never dispatched); `sub_agent_id: R-n`. **Bug found and fixed:**
      `unmatched_measures` in the coverage_context was read off `tie_results`
      (§4's output — which never carries it) instead of `tie_plan` (§3's
      own output) — silently empty on every run until fixed
- [x] Harness loop re-keyed to exception_ids: validate / ledger completion
      check / turn cap force-flag / persist, all ported from p3's pattern
- [x] Outcome contract validation: `resolution ∈ {"explained", None}`;
      `flag_type` null iff resolution is "explained"; `client_question`
      required iff `flag_type == "requires_more_information"`, forbidden
      otherwise. **Contract relaxed from the original one-directional
      p3-copied rule:** `flag_description` is required when `flag_type` is
      set, but no longer forbidden when `flag_type` is null — an
      "explained" resolution legitimately wants to say *why*
- [x] Tools (`tools.py`): `get_tie_results`, `drill`, `find_amount`,
      `compare` (ad-hoc, reuses `ties._execute` via a synthetic instance),
      `get_fact` — all read-only, case-scoped, arguments validated
      (`ToolError` on out-of-scope ids), every call logged
- [x] Evidence validation: an outcome's `evidence` strings must each
      reference a tool actually called this session (substring match
      against the call log's tool names)
- [x] `agent.py` tool-call turn loop: real Anthropic (`tools=` content
      blocks) and OpenAI-compatible (`tool_calls`) multi-turn loops
      implemented — not yet exercised live (see run-note). Heuristic
      backend drives itself off §5's own `detector_hits` (weak hits) and
      the `find_amount` tool (not a fixture table) — including a dedicated
      path for `diff is None` (one-sided) that skips the bogus
      `find_amount(0)` call entirely and flags `requires_more_information`
      with an honest client question
- [x] Run persistence: `1_dispatch.json`, `2_transcript.json` (tool_calls +
      rejected + outcome per turn), `2.1_llm_in.json`/`2.2_llm_out.json`,
      `3_report.json`
- [x] Persist aggregated `6_outcome_maps.json`

## §7 — Operator → recon_report (pure code, sole writer) ✅

- [x] Merge: tie summaries (instances array stripped) + auto_explained
      (`resolution: "explained"`, `explained_by` = the high-confidence
      detector, `by: "operator:p4"`) + Sub-R outcomes (`by: "agent:R-n"`)
- [x] Client questions deduplicated by exact question text, each with
      `from_exceptions` back-references
- [x] Coverage: §3 `unmatched_measures` + `rejected_at_validation` (fixed
      to read from `tie_plan`, not `tie_results`) + §4 `insufficient_ties`
      / `rejected_ties` (by tie_id) + §2 `unplaced_aggregates` (per source)
      + §1 `unusable_facts` (by reason)
- [x] Summary block: `ties_confirmed`/`rejected`/`insufficient`,
      `instances_checked`/`matched` **scoped to confirmed ties only** (a
      rejected tie's forced mismatches were diluting the true match rate —
      found during the audit, fixed), `auto_explained`, `needs_human`
- [x] Flag write-backs: deep-copies `p3/6_case_all_transactions.json` →
      `p4/7_case_all_transactions.json`, appends
      `flag_type`/`flag_description`/`edit_log` only to records implicated
      by an unresolved exception. Verified byte-identical p3 source after a
      full run (test + manual diff)
- [x] Persist `7_recon_report.json` + `7_case_all_transactions.json`

## Pipeline + CLI ✅

- [x] `pipeline.run()` composing §1→§7; `run_and_persist()` writes every
      stage's artifact per the design's file layout
- [x] `run.py` CLI: case dir + `--backend {ai,openai,heuristic}` +
      `--max-turns` + `--catalogue-version`
- [x] Root `run.py`: `p4` stage added (`P4_DIR` on `sys.path`, case-keyed,
      chains after `p3`, reads `p2a2/5_formula_edges.json` +
      `p2a2/5_case_shape.json` + `p3/6_case_all_transactions.json`);
      `run-config.txt` comments updated; `Makefile`'s `test`/`clean`/`help`
      targets extended (p4 tests run via `pytest`, unlike the other four
      suites' `python3 file.py` — no self-executing `__main__` block in
      p4's test file, matches how it's actually invoked)

## Tests — 56 passing (`backend="heuristic"`/`agent_fn`, no API key)

- [x] Every design edge case, plus explicit regression tests for all five
      audit-found bugs (`test_rejected_tie_generates_no_exceptions`,
      `test_insufficient_tie_generates_no_exceptions`, the retry/dedup and
      lag-anchoring tests, etc.)
- [x] Prompt purity: planner inventory asserted value-free
      (`test_prompt_purity_planner_inventory_has_no_values`); Sub-R's
      dispatch packet carries only exception summaries and a stripped
      (`instances`-free) `tie_context` — values reach it only through tool
      results
- [x] Formula pass exercised against a hand-written `formula_edges` fixture
      (real cases have zero)
- [x] Retry-loop bounds: §4→§3 exactly once (`replan_fn` called once,
      asserted); §6 turn cap force-flags and closes the ledger
- [x] Immutability: full chua run leaves `p3/6_case_all_transactions.json`
      byte-identical (`test_chua_end_to_end_no_crash_and_p3_immutable`)
- [x] mike-a degenerate: empty tie plan, full `unmatched_measures`, empty
      §4/§5/§6, `needs_human: 0`, no crash
- [x] chua end-to-end smoke test (real committed data, `backend="heuristic"`):
      asserts no crash, `recon_complete` status, and at least one genuinely
      confirmed tie — **not** the spec's fictional 28/28+22/28+6 numbers,
      which don't hold against the real (partially miscategorized) data;
      see the design's audit addendum for what the real numbers are and why

**Known gaps, not yet closed:**
- Live `ai`/`openai` backend runs for **both** LLM roles — implemented,
  never executed against a real endpoint in this build session (sandbox
  blocked the outbound call as a data-exfiltration risk). Needs a manual
  run outside that constraint before those code paths are trusted.
- §2's LLM proposer — seam wired, not implemented. Real files already show
  a heuristic-pass gap (Payment-Analysis's Total column never labeled
  `Total`), so this is likely needed soon, not hypothetical.
- The heuristic Sub-R backend is intentionally simple (one `find_amount`
  probe, one weak-detector-hit fallback) — a real LLM would investigate
  more thoroughly via `compare`/`drill` before giving up to
  `requires_more_information`. This is the expected keyless-backend gap,
  same as p3's heuristic categorizer.
- `cash_rounding`'s transaction-count multiplier uses the larger side's
  contributing leaf count as `n` — reasonable, but untested against a case
  with a genuinely large `n` (chua's real cash_custody ties are 1:1, so
  `n=1` in practice; the multiplier logic itself is unit-tested separately).
- No dedicated test for the §4→§3 retry path actually **improving** an
  `ai`/`openai` plan (the `tie_rejections` prompt context is wired and unit-
  tested for plumbing, but its real-world effectiveness needs a live run).

---

## Audit findings (why the numbers above look different from the original plan)

A deliberate correctness audit — not just "does it run," but "are the
confirms/auto-explains/flags actually right, and is anything real being
mislabeled unreconcilable" — found and fixed five real bugs after the first
implementation pass. Full writeup:
[p4-design.md § Post-implementation audit](./p4-design.md#post-implementation-audit--real-bugs-found-and-fixed).
Summary of the before/after on chua-a-2026-02 (`backend="heuristic"`):

| Metric | Before fixes | After fixes |
| ------ | ------------ | ----------- |
| Total exceptions | 232 | 1 |
| `needs_human` | 231 | 1 |
| `auto_explained` | 1 (spurious) | 0 |
| Duplicate tie entries | yes (T-CAS-004/005 doubled) | no |
| `unmatched_measures` in coverage | 0 (bug: silently empty) | 11 |
| `instances_checked`/`matched` | 142/55 (39%, misleading) | 55/55 (100%, accurate) |

The single remaining exception is genuine (Payment-Analysis has no cash
figure at all for 2026-02-01, correctly flagged with an accurate client
question). The two confirmed ties were independently hand-verified against
raw values. The three rejected ties are real p3-categorization findings, not
p4 defects.

## Suggested order (as actually built)

1. `input/tie_catalogue/1.0.json` + `catalogue.py`
2. §1 `facts.py`, smoke-tested against real chua/mike-a p3 output
3. §2 formula + row-total + balance-roll passes + verification gate
4. §4 `ties.py`, hand-fixture tested (exact/cash_rounding/lag_window/
   lag_and_fee/period_shift/sum_over_period each verified individually)
5. §5 `walk.py` + `detectors.py`
6. §3 `planner.py` (heuristic backend + real `ai`/`openai` backends + static
   validation + one-shot re-prompt)
7. §6 `tools.py` + `harness.py` (ported) + `agent.py` (extended) +
   `orchestrator.py`; §7 `operator.py`
8. `pipeline.py` + `run.py` + root `run.py`/`run-config.txt`/`Makefile`
   wiring
9. Test suite (56 tests) — written test-after against the real fixture data
   plus hand-built unit fixtures, not test-first
10. **Audit pass** against real chua output → found and fixed 5 real bugs
    (see above) → re-verified all 56 tests + both real cases end-to-end

(Deviated from the original planned order: §2's LLM proposer was never
promoted to "needed now" despite the design's prediction — the heuristic
row-total/balance-roll passes proved sufficient for both real cases, with
gaps correctly falling to `unplaced`/`rejected_edges` rather than silently
misfiring. The chua review-complete precondition was deliberately skipped —
see ⓪ above.)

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
