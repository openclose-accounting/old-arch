# Task — p3 Categorization (one LLM role, everything else deterministic)

Implementation tracker for the p3 backend. Scope: consume p2a2's artifact set,
give every pattern a measure from the registry (or a typed flag), and hand p4
a review-complete `case_all_transactions.json`. One LLM role (Sub-C), wrapped
in a deterministic harness; §2/§4/§5/§6 are pure code.

Design references: [`p3-spec.md`](./p3-spec.md), [`p3-design.md`](./p3-design.md).
Upstream producer: [`p2a2`](../p2a2-case-prep/p2a2-task.md) — **p3 cannot run
end-to-end until p2a2 emits its artifacts**, but §1/§3 are buildable earlier
against hand-written fixture artifacts.
Seed code: `backend/archive/p2b-transaction-categorization/` — registry,
harness loop, and agent backends port; see the design's
[porting map](./p3-design.md#what-ports-from-p2b-what-changes).

## Layout

```
backend/p3-categorization/
  run.py                       # CLI entry: case dir → filled case_all_transactions
  categorize/
    models.py                  # Registry, DispatchPacket, Outcome, Decision, Suggestion
    registry.py                # §1 load by (mode, version)          [port from p2b]
    hints.py                   # §2 junk detect + hypotheses          [new]
    orchestrator.py            # §3 one packet per case file (C-n)    [rewrite, smaller]
    harness.py                 # §3 assemble/validate/ledger/cap/persist [port, re-key to patterns]
    agent.py                   # §3 ai | openai | heuristic backends  [port as-is]
    operator.py                # §4 expansion + single write path     [rewrite around case_all_txns]
    residual.py                # §5 measure×dims identity search      [new]
    review.py                  # §6 review_action() write path        [new]
    pipeline.py                # run() compose + persist stage files
  tests/
```

Persistence root: **`cases/<case_id>/p3/`** (shared `cases/` tree with p2a2).
Registry configs: `input/registry/` — `acct-1.0.json` exists (30 measures,
dummy-real, not accountant-reviewed); `tax-2024.json` does not exist yet.

## How to run locally (target)

```bash
cd backend/p3-categorization
python run.py ../../cases/chua-a-2026-02 --backend heuristic   # keyless
python run.py ../../cases/chua-a-2026-02 --backend ai          # real Sub-C
```

---

## ⓪ Preconditions

- [ ] **p2a2 emits its §5 artifact set** for `chua-a-2026-02` and `mike-a-2024`
      (p3's only structural inputs). Until then: hand-write a minimal
      `folded_shape.json` + `case_all_transactions.json` fixture pair (a
      CC-recon-shaped slice is enough) so §1–§4 develop unblocked.
- [ ] **`input/registry/tax-2024.json`** — tax-mode registry for the mike-a
      regression (form-line measure paths, same file shape as acct-1.0).

## §1 — Measure Registry

- [ ] Port `registry.py`: `load_registry(mode, version)` resolving to
      `input/registry/<version>.json`; `is_leaf()`; `as_prompt_text()`
- [ ] Validate file shape incl. new fields: `kind` (`monetary|count`),
      `normal_side` (carried, not enforced)
- [ ] Unknown `(mode, version)` → loud error at case start, before any LLM call
- [ ] Persist `1_registry_used.json`

## §2 — Label Repair (pre-agent hints) — new code

- [ ] Junk detection on template's final segment: paren-wrapped / ≤4 chars /
      no alphabetic core (+ patterns p1 flagged as structural anomalies)
- [ ] `complementary_coverage` hypotheses: sibling patterns (same file/tab,
      same template shape apart from label segment) with disjoint-adjacent
      `dims_coverage`
- [ ] `numeric_identity` hypotheses: junk member values (via
      case_all_transactions, by id) vs other patterns' members and per-dim
      sums; exact (0.01) then `cash_rounding` (RM0.05); identity must hold
      across ≥ `min_instances` (default 2; 1 ⇒ `medium`) with **no
      contradicting member**
- [ ] Evidence strings name patterns/labels/periods — **never raw amounts**
      (agent-facing; assert in tests)
- [ ] Confidence: `high` = ≥2-instance numeric identity or both bases agree;
      `medium` otherwise; no surviving hypothesis → `unhinted` list
- [ ] Hints are a sidecar — **no p2a2 artifact mutated**
- [ ] Persist `2_repair_hints.json`
- [ ] Fixture assertion: chua's `(J16)` yields a high-confidence
      `bank.settlements.card.amex` hint from the real files

## §3 — Sub-C harness + backends

- [ ] Orchestrator: one packet per `case.files[]` entry; `sub_agent_id: C-n`
      ascending per case, never reused; packet = that file's full pattern
      list + its hints verbatim + registry prompt text + case pass-throughs
      + client/user notes — **no values, no member_ids, no other files'
      patterns** (assert in tests)
- [ ] Port harness loop, re-keyed to **pattern_ids**:
  - [ ] validate: key in dispatch scope; measure is registry leaf; flag
        vocabulary; `flag_description` null iff `flag_type` null; invalid →
        rejected back with the specific error
  - [ ] completion check vs the harness's own pattern ledger (never
        self-report); missing ids → re-prompt exactly those
  - [ ] turn cap → force-flag leftovers
        `{measure: null, flag_type: "other", flag_description: "turn cap hit"}`
- [ ] Port `agent.py` backends: `ai` (Anthropic, `.env` key), `openai`,
      `heuristic` (label→measure lookup covering the chua + mike-a fixtures);
      keep the `agent_fn` override hook for unreachable-by-heuristic turns
- [ ] Run persistence per session: `1_dispatch.json`, `2_transcript.json`
      (append-only per turn), `2.1_llm_in.json` / `2.2_llm_out.json` (raw
      wire, pre-validation), `3_report.json`
- [ ] Persist aggregated `3_outcome_maps.json`

## §4 — Expansion + Operator write

- [ ] Single writer: per pattern outcome, stamp exactly five fields onto every
      `member_id` record — `measure`, `flag_type`, `flag_description`,
      `edit_log` append `{"by": "agent:C-n", "at": …, "action": "categorize"}`,
      `updated_at`; validate record's p2a2 `pattern_id` matches, never rewrite it
- [ ] Clean-skip convention carried from p2b: `measure: null, flags null` is a
      terminal deliberate skip
- [ ] Coverage check: every record in the case terminal (measure / skip /
      flag) — any gap → **hard error, nothing partial ships**
- [ ] Emit `pattern_decisions.json`: outcome + `decided_by` + `samples` +
      `hinted` **derived mechanically** from §2's hint set (never
      agent-reported)
- [ ] Persist `4_case_all_transactions.json` + `4_pattern_decisions.json`

## §5 — Residual Repair — new code

- [ ] Collect patterns with `flag_type != null` after §4
- [ ] Candidate search per member value: (a) equality vs individual
      categorized facts (same dims scope); (b) equality vs sums of each
      (measure × dims) group; exact then `cash_rounding`
- [ ] Identity across ≥ `min_instances` members, no contradiction
- [ ] Output always `status: "proposed"` — **never writes a measure**;
      no-identity patterns listed in `unrepaired`
- [ ] Persist `5_repair_suggestions.json`

## §6 — Review write path (UI out of scope)

- [ ] `review_action(case_all_txns, pattern_id, action, by)` routing all four
      actions (override / resolve flag / accept suggestion / reject
      suggestion) through the §4 Operator cascade; `edit_log`
      `{"by": "<user>"}`
- [ ] Reject-suggestion → suggestion `status: "rejected"`, pattern stays flagged
- [ ] Review-complete = no record with non-null `flag_type` →
      `stats.review_complete: true`
- [ ] Persist `6_case_all_transactions.json` (the p3 → p4 seam artifact)

## Pipeline + CLI

- [ ] `pipeline.run()` composing §1→§5 (+ §6 as callable actions), each stage
      persisted before the next
- [ ] `run.py` CLI: case dir + `--backend`; re-runnable from any stage's
      persisted output
- [ ] Root `run.py` / `run-config.txt`: add `p3` stage (case-keyed, chains
      after `p2a2`)

## Tests

All unit tests run `backend="heuristic"` — no test ever needs an API key
(p2b discipline, kept).

- [ ] Every design edge case (design
      [Edge cases](./p3-design.md#edge-cases-test-fixtures)) — one test each
- [ ] Packet purity: no value / member_ids / cross-file leakage into any
      prompt (assert on assembled packets **and** raw `2.1_llm_in.json`)
- [ ] Hint evidence strings contain no digits-with-decimals (no raw amounts)
- [ ] Golden run: chua case end-to-end heuristic — expected pattern_decisions
      summary (clean/skips/flagged/hinted counts), `(J16)` hinted-clean,
      `(C2)` flagged → §5
- [ ] Tax regression: mike-a + `tax-2024` → p2b's known-good assignments
- [ ] Operator idempotence/attribution: re-applying an outcome appends
      nothing silently; every write has an edit_log entry

---

## Suggested order

1. §1 registry port (+ `tax-2024.json` skeleton) — everything validates
   against it
2. Fixture artifacts (hand-written p2a2 slice until real p2a2 output lands)
3. §3 harness + heuristic backend — the loop is the riskiest port; get the
   pattern-ledger re-keying tested early
4. §4 Operator + pattern_decisions — closes the correctness loop; end-to-end
   heuristic run now possible
5. §2 hints — slots in front of §3 without changing its contract (packet
   field is additive)
6. §5 residual repair
7. §6 review write path
8. mike-a tax regression, then swap fixtures to real p2a2 output and re-golden

## Scope fence (do NOT build here)

- No structural work — identity, dims, values, folding arrive from p2a2
  read-only
- No values into any prompt — §2/§5 read values in code only
- No silent repair — hints are marked, suggestions always pass a human
- No registry growth by agents — gaps are flags; humans version the registry
- No reconciliation (p4), no posting (p5), no UI build
- No cross-case memory — pattern-grain carry-forward is a p2a2 open question
