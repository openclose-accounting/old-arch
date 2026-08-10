# p2a2 — Case Prep (structure · identity · dimensions · values)

## Table of Contents

- [Purpose](#purpose)
- [Output Files](#output-files)
- [Position in the pipeline](#position-in-the-pipeline)
- [§0 — Upstream Contract (inputs into p2a2)](#0--upstream-contract-inputs-into-p2a2)
- [§1 — Record Assembly + Identity](#1--record-assembly--identity)
- [§2 — Dimension Extraction](#2--dimension-extraction)
- [§3 — Value + Formula Attachment](#3--value--formula-attachment)
- [§4 — Shape Folding](#4--shape-folding)
- [§5 — Emitted Artifact Set (the p2a2 → p3/p4 contract)](#5--emitted-artifact-set-the-p2a2--p3p4-contract)
- [Seam check — does p2a2 gel?](#seam-check--does-p2a2-gel)
- [Interface](#interface)
- [Build sequence](#build-sequence)
- [Non-goals](#non-goals)
- [Open questions](#open-questions)

---

## Purpose

The deterministic gel between p1 and p3. Given the p1 outputs of every file in
a **case** plus the case manifest, p2a2 emits the complete artifact set that p3
(categorization) and p4 (reconciliation) consume **directly** — no downstream
phase ever touches a p1 raw file again, and no downstream phase ever performs
structural work (identity, dimension parsing, folding, value joins) that code
below the agent layer can do once.

p2a2 **supersedes p2a**. What it keeps from p2a: deterministic transaction_id
minting, the no-AI rule, the labels-only shape discipline. What it drops:
`board.json` (dead — review happens at pattern grain in p3), per-file scoping
(the case is the unit of work), and the null-skeleton `position_map.json`
(replaced by `case_all_transactions.json`).

**Design principle:**

```
p2a2 contains NO LLM, NO registry, NO judgment — only restructuring.
Anything requiring meaning (label → measure) is p3.
Anything requiring agreement (source vs source) is p4.
If a step is deterministic given p1 output + the manifest alone, it belongs here.
```

There are **zero LLM roles** in p2a2.

---

## Output Files

Every stage persists its output to disk, not just the final artifact set — so
a run is auditable stage-by-stage, the same way p1's `1_fidelity.json` …
`5_llm_out.json` let you inspect each step. Path root: `cases/<case_id>/p2a2/`.

| File | From | Contents |
|---|---|---|
| `0_case.json` | §0 | the case manifest exactly as p2a2 loaded it — audit trail for which manifest version a run used |
| `1_records.json` | §1 | one record per leaf: `transaction_id` + `source_file_name`/`source_tab`/`source_infile_path` only — no dims, values, or pattern_id yet |
| `2_records_dims.json` | §2 | §1's records enriched with `dims{period,grain,outlet}`, `dim_segment_index`, `dim_flags` |
| `3_records_values.json` | §3 | §2's records enriched with `value`, `value_formatted`, `source_cell`, `number_format` |
| `3_formula_edges.json` | §3 | derivation edges parsed from formula text, resolved to transaction_ids |
| `4_folded_shape.json` | §4 | patterns computed by folding — `pattern_id` assignments, not yet stamped onto records |
| `5_case_all_transactions.json` | §5 | **final** — the full per-transaction record store handed to p3 |
| `5_folded_shape.json` | §5 | **final** — same content as `4_folded_shape.json`, under its canonical contract name |
| `5_formula_edges.json` | §5 | **final** — same content as `3_formula_edges.json`, under its canonical contract name |
| `5_case_shape.json` | §5 | **final** — labels-only tree per file/tab (see open question — build step not yet specified) |

Numbering matches section numbers throughout — file `N_*` is that section's
output, so tracing a bad value back to its origin is a matter of opening files
in order until it looks wrong.

---

## Position in the pipeline

```
p1 (per file)           p2a2 (this spec, per case)             p3                  p4               p5
.xlsx → values       →  case_all_transactions / folded_shape → categorization  →   reconciliation → posting
 + provenance           / formula_edges / case_shape            (fills measure)     (ties, walk,
 + formulas                                                                          exceptions)
```

### p2a2 overall flow

```
 case.json (manifest) ─┐
 4_clean.json × N ─────┤
 3_result.json × N ────┴─▶ ┌────────────────────────────────────────────┐
                           │ §1 Record Assembly + Identity     (code)   │
                           └──────────────┬─────────────────────────────┘
                                          │ records (ids + provenance)
                           ┌──────────────▼─────────────────────────────┐
                           │ §2 Dimension Extraction           (code)   │
                           └──────────────┬─────────────────────────────┘
                                          │ records + dims
                           ┌──────────────▼─────────────────────────────┐
                           │ §3 Value + Formula Attachment     (code)   │
                           └──────────────┬─────────────────────────────┘
                                          │ merged into case_all_transactions + formula_edges
                           ┌──────────────▼─────────────────────────────┐
                           │ §4 Shape Folding                  (code)   │
                           └──────────────┬─────────────────────────────┘
                                          ▼
        case_all_transactions.json · folded_shape.json · formula_edges.json ·
        case_shape.json                                ──▶  p3 / p4
```

---

## §0 — Upstream Contract (inputs into p2a2)

### What this section is about

The exact inputs: p1's per-file outputs and the case manifest. The manifest
moves here — p2a2 is the first case-scoped phase, so the case's definition is
its input, not p3's.

### Why it is needed

p2a2 is where per-file artifacts become one case. Everything it needs must
exist per file (p1) or be declared by the human opening the case (manifest).

### Inputs

| Artifact | From | Exists? | p2a2 uses it for |
|---|---|---|---|
| `case.json` | user / intake — **owned by p2a2 from now on** | new | file set, per-file outlet tags, period bounds, client identity |
| `4_clean.json` (per file) | p1 | yes | label tree + values |
| `3_result.json` (per file) | p1 | yes | `source_cell` per value, formula text per cell |

### `case.json` field contract

```json
{
  "case_id": "chua-a-2026-02",
  "client_id": "chua-a",
  "entity_type": "sdn_bhd",
  "country": "Malaysia",
  "period": { "start": "2026-02-01", "end": "2026-02-28" },
  "mode": "accounting",
  "registry_version": "acct-1.0",
  "files": [
    { "file": "chua-a-Sales-Summary-Feb'26.xlsx",            "outlet": "PAV" },
    { "file": "chua-a-Sales-Payment-Analysis-Feb'26.xlsx",   "outlet": "PAV" },
    { "file": "chua-a-CASH-IN-HAND-REPORT-(PAV)-022026.xlsx", "outlet": "PAV" },
    { "file": "chua-a-CREDIT-CARD-RECONCILITION-2026-CBSB.xlsx", "outlet": null }
  ],
  "client_notes": [ { "note_id": "n-001", "applies_to": null, "info": "...", "source": "intake", "created_at": "..." } ],
  "user_notes": [ "..." ]
}
```

| Field | Type | Notes |
|---|---|---|
| `mode` / `registry_version` | string | **passed through untouched** — consumed by p3, carried so p3's only inputs are p2a2 artifacts + registry |
| `country` | string | client jurisdiction — passed through untouched; consumed by p3/p4 agent packets for jurisdiction-specific context (e.g. Malaysian RM0.05 cash rounding, SST/GST vocabulary) |
| `files[].outlet` | string \| null | null = unknown → outlet dim stays null, counted in stats |
| `period` | {start, end} \| null | **OPTIONAL** (`case_metadata.period_start/end` are nullable and `/case/new` does not collect it). Present: also disambiguates dates in §2 (`1/2/2026` = 1 Feb because the case is Feb). Absent: the two ambiguous parsers take their documented default instead — see §2 |

**Gel check:** p1 artifacts + manifest are the only inputs; nothing p2a2 emits
requires information that isn't in this table.

---

## §1 — Record Assembly + Identity

### What this section is about

Walk every file's `4_clean` tree, create **one record per leaf** across the
whole case, and mint each record's permanent `transaction_id`.

### Why it is needed

Identity is the spine of the entire product: p3's measures, p4's ties,
exceptions, edit_logs, and human review all point at transaction_ids. It is
minted exactly once, here, deterministically — so re-running a case never
creates duplicates, and the same transaction seen next month hashes to a
different id only because its path (date segment) differs.

### Architecture

Pure code.

```
case.json ──▶ [1 for each files[] entry: load 4_clean + 3_result — missing   ]
4_clean × N ─▶[  artifact = error, not skip                                  ]
              [2 walk data tree depth-first: every leaf (scalar value) →     ]
              [  one record {source_file_name, source_tab,                   ]
              [  source_infile_path}                                          ]
              [3 transaction_id = short hash(client_id, source_file_name,    ]
              [  source_tab, source_infile_path) — same rule as old p2a,     ]
              [  case_id deliberately EXCLUDED so ids are stable across      ]
              [  cases and re-runs                                            ]
              [4 collision check across the case (hash clash = error)        ]
```

Steps:

1. Load the manifest; for each file load its p1 pair. Fail loud on anything
   missing.
2. Depth-first walk of `4_clean.data`: tab = first level, every scalar leaf
   below becomes a record; the dot-joined path below the tab is
   `source_infile_path` (identical convention to old p2a).
3. Mint `transaction_id` as a deterministic short hash of
   `(client_id, source_file_name, source_tab, source_infile_path)`.
4. Verify case-wide uniqueness.

### Input / Output

Input: §0 artifacts.
Output (§2 enriches it further): the record list —
`{ transaction_id, source_file_name, source_tab, source_infile_path }` per leaf.
**Persisted as:** `cases/<case_id>/p2a2/1_records.json`.

**Gel check:** the id rule is the old p2a rule verbatim — any prior-year
position_map built by old p2a remains matchable for future carry-forward.

---

## §2 — Dimension Extraction

### What this section is about

Parse **when** (period + grain) out of each record's path and tag **where**
(outlet) from the manifest — mechanically, with an explicit parser chain and
explicit ambiguity handling.

### Why it is needed

Everything above p2a2 aligns on dimensions: p3 folds on them, p4 ties on them.
Chua's paths carry dates in three different shapes
(`Sun Feb 01 2026 08:00:00 GMT+0800 (Malaysia Time)`, `2026-01-01`, `Feb-26`);
none of that variety should ever reach an agent.

### Architecture

Pure code.

```
records ──▶ [ per record, per dot-segment, try parsers IN ORDER:            ]
            [   1 ISO            2026-01-01            → day               ]
            [   2 verbose        Sun Feb 01 2026 …     → day               ]
            [   3 d/m/Y | m/d/Y  1/2/2026 — resolve by case.period bounds; ]
            [                    both inside → dim_flag "ambiguous_date"   ]
            [   4 month token    Feb-26 / Feb'26 / 022026 → month          ]
            [                    year-vs-day ambiguity → period bounds;    ]
            [                    unresolvable → period null + dim_flag     ]
            [ first parsing segment wins; its index recorded               ]
            [ outlet = manifest tag for that file                          ]
```

Steps:

1. Run the chain on each segment left-to-right; the first segment that parses
   is the period, and its index is stored as `dim_segment_index` (§4 folds on
   it).
2. `grain` from parse precision: `"day"` or `"month"`.
3. Records with zero date segments (mike-a): `period/grain/dim_segment_index`
   all null — valid; §4 degrades to identity folding.
3b. **No `case.period` at all** — also valid, and different from the above: every
   unambiguous shape still resolves, and only the two bounds-dependent readings
   change. `d/m/Y|m/d/Y` defaults to `d/m/Y` and is flagged `ambiguous_date`
   (the guess is recorded as a guess); `MMM-YY` takes the month reading, since
   the day reading only ever wins when bounds positively rule the month out.
   `out_of_period` stays 0 — nothing is outside bounds that do not exist.
4. `outlet` copied from the manifest's per-file tag (null allowed).
5. Emit dim coverage stats.

### Input / Output

Input: §1 records + `case.period` + manifest outlet tags.
Output: records enriched with
`dims { period, grain, outlet }, dim_segment_index, dim_flags[]` —
these land in `case_all_transactions.json` (§5 table below).
**Persisted as:** `cases/<case_id>/p2a2/2_records_dims.json`.

**Gel check:** `dim_segment_index` is consumed by exactly one thing — §4's
template substitution. `dim_flags` surface in p3's human review.

---

## §3 — Value + Formula Attachment

### What this section is about

Join each record to its **value** (and formatting + cell provenance) once, and
parse every live spreadsheet **formula** into edges over transaction_ids.
Outputs: values + provenance merged into `case_all_transactions.json` records, and
`formula_edges.json` (exact derivation structure, pre-parsed).

### Why it is needed

Before p2a2, three consumers independently re-joined values by walking p1 raw
files (p3's label repair, p4's fact table, p4's formula pass) — three chances
to diverge. Doing the join once makes p1's raw outputs **internal to p2a2**:
downstream code reads values by `transaction_id`, full stop. Formula parsing
sits here for the same reason: it is pure parsing (a formula *is* the exact
relationship, brackets and all) and needs only p1 data — while p4 keeps the
*inference* of relationships where no formula exists, because that requires
verification policy and (optionally) an LLM proposer.

Agent safety is enforced by the harness when building prompts, not by artifact
separation: `case_all_transactions.json` carries values (for code paths and review), but
p3's Sub-C agent never sees them — the harness packet excludes value fields.

### Architecture

Pure code.

```
records ─────▶ [1 value join: walk 4_clean by (tab, path) → value; missing  ]
4_clean × N ─▶ [  path = error (p1 fail-loud rule)                          ]
3_result × N ─▶[2 provenance join: source_cell + number_format +            ]
               [  value_formatted from 3_result records                     ]
               [3 formula parse: for every cell with formula text, extract  ]
               [  cell refs (incl. ranges, nested parens), map each ref     ]
               [  back to a transaction_id via source_cell provenance       ]
               [4 refs pointing at cells with no record (e.g. hidden        ]
               [  helper cells) → edge kept with "unresolved_refs" noted    ]
```

Steps:

1. Resolve every record's value from `4_clean` — missing → error, not skip.
2. Attach `source_cell`, `value_formatted`, `number_format` from `3_result`.
3. For each cell carrying formula text: parse references, resolve each to a
   transaction_id via the provenance map, emit
   `{ parent, children, op, formula_text }`. `op` is `"sum"` for
   SUM/+-chains; anything else (products, conditionals) is `op: "other"` and
   carried for p4 to treat as opaque-but-declared.
4. References that resolve to no record are listed per edge in
   `unresolved_refs` — p4 decides whether the edge is still verifiable.

### Input / Output

Input: §1 records, p1 `4_clean` + `3_result` per file.

Output 1: **merges into case_all_transactions.json** — adds `value`, `value_formatted`, `source_cell`,
`number_format` fields to each record (see §5's case_all_transactions.json table for full
field provenance). **Persisted as:** `cases/<case_id>/p2a2/3_records_values.json`.

Output 2: `formula_edges.json`. **Persisted as:** `cases/<case_id>/p2a2/3_formula_edges.json`.

```json
{
  "case_id": "chua-a-2026-02",
  "edges": [
    { "parent": "t-total-0201",
      "children": ["t-amex-0201","t-cash-0201","t-master-0201","t-mydebit-0201",
                   "t-online-0201","t-tng-0201","t-visa-0201","t-cv50-0201"],
      "op": "sum", "formula_text": "=SUM(C7:R7)", "unresolved_refs": [] }
  ],
  "stats": { "cells_with_formulas": 214, "edges": 214, "with_unresolved_refs": 2 }
}
```

| Field | Notes |
|---|---|
| `values` keyed by `transaction_id` | the only value store any downstream code uses |
| `edges[].op` | `"sum" \| "other"` — p4's graph builder consumes sum edges directly (origin `"formula"`), treats `other` as declared-but-unverified |
| `unresolved_refs` | raw cell addresses that mapped to no record |

**Gel check:** p4 §1's fact table becomes a trivial id-lookup from case_all_transactions
(values already there); p4 §2's formula pass becomes "ingest `formula_edges.json`";
p3's label repair and p4's value lookups both read from case_all_transactions records by id.
No downstream consumer of `4_clean`/`3_result` files remains — they are internal
to p2a2.

---

## §4 — Shape Folding

### What this section is about

Collapse repeating structure: records differing **only by dimension value**
group into one pattern (chua's cash ledger: 28 date-nodes × identical children
= 1 pattern ×28). Patterns are the unit p3's agent decides on and p3's human
reviews.

### Why it is needed

Folding is deterministic given dims (§2) and nothing else — no registry, no
judgment — so it belongs below the agent layer, not inside p3. Placing it here
also means the fold is available to *any* future consumer, and p3's spec
shrinks to pure meaning-assignment. The correctness guarantee carries over:
fold members differ only by dims, so a uniform decision per pattern is safe by
construction.

### Architecture

Pure code.

```
records+dims ─▶ [1 template = source_infile_path with segment at            ]
                [  dim_segment_index replaced by "{period}"                 ]
                [  (records with null index use their path verbatim)        ]
                [2 group by (source_file_name, source_tab, template)        ]
                [3 pattern_id = short hash of the group key (stable)        ]
                [4 emit patterns; singletons are patterns of 1              ]
                [  (mike-a: all singletons — identity fold)                 ]
```

### Input / Output

Input: §2-enriched records.
Output: `folded_shape.json`:

```json
{
  "case_id": "chua-a-2026-02",
  "patterns": [
    { "pattern_id": "p-c81f",
      "source_file_name": "chua-a-CASH-IN-HAND-REPORT-(PAV)-022026.xlsx",
      "source_tab": "CASH COLLECTION",
      "template": "{period}.DEBIT.CASHIER (RM)",
      "leaf_count": 28,
      "dims_coverage": { "grain": "day", "period_min": "2026-02-01",
                         "period_max": "2026-02-28", "outlet": "PAV" },
      "member_ids": ["t-4f8a01", "…27 more…"],
      "samples": ["Sun Feb 01 2026….DEBIT.CASHIER (RM)", "Mon Feb 02 2026….DEBIT.CASHIER (RM)"] }
  ],
  "stats": { "patterns": 26, "leaves_covered": 2114, "singletons": 9 }
}
```

**Persisted as:** `cases/<case_id>/p2a2/4_folded_shape.json`.

**Gel check:** `member_ids` partition the case's transaction_ids — every record
in exactly one pattern. p3's coverage check and pattern→leaf cascade both rely
on this partition; p3 §2 (label repair) reads sibling patterns' complementary
`dims_coverage` for merge hypotheses.

---

## §5 — Emitted Artifact Set (the p2a2 → p3/p4 contract)

### What this section is about

The four output files, their full field contracts, and who consumes what.

### Why it is needed

This *is* the seam the whole redesign exists for: p3 §0 and p4 §0 should list
these artifacts and nothing else (plus registry/catalogue configs).

### The artifacts

**1. `case_all_transactions.json`** — the case's record store. One record per transaction;
all fields written by p2a2 except where noted. p3 fills `measure`/flags; p4
appends flags. Values included but not passed to agents (harness controls
packet content).

```json
{
  "case_id": "chua-a-2026-02",
  "records": [
    {
      "transaction_id": "t-4f8a01",
      "source_file_name": "chua-a-CASH-IN-HAND-REPORT-(PAV)-022026.xlsx",
      "source_tab": "CASH COLLECTION",
      "source_infile_path": "Sun Feb 01 2026 08:00:00 GMT+0800 (Malaysia Time).DEBIT.CASHIER (RM)",
      "dims": { "period": "2026-02-01", "grain": "day", "outlet": "PAV" },
      "dim_segment_index": 0,
      "dim_flags": [],
      "value": 280.2,
      "value_formatted": "RM280.20",
      "source_cell": "D7",
      "number_format": "#,##0.00",
      "measure": null,
      "pattern_id": "p-c81f",
      "flag_type": null,
      "flag_description": null,
      "note": null,
      "edit_log": [],
      "created_at": "2026-07-11T…", "updated_at": "2026-07-11T…"
    }
  ],
  "stats": { "records": 2114, "files": 4, "period_coverage": 0.94, "dim_flags": 3 }
}
```

| Field | Source | Written by | Notes |
|---|---|---|---|
| `transaction_id` | §1 | p2a2 | short hash(client_id, source_file_name, source_tab, source_infile_path) — never re-minted |
| `source_file_name`, `source_tab`, `source_infile_path` | §1 | p2a2 | provenance — exact location in source file |
| `dims.period`, `dims.grain` | §2 | p2a2 | parsed date + precision (day/month) from path segments |
| `dims.outlet` | case.json manifest | p2a2 | per-file tag from case definition |
| `dim_segment_index` | §2 | p2a2 | which path segment held the date (used by §4 folding) |
| `dim_flags` | §2 | p2a2 | e.g. `["ambiguous_date"]` — structural issues in dimension parsing |
| `value` | p1 `4_clean.json` | p2a2 §3 | the numeric amount, verbatim |
| `value_formatted` | p1 `3_result.json` | p2a2 §3 | display format (e.g. "RM280.20") |
| `source_cell` | p1 `3_result.json` | p2a2 §3 | spreadsheet cell address for traceability |
| `number_format` | p1 `3_result.json` | p2a2 §3 | cell format code (e.g. `#,##0.00`) |
| `pattern_id` | §4 | p2a2 | which fold-group this record belongs to (identity folding if no date dims) |
| `measure` | p3 only | p3 §4 / p3 §6 | canonical measure from registry (filled during categorization, correctable in human review) — p4 never writes this: a suspected mis-categorization is a flag routed back to p3, never an edit (p4-spec §7) |
| `flag_type`, `flag_description` | p3 or p4 | p3 §4/§6 / p4 §7 | `"requires_more_information"`, `"conflict"`, `"other"`, or null |
| `note` | p3 or human review | p3 §6 / human UI | free-form user annotation |
| `edit_log` | — | p2a2 (init) + p3 (append) + p4 (append) + human review (append) | one entry per write: `{"by": "agent:C-3" or "agent:R-1" or "<user>", "at": "…", "action": "…"}` |
| `created_at`, `updated_at` | — | p2a2 (init) + any writer (update) | ISO timestamps, UTC |

**Persisted as:** `cases/<case_id>/p2a2/5_case_all_transactions.json`.

**2. `folded_shape.json`** — §4 above. Patterns (repeating structure) across the case,
keyed by pattern_id. **Persisted as:** `cases/<case_id>/p2a2/5_folded_shape.json`
(identical content to `4_folded_shape.json`, carried through under its canonical
contract name).

**3. `formula_edges.json`** — §3 above. Derivation edges: parsed cell references,
already resolved to transaction_ids. p4 consumes as pre-parsed formulas.
**Persisted as:** `cases/<case_id>/p2a2/5_formula_edges.json` (identical content
to `3_formula_edges.json`).

**4. `case_shape.json`** — labels-only tree per file/tab (the union of what old
p2a's per-file `shape.json` held), kept for p4 §2's LLM proposer input and for
debugging. **Not yet given its own build section** — see the open question
below; it should fall out of §1's tree walk as a free byproduct (the walk
already visits every label on its way to minting transaction_ids, it just
needs to retain tree shape here instead of flattening to records).

```json
{
  "case_id": "chua-a-2026-02",
  "files": {
    "chua-a-CASH-IN-HAND-REPORT-(PAV)-022026.xlsx": {
      "CASH COLLECTION": {
        "Sun Feb 01 2026 08:00:00 GMT+0800 (Malaysia Time)": {
          "DEBIT": { "CASHIER (RM)": null },
          "CREDIT": {
            "BANK IN (P)": null,
            "PETTY CASH": null
          }
        },
        "Mon Feb 02 2026 08:00:00 GMT+0800 (Malaysia Time)": {
          "DEBIT": { "CASHIER (RM)": null },
          "CREDIT": {
            "BANK IN (P)": null,
            "PETTY CASH": null
          }
        },
        "…26 more dates…": {},
        "BAL B/F": null,
        "BAL C/F": null
      }
    },
    "chua-a-Sales-Payment-Analysis-Feb'26.xlsx": {
      "Sheet1": {
        "TENDER": {
          "2026-02-01": {
            "CASH": { "Local_Tender": null },
            "AMEX": { "Local_Tender": null },
            "VISA": { "Local_Tender": null },
            "MASTER": { "Local_Tender": null },
            "MYDEBIT": { "Local_Tender": null },
            "ONLINETRANSFER": { "Local_Tender": null },
            "TNG": { "Local_Tender": null },
            "CV50": { "Local_Tender": null },
            "Total": null
          },
          "…27 more dates…": {}
        }
      }
    },
    "chua-a-CREDIT-CARD-RECONCILITION-2026-CBSB.xlsx": {
      "SUMMARY": {
        "Dec-25": ["C2", "C3", "C4", "Total"],
        "Jan-26": ["AMEX", "DCARD", "CCARD", "TNG", "Total", "Difference"],
        "Feb-25": ["AMEX", "DCARD", "C19", "TNG", "Total", "Difference"],
        "Feb-26": ["J16", "J17", "J18", "J19"]
      }
    }
  }
}
```

Notes on the structure:

| Detail | Explanation |
|---|---|
| Nested tree vs. flat array | Files whose labels have real sub-structure (CIH, Payment-Analysis) show nested objects; files where a tab is just a flat list of leaf labels per date (CC-recon's SUMMARY tab) keep the old p2a array form — this is the union p2a2's own description promises, not a stricter new schema |
| Leaf value | `null` — labels only, exactly as `case_values`/values are barred from this artifact |
| Date segments verbatim | Same raw path segments §2 parses dims from (`Sun Feb 01 2026 …`, `2026-02-01`, `Feb-26`) — this tree is pre-dimension-extraction, so it carries the client's original mess |
| `(J16)`, `C2`, `C19` | The junk-labeled patterns that drive p3 §2's label-repair hints — this is why p4 §2's LLM proposer and p3's label repair both want the raw tree, not the folded one |

**Persisted as:** `cases/<case_id>/p2a2/5_case_shape.json`.

### Consumer map

| Artifact | p3 consumes | p4 consumes |
|---|---|---|
| `case_all_transactions.json` | §4/§6 fills measure/flags; §5 expansion writes; §6 human review writes | §1 fact table (values + measure + dims + usable); §7 flag write-backs |
| `folded_shape.json` | §2 repair hints, §3 Sub-C packets, §4 expansion (member_ids) | reporting (exceptions → patterns) |
| `formula_edges.json` | — | §2 graph builder, pass 1 |
| `case_shape.json` | — | §2 LLM proposer (labels only) |

---

## Seam check — does p2a2 gel?

**Upstream:** §0's three inputs fully determine every output — no field in any
artifact requires information beyond p1 output + manifest (the no-judgment
proof: if it did, it couldn't be deterministic).

**Internal:** §1 records → §2 adds dims → §3 joins values/formulas (ids from
§1) → §4 folds (dims from §2) → §5 emits. Single direction, no loops.

**Downstream:** the consumer map above must stay in lockstep with p3-spec §0
and p4-spec §0. Required edits to those specs once this is adopted:

| Spec | Section | Edit |
|---|---|---|
| p3-spec | §0 | inputs become: p2a2's four artifacts (case_all_transactions + folded_shape + formula_edges + case_shape) + registry. `case.json` ownership moves to p2a2 (p3 reads it via pass-through fields) |
| p3-spec | §1 (case assembly) | **deleted** — absorbed by p2a2 §1–§2. p3 renumbers |
| p3-spec | §3 (folding) | **deleted** — absorbed by p2a2 §4 |
| p3-spec | §6 (label repair) | reads values from case_all_transactions records by transaction_id (walks folded_shape + case_all_transactions, not raw p1 files) |
| p4-spec | §0 | inputs become: p2a2 four artifacts (case_all_transactions final from p3) — `4_clean`/`3_result`/`shape` rows replaced by case_all_transactions values / `formula_edges` / `case_shape` |
| p4-spec | §1 | fact table = simple case_all_transactions record lookup (all fields already present) |
| p4-spec | §2 | pass 1 = ingest `formula_edges.json`; heuristic + LLM + verification unchanged |

---

## Interface

```python
def run(
    case: dict,                      # case.json
    p1_outputs: dict[str, tuple],    # file → (4_clean, 3_result)
) -> CasePrep:                       # four artifacts
    # §1 assemble_records → §2 extract_dims → §3 attach_values_and_formulas
    # → §4 fold → §5 emit

def assemble_records(case, cleans) -> list[Record]                           # §1
def extract_dims(records, case) -> list[Record]                             # §2
def attach_values(records, cleans, results) -> list[Record]                 # §3 → enriches records in-place
def fold(records) -> dict                                                   # §4 → folded_shape
def parse_formulas(results) -> dict                                          # §3 → formula_edges
def emit(case, records, folded, formulas) -> tuple[case_all_transactions, folded_shape, formula_edges, case_shape]  # §5
```

## Build sequence

1. §1 + §2 — assemble + dims; test on chua's 4 files (expect ~2k records, high
   period coverage, a few `ambiguous_date` flags) and mike-a (all-null dims)
2. §4 folding — expect ~26 patterns chua / all-singleton mike-a
3. §3 value join + formula parse — verify every record resolves a value;
   formula edges verified numerically as a test assertion (not a runtime gate —
   verification policy is p4's)
4. §5 emit + golden-file tests for all four artifacts on both fixtures
5. Port the old p2a prior-year prefill as pattern-grain carry-forward (open
   question below) — not blocking

## Non-goals

- **No LLM, no registry, no meaning** — a measure never appears in p2a2 output
- **No board.json** — retired with old p2a
- **No verification policy** — formula edges are parsed and reported, not
  gated; deciding what "verified" means (tolerances, dim-instance sweeps) is
  p4 §2
- **No values leaked to agents** — enforced by the harness when building
  prompts; values live in case_all_transactions but are excluded from Sub-C/Sub-R packets
- **No cross-case store** — one case in, one artifact set out

## Open questions

1. **Prior-case carry-forward** — old p2a pre-filled from last year's
   human-confirmed position_map at leaf grain. The p2a2 analogue is pattern
   grain (same `(file-ish, tab, template)` → same measure). Does the match key
   survive renamed files (`Feb'26` → `Mar'26`)? Probably needs a normalized
   file-role key from the manifest instead of the raw filename.
2. **Outlet segments in paths** — outlet currently comes only from the manifest
   tag. If a future client's paths embed outlet names as segments, §2 needs an
   outlet parser (and §4 a second placeholder `{outlet}`) — deferred until a
   real file forces it.
3. **Non-sum formulas** — `op: "other"` edges are carried but unusable by p4's
   sum-verifier. If real books use products/conditionals in load-bearing spots,
   p4 needs an evaluator; deferred.
4. **transaction_id hash inputs** — excluding `case_id` keeps ids stable across
   re-runs and cases, but two *different* cases containing the same file share
   ids. Fine while artifacts are case-scoped folders; revisit if a global store
   ever exists.
5. **`case_shape.json`'s build section** — §5 declares the artifact but no
   section (§1–§4) specifies how it's produced. It should fall out of §1's
   depth-first tree walk as a byproduct — that walk already visits every label
   on the way to minting transaction_ids, so retaining the tree shape (instead
   of only flattening to records) costs nothing extra. Needs an explicit step
   added to §1, or its own micro-section, before implementation.
