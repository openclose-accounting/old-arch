# p4 — Reconciliation

## Table of Contents

- [Purpose](#purpose)
- [Output Files](#output-files)
- [Position in the pipeline](#position-in-the-pipeline)
- [§0 — Upstream Contract (inputs into p4)](#0--upstream-contract-inputs-into-p4)
- [§1 — Fact Table Assembly](#1--fact-table-assembly)
- [§2 — Derivation Graph Builder](#2--derivation-graph-builder)
- [§3 — Tie Planning (LLM: Recon Planner)](#3--tie-planning-llm-recon-planner)
- [§4 — Tie Confirmation](#4--tie-confirmation)
- [§5 — Backward Walk + Discrepancy Detectors](#5--backward-walk--discrepancy-detectors)
- [§6 — Sub-R: Exception Interpretation (LLM)](#6--sub-r-exception-interpretation-llm)
- [§7 — Operator → `recon_report.json`](#7--operator--recon_reportjson)
- [Seam check — do the sections gel?](#seam-check--do-the-sections-gel)
- [Interface](#interface)
- [Build sequence](#build-sequence)
- [Non-goals](#non-goals)
- [Open questions](#open-questions)

---

## Purpose

Given one **case** whose transactions p3 has categorized (canonical measures +
dimensions in `case_all_transactions.json`), verify that the numbers across the case's files
agree, isolate exactly where they don't, explain what each discrepancy is, and
produce the client questions a human accountant would ask. p4 runs **after**
categorization (p3) because categorization is what gives differently-labeled
data a common key to compare on (`CASHIER (RM)` → `cash_on_hand.receipts`,
`CASH-Cash` → `clearing.cash` — two measures a tie can now relate).

**Design principle (inherited from p1's trust boundary, extended):**

```
LLM  →  proposes structure and interprets residuals   (judgment)
Code →  verifies every proposal numerically, computes every comparison (arithmetic)

No LLM-proposed relationship is ever trusted until it survives verification
against the actual values. The numbers vote.
```

There are exactly **two LLM roles** in p4, both narrow:

| LLM role | Section | Runs | Sees values? |
|---|---|---|---|
| Recon Planner | §3 | once per case | No — measure inventory only |
| Sub-R (exception interpreter, `R-n`) | §6 | once per exception cluster | Only via read-only deterministic tools, scoped to its cluster |

Everything else is pure code. (§2 has an optional verify-gated LLM proposer for
sheets without formulas — its output is discarded unless arithmetic confirms it.)

---

## Output Files

Every stage persists its output to disk — same convention as p2a2 and p3: file
`N_*` is section `§N`'s output, and every LLM call (Recon Planner, Sub-R) gets
its own `runs/` folder with raw wire-level `llm_in`/`llm_out` capture. Path
root: `cases/<case_id>/p4/`.

| File | From | Contents |
|---|---|---|
| `0_tie_catalogue.json` (input, not generated) | §3 config | the standard-relationship library — static, versioned, checked in (not yet given a concrete dummy fixture; see open questions) |
| `1_fact_table.json` | §1 | the joined, valued, dimensioned fact table — every later section's sole read source |
| `2_derivation_graph_<source_file_name>.json` | §2 | one per source file — formula/heuristic/LLM-proposed edges, all arithmetic-verified before being kept |
| `3_run/1_dispatch.json` | §3 | the single Recon Planner session's dispatch packet (measure inventory + catalogue + case context) |
| `3_run/2_transcript.json` | §3 | append-only, one entry per turn (planner runs once, plus at most one re-prompt on invalid instances) |
| `3_run/2.1_llm_in.json` | §3 | raw wire-level prompt sent to the Recon Planner, one entry per turn |
| `3_run/2.2_llm_out.json` | §3 | raw completion received from the Recon Planner, one entry per turn, before static validation |
| `3_tie_plan.json` | §3 | validated tie instances + `unmatched_measures` — the final §3 output |
| `4_tie_results.json` | §4 | every tie instance executed and scored, confirmed/rejected/insufficient |
| `5_exceptions.json` | §5 | isolated leaf-level discrepancies + detector hits + clusters |
| `6_runs/R-n/1_dispatch.json` | §6 | one per Sub-R session (one per exception cluster) — the dispatch packet that session received |
| `6_runs/R-n/2_transcript.json` | §6 | append-only, one entry per turn: input exception_ids, reprompt_reason, parsed outcome |
| `6_runs/R-n/2.1_llm_in.json` | §6 | raw wire-level prompt sent to Sub-R, one entry per turn |
| `6_runs/R-n/2.2_llm_out.json` | §6 | raw completion received from Sub-R, one entry per turn, before validation |
| `6_runs/R-n/3_report.json` | §6 | mechanical coverage report for that session (resolved/flagged/escalated counts) |
| `6_outcome_maps.json` | §6 | aggregated validated outcome maps across all R-n sessions in the case |
| `7_recon_report.json` | §7 | **final** — the case's reconciliation result: ties, exceptions, client questions, coverage gaps; consumed by human review and p5 |

---

## Position in the pipeline

```
p1 (per file)    p2a2 (per case)                       p3 (categorization)          p4 (this spec)   p5
.xlsx → values → case_all_transactions / formula_edges →  measures filled in      →  reconciliation → posting
 + provenance    / case_shape (ids, dims, values,          case_all_transactions,                     (QBO/Xero/
 + formulas      folded)                                  reviewed                                    Drake)
```

### p4 overall flow

```
 p3: case_all_transactions.json (final)
                       ┌───────────────────────────────────────────────────────┐
                       │ §1 Fact Table Assembly            (code)              │
                       └──────────────┬────────────────────────────────────────┘
                                      │ fact_table.json
                       ┌──────────────▼─────────────────────────────────────────┐
                       │ §2 Derivation Graph Builder       (code, LLM assist    │
                       │                                    verify-gated)       │
                       └──────────────┬─────────────────────────────────────────┘
                                      │ derivation_graph.json (per source)
                       ┌──────────────▼─────────────────────────────────────────┐
                       │ §3 Tie Planning                   (LLM: Recon Planner) │
                       └──────────────┬─────────────────────────────────────────┘
                                      │ tie_plan.json
                       ┌──────────────▼─────────────────────────────────────────┐
                       │ §4 Tie Confirmation               (code)               │◀─┐
                       └──────────────┬──────────────────────────────┬──────────┘  │ rejected ties,
                                      │ tie_results.json             └─────────────┘ one retry max
                       ┌──────────────▼─────────────────────────────────────────┐
                       │ §5 Backward Walk + Detectors      (code)               │
                       └──────────────┬─────────────────────────────────────────┘
                                      │ exceptions.json
                       ┌──────────────▼─────────────────────────────────────────┐
                       │ §6 Sub-R Exception Interpretation (LLM, p3 harness)    │
                       └──────────────┬─────────────────────────────────────────┘
                                      │ resolutions (per cluster)
                       ┌──────────────▼─────────────────────────────────────────┐
                       │ §7 Operator → recon_report.json   (code, sole writer)  │
                       └──────────────┬─────────────────────────────────────────┘
                                      ▼
                        recon_report.json  +  case_all_transactions flag write-backs
                        (human review UI / client questions)
```

---

## §0 — Upstream Contract (inputs into p4)

### What this section is about

The exact artifacts p4 consumes, and the specific fields of the p3 → p4 seam.
Everything here is produced by p1/p3 as specced — p4 invents no upstream
requirements.

### Why it is needed

p4's entire keying system (what compares against what) rides on fields p3
writes. Declaring the seam field-by-field is what makes the two specs
verifiable against each other (see p3-spec's "Seam to p4" check — the two
tables must always agree).

### Inputs

| Artifact | From | p4 uses it for |
|---|---|---|
| `case.json` | p2a2 §0 (user/intake, owned by p2a2 from here on) | case identity, period bounds, outlets, notes |
| `case_all_transactions.json` (final, review-complete) | p3 §6 | transaction_id ↔ source path ↔ measure ↔ dims ↔ pattern_id ↔ value + value_formatted + source_cell + number_format |
| `formula_edges.json` | p2a2 §3 | derivation edges already parsed from formula text and resolved to transaction_ids |
| `case_shape.json` | p2a2 §5 | label tree for the §2 LLM proposer (labels only, no values) |
| `tie_catalogue.json` | static config (this spec, §3) | the standard-relationship library |

### Fields relied on from `case_all_transactions.json` (the p2a2 / p3 seam, exact)

| Field | Written by | p4 usage |
|---|---|---|
| `transaction_id` | p2a2 §1 | identity everywhere; exceptions point back to these |
| `source_file_name`, `source_tab`, `source_infile_path` | p2a2 §1 | provenance only |
| `measure` | p3 §4/§6 | what ties key on; null = deliberate skip (aggregate candidates for §2) |
| `dims.period` / `dims.grain` / `dims.outlet` | p2a2 §2 | what comparisons align on |
| `flag_type` | p3 §4/§6 | non-null (unresolved) → fact tagged `usable: false` |
| `pattern_id` | p2a2 §4 | reporting convenience (exceptions grouped back to reviewable patterns) |
| `value`, `value_formatted`, `source_cell`, `number_format` | p2a2 §3 | values and formatting for fact table assembly; harness controls what reaches agents |

**Gel check:** this table must stay in lockstep with p2a2-spec §5's consumer
map and p3-spec §0's field table. p4 reads nothing p2a2 or p3 does not write.

---

## §1 — Fact Table Assembly

### What this section is about

Join the case's artifacts into **one flat table of valued, dimensioned,
measure-labeled facts** — the single dataset every later section reads. One row
per transaction: *what is it (measure), when/where is it (dims), how much is it
(value), where did it come from (provenance)*.

### Why it is needed

All transaction data lives in `case_all_transactions.json` — identity, provenance, values,
measures, dims, and flags — assembled once by p2a2 and categorized by p3.
p4's job here is not a join but a selection: extract the records p4 needs to
work with and tag their roles in the derivation graph. The rule that *agents
never see the full value set* is enforced by the harness when building prompts:
the fact table is readable only by deterministic code and scoped tools (§6),
never dumped into a prompt.

### Architecture

Pure code. A selection and role-tagging pass.

```
case.json ──────────────────────────┐
case_all_transactions.json (final) ─┴─▶ [ for each record: tag node_role = null,  ]  ─▶ fact_table.json
                                         [ tag usable from p3 flag state,          ]
                                         [ copy measure, dims, pattern_id, values  ]
                                         [ fail loud on: non-numeric value where   ]
                                         [   measure kind is monetary               ]
```

Steps:

1. Load `case.json`; load `case_all_transactions.json`.
2. For each case_all_transactions record, copy all fields: provenance, values, measure,
   dims, pattern_id, flags. Tags inherited from p2a2/p3 remain read-only.
3. Copy `measure`, `dims`, `pattern_id` from the record. Records with
   `measure: null` and no flag (p3 deliberate skips — computed totals) are
   **kept**: they are §2's aggregate candidates. Records with an unresolved p3
   flag are kept but tagged `usable: false`.
4. Emit `fact_table.json` + assembly stats (counts per source × measure).

### Input fields

Exactly the §0 artifacts.

### Output: `fact_table.json`

```json
{
  "case_id": "chua-a-2026-02",
  "facts": [
    {
      "transaction_id": "t-4f8a01",
      "source_file_name": "chua-a-Sales-Payment-Analysis-Feb'26.xlsx",
      "source_tab": "Sheet1",
      "source_infile_path": "TENDER.2026-02-01.CASH.Local_Tender",
      "measure": "clearing.cash",
      "dims": { "period": "2026-02-01", "grain": "day", "outlet": "PAV" },
      "pattern_id": "p-a203",
      "value": 280.2,
      "usable": true,
      "node_role": null
    }
  ],
  "stats": { "facts": 2114, "unusable": 3, "sources": 4 }
}
```

| Field | Type | Notes |
|---|---|---|
| `transaction_id` | string | from p2a2 §1 via p3 — never re-minted |
| `measure` | string \| null | registry path; null = uncategorized total (aggregate candidate) |
| `dims` | object | copied verbatim from case_all_transactions |
| `value` | number | verbatim from case_all_transactions `value` field — never computed |
| `usable` | bool | false when an unresolved p3 flag exists |
| `node_role` | null here | **filled by §2** (`"leaf"` \| `"aggregate"`) — the one field a later section writes back |

**Gel check:** `fact_table.json` is the sole value source for §2, §4, §5, and
§6's tools. §2 fills its `node_role` field in place (one writer, one field).

**Persisted as:** `cases/<case_id>/p4/1_fact_table.json`.

---

## §2 — Derivation Graph Builder

### What this section is about

Per source file: discover **what adds up to what inside that file** ("the 8
tender columns sum to the Total column", "BAL B/F + receipts − deposits = BAL
C/F") and record it as a tree — leaves at the bottom, totals above them, the
file's end-figures (monthly totals, closing balances) as roots.

### Why it is needed

Two consumers: (a) §5's backward walk needs the tree to check one root instead
of N leaves and to descend only on mismatch — the accountant's "look at the end
sum first" trick as a data structure; (b) it validates extraction: a total that
doesn't verify against its own children flags a p1/extraction problem *before*
cross-file comparison can be confused by it. On chua's payment sheet the 8
tenders summed to the unlabeled Total column exactly 28/28 days — that column
had junk provenance, and the graph is what identifies it as a row-total.

### Architecture

Code first, LLM only as a fallback proposer, and **the LLM's proposals are
discarded unless arithmetic confirms them**.

```
fact_table (one source) ─▶ [1 formula pass: ingest p2a2's formula_edges.json   ]
formula_edges.json ──────▶ [  for this source — already parsed, already        ]
 (p2a2 §3)                 [  resolved to transaction_ids; origin="formula"     ]
                           [2 heuristic pass: label patterns (Total/TOTAL/BAL) ]
                           [  + adjacency → candidate edges                    ]
                           [3 LLM proposer (only for still-unplaced aggregate  ]
case_shape.json ─────────▶ [  candidates): labels in, candidate edges out      ]
 (p2a2 §5)                 [4 VERIFY every candidate edge: |Σ children − parent|]
                           [  ≤ tolerance, across ALL dim instances of the     ]
                           [  pattern. Fail → edge dropped (LLM or heuristic   ]
                           [  alike). Pass → edge kept, origin recorded        ]
                           [5 tag node_role leaf/aggregate; find roots         ]
                                        │
                                        ▼
                              derivation_graph.json (per source)
```

Steps:

1. **Formula pass.** Filter `formula_edges.json` (p2a2 §3 — cell refs already
   parsed, including ranges and nested brackets, and already resolved to
   transaction_ids via provenance) down to this source file's edges; carry
   them through unchanged with `origin: "formula"`. p4 does no formula parsing
   of its own — a formula *is* the exact relationship, and p2a2 extracted it
   once for every consumer, p4 included.
2. **Heuristic pass.** For aggregate candidates without formulas (facts with
   `measure: null`, labels matching total/balance patterns, or `Total`-suffixed
   paths): propose children = the sibling facts in the same shape group / same
   dim instance.
3. **LLM proposer (optional, only for what steps 1–2 left unplaced).**
   - **When:** an aggregate candidate has no verified edge after steps 1–2.
   - **Input fields:** `{ source_file_name, shape_slice (from case_shape.json, labels only, no values), unplaced: [source_infile_path], already_verified_edges: [{parent_path, child_paths}] }`
   - **Output fields:** `{ proposed_edges: [{ parent_path, child_paths, op: "sum" | "balance_roll", rationale }] }`
   - The proposer never sees values and its output is *only* a candidate list
     for step 4.
4. **Verification (the gate).** For every candidate edge from any pass: evaluate
   `|Σ children − parent| ≤ tolerance` (default 0.01) for **every** dim instance
   the pattern covers (e.g. all 28 days). Any instance fails → the edge is
   dropped and logged in `rejected_edges`. All pass → kept with `residual: max
   observed`.
5. **Roles & roots.** Facts that are parents → `node_role: "aggregate"` (written
   back into fact_table); the rest → `"leaf"`. Nodes with no parent →
   `roots`. Aggregate candidates that verified nothing → `unplaced` (a data-quality
   signal, surfaced in §7's coverage report).

### Input fields

`fact_table.json` (one source's facts), `formula_edges.json` (p2a2, filtered
to this source), `case_shape.json` (p2a2, LLM proposer only).

### Output: `derivation_graph.json` (one per source file)

```json
{
  "source_file_name": "chua-a-Sales-Payment-Analysis-Feb'26.xlsx",
  "edges": [
    {
      "parent": "t-total-0201",
      "children": ["t-amex-0201","t-cash-0201","t-master-0201","t-mydebit-0201",
                   "t-online-0201","t-tng-0201","t-visa-0201","t-cv50-0201"],
      "op": "sum",
      "origin": "verified_inference",
      "verified": true,
      "residual": 0.0
    }
  ],
  "roots": ["t-month-total"],
  "unplaced": [{ "transaction_id": "t-9xk2", "reason": "no candidate edge verified" }],
  "rejected_edges": [{ "parent_path": "...", "child_paths": ["..."], "origin": "llm", "max_residual": 132.4 }]
}
```

| Field | Type | Notes |
|---|---|---|
| `edges[].op` | `"sum"` \| `"balance_roll"` | balance_roll: `cf = bf + Σin − Σout`, also links `bf[d+1] = cf[d]` |
| `edges[].origin` | `"formula" \| "verified_inference"` | verified_inference covers heuristic and LLM proposals — both had to pass step 4 |
| `edges[].residual` | number | max \|Σ−parent\| observed across instances |
| `unplaced` | array | aggregates that verified nothing → coverage report |

**Gel check:** §5 walks these edges top-down; `node_role` written back into
fact_table is what §3's inventory uses to exclude aggregates from double-count
(§3 sums leaves only).

**Persisted as:** `cases/<case_id>/p4/2_derivation_graph_<source_file_name>.json`
(one file per source file).

---

## §3 — Tie Planning (LLM: Recon Planner)

### What this section is about

Decide **what should equal what *across* sources** — the cross-file counterpart
to §2. Output is a list of concrete, testable equations ("payment-analysis
`clearing.cash` per day = cash-in-hand `cash_on_hand.receipts` per day, exact"),
instantiated from a hand-curated catalogue of standard accounting relationships.

### Why it is needed

This is the answer to "how does the system know which data to reconcile when
names and shapes differ." The knowledge of *what ties in accounting* is generic
and small (cash custody, completeness, settlement, balance rolls) — it's encoded
once in the **tie catalogue**, written over canonical measures, never over
client labels (p3 already absorbed the label diversity). What's client-specific
— *which of this client's sources carry which side of each tie* — is a judgment
call, so an LLM makes it. But its proposals are only proposals: §4 confirms
every one against the data before anything is trusted. A wrong pairing costs
one rejected tie, never a wrong conclusion.

### The Tie Catalogue (static, versioned config — not LLM-generated)

```json
{
  "catalogue_version": "1.0",
  "tie_types": [
    { "tie_type": "completeness",  "lhs": "sum(clearing.*)",            "rhs": "sales.net + sales.service_charges", "default_tolerance": "cash_rounding" },
    { "tie_type": "cash_custody",  "lhs": "clearing.cash",              "rhs": "cash_on_hand.receipts",             "default_tolerance": "exact" },
    { "tie_type": "balance_roll",  "lhs": "cash_on_hand.balance_cf",    "rhs": "next(cash_on_hand.balance_bf)",     "default_tolerance": "exact" },
    { "tie_type": "banking",       "lhs": "cash_on_hand.deposits_to_bank", "rhs": "bank.deposits.cash",             "default_tolerance": "lag_window" },
    { "tie_type": "settlement",    "lhs": "sum_period(clearing.card.X)", "rhs": "bank.settlements.card.X",          "default_tolerance": "lag_and_fee" },
    { "tie_type": "aggregation",   "lhs": "sum_period(measure@day)",     "rhs": "measure@month",                    "default_tolerance": "exact" }
  ]
}
```

Tolerance policies (deterministic, parameterized): `exact` (|diff| ≤ 0.01),
`cash_rounding` (|diff| ≤ 0.05 × cash-transaction count — Malaysian RM0.05
rounding), `lag_window` (match within ±k days, k default 3), `lag_and_fee`
(lag_window plus a fitted fee rate 0–3.5%).

### Architecture

```
fact_table ─▶ [1 build measure inventory (code): per source × measure —      ]
derivation    [  dim coverage, grain, count, node_role mix. NO VALUES.        ]
graphs ─────▶ [2 Recon Planner (LLM, one session per case):                   ]
catalogue ──▶ [  inventory + catalogue + case context in → tie instances out  ]
case.json ──▶ [3 static validation (code): measures exist, sources exist,     ]
              [  align_on dims are present on both sides, tolerance policy    ]
              [  is a known name. Invalid instance → back to planner once.    ]
                            │
                            ▼
                      tie_plan.json
```

Steps:

1. **Measure inventory (code).** For each `(source_file, measure)` pair:
   `{ dim_coverage: {period_min, period_max, grain, n_instances}, outlet, count, has_aggregates }`.
   Built from fact_table + node_roles. Contains **no values** — the planner
   never sees amounts.
2. **Recon Planner (LLM, once per case).**
   - **When:** after §1/§2 complete, once.
   - **Input fields:**
     `{ case: {client_id, entity_type, country, period: {start, end}, mode, user_notes}, outlets: [derived — unique files[].outlet values from case.json, not a case.json field itself], measure_inventory: [as above], tie_catalogue, client_notes }`
   - **Output fields:**
     ```json
     {
       "tie_instances": [
         {
           "tie_id": "T2-001",
           "tie_type": "cash_custody",
           "lhs": { "source_file_name": "chua-a-Sales-Payment-Analysis-Feb'26.xlsx", "measure": "clearing.cash", "agg": null },
           "rhs": { "source_file_name": "chua-a-CASH-IN-HAND-REPORT-(PAV)-022026.xlsx", "measure": "cash_on_hand.receipts", "agg": null },
           "align_on": ["period", "outlet"],
           "tolerance": { "policy": "exact" },
           "rationale": "POS cash tender should equal cash physically recorded by cashier same day"
         }
       ],
       "unmatched_measures": [
         { "source_file_name": "chua-a-CREDIT-CARD-RECONCILITION-2026-CBSB.xlsx",
           "measure": "bank.settlements.card.ccard",
           "reason": "no PAV-side counterpart measure in inventory" }
       ]
     }
     ```
   - `agg`: null (row-level, aligned per dim instance) or `"sum_over_period"`
     (LHS summed to RHS's grain — used when day-grain ties to month-grain).
   - `unmatched_measures` is a **required** output — measures the planner could
     not pair. These flow directly to §7's coverage report; silence is not
     allowed.
3. **Static validation (code).** Referenced measures/sources exist in the
   inventory; `align_on` dims present on both sides; tolerance policy known.
   Violations → one re-prompt with the specific errors; still invalid → instance
   dropped and logged.
4. **Persist (code).** `cases/<case_id>/p4/3_run/`: `1_dispatch.json`;
   `2_transcript.json` (append-only, one entry per turn — the planner runs
   once, plus at most one re-prompt from step 3's validation);
   `2.1_llm_in.json` / `2.2_llm_out.json` (raw wire-level prompt and
   completion, one entry per turn, captured independently of the transcript's
   parsed view).

### Input / Output

Input: `fact_table.json`, derivation graphs, `tie_catalogue.json`, `case.json`.
Output: `tie_plan.json` = `{ tie_instances: [...], unmatched_measures: [...] }`
(fields exactly as above).
**Persisted as:** `cases/<case_id>/p4/3_run/*` (dispatch, transcript, llm
capture) + `cases/<case_id>/p4/3_tie_plan.json` (the validated final output).

**Gel check:** every field §4 needs to *execute* a tie (both sides' source +
measure + agg, align_on, tolerance) is present on each instance; §4 needs
nothing else.

---

## §4 — Tie Confirmation

### What this section is about

Execute every proposed tie instance across every shared dim value and score it.
High score → the pairing is real (its few misses are genuine findings). Low
score → the pairing was wrong (rejected, planner gets one retry). **This is
where LLM proposals become trusted facts or garbage — mechanically.**

### Why it is needed

It converts the diversity problem from "trust the LLM's semantic matching" to
"trust 28 independent data points." On chua: cash_custody confirmed 28/28,
completeness confirmed 22/28 with all six misses within the cash-rounding
tolerance, and a deliberately wrong pairing (CASH ↔ bank MBB) scores ~0/28 and
dies. Probability of a spurious confirmation across a month of dailies is nil.

### Architecture

Pure code.

```
tie_plan ───▶ [ for each tie instance:                                    ]
fact_table ─▶ [   1 resolve LHS facts, RHS facts (leaves only, usable only)]
              [   2 align on align_on dims (apply agg / lag window)        ]
              [   3 per instance: diff = LHS − RHS; status via tolerance   ]
              [   4 score = matched / checked                              ]
              [   5 classify: confirmed / rejected / insufficient          ]
              [ rejected → back to §3 planner ONCE with scores; then drop  ]
                            │
                            ▼
                      tie_results.json
```

Steps:

1. Resolve each side to facts: filter fact_table on `(source_file_name,
   measure, usable=true, node_role="leaf")`; apply `agg` if set.
2. Align: group both sides by `align_on` dim tuple. `lag_window` tolerance
   tries offsets 0, ±1…±k and keeps the best-matching offset (recorded).
   Dim tuples present on one side only → `status: "one_sided"`.
3. Per aligned instance compute `diff` and evaluate the tolerance policy →
   `match` / `mismatch` / `within_tolerance` (matched-with-explanation, e.g.
   cash_rounding — records which policy explained it).
4. `score = (match + within_tolerance) / checked`.
5. Classify: `confirmed` if `score ≥ 0.8` and `checked ≥ 3`; `rejected` if
   `score < 0.8`; `insufficient` if `checked < 3` (too little overlap to
   judge — goes to coverage report, not to the planner).
   **Retry loop:** rejected instances are returned to the §3 planner once, with
   their scores and 3 sample diffs, for re-pairing. Second rejection is final.

### Input / Output

Input: `tie_plan.json` + `fact_table.json`.
Output: `tie_results.json`:

```json
{
  "ties": [
    {
      "tie_id": "T2-001", "tie_type": "cash_custody", "status": "confirmed",
      "checked": 28, "matched": 28, "within_tolerance": 0, "mismatched": 0, "one_sided": 0,
      "score": 1.0, "lag_offset": 0,
      "instances": [
        { "dims": { "period": "2026-02-01", "outlet": "PAV" },
          "lhs_value": 280.2, "rhs_value": 280.2, "diff": 0.0,
          "status": "match", "explained_by": null,
          "lhs_ids": ["t-cash-0201"], "rhs_ids": ["t-cih-0201"] }
      ]
    },
    {
      "tie_id": "T1-001", "tie_type": "completeness", "status": "confirmed",
      "checked": 28, "matched": 22, "within_tolerance": 6, "mismatched": 0,
      "score": 1.0,
      "instances": [
        { "dims": { "period": "2026-02-11", "outlet": "PAV" },
          "lhs_value": 2183.80, "rhs_value": 2183.84, "diff": -0.04,
          "status": "within_tolerance", "explained_by": "cash_rounding",
          "lhs_ids": ["…8 tender ids…"], "rhs_ids": ["t-ns-0211","t-ch-0211"] }
      ]
    },
    { "tie_id": "T5-002", "status": "rejected", "checked": 28, "score": 0.0,
      "retry": "re-planned once, rejected again", "instances": [] }
  ]
}
```

Every instance carries `lhs_ids` / `rhs_ids` — the transaction_ids behind each
side. **Gel check:** §5 starts from `instances[].status == "mismatch"` (and
`one_sided`), and needs exactly `dims`, `diff`, `lhs_ids`, `rhs_ids` — all
present.

**Persisted as:** `cases/<case_id>/p4/4_tie_results.json`.

---

## §5 — Backward Walk + Discrepancy Detectors

### What this section is about

For each mismatched tie instance: use §2's derivation graphs to descend from
the mismatched aggregate to the exact leaf transactions that diverge, then run
a battery of deterministic accountant-heuristics that explain the most common
causes without any LLM.

### Why it is needed

A mismatch at month grain ("Feb card settlements off by RM4,211") is
uninvestigable; the same mismatch isolated to "Feb-17, VISA, diff = 300.00,
which exactly equals leaf t-visa-0217's sibling voucher entry" is nearly
self-explaining. Descent is a tree property (the accountant's backwards trick:
matching parent ⇒ skip whole subtree), and the classic causes — rounding,
transposition, single missing entry, duplicate, timing lag — are all
*computable*. The LLM should only ever see what survives this.

### Architecture

Pure code.

```
mismatched instances ─▶ [1 for aggregated ties: re-run comparison one graph  ]
derivation graphs ────▶ [  level down (children of the mismatched aggregate),]
fact_table ───────────▶ [  recurse until divergent leaves isolated           ]
                        [2 detector battery on each isolated diff:           ]
                        [   single_amount / transposition / duplicate_sign / ]
                        [   lag_shift / subset_sum / fee_fit / rounding      ]
                        [3 auto-explain policy → status                      ]
                        [4 cluster surviving exceptions by (tie_id, cause    ]
                        [  signature) for §6 dispatch                        ]
                                       │
                                       ▼
                                exceptions.json
```

Steps:

1. **Descent.** If the mismatched instance compared aggregates (e.g. month
   totals), replace each side with its graph children and re-compare at the
   finer grain; recurse. Terminates at leaves or where a side has no children.
   Output per mismatch: the minimal set of leaf ids that diverge + the residual
   diff. If the two sides' trees don't align structurally, descent runs on each
   side independently and re-aligns on dims at each level.
2. **Detector battery** (each detector: name, hit bool, evidence string,
   confidence high/medium/low):

   | Detector | Fires when | Example evidence |
   |---|---|---|
   | `rounding` | \|diff\| ≤ policy bound | "diff 0.04 ≤ 0.05×n_cash" |
   | `single_amount` | diff equals exactly one in-scope fact's value | "diff 1478.60 = t-amex-month (AMEX Feb total)" |
   | `duplicate_sign` | diff = 2 × some in-scope value | sign error / double post |
   | `transposition` | diff divisible by 9 | digit swap |
   | `lag_shift` | re-align at ±k days closes the diff | settlement timing |
   | `subset_sum` | small subset (≤3) of one-sided facts sums to diff | missing entries |
   | `fee_fit` | rhs = lhs × (1−r), r stable across instances, 0<r≤3.5% | merchant fee |

3. **Auto-explain policy.** Exactly one high-confidence detector hit →
   `status: "auto_explained"` (logged, human-reviewable, no LLM). Zero or
   multiple hits, or medium/low confidence → `status: "needs_interpretation"`.
4. **Clustering.** Group `needs_interpretation` exceptions by `(tie_id,
   detector-signature)` — one Sub-R session per cluster, so 6 rounding-like
   leftovers don't cost 6 sessions.

### Input / Output

Input: `tie_results.json` (mismatch + one_sided instances), derivation graphs,
fact_table.
Output: `exceptions.json`:

```json
{
  "exceptions": [
    {
      "exception_id": "x-003",
      "tie_id": "T5-001",
      "dims": { "period": "2026-02", "outlet": null },
      "diff": -23460.35,
      "isolated_to": { "lhs_ids": ["t-master-month","t-visa-month","t-mydebit-month"], "rhs_ids": ["t-j18"] },
      "detector_hits": [],
      "status": "needs_interpretation",
      "cluster_id": "c-T5"
    },
    {
      "exception_id": "x-001",
      "tie_id": "T1-001",
      "dims": { "period": "2026-02-11", "outlet": "PAV" },
      "diff": -0.04,
      "isolated_to": { "lhs_ids": ["t-cash-0211"], "rhs_ids": ["t-adj-0211"] },
      "detector_hits": [{ "detector": "rounding", "confidence": "high", "evidence": "diff 0.04 ≤ 0.05 × 4 cash txns" }],
      "status": "auto_explained",
      "cluster_id": null
    }
  ],
  "clusters": [{ "cluster_id": "c-T5", "exception_ids": ["x-003","x-004"], "shared_signature": "one_sided settlement, no detector hit" }]
}
```

**Gel check:** §6 dispatches one Sub-R per `clusters[]` entry; each exception
carries everything Sub-R's packet needs (`dims`, `diff`, `isolated_to`,
`detector_hits`). `auto_explained` exceptions skip §6 and flow straight to §7.

**Persisted as:** `cases/<case_id>/p4/5_exceptions.json`.

---

## §6 — Sub-R: Exception Interpretation (LLM)

### What this section is about

One LLM agent session per exception cluster, wrapped in the **same harness
pattern built for p3's Sub-C** (dispatch packet → assemble → validate → cap →
completion check → persist), interpreting what each residual discrepancy
*means* and drafting the client question when a human must be asked.

### Why it is needed

What survives §5 genuinely requires judgment: "these CBSB card totals tie to
nothing in the PAV files — probably CBSB aggregates multiple outlets; ask the
client" is not computable. This is one of the product's two legitimate AI
judgment points (the other is p3 categorization). Reusing the Sub-C harness
pattern means caps, mechanical completion checks, permanent run persistence,
and Operator-only writes come for free.

### Architecture

```
clusters ─▶ Orchestrator (dumb: one Sub-R per cluster, ids R-1, R-2, …)
                │ dispatch packet
                ▼
            Sub-R Harness (p3 harness reused: assemble / validate /
                cap / completion-check against exception ledger / persist)
                │ session
                ▼
            Sub-R agent ──read-only tools──▶ [ get_tie_results(tie_id)      ]
                │                            [ drill(transaction_id)        ]
                │                            [ find_amount(x, tol, scope)   ]
                │                            [ compare(lhsspec, rhsspec)    ]
                ▼                            [ get_fact(transaction_id)     ]
            flat outcome map (one entry per exception_id)
                │
                ▼
            §7 Operator (sole writer)
```

Steps:

1. **Dispatch.** One packet per cluster:
   ```json
   {
     "sub_agent_id": "R-1",
     "case": { "client_id": "chua-a", "entity_type": "...", "country": "Malaysia",
               "period": { "start": "2026-02-01", "end": "2026-02-28" },
               "user_notes": [] },
     "outlets": ["PAV"],
     "cluster": { "cluster_id": "c-T5", "exceptions": [ …full exception objects from §5… ] },
     "tie_context": { …the confirmed/rejected tie summaries for the ties involved… },
     "coverage_context": { "unmatched_measures": [ …from §3… ] }
   }
   ```
2. **Tools (all deterministic, all read-only, all scoped to the case):**

   | Tool | Input fields | Output fields |
   |---|---|---|
   | `get_tie_results` | `tie_id` | tie summary + instances (values included — scoped) |
   | `drill` | `transaction_id` | graph children with `{id, path, value, dims}` |
   | `find_amount` | `amount, tolerance, dims_scope` | facts with matching value |
   | `compare` | `{source,measure,agg} × 2, align_on` | aligned diffs (ad-hoc tie run) |
   | `get_fact` | `transaction_id` | full fact row |

   This is how Sub-R sees values: only through scoped lookups, never a bulk dump.
3. **Outcome.** Sub-R returns one flat map, one uniform object per exception_id
   (same shape discipline as Sub-C's):
   ```json
   {
     "x-003": {
       "resolution": null,
       "flag_type": "requires_more_information",
       "flag_description": "CBSB card totals exceed PAV POS card totals by RM23,460; CBSB likely aggregates multiple outlets",
       "client_question": "Does the CBSB credit-card reconciliation include outlets other than Pavilion? If so, please provide the other outlets' POS payment reports for Feb 2026.",
       "evidence": ["compare(clearing.card.* PAV vs bank.settlements.* CBSB): no lag offset closes gap", "find_amount(23460.35): no match"]
     }
   }
   ```
   Field contract: `resolution` (`"explained"` \| null) with `flag_type` null
   exactly when resolution is `"explained"`; `flag_type ∈ {conflict,
   requires_more_information, other}` otherwise (same vocabulary as p3);
   `client_question` non-null only for `requires_more_information`; `evidence`
   = tool-call references the harness validates actually occurred.
4. **Harness mechanics (same pattern as p3 §3's Sub-C harness):** completion
   check = every exception_id in the cluster has a terminal outcome, re-prompt
   with exactly the missing ids; step/turn cap force-flags leftovers as
   `flag_type: "other"`; full run persisted under
   `cases/<case_id>/p4/6_runs/R-n/`: `1_dispatch.json`; `2_transcript.json`
   (append-only, one entry per turn: input exception_ids, reprompt_reason,
   parsed outcome); `2.1_llm_in.json` / `2.2_llm_out.json` (raw wire-level
   prompt and completion, one entry per turn, captured independently of the
   transcript's parsed view); `3_report.json` (mechanical coverage report).

### Input / Output

Input: `exceptions.json` clusters + tie_results + coverage context.
Output: per-cluster outcome maps (validated by the harness), consumed only by §7.
**Persisted as:** `cases/<case_id>/p4/6_runs/R-n/*` (per session) +
`cases/<case_id>/p4/6_outcome_maps.json` (aggregated across all sessions).

**Gel check:** outcome keys are exception_ids from §5 — the harness rejects any
key not in the dispatched cluster (same scope-validation pattern as Sub-C).

---

## §7 — Operator → `recon_report.json`

### What this section is about

The single deterministic writer that merges everything — tie results, auto-
explained exceptions, Sub-R resolutions, coverage gaps — into the case's final
artifact, and appends flags to `case_all_transactions` records implicated by exceptions.

### Why it is needed

Same reason p3 has one: agents propose, one deterministic component commits.
Immutability principle: values are never edited; the only writes are (a) the
new `recon_report.json` and (b) append-only flag/edit_log entries on case_all_transactions
records.

### Architecture

```
tie_results + exceptions(auto) + Sub-R outcomes + coverage ─▶ [ merge ]
                                                              [ write recon_report.json ]
                                                              [ for each exception implicating
                                                                transaction_ids: append flag +
                                                                edit_log {"by":"agent:R-n"} to
                                                                case_all_transactions records ]
```

Steps:

1. Merge each exception with its resolution (auto_explained → resolution
   `"explained"`, explained_by = detector).
2. Collect all `client_question`s into one deduplicated list.
3. Build coverage section: §3 `unmatched_measures`, §4 `insufficient`/final-
   rejected ties, §2 `unplaced` aggregates, §1 `unusable` facts.
4. Write `recon_report.json`; append `flag_type`/`flag_description`/`edit_log`
   to implicated case_all_transactions records (never touching values — case_all_transactions has none —
   and never re-categorizing: a suspected mis-categorization is a flag routed
   back to p3 review, not an edit).

### Output: `recon_report.json` (final)

```json
{
  "case_id": "chua-a-2026-02",
  "status": "recon_complete",
  "summary": { "ties_confirmed": 4, "ties_rejected": 1, "instances_checked": 96,
               "matched": 84, "auto_explained": 6, "needs_human": 2 },
  "ties": [ …§4 tie summaries (without full instance arrays)… ],
  "exceptions": [ …§5 exceptions merged with resolutions… ],
  "client_questions": [ { "question": "...", "from_exceptions": ["x-003"] } ],
  "coverage": { "unmatched_measures": [...], "unplaced_aggregates": [...], "insufficient_ties": [...] },
  "edit_log": [{ "by": "operator:p4", "at": "2026-07-11T…" }]
}
```

Consumed by: human review UI (accept/override each exception, send client
questions), and p5 gates posting on `needs_human == 0` or explicit human
sign-off.

**Persisted as:** `cases/<case_id>/p4/7_recon_report.json`.

---

## Seam check — do the sections gel?

| Producer | Artifact | Consumer(s) | Consumed fields |
|---|---|---|---|
| §0 upstream | case.json (p2a2), case_all_transactions.json (p3 final, with values merged), formula_edges.json (p2a2), case_shape.json (p2a2), tie_catalogue | §1 (§2 reads formula_edges/case_shape; §3 reads catalogue) | per §0 tables |
| §1 | `fact_table.json` | §2, §3 (inventory), §4 (values), §5, §6 (via tools) | every field; §2 writes back `node_role` |
| §2 | `derivation_graph.json` × N | §3 (aggregate exclusion), §5 (descent), §6 (`drill`) | edges, roots, node_role |
| §3 | `tie_plan.json` | §4 | tie_instances (all fields); unmatched_measures → §7 |
| §4 | `tie_results.json` | §5 (mismatch/one_sided instances), §6 (`get_tie_results`), §7 (summaries) | instances.dims/diff/lhs_ids/rhs_ids/status |
| §5 | `exceptions.json` | §6 (needs_interpretation clusters), §7 (auto_explained) | full exception objects |
| §6 | outcome maps | §7 only | keyed by §5's exception_ids |
| §7 | `recon_report.json` + case_all_transactions flags | human review, p5 | — |

Two deliberate loops, both bounded: §4→§3 (rejected ties re-planned **once**),
and the §6 harness's internal re-prompt loop (capped, same pattern as p3 §3's
Sub-C harness). No section reads anything its predecessors didn't emit; the
only backward write is §2 filling `node_role` in fact_table, declared in both
sections. The upstream seam is declared field-by-field in §0 and must stay in
lockstep with p2a2-spec §5's consumer map and p3-spec §0's field table.

---

## Interface

```python
def assemble_facts(case: dict, case_all_transactions: dict) -> dict                                       # §1
def build_graph(facts: dict, formula_edges: dict, case_shape: dict, llm=None) -> dict          # §2, per source
def plan_ties(facts: dict, graphs: list[dict], catalogue: dict, case: dict, llm) -> dict     # §3
def confirm_ties(plan: dict, facts: dict) -> dict                                            # §4 (calls plan_ties once on rejects)
def walk_and_detect(results: dict, graphs: list[dict], facts: dict) -> dict                  # §5
def interpret(clusters: dict, results: dict, coverage: dict, llm) -> dict                    # §6 (p3 harness reuse)
def finalize(everything...) -> dict                                                          # §7 Operator
```

## Build sequence

1. §1 fact table + §2 formula/heuristic passes (no LLM) — buildable as soon as
   p3 emits a filled case_all_transactions for chua (p2a2's `formula_edges`/`case_shape`
   are already in hand from p2a2)
2. Tie catalogue JSON + §4 executor with tolerance policies — testable with a
   hand-written tie_plan (skip §3) against chua's known results (28/28 cash
   custody, 22/28+rounding completeness)
3. §5 descent + detectors
4. §3 Recon Planner (LLM) — last of the core, because §4 makes it safe
5. §6 Sub-R on the p3 harness pattern; §7 Operator
6. §2 LLM proposer (only if real files show formula-less totals the heuristic
   pass misses)

## Non-goals

- No value edits, ever — recon reports and flags only
- No auto re-categorization — suspected p3 errors are flags routed to p3 review
- No posting — p5 consumes the report's gate
- No cross-case memory in v1
- No PDF/bank-feed ingestion — p1's job, when loaders exist

## Open questions

1. **Confirmation thresholds** (0.8 / min 3 instances) are seeded guesses —
   calibrate on real cases; monthly-grain ties may need a lower min.
2. **Auto-explain trust** — should `auto_explained` rounding hits ever reach a
   human digest, or is a count in the summary enough?
3. **Cluster granularity** — by (tie_id, signature) is a guess; one giant
   cluster per tie may starve context, per-exception may waste sessions.
4. **`tie_catalogue.json` has no dummy fixture yet** — unlike the registry
   (`input/registry/acct-1.0.json`), the tie catalogue example in §3 is still
   only prose in this spec. Should get the same treatment: a real checked-in
   file at `input/tie_catalogue/1.0.json` before §3/§4 are implemented.
