# p3 — Categorization

## Table of Contents

- [Purpose](#purpose)
- [Output Files](#output-files)
- [Position in the pipeline](#position-in-the-pipeline)
- [§0 — Upstream Contract (inputs into p3)](#0--upstream-contract-inputs-into-p3)
- [§1 — Measure Registry](#1--measure-registry)
- [§2 — Label Repair (pre-agent hints)](#2--label-repair-pre-agent-hints)
- [§3 — Sub-C: the Categorization Agent (LLM)](#3--sub-c-the-categorization-agent-llm)
- [§4 — Expansion + Operator Write](#4--expansion--operator-write)
- [§5 — Residual Repair](#5--residual-repair)
- [§6 — Human Review](#6--human-review)
- [Seam check — do the sections gel?](#seam-check--do-the-sections-gel)
- [Interface](#interface)
- [Build sequence](#build-sequence)
- [Non-goals](#non-goals)
- [Open questions](#open-questions)

---

## Purpose

Give every transaction in a case a **meaning**: assign each of p2a2's folded
patterns a canonical measure from a registry (or a typed flag when it can't be
assigned). p3 is the layer that absorbs the *semantic* diversity of client
files: after p3, `CASHIER (RM)` in a manual cash ledger and `CASH-Cash` in a
POS report are related measures (`cash_on_hand.receipts`, `clearing.cash`)
that a p4 tie can compare. Everything downstream — reconciliation (p4) and
posting (p5) — works exclusively in this canonical vocabulary and never sees a
client label again.

p3 does **meaning only**. All structural work — case assembly, identity,
dimension extraction, value joins, shape folding — is p2a2's and arrives done.
This spec replaces the old p2b entirely.

**Design principle (inherited from p1's trust boundary):**

```
LLM  →  decides meaning (pattern → measure)         — judgment, per PATTERN
Code →  everything else: junk-label hints, expansion
        to leaves, coverage checks, all writes       — arithmetic and bookkeeping

The LLM never sees a value. Code never decides a meaning.
```

There is exactly **one LLM role** in p3:

| LLM role | Section | Runs | Sees values? |
|---|---|---|---|
| Sub-C (categorizer, `C-n`) | §3 | once per source file in the case | No — labels, structure, and code-produced evidence strings only |

(§2 and §5 label repair use values — but both are pure code; §2 produces hints
for the agent, §5 produces suggestions for a human. Neither writes a measure.)

---

## Output Files

Every stage persists its output to disk — including per-agent Sub-C runs — so
a case can be audited section-by-section. Path root: `cases/<case_id>/p3/`.

| File | From | Contents |
|---|---|---|
| `0_registry.json` (input, not generated) | §1 | the actual registry config file loaded for the case's `mode` + `registry_version` — checked-in dummy fixture: `input/registry/acct-1.0.json` |
| `1_registry_used.json` | §1 | `{ "mode": ..., "registry_version": ... }` — which registry version this run used |
| `2_repair_hints.json` | §2 | pre-agent junk-label hints: hypotheses, evidence, confidence, per pattern_id |
| `3_runs/C-n/1_dispatch.json` | §3 | one per Sub-C session — the exact dispatch packet that session received |
| `3_runs/C-n/2_transcript.json` | §3 | append-only, one entry per turn: input pattern_ids, reprompt_reason, parsed outcome |
| `3_runs/C-n/2.1_llm_in.json` | §3 | raw wire-level prompt sent to the model, one entry per turn (system prompt + messages, exact — same purpose as p1's `5_llm_in.json`) |
| `3_runs/C-n/2.2_llm_out.json` | §3 | raw completion received from the model, one entry per turn, **before** validation/parsing — lets you tell a harness-rejection bug from a model-output bug |
| `3_runs/C-n/3_report.json` | §3 | mechanical coverage report for that session (assigned/flagged/escalated counts) |
| `3_outcome_maps.json` | §3 | aggregated validated outcome maps across all C-n sessions in the case |
| `4_case_all_transactions.json` | §4 | case_all_transactions after expansion write (measure/flags stamped onto every member record) |
| `4_pattern_decisions.json` | §4 | the pattern-grain decisions artifact — human review's input |
| `5_repair_suggestions.json` | §5 | post-categorization numeric-identity suggestions for patterns still flagged after §4 |
| `6_case_all_transactions.json` | §6 | **final** — review-complete case_all_transactions.json, the p3 → p4 seam artifact |

Numbering matches section numbers — file `N_*` is that section's output, same
convention as p2a2's output files.

---

## Position in the pipeline

```
p1 (per file)    p2a2 (per case)                       p3 (this spec)         p4              p5
.xlsx → values → case_all_transactions / folded_shape → measures filled in →  reconciliation → posting
 + provenance    / formula_edges / case_shape           case_all_transactions,                (QBO/Xero/
 + formulas                                             reviewed at pattern grain               Drake)
```

### p3 overall flow

```
 p2a2: folded_shape ──┐
 p2a2: case_all_transactions.json (values merged) ─┤
                          └─▶┌───────────────────────────────────────────────┐
                             │ §2 Label Repair — pre-agent hints   (code)    │
                             └──────────────┬──────────────────────────────┘
                                            │ repair_hints.json
 §1 measure registry ──▶     ┌──────────────▼──────────────────────────────┐
 (config, versioned)         │ §3 Sub-C Categorization Agent       (LLM)   │
                             └──────────────┬──────────────────────────────┘
                                            │ pattern outcome maps
                             ┌──────────────▼──────────────────────────────┐
                             │ §4 Expansion + Operator Write       (code)  │
                             └──────────────┬──────────────────────────────┘
                                            │ case_all_transactions (filled)
                                            │ + pattern_decisions.json
                             ┌──────────────▼──────────────────────────────┐
                             │ §5 Residual Repair                  (code)  │
                             └──────────────┬──────────────────────────────┘
                                            │ repair_suggestions.json
                             ┌──────────────▼──────────────────────────────┐
                             │ §6 Human Review                     (UI)    │
                             └──────────────┬──────────────────────────────┘
                                            ▼
                              case_all_transactions.json (final) ──▶ p4 reconciliation
```

---

## §0 — Upstream Contract (inputs into p3)

### What this section is about

The exact artifacts p3 consumes: p2a2's outputs plus the registry config.

### Why it is needed

p3's spec is only trustworthy if every field it reads is declared as written
by someone. p2a2-spec §5's consumer map and this table must stay in lockstep.

### Inputs

| Artifact | From | p3 uses it for |
|---|---|---|
| `case.json` | intake, owned by p2a2 §0 | client context, mode, registry_version, client/user notes for the Sub-C packet |
| `case_all_transactions.json` | p2a2 §5 | skeleton filled by p3: record store with ids, provenance, dims, pattern_id, values; p3 fills `measure`, flags, `note`, `edit_log` |
| `folded_shape.json` | p2a2 §4 | the patterns Sub-C decides on; member_ids partition for expansion |
| registry file | §1 config, selected by `case.mode` + `case.registry_version` | Sub-C vocabulary + validation set |

p2a2's `formula_edges.json` and `case_shape.json` are **not consumed by p3** —
they are p4 inputs.

**Gel check:** p3 writes exactly three things into case_all_transactions records —
`measure`, `flag_type`/`flag_description` (+`note`), `edit_log` entries. Values and
other fields (ids, provenance, dims, `pattern_id`) arrive written by p2a2 and
are read-only here.

---

## §1 — Measure Registry

### What this section is about

The closed vocabulary §3's agent assigns from: a versioned JSON file of
canonical **measures**, selected per case by `mode` + `registry_version`.

### Why it is needed

Categorization is only useful if two differently-named things land on
comparable canonical names — that requires one fixed, curated vocabulary, not
agent-invented labels. The registry is also the product's mode switch: swap the
file, and the same machinery does tax prep (mike-a) or bookkeeping (chua).

### Architecture

Static config — no flow. One file per `(mode, version)`, checked into the repo
(not generated, not agent-writable) at `input/registry/`.

### Accounting registry v1 (`registry/acct-1.0.json`) — the actual taxonomy

A dummy/example instance of this file exists at
[`input/registry/acct-1.0.json`](../../input/registry/acct-1.0.json) —
30 measures covering every row of the table below plus three placeholder
`expenses.*` entries standing in for the "grown as cases demand" family. It's
real enough to load and validate against, not yet accountant-reviewed for
production use.

Modeled on double-entry as QBO/Xero structure it, with **clearing accounts**
because that is simultaneously how the posting side wants the data and the
structure reconciliation (p4) exploits — every clearing account should net out.

| Measure | Meaning | Chua example source |
|---|---|---|
| `sales.gross` | gross sales before discounts | Sales Summary "Gross Amount Excl." |
| `sales.discounts` | discounts given | Sales Summary "Discount" |
| `sales.net` | net sales | Sales Summary "Net Sales" |
| `sales.service_charges` | service charges collected | Sales Summary "Charges" |
| `sales.tax_collected` | SST/GST collected | Sales Summary "Tax" |
| `sales.adjustments` | rounding / manual adjustments | Sales Summary "Adj. Amount" |
| `clearing.cash` | cash tender awaiting custody count | Payment Analysis "CASH-Cash" |
| `clearing.card.amex` / `.visa` / `.master` / `.debit` | card tender awaiting settlement | Payment Analysis tender columns |
| `clearing.ewallet.tng` / `.grab` | e-wallet tender | Payment Analysis "TNG-…" |
| `clearing.online_transfer` | direct transfer tender | "ONLINETRANSFER-…" |
| `clearing.voucher` | vouchers redeemed | "CV50-RM50 Cash Voucher" |
| `cash_on_hand.balance_bf` / `.balance_cf` | cash float brought/carried forward | CIH "BAL B/F" / "BAL C/F" |
| `cash_on_hand.receipts` | cash physically received | CIH "DEBIT.CASHIER (RM)" |
| `cash_on_hand.deposits_to_bank` | cash banked in | CIH "CREDIT.BANK IN (P)" |
| `cash_on_hand.petty_cash_out` | petty cash paid out | CIH "CREDIT.PETTY CASH" |
| `bank.deposits.cash` | cash deposits per bank records | CC-recon "MBB" column |
| `bank.settlements.card.amex` / `.visa` / `.master` / … | card settlements received | CC-recon SUMMARY rows |
| `bank.settlements.ewallet.tng` | e-wallet settlements | CC-recon "TNG" |
| `expenses.<group>.<item>` | expense families (grown as cases demand) | — |
| `stats.trans_count` / `stats.guest_count` | non-monetary counts — never posted, usable by p4 | Sales Summary counts |

Registry file shape:

```json
{
  "registry_version": "acct-1.0",
  "mode": "accounting",
  "measures": [
    { "path": "clearing.cash", "kind": "monetary", "normal_side": "debit",
      "description": "Cash tender received, awaiting physical custody count" }
  ]
}
```

| Field | Notes |
|---|---|
| `kind` | `"monetary" \| "count"` — §4 validates counts never carry flag-free monetary meaning downstream |
| `normal_side` | debit/credit — consumed by p5 posting, carried not enforced in p3 |

**Tax mode** (`registry/tax-<year>.json`): same file shape, measures are
form-line paths (`schedule_e.expenses.insurance`, …). mike-a runs through p3
unchanged as the regression fixture: p2a2 gives it all-singleton patterns, so
one decision per leaf — the same pipe, degraded gracefully.

**Built as `registry/tax-1.0.json`**, not the `tax-<year>` convention
suggested above — `cases/mike-a-2024/p2a2/0_case.json` already declares
`registry_version: "tax-1.0"`, parallel to `acct-1.0`'s versioning, so the
checked-in file matches the real case data. A future tax-year-specific
registry (e.g. `tax-2024.json`) can still be added as a separate version
whenever form-line paths need to diverge by year.

Governance: agents never add measures — a gap is `flag_type: "other"` (§3) and
a human extends the registry in a new version.

### Input / Output

Input: `case.mode` + `case.registry_version`, resolved to a file under
`input/registry/` (e.g. `acct-1.0.json`). Output: the
loaded registry, handed to §3 (as prompt vocabulary) and §4 (as validation set).
**Persisted as:** `cases/<case_id>/p3/1_registry_used.json` — the version used.

---

## §2 — Label Repair (pre-agent hints)

### What this section is about

Filtering/enrichment **before** the judgment step: pure code detects
junk-labeled patterns (`(J16)`, `(C2)` — extraction artifacts with no semantic
content), works out what they probably are from structure and numbers, and
attaches evidence hints to those patterns so §3's agent can categorize them in
one pass instead of flagging them.

### Why it is needed

Without this, a junk label costs three touches: the agent flags it, a repair
pass suggests, a human applies. With hints, it costs one agent decision
(marked and reviewable). The two hint signals both come from work p2a2 already
did — which is why this runs *after* folding, not before it:

- **Complementary coverage** (from the fold): in chua's CC-recon SUMMARY tab,
  the `SUMMARY.{period}.AMEX` pattern covers Jan-26/Feb-25 but is missing
  Feb-26, while `SUMMARY.{period}.(J16)` exists *only* for Feb-26 at the same
  structural position — a merge hypothesis handed over by the fold itself.
- **Numeric identity** (from case_all_transactions values): `(J16)`'s value equals the February
  sum of the Payment-Analysis AMEX tender column, exact. One instance could be
  coincidence; a consistent identity across instances cannot.

The trust boundary survives because the hint is an **evidence string produced
deterministically by code** — the agent receives the identity claim (naming
patterns and labels, never raw amounts), not values.

### Architecture

Pure code. No writes to any p2a2 artifact — hints are a new sidecar file.

```
folded_shape ───────────────▶ [1 junk detection: final label segment charset  ]
                               [  heuristics (paren-wrapped / very short /     ]
                               [  no alphabetic semantics)                     ]
case_all_transactions.json ─▶ [2 structural hypotheses: sibling patterns in   ]
                               [  same tab with same template shape except the]
                               [  label segment AND complementary dims        ]
                               [  coverage → "occupies X's position"          ]
case_all_transactions.json ─▶ [3 numeric identity: junk member values vs      ]
 (values field)                [  other patterns' member values and per-dim   ]
                               [  sums; exact (0.01) then cash_rounding;       ]
                               [  identity must be consistent across          ]
                               [  ≥ min_instances (default 2; 1 ⇒ medium)      ]
                               [4 emit repair_hints.json — hints only,        ]
                               [  nothing mutated                             ]
```

Steps:

1. **Detect.** A pattern is a junk candidate when its template's final label
   segment matches the junk signature (paren-wrapped token, ≤4 chars,
   non-alphabetic core) — plus any pattern whose label p1 flagged as a
   structural-anomaly warning.
2. **Structural hypotheses.** For each junk candidate, scan sibling patterns
   (same file, same tab, same template shape apart from the label segment):
   a sibling whose `dims_coverage` is complementary (their period sets are
   disjoint and adjacent) yields a `complementary_coverage` hypothesis.
3. **Numeric hypotheses.** Match the candidate's member values (via case_all_transactions
   records, by transaction_id) against other patterns' member values and
   per-dim sums, exact tolerance first, then cash_rounding. An identity
   counts only if no member contradicts it.
4. Emit hints; junk candidates with no surviving hypothesis are listed in
   `unhinted` (they will reach the agent bare, get flagged, and fall through
   to §5).

### Input / Output

Input: `folded_shape.json`, `case_all_transactions.json` (values field used).
Output: `repair_hints.json`:

```json
{
  "hints": [
    {
      "pattern_id": "p-j16x",
      "template": "SUMMARY.{period}.(J16)",
      "junk_signals": ["paren_wrapped", "no_alpha_core"],
      "hypotheses": [
        { "basis": "complementary_coverage",
          "related_pattern_id": "p-sum-amex",
          "evidence": "occupies the AMEX row position; the AMEX series covers Dec-25/Jan-26/Feb-25 and is missing exactly this pattern's period (Feb-26)" },
        { "basis": "numeric_identity",
          "related_pattern_id": "p-a201",
          "evidence": "member value equals the Feb-2026 sum of the AMEX Local-Tender column (Sales-Payment-Analysis), exact; 1/1 instances, no contradiction" }
      ],
      "confidence": "high"
    }
  ],
  "unhinted": [ { "pattern_id": "p-c2xx", "reason": "junk signals present, no hypothesis survived" } ]
}
```

| Field | Notes |
|---|---|
| `hypotheses[].basis` | `"complementary_coverage" \| "numeric_identity"` |
| `hypotheses[].evidence` | code-generated string — names patterns/labels/periods, **never raw amounts** (agent-facing) |
| `confidence` | `high` = numeric identity with ≥2 instances, or both bases agreeing; `medium` = single-instance or structural-only |

**Gel check:** hints key on p2a2 pattern_ids; §3 attaches each file's hints to
that file's dispatch packet; `unhinted` patterns flow through §3 (flagged) into
§5.

**Persisted as:** `cases/<case_id>/p3/2_repair_hints.json`.

---

## §3 — Sub-C: the Categorization Agent (LLM)

### What this section is about

The one judgment step: one LLM session per source file assigns each **pattern**
a measure from the registry — or a typed flag when it can't. Wrapped in a
harness that assembles context, validates output, enforces caps, runs a
mechanical completion check, and persists every run.

### Why it is needed

Label → meaning is genuinely judgment: `"DEBIT.CASHIER (RM)"` → cash received;
`"CV50-RM50 Cash Voucher"` → voucher clearing, not cash. No rule set survives
contact with the next client's naming; a curated vocabulary + an LLM choosing
from it does. Everything around the LLM is mechanical so its failures are
contained: invalid measures rejected, missing patterns re-prompted, runaway
sessions capped, every run reconstructable.

### Architecture

```
folded_shape ─▶ Orchestrator (dumb: one Sub-C per source file, ids C-1, C-2, …)
repair_hints ─▶     │ dispatch packet (patterns + that file's hints)
                    ▼
                Sub-C Harness ── assemble session (packet → prompt)
                    │            validate each output key/value
                    │            completion check vs pattern ledger
                    │            turn cap → force-flag leftovers
                    │            persist run permanently
                    ▼
                Sub-C (LLM) ──▶ flat outcome map, one entry per pattern_id
                    │
                    ▼
                §4 Expansion + Operator (the only writer)
```

Steps:

1. **Dispatch (code).** One packet per `case.files[]` entry (chua: 4 sessions;
   mike-a: 1). `sub_agent_id` = `C-n`, ascending per case, never reused.
2. **Assemble (code).** Build the session from the packet — nothing enters the
   prompt that isn't in the packet.
3. **Sub-C turn(s) (LLM).** Input/output fields below.
4. **Validate (code).** Every key must be a pattern_id in this dispatch's
   scope; every `measure` must be a registry leaf; flag vocabulary enforced;
   `flag_description` null exactly when `flag_type` null. Invalid entries
   rejected back to the agent with the specific error.
5. **Completion check (code).** Against the harness's own pattern ledger — not
   the agent's self-report. Missing pattern_ids → re-prompt with exactly those
   ids. Turn cap hit → remaining patterns force-flagged
   `{measure: null, flag_type: "other", flag_description: "turn cap hit"}`.
6. **Persist (code).** `cases/<case_id>/p3/3_runs/C-n/`: `1_dispatch.json`;
   `2_transcript.json` (append-only, one entry per turn: input pattern_ids,
   reprompt_reason, parsed outcome); `2.1_llm_in.json` / `2.2_llm_out.json`
   (raw wire-level prompt and completion, one entry per turn, captured
   independently of the transcript's parsed view — the harness can reject a
   validly-generated completion, and this is how you tell that apart from the
   model actually generating garbage); `3_report.json` (mechanical coverage
   report).

### LLM I/O — exact fields

**Input (dispatch packet → prompt):**

```json
{
  "sub_agent_id": "C-3",
  "case": { "client_id": "chua-a", "entity_type": "sdn_bhd", "country": "Malaysia",
            "period": { "start": "2026-02-01", "end": "2026-02-28" },
            "mode": "accounting" },
  "source_file_name": "chua-a-CREDIT-CARD-RECONCILITION-2026-CBSB.xlsx",
  "patterns": [
    { "pattern_id": "p-j16x", "source_tab": "SUMMARY",
      "template": "SUMMARY.{period}.(J16)", "leaf_count": 1,
      "dims_coverage": { "grain": "month", "period_min": "2026-02-01",
                         "period_max": "2026-02-28", "outlet": null },
      "samples": ["SUMMARY.Feb-26.(J16)"] }
  ],
  "repair_hints": [ "…this file's §2 hints, verbatim…" ],
  "registry": "…full measure list with descriptions (as_prompt_text)…",
  "client_notes": [ "…notes whose applies_to is null or in this file…" ],
  "user_notes": [ "…" ]
}
```

Every field on `case` here is a verbatim pass-through of a `case.json` field
(p2a2-spec §0's field contract) — no field is invented at the dispatch layer.
`dims_coverage` is copied unchanged from `folded_shape.json` (p2a2 §4); nothing
is trimmed from it in the packet.

No values, no member_ids, no other files' patterns (the file's own full pattern
list gives grouping context — siblings under one tab are strong signal:
everything under `CASH COLLECTION` is presumptively cash-ledger).

**Output (one flat map, one uniform outcome per pattern_id):**

```json
{
  "p-c81f": { "measure": "cash_on_hand.receipts", "flag_type": null, "flag_description": null },
  "p-9d2e": { "measure": null, "flag_type": null, "flag_description": null },
  "p-j16x": { "measure": "bank.settlements.card.amex", "flag_type": null, "flag_description": null },
  "p-c2xx": { "measure": null, "flag_type": "other",
              "flag_description": "label '(C2)' carries no semantic content and no repair hint" }
}
```

| Outcome | Encoding | Meaning |
|---|---|---|
| clean assignment | `measure` set, flags null | pattern means this measure (hinted junk resolves here — `p-j16x` above) |
| deliberate skip | `measure` null, flags null | no posting/recon meaning (e.g. a row-total column — p4's graph builder identifies aggregates itself) |
| ambiguous | `flag_type: "requires_more_information"` (+ optional best-guess measure) | a client fact would settle it |
| two defensible measures | `flag_type: "conflict"` | human picks |
| registry gap / unhinted junk | `flag_type: "other"` | registry update (human) or §5 residual repair |

### Input / Output of the section

Input: `folded_shape.json` + `repair_hints.json` + registry + case context.
Output: validated outcome maps per Sub-C + run persistence.
**Persisted as:** `cases/<case_id>/p3/3_runs/C-n/*` (per session) +
`cases/<case_id>/p3/3_outcome_maps.json` (aggregated across all sessions).
**Gel check:** outcome keys are p2a2's pattern_ids; §4 consumes the maps and
the same `member_ids` partition.

---

## §4 — Expansion + Operator Write

### What this section is about

Mechanically expand each pattern decision to its member leaves and commit:
the single deterministic Operator fills `case_all_transactions.json` and emits
`pattern_decisions.json`, the human-review artifact.

### Why it is needed

Immutability principle: the agent proposes, exactly one deterministic component
writes, every write attributed and append-only. Expansion also closes the
correctness loop — the coverage check proves every transaction_id in the case
received a terminal state, which no agent self-report can.

### Architecture

Pure code.

```
outcome maps ───────────────▶ [1 for each pattern outcome: stamp measure/flags]
folded_shape ───────────────▶ [  onto every member_id's case_all_transactions ]
case_all_transactions.json ─▶ [  record + edit_log {"by":"agent:C-n"} (pattern]
repair_hints ───────────────▶ [  _id already stamped by p2a2 — validated, not ]
                               [  written)                                    ]
                               [2 coverage check: every record in the case has]
                               [  a terminal state (measure, deliberate skip, ]
                               [  or flag) — else FAIL                        ]
                               [3 emit pattern_decisions.json; hinted =       ]
                               [  pattern had a §2 hint (derived mechanically,]
                               [  not agent-reported)                         ]
```

Steps:

1. Per pattern outcome, write to every member record: `measure`, `flag_type`,
   `flag_description`, append `edit_log: {"by": "agent:C-n", "at": …}`, stamp
   `updated_at`. Validate the record's p2a2-stamped `pattern_id` matches.
2. Coverage check: p2a2's fold partitions records into patterns; verify every
   pattern got a terminal outcome (§3's harness already enforced this — this
   is the belt-and-braces re-check at write time). Any gap → hard error,
   nothing partial ships.
3. Emit `pattern_decisions.json`.

### Input / Output

Input: §3 outcome maps + `folded_shape.json` + `repair_hints.json` +
skeleton `case_all_transactions.json`.
Output: **filled `case_all_transactions.json`** — §4 writes exactly five
fields on each member record (the rest is p2a2's metadata, read to validate
`pattern_id` but never rewritten). For the `p-j16x` pattern above
(`leaf_count: 1`, member `transaction_id: "t-j16f26"`), the write is:

```json
{
  "measure": "bank.settlements.card.amex",
  "flag_type": null,
  "flag_description": null,
  "edit_log": [ { "by": "agent:C-3", "at": "2026-07-11T…", "action": "categorize" } ],
  "updated_at": "2026-07-11T…"
}
```

Every other field on that record (`transaction_id`, provenance, `dims`,
`value`/`value_formatted`/`source_cell`/`number_format`, `pattern_id`, `note`,
`created_at`) is p2a2's, untouched — see p2a2-spec §5's record skeleton for
the full shape.

And `pattern_decisions.json` (the human-review artifact, at pattern grain):

```json
{
  "case_id": "chua-a-2026-02",
  "decisions": [
    {
      "pattern_id": "p-j16x",
      "source_file_name": "chua-a-CREDIT-CARD-RECONCILITION-2026-CBSB.xlsx",
      "template": "SUMMARY.{period}.(J16)",
      "leaf_count": 1,
      "outcome": { "measure": "bank.settlements.card.amex", "flag_type": null, "flag_description": null },
      "decided_by": "agent:C-3",
      "hinted": true,
      "samples": ["SUMMARY.Feb-26.(J16)"]
    }
  ],
  "summary": { "patterns": 26, "clean": 22, "skips": 2, "flagged": 2, "hinted": 3 }
}
```

**Gel check:** `pattern_decisions.decisions[].pattern_id` ↔
`case_all_transactions.records[].pattern_id` — a human action on one pattern (§6)
mechanically cascades to exactly its member records, attributed. `hinted:
true` decisions are visually distinguishable in review.

**Persisted as:** `cases/<case_id>/p3/4_case_all_transactions.json` +
`cases/<case_id>/p3/4_pattern_decisions.json`.

---

## §5 — Residual Repair

### What this section is about

The post-categorization second chance for patterns **still flagged** after §3:
pure code searches the case's values for a numeric identity at **measure
level** — a search that is structurally impossible before categorization —
and produces an evidence-backed *suggestion* for human review. Never an
automatic write.

### Why it is needed

§2's pre-agent matching is label↔label only; a junk label whose counterpart is
a *combination* of measures (e.g. equals `sum(clearing.card.*)` — a cards
total with no single-label counterpart) only falls to matching against
**measure×dims groups**, which exist only after §4 has written measures. This
pass also can't be delegated to p4: an unmapped pattern has no measure, joins
no tie, and would die silently in p4's coverage report.

### Architecture

Pure code. Runs after §4.

```
flagged patterns ──────────────▶ [1 collect patterns with flag_type != null   ]
case_all_transactions (filled) ▶ [  after §4                                  ]
                                  [2 resolve member values (from              ]
                                  [  case_all_transactions records by id)     ]
                                  [3 candidate search per member value:       ]
                                  [   a) equality vs individual categorized   ]
                                  [      facts (same dims scope)              ]
                                  [   b) equality vs SUMS of each (measure ×  ]
                                  [      dims) group                          ]
                                  [   tolerance: exact (0.01), then           ]
                                  [   cash_rounding                           ]
                                  [4 identity must hold across ≥             ]
                                  [  min_instances (default 2) members with  ]
                                  [  no contradiction                         ]
                                  [5 emit suggestions with per-member         ]
                                  [  evidence                                 ]
```

### Input / Output

Input: filled `case_all_transactions.json` (values field), `pattern_decisions.json`.
Output: `repair_suggestions.json`:

```json
{
  "suggestions": [
    {
      "pattern_id": "p-c19y",
      "template": "SUMMARY.{period}.(C19)",
      "suggested_measure": "clearing.card.master",
      "confidence": "medium",
      "evidence": [
        { "member_path": "SUMMARY.Feb-25.(C19)", "value": 1078.25,
          "matched": "sum(clearing.card.master, period=2025-02) = 1078.25", "diff": 0.0 }
      ],
      "status": "proposed"
    }
  ],
  "unrepaired": [ { "pattern_id": "p-c2xx", "reason": "no consistent numeric identity found" } ]
}
```

| Field | Notes |
|---|---|
| `confidence` | `high` = ≥2 exact instances, no contradiction; `medium` = 1 instance or tolerance-matched |
| `status` | always `"proposed"` — §6 human accepts/rejects; acceptance writes `measure` + `edit_log {"by": "<human>"}` (the repair itself is never the writer) |

**Gel check:** suggestions key on pattern_ids still flagged in
`pattern_decisions`; acceptance flows through §6's edit semantics into
case_all_transactions — same single-writer path as every other change.

**Persisted as:** `cases/<case_id>/p3/5_repair_suggestions.json`.

---

## §6 — Human Review

### What this section is about

The contract (not the UI build) for how a human finalizes the case:
what they see, what actions exist, and how each action writes back.

### Why it is needed

p3's output gates everything downstream — p4 treats records with unresolved
flags as unusable, p5 posts nothing unreviewed. Review must be at **pattern
grain** (26 rows for chua, not 2,114) or it will not happen in practice.

### Architecture

```
pattern_decisions + repair_suggestions + dim-flagged records ─▶ review UI
   actions per pattern:
     accept            → no change (silence is acceptance for clean patterns)
     override measure  → case_all_transactions: measure updated on all members, edit_log {"by":"<human>"}
     resolve flag      → flags cleared (optionally measure set), edit_log appended
     accept suggestion → §5 suggestion's measure applied to members, edit_log appended
     reject suggestion → suggestion status="rejected", pattern stays flagged
```

Steps:

1. UI lists §4's decisions (flagged first, `hinted` marked), §5's suggestions,
   and p2a2's dim-flagged records (`ambiguous_date` etc.).
2. Every human action writes through the same Operator code path — pattern-level
   action, mechanical cascade to member records, append-only `edit_log`.
3. Case is **review-complete** when no record has a non-null `flag_type`.
   `case_all_transactions.json` with `stats.review_complete: true` is p3's final output.

**Output:** final `case_all_transactions.json` — the p3 → p4 seam artifact.
**Persisted as:** `cases/<case_id>/p3/6_case_all_transactions.json`.

---

## Seam check — do the sections gel?

| Producer | Artifact | Consumer(s) | Consumed fields |
|---|---|---|---|
| §0 | p2a2's case_all_transactions (with values) / folded_shape + case.json + registry | §1–§5 as declared per section | per §0 table |
| §1 | registry | §3 (vocabulary), §4 (validation set) | measure paths, kind |
| §2 | `repair_hints.json` | §3 (packet field), §4 (`hinted` derivation) | pattern_id, hypotheses, evidence |
| §3 | outcome maps | §4 only | keyed by p2a2 pattern_ids |
| §4 | filled `case_all_transactions.json` + `pattern_decisions.json` | §5, §6, **p4** | measure, dims, pattern_id, flags |
| §5 | `repair_suggestions.json` | §6 only | pattern_id, suggested_measure, evidence |
| §6 | final `case_all_transactions.json` | **p4 §1 fact table** | see below |

**Seam to p4** (the contract p4-spec §0 declares): p4's fact table reads
case_all_transactions records directly (all fields present) and uses `measure`,
`dims{period, grain, outlet}`, `pattern_id`, `value`, `flag_type` (unresolved flag →
`usable: false`). `measure` and flags are written by p3 (§4/§6); everything
else arrived from p2a2 and passed through untouched. No p4 input field exists
that p2a2 or p3 does not produce.

Internal loops, both bounded: §3's harness re-prompt loop (capped, missing-ids
only) and §6's suggestion accept/reject (terminal states only). No section
reads a field its predecessors didn't declare.

---

## Interface

```python
def load_registry(mode: str, version: str) -> Registry                                          # §1
def repair_hints(folded: dict, case_all_transactions: dict, values: dict) -> dict                            # §2
def dispatch(case: dict, folded: dict, hints: dict) -> list[DispatchPacket]                     # §3 orchestrator
def run_agent(packet: DispatchPacket, registry: Registry, backend: str) -> dict                 # §3 Sub-C (+harness loop)
def apply(outcomes: dict, folded: dict, case_all_transactions: dict, hints: dict, agent_id: str) -> tuple[dict, dict]  # §4
def residual_repair(case_all_transactions: dict, decisions: dict, values: dict) -> dict                      # §5
def review_action(case_all_transactions: dict, pattern_id: str, action: dict, by: str) -> dict               # §6 write path
```

## Build sequence

**Status: built, in `backend/p3-categorization/`, all steps below complete.**

1. **§1 registry `acct-1.0`** — the table above as JSON
2. **§2 repair hints** — fixture: `(J16)` must produce a high-confidence
   `bank.settlements.card.amex` hint from chua's real files
3. **§3 Sub-C harness + heuristic backend** (label→measure lookup table for
   chua fixtures) — all tests run keyless, real backend behind `backend="ai"`
   (wired, not yet exercised against a live API)
4. **§4 expansion/Operator + pattern_decisions**
5. **§5 residual repair**
6. **Tax regression** — mike-a through the same pipe with `registry/tax-1.0`
   (built as `tax-1.0.json`, not the `tax-2024` name used here originally —
   `mike-a-2024/p2a2/0_case.json` already declares `registry_version:
   "tax-1.0"`, parallel to `acct-1.0`'s versioning) — p2a2 gives it singleton
   patterns; known mike-a assignments reproduced
7. §6 review write path (UI itself is out of scope)

## Non-goals

- **No structural work** — case assembly, identity, dims, values, folding are
  p2a2's; p3 consumes them read-only
- **No values into the agent** — §2/§5 are the only value-readers, both code;
  §2's agent-facing evidence strings carry no raw amounts
- **No silent repair** — hinted decisions are marked `hinted` and reviewable;
  §5 suggestions always pass through a human
- **No reconciliation** — comparing numbers across sources is p4
- **No posting** — p5
- **No registry growth by agents** — gaps are flags; humans version the registry
- **No cross-case memory in v1** — pattern-grain carry-forward is a p2a2 open
  question

## Open questions

1. **Hint evidence and amounts** — evidence strings currently exclude raw
   amounts from the agent's view (trust-boundary conservatism). If hinted
   junk-label accuracy is poor, revisit whether including the matched amount
   materially helps the agent.
2. **Date ambiguity resolution** — p2a2 flags `ambiguous_date`; review resolves
   it today. Should Sub-C get a shot at reading context (e.g. a title row
   saying "February 2026") before it reaches a human?
3. **Confidence** — dropped from the outcome object (flags carry the
   uncertainty signal; hints/suggestions carry their own confidence). Does
   review need a numeric confidence back on clean assignments?
