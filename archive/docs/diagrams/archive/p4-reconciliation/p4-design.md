# Design — p4 Reconciliation

Companion to [`p4-spec.md`](./p4-spec.md). The spec defines the eight sections
(§0 upstream contract → §1 fact table → §2 derivation graphs → §3 tie planning
→ §4 tie confirmation → §5 backward walk + detectors → §6 Sub-R → §7 Operator)
and their artifact contracts. This document shows **how those sections gel
into one flow**, **how p4's input matches what p3 actually emits on disk
today** (including three realities the spec doesn't address), and **what is
ported from the p3 build versus written new** — p4's one agent harness (§6) is
a re-key of p3's working, tested Sub-C harness; everything else in p4 is new
pure code with no ancestor.

```
p3 ──6_case_all_transactions.json (final)──▶  p4  ──7_recon_report.json──────▶  p5
p2a2 ──5_formula_edges.json ───────────────▶      ──7_case_all_transactions   (posting)
     ──5_case_shape.json ──────────────────▶        (flag write-backs)──▶ review UI
   + case.json + input/tie_catalogue/<version>.json
```

p4 does **arithmetic and interpretation only**: verify that the case's numbers
agree across files, isolate exactly where they don't, explain each residual,
and draft the client questions. Two LLM roles (Recon Planner §3, Sub-R §6),
everything around them deterministic. The core trust rule, inherited from p1
and restated in the spec: **no LLM-proposed relationship is ever trusted until
it survives numeric verification — the numbers vote.**

**Scope (what this design does NOT cover):** no categorization (p3's, arrives
done and read-only), no value edits ever, no auto re-categorization (suspected
p3 errors become flags routed to p3 review), no posting (p5), no PDF/bank-feed
ingestion (p1's job), no cross-case memory, no UI build (§7's report is a
contract for the review UI, not a frontend).

---

## What ports from p3, what changes

`backend/p3-categorization/categorize/` implements the architectural pattern
p4 §6 needs (dumb orchestrator → deterministic harness → LLM → single-writer
Operator) and it is working, golden-tested code. Porting map:

| p3 module | Fate in p4 | What changes |
| --------- | ---------- | ------------ |
| `harness.py` (validate / ledger / completion check / turn cap / force-flag / persist) | **Ports as the skeleton for §6** | Ledger tracks **exception_ids, not pattern_ids**; scope comes from the cluster dispatch packet; outcome-map validation gains the Sub-R field contract (`resolution` / `flag_type` / `client_question` / `evidence`); **new responsibility: register and mediate the five read-only tools** — Sub-C was zero-tool single-shot, Sub-R is multi-turn tool-using |
| `agent.py` (`ai` / `openai` / `heuristic` backends, `agent_fn` test hook) | **Ports with one extension** | Backend plumbing, `.env` key loading, keyless-test discipline carry as-is; needs a **tool-call turn loop** added (p3 sessions were prompt→outcome-map; Sub-R sessions interleave tool calls before the final flat map) |
| `env.py` | **Ports as-is** | — |
| `orchestrator.py` | **Rewritten (smaller)** | One Sub-R per §5 cluster (`R-n`, ascending per case, never reused); packet = cluster's full exception objects + tie context + coverage context |
| `operator.py` (single writer, edit_log, coverage check) | **Rewritten around the report** | §7's writer merges four inputs into `recon_report.json` and **appends** flags/edit_log to implicated case_all_transactions records; the append-only, attributed-edit discipline carries verbatim |
| `models.py` | **Rewritten** | Fact, Edge, TieInstance, TieResult, Exception, Cluster, OutcomeEntry dataclasses |
| `registry.py` | **Pattern reused, not code** | `catalogue.py` loads `input/tie_catalogue/<version>.json` the way `registry.py` loads `input/registry/` — checked-in versioned config, loud error on unknown version, `as_prompt_text()` for the planner packet |
| `hints.py`, `residual.py`, `review.py`, `pipeline.py`, `run.py` | **No p4 ancestor / rewritten** | §1, §2, §4, §5 are new pure code — they exist because p3's measures give facts a common key, which nothing upstream of p3 could exploit |

The Recon Planner (§3) does **not** need the full harness: it is one session,
one (at most two) turns, no tools, no ledger — a thin wrapper over `agent.py`'s
backend call with static validation and the standard `runs/` persistence is
enough. Only Sub-R gets the ported harness.

---

## The seam p4 owns — p3 → p4 (input contract)

p4's inputs are p2a2/p3 artifacts unchanged, plus the tie catalogue. The
invariants p4 *relies on* upstream having guaranteed:

| Input | p4 uses it as | Relied-on invariant |
| ----- | ------------- | ------------------- |
| `cases/<id>/p3/6_case_all_transactions.json` | The sole value/measure/dims source (§1 selects from it; nothing else carries amounts) | One record per leaf; `measure` filled or typed flag; `value` present as extracted; `pattern_id`, dims, provenance verbatim from p2a2; append-only `edit_log` |
| `cases/<id>/p2a2/5_formula_edges.json` | §2's formula pass — edges pre-parsed, pre-resolved to transaction_ids | p4 does **no formula parsing of its own**, ever |
| `cases/<id>/p2a2/5_case_shape.json` | §2 LLM proposer's label tree (labels only, no values) | `files → tabs → path tree` shape, values null |
| `cases/<id>/case.json` | Case identity, period bounds, `files[].outlet`, mode, notes → §3 packet pass-throughs | Verbatim from intake; `outlets` derived from `files[].outlet`, not a field |
| `input/tie_catalogue/<version>.json` | §3's closed relationship vocabulary + §4's tolerance parameters | Checked-in config, never generated, never agent-writable — same discipline as `input/registry/` |

### Three realities of the committed data the spec doesn't address

These are measured from the real `chua-a-2026-02` / `mike-a-2024` artifacts on
disk, and each forces a design decision:

1. **Zero formula edges exist.** Both cases' `5_formula_edges.json` have
   `edges: []` — the client files are POS/report exports saved as values, no
   live formulas anywhere. So §2's formula pass is a **no-op on every current
   fixture** and the heuristic pass (label patterns + adjacency + arithmetic
   verification) is load-bearing from day one. Consequence: the spec's build
   sequence puts the §2 LLM proposer last ("only if real files show
   formula-less totals the heuristic pass misses") — keep that order, but
   expect to reach it: with no formulas at all, any total the heuristic
   mis-guesses has no fallback. The verification gate (step 4) is what makes
   this safe either way — an unverified edge is dropped, never used.

2. **Null values are common.** 1,513 of chua's 4,961 records carry
   `value: null` (empty cells inside dimensioned ranges — real, extracted,
   but valueless). The spec's §1 "fail loud on non-numeric value where
   measure kind is monetary" is about *junk*, not *absence*. Policy:
   `value: null` → fact kept, `usable: false`, `unusable_reason:
   "null_value"`. Null-valued facts never enter §2 verification sums, §4
   alignment, or §5 detectors, but remain visible to §6's `get_fact` and to
   §7's coverage stats. Fail-loud stays reserved for non-null non-numeric
   values on monetary measures.

3. **Out-of-period facts are common.** 1,754 chua records fall outside the
   case period (the CC-recon SUMMARY carries Jan-26 and Feb-25 history
   columns). Policy: keep them, derive `in_period` (bool) on each fact from
   `case.json.period`. The §3 measure inventory reports **true** dim
   coverage (planner sees that `bank.settlements.card.*` spans three
   months); §4 executes ties **only over in-period dim instances**, except
   where the tolerance policy itself crosses the boundary (`lag_window` /
   `lag_and_fee` may match up to ±k days outside; `balance_roll` links
   `bf[first day]` to nothing and must not fire a false one_sided there).
   Out-of-period facts never generate exceptions of their own.

Additionally, one gate: the spec's §0 names p3's output "final,
review-complete", but both committed cases currently have
`stats.review_complete: false` (chua's last run left 1,169 records flagged:
562 conflict / 393 other / 214 requires_more_information). p4 **runs anyway**
— the spec's own rule (unresolved flag → `usable: false`) covers it — but the
coverage report will be loud and the golden numbers (28/28 cash custody)
require those measures to be review-resolved first. This is a fixture
precondition, tracked in [`p4-task.md`](./p4-task.md), not a design change.

p4 writes exactly two things: its own artifact set under `cases/<id>/p4/`,
and **append-only** `flag_type`/`flag_description`/`edit_log` entries on
case_all_transactions records implicated by exceptions. It never edits a
value, a measure, or anything p2a2/p3 wrote.

---

## Roles as a data flow

The architectural rule, carried from p3 unchanged: **agents propose, code
verifies, one deterministic Operator writes.** p4 adds its own sharpening:
between §3 and §5 there is a second boundary — *the planner proposes what
should tie, §4 confirms it against ~28 independent data points before anyone
believes it*. A wrong LLM pairing costs one rejected tie, never a wrong
conclusion.

```
p3 6_case_all_transactions ─▶ §1 assemble_facts (code) ── 1_fact_table.json
case.json ──────────────────▶    null-value / flag / in_period tagging          │
                                                                                ▼
p2a2 5_formula_edges ───────▶ §2 build_graph (code; LLM proposer verify-gated,  │
p2a2 5_case_shape ──────────▶    per source file) ── 2_derivation_graph_*.json  │
                                 writes node_role back into fact_table          │
                                                                                ▼
input/tie_catalogue ────────▶ §3 plan_ties: measure inventory (code, NO VALUES) │
                                 → Recon Planner (LLM, once per case)           │
                                 → static validation (code, one re-prompt)      │
                                 ── 3_tie_plan.json                             │
                                                                                ▼
                              §4 confirm_ties (code): resolve → align → diff    │
                                 → score → confirm / reject / insufficient      │
                                 rejected → §3 planner ONCE, then final         │
                                 ── 4_tie_results.json                          │
                                                                                ▼
                              §5 walk_and_detect (code): descend graphs to      │
                                 divergent leaves → detector battery →          │
                                 auto_explain / needs_interpretation → cluster  │
                                 ── 5_exceptions.json                           │
                                                                                ▼
                              §6 Orchestrator → Sub-R harness (p3 port) → R-n   │
                                 read-only tools: get_tie_results / drill /     │
                                 find_amount / compare / get_fact              │
                                 ── 6_runs/R-n/* + 6_outcome_maps.json          │
                                                                                ▼
                              §7 Operator (code, sole writer):                  │
                                 ── 7_recon_report.json                         │
                                 ── 7_case_all_transactions.json (flag appends) ▶ review UI / p5
```

### §1 — selection, not a join; `usable` is a derived verdict

All the data already lives in one artifact (p2a2 assembled it, p3 filled it).
§1 copies every record into a fact row and derives two tags the spec's later
sections key on:

| Condition on the record | `usable` | Reason recorded |
| ----------------------- | -------- | --------------- |
| `flag_type` non-null (unresolved p3 flag) | false | `"p3_flag:<type>"` |
| `value: null` | false | `"null_value"` |
| `measure: null`, no flag (p3 deliberate skip) | true | — kept as §2 **aggregate candidate** |
| everything else | true | — |

plus `in_period` from `case.json.period` (see seam reality #3). `node_role`
starts null and is the **one field a later section writes back** (§2 fills
`"leaf"`/`"aggregate"`) — one writer, one field, declared in both sections.
The fact table is readable only by deterministic code and §6's scoped tools;
it is never dumped into a prompt.

### §2 — the verification gate is the whole design

Three edge sources of descending trust — formula (exact by definition),
heuristic (label patterns + shape adjacency), LLM proposer (labels in,
candidates out, sees no values) — feed **one** gate: every candidate edge
must satisfy `|Σ children − parent| ≤ 0.01` across **every** dim instance the
pattern covers (all 28 days, not a sample), using only `usable` facts. Pass →
kept with `origin` and max `residual` recorded; fail → dropped into
`rejected_edges` regardless of source. Because origin doesn't grant trust,
the LLM proposer is *architecturally* safe to add whenever the heuristic pass
proves insufficient — which the zero-formula reality (seam reality #1) makes
likely.

Two ops: `sum` (row/column totals — chua's 8 tenders → Total, 28/28) and
`balance_roll` (`cf = bf + Σin − Σout` on the cash-in-hand ledger, plus the
day-link `bf[d+1] = cf[d]`). Aggregate candidates that verify nothing land in
`unplaced` — a data-quality signal surfaced in §7's coverage, not an error.

A verified graph also **validates extraction retroactively**: a total that
won't reconcile against its own children flags a p1/p2a2 problem before any
cross-file comparison can be confused by it.

### §3 — generic knowledge in the catalogue, client judgment in the planner

The catalogue holds what is true of *accounting* (completeness, cash custody,
settlement, banking, balance rolls, day→month aggregation), written over
canonical measures — p3 already absorbed the label diversity, so six entries
cover every client. It ships as `input/tie_catalogue/1.0.json` (resolving the
spec's open question 4: a real checked-in file with the same versioning
discipline as `input/registry/acct-1.0.json`), loaded by `catalogue.py`.

What's client-specific — *which sources carry which side of each tie* — is
the Recon Planner's single judgment. Its packet carries the measure inventory
(per source × measure: dim coverage, grain, count, aggregate mix — **no
values**), the catalogue, and case context. Its output must account for every
inventoried measure: `tie_instances` or `unmatched_measures`, silence
disallowed. Static validation (measures exist, sources exist, `align_on` dims
present on both sides, tolerance policy known) gets one re-prompt with the
specific errors, then drops.

One alignment subtlety from the real case.json: the CBSB file has
`outlet: null` (a bank-side statement, not an outlet report), so its facts
carry `dims.outlet: null` and **`align_on` may not include `outlet` for any
tie touching it** — settlement ties align on period only. Static validation's
"dims present on both sides" check must treat null-outlet as *absent*, so a
planner that proposes outlet-alignment against CBSB is caught before §4.

### §4 — where LLM proposals become facts or garbage, mechanically

Resolve each side to `usable`, `node_role: "leaf"`, `in_period` facts; apply
`agg`; align on `align_on` dim tuples; per-instance diff → tolerance policy →
`match` / `within_tolerance` (records which policy explained it) /
`mismatch`; one-side-only tuples → `one_sided`. Score = (match +
within_tolerance) / checked. Confirmed ≥ 0.8 with ≥ 3 checked; rejected
otherwise; `insufficient` (< 3 checked) goes to coverage, not back to the
planner.

Tolerance policies are deterministic and parameterized in the catalogue:
`exact` (≤ 0.01), `cash_rounding` (≤ 0.05 × cash-txn count — Malaysian RM0.05
rounding), `lag_window` (best offset within ±k days, offset recorded),
`lag_and_fee` (lag plus fitted fee rate 0–3.5%, rate must be stable across
instances).

**The bounded retry loop:** rejected instances go back to the §3 planner
exactly once, carrying their scores and 3 sample diffs; a second rejection is
final. `confirm_ties()` owns this loop (it calls `plan_ties`'s re-plan entry
point), so §4's caller sees one call, one result. Statistical safety: a real
tie confirms 28/28 or 22/28-plus-rounding; a wrong pairing scores ~0/28. The
probability a spurious pairing survives a month of dailies is nil — this is
what converts "trust the LLM's matching" into "trust 28 independent data
points."

### §5 — make the LLM's job small

Descent is the accountant's backward pass as a tree property: a matching
parent prunes its whole subtree; a mismatching aggregate is replaced by its
graph children and re-compared at finer grain, recursing to the minimal set
of divergent leaves. Sides whose trees don't align structurally descend
independently and re-align on dims per level.

Then the detector battery — rounding, single_amount, duplicate_sign,
transposition (diff ÷ 9), lag_shift, subset_sum (≤ 3 one-sided facts),
fee_fit — each returning hit/evidence/confidence. Exactly one
high-confidence hit → `auto_explained`, logged, human-reviewable, **no LLM**.
Everything else → `needs_interpretation`, clustered by (tie_id,
detector-signature) so six rounding-like leftovers cost one session, not six.

### §6 — Sub-R is Sub-C with tools

The harness loop ports intact (validate → ledger completion check → turn cap
force-flag → persist everything), re-keyed from pattern_ids to exception_ids.
What's genuinely new:

- **Tools.** Five read-only, case-scoped, deterministic lookups
  (`get_tie_results`, `drill`, `find_amount`, `compare`, `get_fact`). This is
  the *only* way Sub-R sees values — scoped pulls, never a bulk dump. The
  harness validates every call's arguments against the case scope before
  executing, and logs calls into the transcript.
- **Multi-turn sessions.** Sub-C was prompt → outcome map. Sub-R interleaves
  tool calls, then ends with the same flat-map discipline: one uniform object
  per exception_id. `agent.py`'s backends grow a tool-call loop; the
  `agent_fn` hook and heuristic backend keep tests keyless.
- **Evidence validation.** Each outcome's `evidence` entries are checked
  against the harness's own tool-call log — an agent can't cite a lookup it
  never made.

Field contract (validated, same strictness as p3): `resolution: "explained" |
null`; `flag_type` null iff resolution is `"explained"`, else ∈ {conflict,
requires_more_information, other} (p3's vocabulary, reused);
`client_question` non-null exactly for `requires_more_information`. Turn cap
force-flags leftovers as `other`; the ledger always closes.

### §7 — one writer, and p3's artifact stays immutable

The Operator merges tie summaries, auto-explained exceptions (resolution
`"explained"`, explained_by = detector), Sub-R outcomes, and the coverage
section (§3 unmatched_measures + §4 insufficient/final-rejected + §2
unplaced + §1 unusable) into `7_recon_report.json`, deduplicating
`client_question`s with back-references to their exceptions.

Flag write-backs follow the phase-artifact convention rather than mutating
p3's file in place: the Operator copies `p3/6_case_all_transactions.json` to
`p4/7_case_all_transactions.json` and appends
`flag_type`/`flag_description`/`edit_log {"by": "agent:R-n"}` (or
`"operator:p4"` for auto-explained) onto implicated records there. Each
phase's final artifact stays immutable once its successor exists — the same
reason p3 wrote `4_` and `6_` copies instead of editing p2a2's file. A
suspected mis-categorization is a flag routed to p3 review, never a measure
edit here.

---

## Phase outputs on disk

Case-scoped root: **`cases/<case_id>/p4/`** (same `cases/` tree as p2a2/p3).
File `N_*` = section §N's output, same tracing discipline throughout.

```
cases/chua-a-2026-02/p4/
  1_fact_table.json                       ← §1 facts + usable/in_period tags + stats
  2_derivation_graph_<source>.json        ← §2 one per source file: verified edges,
                                               roots, unplaced, rejected_edges
  3_run/                                  ← §3 the single Recon Planner session
    1_dispatch.json                            exact packet (inventory, catalogue, case)
    2_transcript.json                          parsed per-turn view (append-only;
                                               ≤2 turns: plan + one validation re-prompt)
    2.1_llm_in.json                            raw wire prompts, per turn
    2.2_llm_out.json                           raw completions, per turn, pre-validation
  3_tie_plan.json                         ← §3 validated instances + unmatched_measures
  4_tie_results.json                      ← §4 every instance executed and scored
  5_exceptions.json                       ← §5 isolated diffs + detector hits + clusters
  6_runs/R-1/ … R-n/                      ← §6 one folder per Sub-R session (per cluster)
    1_dispatch.json                            cluster packet
    2_transcript.json                          per-turn: tool calls + outcomes (append-only)
    2.1_llm_in.json / 2.2_llm_out.json         raw wire, per turn, pre-validation
    3_report.json                              mechanical coverage report
  6_outcome_maps.json                     ← §6 aggregated validated maps
  7_recon_report.json                     ← §7 FINAL — ties, exceptions, client
                                               questions, coverage; p4 → p5 / review seam
  7_case_all_transactions.json            ← §7 p3's artifact + appended p4 flags
```

`0_tie_catalogue.json` is an *input* (the checked-in
`input/tie_catalogue/1.0.json`), not generated — the registry convention.

---

## Worked example — chua, end-to-end

Grounded in the four committed source files (values from the real p1/p2a2/p3
output; tie outcomes are the spec's §4 predictions, to be goldened once the
review-complete precondition lands).

| Stage | What happens |
| ----- | ------------ |
| §1 | 4,961 records → facts; 1,513 null-valued → `usable: false (null_value)`; still-flagged records → `usable: false (p3_flag:*)`; CC-recon's Jan-26/Feb-25 columns → `in_period: false` |
| §2 payment-analysis | No formulas (none exist anywhere in the case) — heuristic pass proposes the 8 tender columns sum to the unlabeled Total column; verification confirms 28/28 days; Total gets `node_role: "aggregate"`, tenders `"leaf"` |
| §2 cash-in-hand | `balance_roll` edges: `cf = bf + receipts − deposits` per day + `bf[d+1] = cf[d]` day links; roots = closing balance |
| §3 inventory | per source × measure, no values: `clearing.cash@day` (payment-analysis), `cash_on_hand.receipts@day` (cash-in-hand), `bank.settlements.card.*@month` (CBSB, outlet null), `sales.net@day` (sales-summary), … |
| §3 planner | instantiates cash_custody (`clearing.cash` ↔ `cash_on_hand.receipts`, align period+outlet, exact), completeness (`sum(clearing.*)` ↔ `sales.net + service charges`, cash_rounding), settlement (`sum_period(clearing.card.X)` ↔ `bank.settlements.card.X`, period only — CBSB has no outlet, so outlet-alignment is invalid and static validation would reject it), aggregation ties day→month |
| §4 | cash_custody: 28/28 match, confirmed 1.0. Completeness: 22 match + 6 within_tolerance (cash_rounding, e.g. Feb-11 diff −0.04 ≤ 0.05×4), confirmed. A deliberately wrong pairing (CASH ↔ bank MBB) scores ~0/28 → rejected → re-planned once → dies |
| §5 | Settlement mismatch at month grain (CBSB card totals exceed PAV POS by RM23,460.35) descends: CBSB side has no finer grain (leaf at month), PAV side descends day→month cleanly — divergence isolated to the month aggregates. No detector fires (not rounding, no single amount, no lag offset closes it, fee_fit unstable) → `needs_interpretation`, cluster `c-T5` |
| §6 | R-1 gets cluster c-T5 + tie context + `unmatched_measures`. Tools: `compare` re-runs the settlement tie at every lag offset (no offset closes the gap), `find_amount(23460.35)` finds no matching fact. Outcome: `flag_type: requires_more_information`, client_question: *"Does the CBSB credit-card reconciliation include outlets other than Pavilion? If so, please provide the other outlets' POS payment reports for Feb 2026."* |
| §7 | Report: ties confirmed/rejected, 6 auto-explained rounding instances (count in summary), 1 client question ← x-003; coverage lists unmatched CBSB measures, unplaced aggregates, unusable counts. Flags appended to the implicated month-total records in `7_case_all_transactions.json` |

**mike-a degenerate regression:** one file, tax mode, **no `dims.period` at
all** (`period_coverage: 0.0` in the committed p2a2 output). §2 still works —
the income sheet's skipped `Total` (p3 clean-skip, measure null) is an
aggregate candidate and verifies against its expense leaves. §3's inventory
then contains one source, so no cross-file tie can instantiate: the planner
must emit `tie_instances: []` and every measure in `unmatched_measures`
(silence disallowed), §4/§5/§6 pass through empty without crashing, and §7
emits a coverage-only report. This is p4's graceful-degradation contract: a
single-file case gets intra-file arithmetic validation and an honest "nothing
to reconcile against" — never a fabricated tie.

---

## What p4 deliberately does not do (scope fence)

- **No value edits, ever** — the only writes are `recon_report.json` and
  append-only flags/edit_log on the p4 copy of case_all_transactions.
- **No auto re-categorization** — suspected p3 errors are flags routed back
  to p3 review; p4 never touches `measure`.
- **No bulk values into any prompt** — the planner sees an inventory with no
  amounts; Sub-R sees values only through scoped read-only tools.
- **No unverified edges** — LLM-proposed and heuristic-proposed derivation
  edges alike die unless arithmetic confirms them across every dim instance.
- **No catalogue growth by agents** — a relationship gap surfaces as
  unmatched_measures; humans version `input/tie_catalogue/`.
- **No posting** — p5 consumes `needs_human == 0` or explicit sign-off.

---

## Post-implementation audit — real bugs found and fixed

A rigorous pass against the real chua-a-2026-02 output (built to check for
false positives/negatives, not just "does it run") surfaced five defects in
the first implementation, all fixed and covered by regression tests:

1. **§4→§3 retry duplicated already-good ties.** A backend that re-proposes
   its whole plan on retry (the heuristic backend, and potentially a
   real LLM echoing context) would re-emit ties that were never rejected,
   and the pipeline accepted them as new — every confirmed cash_custody tie
   appeared twice in `4_tie_results.json`. Fixed by deduping replacements
   against already-kept ties by `(lhs, rhs)` signature, not by `tie_id` (a
   new proposal has a new id).
2. **§5 generated exceptions from *rejected* ties.** `walk_and_detect`
   processed every tie's mismatched instances regardless of the tie's own
   status — on chua this meant 231 of 232 exceptions (99.6%) were noise from
   three wrong-hypothesis pairings that §4 had already rejected, including
   one that got spuriously `auto_explained`. p4-spec.md §4 is explicit that
   a low score means "the pairing was wrong," not "28 genuine findings" —
   §5 now only descends into **confirmed** ties; rejected/insufficient ties
   surface once, at the tie level, in §7's coverage section.
3. **One-sided exceptions coerced `diff` to `0.0`.** A missing counterpart
   (no diff exists) was defaulted to `0.0` so the heuristic Sub-R backend's
   `find_amount(0.0)` matched any unrelated near-zero fact and marked the
   gap "explained." `Exception_.diff` is now `Optional[float]`, `None` flows
   through untouched, and both the heuristic backend and the detector
   battery treat `None` as "no diff to search for" — a one-sided exception
   now correctly reads as a data-completeness question ("was this period's
   source captured?"), not a spurious match.
4. **`unmatched_measures` never reached the coverage report.** §7 and §6's
   orchestrator both read it off `tie_results` (§4's output), but it's a §3
   (planner) field — `tie_results` never carried it. Both now take `tie_plan`
   explicitly. This silently dropped mike-a's entire coverage picture (7/7
   measures unmatched, invisible) and chua's 11.
5. **Summary `matched`/`instances_checked` mixed confirmed and rejected
   ties.** A rejected tie's 27 mismatches were counted as "checked" in the
   headline stats, diluting the true match rate of the ties that actually
   hold (55/142 ≈ 39% before the fix, vs. the real 55/55 = 100% among
   confirmed ties). Scoped to confirmed ties only.

Net effect on chua-a-2026-02 (`backend="heuristic"`): `needs_human` went from
231 (mostly noise) to 1 (a genuine one-sided gap on 2026-02-01 where
Payment-Analysis has no cash figure at all); `auto_explained` from 1 (a false
match) to 0; coverage now correctly lists 11 unmatched measures, 210 unplaced
aggregate candidates, and the three rejected/five insufficient tie_ids by
name. The two genuinely confirmed ties (`clearing.cash` from both
Payment-Analysis and Sales-Summary tying to `cash_on_hand.receipts`, 27/27
and 28/28) were independently verified by hand against the raw values and
are real — Payment-Analysis and Sales-Summary report *identical* cash
figures on every overlapping day, so both ties are non-spurious, if
partially redundant. The three rejected ties are also real findings, not
engine bugs: Sales-Summary's `clearing.*` measures roughly double-count
Payment-Analysis's (a p3 categorization artifact, not a p4 defect — Sales-
Summary's payment-method columns were categorized under the same canonical
measures as Payment-Analysis's own tender columns), and CBSB's `clearing.cash`
disagrees with `cash_on_hand.receipts` by a consistent ~$1,000–3,000/day
(0/28 exact matches) — a genuinely wrong pairing the engine correctly killed
rather than forcing.

A sixth, non-bug contract clarification: the harness originally required
`flag_description` to be `null` exactly when `flag_type` is `null` — copied
from p3's convention — but Sub-R's own heuristic backend legitimately wants
to explain *why* something resolved (`resolution: "explained"`, `flag_type:
null`, but a non-null description of the explanation). The rule is now
one-directional: `flag_description` is *required* when `flag_type` is set,
never *forbidden* when it's null.

---

## Edge cases (test fixtures)

To be covered by `backend/p4-reconciliation/tests/test_pipeline.py`
(`backend="heuristic"` / `agent_fn`, no API key — p3's keyless discipline):

- [ ] Null-valued record → fact kept, `usable: false`, excluded from §2 sums / §4 alignment / §5 detectors
- [ ] Unresolved p3 flag → `usable: false (p3_flag:*)`, surfaces in §7 coverage
- [ ] Non-null non-numeric value on a monetary measure → §1 fails loud
- [ ] Out-of-period fact → kept, `in_period: false`, no tie instance and no exception generated from it
- [ ] Heuristic edge verifies 28/28 → kept, `origin: "verified_inference"`; same edge with one bad instance → dropped into `rejected_edges`
- [ ] LLM-proposed edge failing verification → dropped identically (origin grants no trust)
- [ ] `balance_roll` day-link at period boundary → no false one_sided on the first `bf`
- [ ] Aggregate candidate verifying nothing → `unplaced`, reaches §7 coverage
- [ ] Planner references unknown measure / source, or `align_on` dim missing on one side (incl. null-outlet CBSB) → static validation error, one re-prompt, then dropped and logged
- [ ] Planner omits a measure from both instances and unmatched → validation error (silence disallowed)
- [ ] Wrong pairing scores < 0.8 → rejected → re-planned once → second rejection final
- [ ] `checked < 3` → `insufficient`, coverage-bound, never re-planned
- [ ] `cash_rounding` instance → `within_tolerance` with `explained_by` recorded
- [ ] `lag_window` picks best offset, offset recorded
- [ ] Descent prunes matching subtrees; isolates the minimal divergent leaf set
- [ ] Exactly one high-confidence detector hit → `auto_explained`, skips §6
- [ ] Zero or multiple detector hits → `needs_interpretation`, clustered by (tie_id, signature)
- [ ] Sub-R outcome keyed outside its dispatched cluster → rejected with specific error, re-prompted
- [ ] Sub-R `client_question` present without `requires_more_information` (and inverse) → validation error
- [ ] Sub-R `evidence` citing a tool call the harness never executed → validation error
- [ ] Turn cap hit → leftovers force-flagged `other`, ledger closes, run persists
- [ ] §7 write-backs: p3's `6_case_all_transactions.json` byte-identical after a full p4 run; appends land only in `p4/7_case_all_transactions.json` with attributed edit_log
- [ ] mike-a single-file case → empty tie plan with full unmatched_measures, empty §4/§5/§6, coverage-only report, no crash
- [ ] chua golden (post review-complete precondition): cash_custody 28/28 confirmed, completeness 22 match + 6 cash_rounding, CBSB settlement exception → one client question
