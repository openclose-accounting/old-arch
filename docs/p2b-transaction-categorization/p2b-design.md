# Design — p2b Transaction Categorization

Companion to [`p2b-spec.md`](./p2b-spec.md). The spec defines the roles
(Orchestrator, Sub-A Harness, Sub-Agent A, Operator), the dispatch packet, and
the output contracts. This document shows **how those parts gel into one flow**
and **how p2b's input exactly matches p2a's output** — it consumes the three
artifacts p2a emitted, category-labels them, and writes them back filled.

```
p2a  ──shape.json──────────▶  p2b  ──board.json (filled)────────▶  human review / p4
     ──position_map.json────▶       ──position_map.json (filled)──▶
     ──board.json───────────▶
   + client_id, tax_year, entity_type, state
```

**Scope (what this design does NOT cover):** no value access (Sub-A never reads
amounts — those stayed in p1's `4_clean.json`), no UI, no Drake entry (p4), no
splitting math, no `lookup_tax_rule` (p2c, deferred). p2b's single job is:
*resolve each transaction to one tax position (or flag/escalation) and write it
back*. Extraction is p1; restructure + identity + init is p2a.

---

## The seam p2b owns — p2a → p2b (input contract)

p2b's inputs **are** p2a's three outputs, unchanged, plus the four context
fields the caller threads through (they originated as p2a `run()` params, not from
p1). The contract p2b relies on p2a having guaranteed:

| From p2a | p2b uses it as | Relied-on invariant |
| -------- | -------------- | ------------------- |
| `shape.json` (labels only) | `input_range.shape` — the **whole** tree handed to every Sub-A, every dispatch | Zero values present, so Sub-A structurally *cannot* see amounts |
| `position_map.json` (null skeleton) | The record set the Operator resolves keys against and fills | One record per leaf, keyed by stable `transaction_id`, all assignment fields null |
| `board.json` (ids in `unassigned`) | The workspace ids get moved through | Only inception columns (`unassigned`/`flagged`/`skip`); ids only, never paths |

Because p2a already assigned every `transaction_id`, p2b **never mints identity** —
it only moves and fills. The binding key across the seam is `transaction_id`; the
Sub-A-facing key is `source_infile_path` (which the Operator maps back to an id).

> **Canonical id set (shared with [p2a-design](../p2a-shape-board/p2a-design.md)).**
> This doc reuses p2a's exact worked-example ids so the two gel leaf-for-leaf —
> see the [worked example](#worked-example--mike-a-end-to-end).

---

## Roles as a data flow

The spec lists four roles; here is how a transaction actually moves through them.
The key architectural rule: **only the Operator writes** to `board.json` /
`position_map.json`. Everything else produces proposals.

```
                    full shape (every time)
Orchestrator ──dispatch packet(s)──▶ Sub-A Harness ──assembled session──▶ Sub-Agent A
   split scope,                        Assemble / validate /                 pure reasoning,
   pick output_range,                  cap / completion check                flat JSON map out
   assign A-n                                │                                    │
        ▲                                    │ validated {path: position}         │
        │ escalation (bad output_range)      ▼                                    │
        └──────────────────────────── Operator ◀───────────────────────────────┘
                                    resolve path→id, move column,
                                    append edit_log, hold clashes
                                          │
                                          ▼
                            board.json + position_map.json (filled)
```

### Orchestrator — dumb dispatcher (no relevance judgment)

Splits the transaction set into scoped ranges, one **Sub-Agent A** (`A-n`,
ascending, never reused) per range. It hands each Sub-A the **entire** shape —
**no pre-filtering** — and picks the `output_range` (the relevant slice of the
[Position Registry](./p2b-spec.md#position-registry)) for that scope. That's the
whole of its intelligence: *how many Sub-As, which transactions each writes, which
position vocabulary each is allowed*. It does **not** decide what shape sections
are relevant — that's pushed into the Sub-A Harness, so the Orchestrator stays
trivially correct.

### Sub-A Harness — one per Sub-A, owns *Assemble* + gatekeeping

A **per-Sub-A** wrapper (not a shared component). It:

1. **Assembles** the session, branching on shape size:
   - **Small shape** → dump the whole shape in, one pass, full output.
   - **Large shape** → two-phase: (1) Sub-A skims top-level sections to pick which
     are relevant to its scope, (2) fed just those for the real decisions. Keeps
     context proportional to need without the Orchestrator pre-judging relevance.
2. **Validates** every output key resolves to an id **in this Sub-A's scope** and
   every value is a leaf in `output_range`.
3. **Caps** steps/turns; on hit, force-flags whatever's unresolved rather than
   spinning.
4. **Completion-checks** against its *own* record of scope coverage — not Sub-A's
   "I'm done." If any scoped id lacks a terminal outcome, it re-prompts with
   exactly the missing ids.
5. **Persists** the full run (packet + transcript + completion report), keyed by
   `agent_id`, permanently — this is what makes `edit_log` entries traceable to a
   specific `agent:A-n`.

### Sub-Agent A — 100% of the thinking, 0% of the writing

Works top-down through its shape slice. Parent grouping is strong signal (under
`RENTAL_PROPERTY_EXPENSES`, every child is presumptively Schedule E unless a
deviation signal appears). For each transaction it resolves to exactly one of:

- a **position** from `output_range`,
- a **flag** — real ambiguity *within* the menu (e.g. personal/business split) →
  human review,
- an **escalation** — nothing in `output_range` fits → back to the Orchestrator
  for a broader slice (the scope was wrong, not the taxonomy).

Output is **one flat JSON map**, no side-effecting tool calls:

```json
{
  "RENTAL_PROPERTY_EXPENSES.Insurance": "schedule_e.expenses.insurance",
  "RENTAL_PROPERTY_EXPENSES.Property_Taxes": "schedule_e.expenses.taxes"
}
```

Key = `source_infile_path` only (Operator knows tab/file/client from dispatch
context). Value = full Position Registry dot-path. Batching is implicit: shared
value = group decision.

### Operator — the only writer, deterministic queue consumer

Drains validated outputs from every concurrent Sub-A. Per entry:

1. Match `source_infile_path` → resolve `transaction_id` via `position_map`.
2. Write `board_position`, move the id between board columns (creating tax-form
   columns as needed — p2a only laid down inception columns).
3. Append `{ "by": "agent:A-n", "at": … }` to `edit_log`, stamp `updated_at`.
4. On a **clash** (same id already resolved by another concurrent Sub-A), hold it
   for a conflict check — never overwrite or crash. Merge-conflict resolution is
   the Operator's job, not Sub-A's.

---

## How the seam closes — p2b → downstream (output contract)

p2b writes the **same two artifacts back, filled**. It does not invent a new
schema; it populates the nulls p2a left.

- **`board.json`** — ids moved out of `unassigned` into tax-form / `flagged` /
  `skip` columns; `status: "agent_complete"`.
- **`position_map.json`** — every record's `board_position`, `flag`,
  `confidence`, `note`, `edit_log` filled. This is what human review and p4 (Drake)
  consume.

**edit_log attribution refines p2a's contract.** p2a wrote `edit_log: []` and
described `by` as `"agent" | human`. p2b makes the agent form specific:
`"agent:A-3"` — traceable to the persisted run of that exact Sub-A. Human review
later appends `{ "by": "shannon", … }`.

---

## Worked example — mike-a, end to end

Reusing p2a's canonical id set (the seam gels leaf-for-leaf):

| transaction_id | source_infile_path | Sub-A outcome | Operator lands it in |
| -------------- | ------------------ | ------------- | -------------------- |
| `a1b2c3d4` | `INCOME.RENTAL_INCOME` | `schedule_e.income.gross_rents` | `schedule_e_income` |
| `b2c3d4e5` | `INCOME.REAL_ESTATE_1099` | `schedule_e.income.gross_rents` | `schedule_e_income` |
| `c3d4e5f6` | `INCOME.SOCIAL_SECURITY` | `form_1040.line_6a` | `form_1040_other` |
| `d4e5f6g7` | `INCOME.TOTAL` | *skip* (computed total, no tax entry) | `skip` |
| `e5f6g7h8` | `RENTAL_PROPERTY_EXPENSES.Internet_and_TV` | **flag** (personal/business split unknown) | `flagged` |
| `f6g7h8i9` | `RENTAL_PROPERTY_EXPENSES.Insurance` | `schedule_e.expenses.insurance` | `schedule_e_expenses` |
| `g7h8i9j0` | `RENTAL_PROPERTY_EXPENSES.Property_Taxes` | `schedule_e.expenses.taxes` | `schedule_e_expenses` |

Filled `board.json` (ids only — the ids-vs-paths reconciliation lives in
[p2a-design](../p2a-shape-board/p2a-design.md#identity-the-load-bearing-decision);
stored values are always ids, a path view is a `position_map` lookup):

```json
{
  "source_file_name": "mike-a.xlsx", "client_id": "mike-a", "tax_year": 2024,
  "status": "agent_complete",
  "columns": {
    "unassigned": [],
    "schedule_e_income":  ["a1b2c3d4","b2c3d4e5"],
    "form_1040_other":    ["c3d4e5f6"],
    "schedule_e_expenses":["f6g7h8i9","g7h8i9j0"],
    "flagged":            ["e5f6g7h8"],
    "skip":               ["d4e5f6g7"]
  },
  "generated_at": "2026-06-30T10:05:00Z"
}
```

Filled `position_map.json` (one record shown — the flagged one):

```json
{
  "transaction_id": "e5f6g7h8",
  "client_id": "mike-a", "source_file_name": "mike-a.xlsx",
  "source_tab": "Expenses",
  "source_infile_path": "RENTAL_PROPERTY_EXPENSES.Internet_and_TV",
  "board_position": "schedule_e.expenses.utilities",
  "flag": "Personal/business split unknown — confirm % with client",
  "edit_log": [{ "by": "agent:A-2", "at": "2026-06-30T10:05:00Z" }],
  "confidence": 0.55, "note": null,
  "created_at": "2026-06-30T10:00:00Z", "updated_at": "2026-06-30T10:05:00Z"
}
```

Every id p2a placed in `unassigned` now has a terminal home; every null field p2a
left is now written or intentionally null (`board_position: null` for skips).
Nothing p2a produced had to be re-derived — p2b only moved and filled.

---

## Phase outputs on disk (persistence layout)

The spec requires every run — dispatch packet, full session transcript,
completion report — persisted **permanently, keyed by `agent_id`** (that's what
makes `edit_log` attribution traceable). Like p1's numbered phase outputs, p2b
writes an ordered set of artifacts, and the **Operator's two files are last**:

```
output/<client_id>/<tax_year>/p2b/
  1_dispatch.json              ← Orchestrator: all packets for the run
  runs/A-1/2_session.json      ← Sub-A Harness: assembled session (Assemble output)
  runs/A-1/3_transcript.json   ← Sub-Agent A: every turn's flat map
  runs/A-1/4_report.json       ← Sub-A Harness: completion report
  runs/A-2/2_session.json
  runs/A-2/3_transcript.json
  runs/A-2/4_report.json
  5_board.json                 ← Operator: filled board   (FINAL)
  5_position_map.json          ← Operator: filled map      (FINAL)
```

| # | Written by | Artifact | One per |
| - | ---------- | -------- | ------- |
| 1 | Orchestrator | `1_dispatch.json` | run |
| 2 | Sub-A Harness | `2_session.json` | Sub-A |
| 3 | Sub-Agent A | `3_transcript.json` (all turns) | Sub-A |
| 4 | Sub-A Harness | `4_report.json` | Sub-A |
| 5 | Operator | `5_board.json` + `5_position_map.json` | run (final) |

The full trace below walks these artifacts for mike-a, in order.

---

## Full role-output trace (mike-a)

One run, two Sub-As: **A-1** = Income scope (single clean turn), **A-2** = Expenses
scope (**two turns** — demonstrates the completion check re-prompting a Sub-A that
left an id unresolved). Every role's output is shown; the Operator's is last.

### ① Orchestrator → `1_dispatch.json`

Splits the seven transactions into two scoped ranges, assigns `A-1`/`A-2`, hands
each the **whole** shape (elided below — it's identical to p2a's `shape.json`
every time) and a scope-relevant `output_range` slice of the Position Registry:

```json
{
  "run_id": "mike-a-2024-r1",
  "packets": [
    {
      "sub_agent_id": "A-1",
      "client_background": { "client_id": "mike-a", "entity_type": "individual",
                             "tax_year": 2024, "state": "ID", "country": "United States" },
      "input_range": {
        "shape": "… full shape.json tree …",
        "transactions": [
          { "id": "a1b2c3d4", "path": "INCOME.RENTAL_INCOME" },
          { "id": "b2c3d4e5", "path": "INCOME.REAL_ESTATE_1099" },
          { "id": "c3d4e5f6", "path": "INCOME.SOCIAL_SECURITY" },
          { "id": "d4e5f6g7", "path": "INCOME.TOTAL" }
        ]
      },
      "output_range": {
        "income": { "gross_rents": "schedule_e.income.gross_rents" },
        "other":  { "social_security": "form_1040.line_6a" }
      },
      "orchestrator_instructions": ["Computed TOTAL rows carry no tax entry — skip."],
      "client_notes": [],
      "user_notes": ["Flag anything under 85% confidence this season."]
    },
    {
      "sub_agent_id": "A-2",
      "client_background": { "client_id": "mike-a", "entity_type": "individual",
                             "tax_year": 2024, "state": "ID", "country": "United States" },
      "input_range": {
        "shape": "… full shape.json tree …",
        "transactions": [
          { "id": "e5f6g7h8", "path": "RENTAL_PROPERTY_EXPENSES.Internet_and_TV" },
          { "id": "f6g7h8i9", "path": "RENTAL_PROPERTY_EXPENSES.Insurance" },
          { "id": "g7h8i9j0", "path": "RENTAL_PROPERTY_EXPENSES.Property_Taxes" }
        ]
      },
      "output_range": {
        "expenses": {
          "insurance": "schedule_e.expenses.insurance",
          "taxes": "schedule_e.expenses.taxes",
          "utilities": "schedule_e.expenses.utilities"
        }
      },
      "orchestrator_instructions": ["RENTAL_PROPERTY_EXPENSES → presumptively Schedule E."],
      "client_notes": [
        { "note_id": "n-042", "applies_to": "e5f6g7h8",
          "info": "Internet/TV — business vs personal % not confirmed.",
          "source": "intake", "created_at": "2024-11-02" }
      ],
      "user_notes": ["Flag anything under 85% confidence this season."]
    }
  ]
}
```

### ② Sub-A Harness (A-2) → `runs/A-2/2_session.json` (Assemble output)

The Harness measures the shape. mike-a is **small**, so it takes the one-pass
branch: whole shape in, ready to run. (For a large shape it would emit a
two-phase session — a section-skim prompt first, then a categorize prompt scoped
to the sections the skim picked; noted here, not exercised by mike-a.)

```json
{
  "sub_agent_id": "A-2",
  "assemble_mode": "small_shape_single_pass",
  "assembled_context": {
    "shape": "… full shape.json tree …",
    "scope_transactions": ["e5f6g7h8", "f6g7h8i9", "g7h8i9j0"],
    "output_range": {
      "expenses": { "insurance": "schedule_e.expenses.insurance",
                    "taxes": "schedule_e.expenses.taxes",
                    "utilities": "schedule_e.expenses.utilities" }
    },
    "client_notes": [{ "note_id": "n-042", "applies_to": "e5f6g7h8", "info": "Internet/TV — business vs personal % not confirmed." }],
    "user_notes": ["Flag anything under 85% confidence this season."]
  },
  "caps": { "max_turns": 6, "max_steps": 40 },
  "scope_ledger": { "e5f6g7h8": "pending", "f6g7h8i9": "pending", "g7h8i9j0": "pending" }
}
```

### ③ Sub-Agent A-2 → `runs/A-2/3_transcript.json` (all turns)

**Turn 1** — A-2 resolves the two clean expenses but omits `e5f6g7h8` (the client
note flags an unconfirmed split; Sub-A leaves it rather than guessing):

```json
{
  "RENTAL_PROPERTY_EXPENSES.Insurance": "schedule_e.expenses.insurance",
  "RENTAL_PROPERTY_EXPENSES.Property_Taxes": "schedule_e.expenses.taxes"
}
```

The Harness runs its **completion check** against `scope_ledger`: `e5f6g7h8` is
still `pending`. It does **not** trust "I'm done" — it re-prompts A-2 with exactly
the missing id.

**Turn 2** — re-prompted with `[e5f6g7h8]`, A-2 can't resolve a clean position
(personal/business split unknown) and **flags** it. Flag encoding is an
[open question](#open-questions-carried-from-the-spec); this design shows the
sidecar-object convention:

```json
{
  "RENTAL_PROPERTY_EXPENSES.Internet_and_TV": {
    "outcome": "flag",
    "position": "schedule_e.expenses.utilities",
    "reason": "Personal/business split unknown — confirm % with client",
    "confidence": 0.55
  }
}
```

> **Escalation shape (not hit here).** Had nothing in `output_range` fit, A-2 would
> emit `{ "…path…": { "outcome": "escalation", "reason": "no expenses leaf covers HOA capital assessment" } }`,
> routing back to the Orchestrator for a broader slice — not to human review.

A-1's transcript is analogous but single-turn (all four Income items resolve
cleanly; `INCOME.TOTAL` → skip per the orchestrator instruction).

### ④ Sub-A Harness (A-2) → `runs/A-2/4_report.json` (completion report)

Derived **mechanically from scope coverage**, not from Sub-A's self-report:

```json
{
  "agent_id": "A-2",
  "status": "complete",
  "assigned": 3,
  "turns": 2,
  "flagged": ["e5f6g7h8"],
  "escalations": [],
  "positions_used": ["schedule_e.expenses.insurance", "schedule_e.expenses.taxes"],
  "unresolved": []
}
```

A-1's report: `{ "agent_id": "A-1", "status": "complete", "assigned": 4, "turns": 1, "flagged": [], "escalations": [], "positions_used": ["schedule_e.income.gross_rents", "form_1040.line_6a"], "unresolved": [] }`.

### ⑤ Operator → `5_board.json` + `5_position_map.json` (FINAL)

The Operator drains both Sub-As' validated outputs, resolves each
`source_infile_path` → `transaction_id`, moves ids between columns (creating the
tax-form columns), and appends `edit_log`. This is the **last** output of p2b.

`5_board.json`:

```json
{
  "source_file_name": "mike-a.xlsx", "client_id": "mike-a", "tax_year": 2024,
  "status": "agent_complete",
  "columns": {
    "unassigned": [],
    "schedule_e_income":  ["a1b2c3d4","b2c3d4e5"],
    "form_1040_other":    ["c3d4e5f6"],
    "schedule_e_expenses":["f6g7h8i9","g7h8i9j0"],
    "flagged":            ["e5f6g7h8"],
    "skip":               ["d4e5f6g7"]
  },
  "generated_at": "2026-06-30T10:05:00Z"
}
```

`5_position_map.json` (all seven records filled; three shown — a clean income, the
flagged expense, and the skipped total):

```json
[
  {
    "transaction_id": "a1b2c3d4", "client_id": "mike-a", "source_file_name": "mike-a.xlsx",
    "source_tab": "Income", "source_infile_path": "INCOME.RENTAL_INCOME",
    "board_position": "schedule_e.income.gross_rents",
    "flag": null, "confidence": 0.97, "note": null,
    "edit_log": [{ "by": "agent:A-1", "at": "2026-06-30T10:05:00Z" }],
    "created_at": "2026-06-30T10:00:00Z", "updated_at": "2026-06-30T10:05:00Z"
  },
  {
    "transaction_id": "e5f6g7h8", "client_id": "mike-a", "source_file_name": "mike-a.xlsx",
    "source_tab": "Expenses", "source_infile_path": "RENTAL_PROPERTY_EXPENSES.Internet_and_TV",
    "board_position": "schedule_e.expenses.utilities",
    "flag": "Personal/business split unknown — confirm % with client",
    "confidence": 0.55, "note": null,
    "edit_log": [{ "by": "agent:A-2", "at": "2026-06-30T10:05:00Z" }],
    "created_at": "2026-06-30T10:00:00Z", "updated_at": "2026-06-30T10:05:00Z"
  },
  {
    "transaction_id": "d4e5f6g7", "client_id": "mike-a", "source_file_name": "mike-a.xlsx",
    "source_tab": "Income", "source_infile_path": "INCOME.TOTAL",
    "board_position": null,
    "flag": null, "confidence": 1.0, "note": "Computed total — no direct tax entry",
    "edit_log": [{ "by": "agent:A-1", "at": "2026-06-30T10:05:00Z" }],
    "created_at": "2026-06-30T10:00:00Z", "updated_at": "2026-06-30T10:05:00Z"
  }
]
```

This pair is what human review and p4 consume — the end of the p1 → p2a → p2b
chain.

---

## What p2b deliberately does not do (scope fence)

- **Read values** — Sub-A works from `shape.json` (label-only); amounts never
  enter. A split (80/20 personal/business) is *flagged*, never *computed* — the
  math is human review's, downstream.
- **Mint identity** — `transaction_id`s come from p2a; p2b only resolves against
  them.
- **Invent taxonomy** — no entry in `output_range` fits → **escalate**, never add
  a new registry leaf.
- **Cite regulation** — `lookup_tax_rule` (p2c) is deferred until the
  treatment-vs-fact ambiguity heuristic exists.
- **Present / enter** — the UI consumes `position_map.json`; Drake entry is p4.

---

## Open questions carried from the spec

These are unresolved in the flat-map design and intentionally **not** decided
here (see [spec Open Questions](./p2b-spec.md#open-questions)):

1. **Confidence encoding** — `position_map` has a `confidence` slot (from p2a),
   but the flat map carries only a bare position. Needs a shape decision (value
   becomes `{ position, confidence }`?).
2. **Flag/escalation encoding** — a bare `path: position` map has no slot for
   "can't resolve." Needs a convention (sentinel value / sidecar list / null +
   reason).
3. **Streaming vs. single blob** — is the map incremental per turn (crash-safe,
   like the old tool-call harness) or one blob at session end?
4. **Escalation retry bound** — if a broader slice still doesn't fit, what's the
   terminal state?

---

## Edge cases (test fixtures)

- [ ] Whole-group batch (all `RENTAL_PROPERTY_EXPENSES` children → Schedule E) via shared value
- [ ] One child deviates from its parent group (personal-use signal) → flag, siblings still batch
- [ ] Position not in `output_range` → escalation back to Orchestrator, not human review
- [ ] Two concurrent Sub-As resolve the same id → Operator holds for conflict check
- [ ] Sub-A self-reports "done" but leaves a scoped id unresolved → Harness re-prompts missing ids
- [ ] Step/turn cap hit mid-run → remaining ids force-flagged, not spun
- [ ] Large shape → two-phase Assemble (skim sections, then categorize)
- [ ] Computed total (`INCOME.TOTAL`) → `skip` column, `board_position: null`
