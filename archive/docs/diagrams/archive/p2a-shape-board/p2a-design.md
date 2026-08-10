# Design — p2a Shape & Board Processor

Companion to [`p2a-spec.md`](./p2a-spec.md). The spec defines the three artifacts
p2a produces and their field contracts. This document shows **how p2a turns p1's
output into those artifacts**, and — critically — **how the seams gel**: what p2a
consumes from p1 and what it hands to p2b, so the input of each stage exactly
matches the output of the one before it.

```
p1  ──4_clean.json──▶  p2a  ──shape.json──────────▶  p2b
                            ──position_map.json────▶
                            ──board.json───────────▶
```

p2a is the **deterministic seam** between a value-bearing extraction artifact
(p1) and an AI categorizer that must never see values (p2b). Its whole reason to
exist is to strip values, assign stable identity, and lay out an empty workspace.

**Scope (what this design does NOT cover):** no AI, no LLM, no categorization
decisions, no value reading beyond what's needed to enumerate leaves. Those are
p1 (extraction) and p2b (categorization) respectively. p2a's only job is
*restructure + identity + init*.

---

## The two seams p2a owns

### Seam A — p1 → p2a (input contract)

p2a consumes exactly one file from p1: **`4_clean.json`**, the clean projection
(p1 Part 4). Its shape is `file → data → sheet → table title → key → value`:

```json
{
  "file": "mike-a.xlsx",
  "phase": "4_clean",
  "data": {
    "Income":   { "INCOME": { "SOCIAL SECURITY": 0, "REAL ESTATE 1099": 4800.00,
                              "RENTAL INCOME": 25163.22, "TOTAL": 29963.22 } },
    "Expenses": { "RENTAL PROPERTY EXPENSES": { "Repairs, tools and parts": 1727.00,
                              "Internet and TV": 2234.77, "Insurance": 1200.00,
                              "Property Taxes": 2400.00 } }
  }
}
```

What p1 provides and what it does **not**, and how p2a bridges the gap:

| p2a needs | Source | How it's obtained |
| --------- | ------ | ----------------- |
| Sheet / table / key structure | `4_clean.json` `data` tree | Walked directly |
| Leaf values | `4_clean.json` leaves | Read **only** to enumerate leaves; discarded — never carried forward |
| `source_file_name` | `4_clean.json` `file` field | Copied from envelope |
| `client_id`, `tax_year`, `entity_type`, `state` | **Not in `4_clean.json`** | Passed as `run()` params by the caller |

The context fields (`client_id`, `tax_year`, …) are deliberately **not** derived
from p1 — p1 is a pure sheet extractor and has no notion of a client or tax year.
They enter as explicit parameters (see [Interface](#interface) in the spec). This
is why the seam is clean: p2a never has to guess client metadata from a filename.

#### Two p1 shapes p2a must handle at the leaf

p1's clean projection has two leaf forms p2a must walk correctly:

1. **Bare-number leaf** (single de var — the normal tax-sheet case):
   `"Insurance": 1200.00`. One leaf → one transaction.
2. **Promoted single-row titleless leaf** — p1 lifts an orphan `TOTAL` row to the
   sheet level, bypassing the `table_N` key (p1-design §4.2). So a value can sit
   one level shallower, e.g. `"Expenses": { "TOTAL RENTAL PROPERTY EXPENSES": 9519.94 }`.
   p2a treats it as a leaf directly under the tab — its `source_infile_path` is
   just the promoted key, with no table segment.

> **Multi-de-var leaf (deferred).** p1 can also emit a de-var dict for
> `accounting_multicol` (`"Revenue": { "Budget": 100, "Actual": 90 }`). Real tax
> intake sheets are single-value, so p2a v1 treats a dict-valued leaf as an
> **enumeration boundary**: one transaction per de-var leaf, path extended by the
> de-var name (`REVENUE.Budget`). Called out here so the walk rule is explicit,
> not silently undefined.

### Seam B — p2a → p2b (output contract)

p2a emits the three artifacts p2b's dispatch consumes. The contract that makes
them gel:

| Artifact | p2b reads it as | Invariant p2a guarantees |
| -------- | --------------- | ------------------------ |
| `shape.json` | The full tree handed to every Sub-A as `input_range.shape` | Labels only — **zero values** |
| `position_map.json` | The skeleton the Operator resolves keys against and fills | Every leaf present exactly once, keyed by stable `transaction_id`; all assignment fields null |
| `board.json` | The workspace Sub-A/Operator move ids through | Every `transaction_id` present once, all in `unassigned` |

The binding identifier across both directions is **`transaction_id`** — see
[Identity](#identity-the-load-bearing-decision).

---

## Pipeline

p2a is four deterministic steps composed by `run()` (spec [Build Sequence](./p2a-spec.md)).
No step calls a model.

```
4_clean.json
   │
   ▼  ① extract_shape        walk data tree → label-only tree + ordered leaf-path list
   │
   ▼  ② init_position_map    one record per leaf; hash → transaction_id; fields null
   │
   ▼  ③ init_board           all transaction_ids into `unassigned`; inception columns only
   │
   ▼
shape.json + position_map.json + board.json
```

### ① extract_shape — walk + normalize

Walk the `data` tree depth-first. Every leaf becomes one path; interior keys
become the tree's grouping structure.

**Label normalization is the one transform that makes Seam A gel.** p1 keys are
human labels with spaces and punctuation (`"Repairs, tools and parts"`,
`"REAL ESTATE 1099"`). Downstream paths must be stable dot-path tokens. p2a
normalizes each label to a path-safe token (whitespace/punctuation → `_`,
collapse repeats) when building both `shape.tree` and each `source_infile_path`:

```
"Repairs, tools and parts"  →  Repairs_tools_parts
"REAL ESTATE 1099"          →  REAL_ESTATE_1099
"Internet and TV"           →  Internet_and_TV
```

Normalization is **deterministic and total** — the same p1 label always yields
the same token, which is what lets `transaction_id` be stable across re-runs
(step ②). The original label is recoverable from p1 if ever needed; p2a's job is
the categorization-facing view, not an audit trail (that's p1's `3_result.json`).

Output — `shape.json` `tree` (labels only, grouping preserved):

```json
{
  "source_file_name": "mike-a.xlsx",
  "client_id": "mike-a", "tax_year": 2024, "entity_type": "individual", "state": "ID",
  "tree": {
    "Income":   { "INCOME": ["SOCIAL_SECURITY","REAL_ESTATE_1099","RENTAL_INCOME","TOTAL"] },
    "Expenses": { "RENTAL_PROPERTY_EXPENSES": ["Repairs_tools_parts","Internet_and_TV",
                  "Insurance","Property_Taxes"] }
  },
  "generated_at": "2026-06-30T10:00:00Z"
}
```

The tree keeps the parent grouping intact on purpose: p2b's Sub-A leans on it
("everything under `RENTAL_PROPERTY_EXPENSES` is presumptively a Schedule E
expense"). The grouping *is* the signal — so p2a must not flatten it.

### ② init_position_map — identity + null skeleton

One record per leaf path. Every assignment field (`board_position`, `flag_type`,
`flag_description`, `confidence`, `note`) is `null`; `edit_log` is `[]`;
`created_at`/`updated_at` stamped now. `source_tab` is the first tree level;
`source_infile_path` is the normalized dot-path **below** the tab. (p2b sets
`flag_type` to one of `conflict` / `requires_more_information` / `other` when it
flags an item — see [p2b](../p2b-transaction-categorization/p2b-design.md).)

```json
{
  "transaction_id": "e5f6g7h8",
  "client_id": "mike-a", "source_file_name": "mike-a.xlsx",
  "source_tab": "Expenses",
  "source_infile_path": "RENTAL_PROPERTY_EXPENSES.Internet_and_TV",
  "board_position": null, "flag_type": null, "flag_description": null, "confidence": null, "note": null,
  "edit_log": [],
  "created_at": "2026-06-30T10:00:00Z", "updated_at": "2026-06-30T10:00:00Z"
}
```

### ③ init_board — empty workspace, ids only

`board.json` columns hold **`transaction_id`s only, never paths or labels**
(spec, Output 3). p2a creates exactly the three **inception columns** —
`unassigned` (everything starts here), `flagged`, `skip` — and nothing else.
Every other column (`schedule_e_income`, `schedule_e_expenses`, …) is created by
p2b when it decides the client needs it.

```json
{
  "source_file_name": "mike-a.xlsx", "client_id": "mike-a", "tax_year": 2024,
  "status": "pending",
  "columns": {
    "unassigned": ["a1b2c3d4","b2c3d4e5","c3d4e5f6","d4e5f6g7","e5f6g7h8","f6g7h8i9","g7h8i9j0"],
    "flagged": [], "skip": []
  },
  "generated_at": "2026-06-30T10:00:00Z"
}
```

---

## Phase outputs on disk

Like p1's numbered phase outputs (`1_fidelity.json` … `4_clean.json`), a p2a run
writes an ordered, inspectable artifact per step under the client's run folder.
This makes each step independently checkable — and step 3's artifacts are the
exact files p2b consumes:

```
output/<client_id>/<tax_year>/p2a/
  1_shape.json           ← ① extract_shape   (label-only tree)
  2_position_map.json    ← ② init_position_map (null skeleton)
  3_board.json           ← ③ init_board       (ids in unassigned)
```

| # | Written by | Artifact | Consumed by |
| - | ---------- | -------- | ----------- |
| 1 | `extract_shape` | `1_shape.json` — grouping + labels, zero values | p2b `input_range.shape` |
| 2 | `init_position_map` | `2_position_map.json` — one null record per leaf | p2b Operator (resolve + fill) |
| 3 | `init_board` | `3_board.json` — all ids in `unassigned` | p2b (move ids into columns) |

The three concrete artifacts for mike-a are the objects shown inline in
[Pipeline](#pipeline) above (`1_shape.json` = the step ① tree, `2_position_map.json`
= the step ② record set, `3_board.json` = the step ③ workspace). p2a is a single
deterministic pass — there is no intermediate model call to persist between them,
so unlike p2b (which persists a run per Sub-A) p2a's three files are the whole
story.

---

## Identity: the load-bearing decision

Everything downstream references transactions by **`transaction_id`**, never by
path. This is what lets the board carry ids (compact, rename-safe) while paths
live in one place (`position_map`).

`transaction_id = short_hash(client_id, source_file_name, source_tab, source_infile_path)`

- **Deterministic** — same transaction → same id across re-runs, so re-processing
  a client is idempotent and never forks duplicates.
- **Computed on the normalized path** (step ①), so a cosmetic relabel in the
  source sheet that normalizes to the same token keeps the same id.

### Why ids-only on the board (the p2a↔p2b reconciliation)

The board stores ids; to see a transaction's source you look it up in
`position_map` by id. This keeps the board a pure lay­out structure and gives one
authoritative place for path/label data.

> **Seam note for p2b authors.** p2b's Operator prose is consistent with this —
> it "moves the `transaction_id` between board columns." Where a p2b example shows
> *paths* inside filled board columns, read that as a **human-readable
> projection** (resolve each id → `source_infile_path` via `position_map`), not a
> change to what's physically stored. The stored value is always the id. p2b's
> [design](../p2b-transaction-categorization/p2b-design.md) reuses this exact
> canonical id set so the two docs line up leaf-for-leaf.

---

## Worked example — mike-a, carried into p2b

The canonical id ↔ path map (reused verbatim by p2b-design so the seam gels):

| transaction_id | source_tab | source_infile_path | starts in |
| -------------- | ---------- | ------------------ | --------- |
| `a1b2c3d4` | Income | `INCOME.RENTAL_INCOME` | unassigned |
| `b2c3d4e5` | Income | `INCOME.REAL_ESTATE_1099` | unassigned |
| `c3d4e5f6` | Income | `INCOME.SOCIAL_SECURITY` | unassigned |
| `d4e5f6g7` | Income | `INCOME.TOTAL` | unassigned |
| `e5f6g7h8` | Expenses | `RENTAL_PROPERTY_EXPENSES.Internet_and_TV` | unassigned |
| `f6g7h8i9` | Expenses | `RENTAL_PROPERTY_EXPENSES.Insurance` | unassigned |
| `g7h8i9j0` | Expenses | `RENTAL_PROPERTY_EXPENSES.Property_Taxes` | unassigned |

p2a hands p2b: this `position_map` skeleton (all fields null), the label-only
`shape.tree` above, and a `board` with all seven ids in `unassigned`. p2b's job
is to move them into the right columns and fill the null fields — nothing p2a
produced needs re-deriving.

---

## What p2a deliberately does not do (scope fence)

Each of these belongs to a neighbor and must not leak into p2a:

- **Read or carry values** — values are enumerated then dropped; they stay in
  p1's `4_clean.json` / `3_result.json`. No amount ever reaches `shape.json`.
- **Categorize** — every `board_position` is null on exit. Assignment is p2b.
- **Create tax-form columns** — p2a lays down only inception columns; p2b creates
  the rest.
- **Call a model** — fully deterministic; a p2a run is byte-reproducible given
  the same inputs.

---

## Edge cases (test fixtures)

- [ ] Bare-number leaf → one record, path below tab
- [ ] Promoted single-row titleless leaf (orphan `TOTAL`) → path has no table segment
- [ ] Two source labels normalizing to the same token → id collision surfaced, not silently merged
- [ ] Re-run same `4_clean.json` → identical `transaction_id`s (idempotent)
- [ ] Multi-de-var (dict) leaf → one record per de-var, path extended (deferred-shape)
- [ ] Empty tab / empty sheet → no phantom records
- [ ] `state: null` (no-state entity) → context field carried through as null
