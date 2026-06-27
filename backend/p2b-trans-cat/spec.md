# p2b — Transaction Categorization Agent

## Purpose

Take the structured JSON output from p1 and produce a stream of **categorization operations** — moves that assign each item to the correct tax category. The agent streams operations one at a time; the user accepts or rejects each. Values are never mutated.

---

## Core Design Principle: Tile Board

The p1 JSON is treated as an immutable board of tiles. Each leaf node in the JSON tree is a tile identified by its **path**. The agent does not rewrite JSON — it calls tools that move path references between category columns.

```
ORIGINAL JSON (immutable)                  BOARD OVERLAY (references only)
─────────────────────────                  ────────────────────────────────
Income.INCOME.RENTAL_INCOME  → 25163.22    unassigned:           [all paths start here]
Income.INCOME.SOCIAL_SECURITY → 36400.40   schedule_e_income:    []
Expenses.RENTAL.Internet_TV  → 2234.77     schedule_e_expenses:  []
Expenses.RENTAL.Idaho_Power  → 843.38      non_deductible:       []
...                                        flagged:              []
```

After the agent runs, the board records where each tile was moved. The resolved view is computed by joining original JSON values with accepted operations — the source file is never touched.

---

## Input

Output of p1 phase 4 (`4_clean.json`). Two shapes seen in practice:

**Aggregated labeled data** (mike-a — individual with rental property):
```json
{
  "Income": {
    "INCOME": {
      "SOCIAL SECURITY": 36400.40,
      "REAL ESTATE 1099": 31530.00,
      "RENTAL INCOME": 25163.22,
      "TOTAL": 93093.62
    }
  },
  "Expenses": {
    "RENTAL PROPERTY EXPENSES": {
      "Repairs, tools and parts": 1727.00,
      "Internet and TV": 2234.77,
      "Water, Sewer, Garbage": 652.18,
      "Idaho Power": 843.38,
      "Intermountain Gas": 351.61,
      "Lawn Maint": 70.00,
      "Cleaning": 545.00,
      "Other Maint": 337.00,
      "Irrigation": 45.00,
      "Supplies": 337.00,
      "Homeowners Insurance": 608.00,
      "Property Taxes": 1769.00
    }
  }
}
```

**Raw daily POS data** (chua-b — cafe with multiple outlets):
```json
{
  "Sheet1": {
    "Outlet: PAVILION-Harriston Chocolatier Cafe": {
      "Sun Feb 01 2026": { "Net Total": 2554.10, "AMEX": 116.60, "CASH": 280.20, ... },
      "Mon Feb 02 2026": { "Net Total": 1543.80, ... },
      ...
      "Subtotal": { "Net Total": 63932.15, "AMEX": 1478.60, "CASH": 8637.45, ... }
    }
  }
}
```

---

## Agent Tool Set

The agent has exactly four tools. It cannot read or write the original JSON.

> **Why four and not five:** an earlier version included `split` as an agent tool. It is now a **resolution action**, not an agent action — see the Split section below.

---

### `move(path, to_column, reason)`

**Goal:** assign one tile to one tax category with certainty.

Use when the agent is confident about the categorization with no ambiguity.

**Input tile:** `Income.INCOME.RENTAL_INCOME` = 25163.22

**Agent calls:**
```python
move(
    path="Income.INCOME.RENTAL_INCOME",
    to_column="schedule_e_income",
    reason="Gross rents received — Schedule E line 3"
)
```

**Operation emitted:**
```json
{
  "op_id": "op_001",
  "tool": "move",
  "path": "Income.INCOME.RENTAL_INCOME",
  "to_column": "schedule_e_income",
  "reason": "Gross rents received — Schedule E line 3",
  "rule_citation": "IRC § 61; Sch E line 3",
  "confidence": 0.97,
  "status": "pending"
}
```

**Resolved view contribution (if accepted):**
```json
{ "schedule_e_income": { "gross_rents": 25163.22 } }
```

---

### `group(paths, group_name, to_column, reason)`

**Goal:** batch-move multiple tiles that share the same categorization into one operation.

Use when many tiles have the same pattern and reviewing them one-by-one would be noise. Paths support wildcards.

**Input tiles:** 28 daily `Net Total` entries for the PAVILION outlet (Feb 1–28) plus a Subtotal row.

**Agent calls:**
```python
group(
    paths=["Sheet1.Outlet_PAVILION.*.Net_Total"],  # wildcard across all dates
    group_name="pavilion_feb_gross_revenue",
    to_column="gross_revenue",
    reason="Daily net sales for PAVILION outlet — 28 entries aggregate to MYR 63,932.15 monthly gross"
)
```

**Operation emitted:**
```json
{
  "op_id": "op_002",
  "tool": "group",
  "paths": [
    "Sheet1.Outlet_PAVILION.Sun_Feb_01.Net_Total",
    "Sheet1.Outlet_PAVILION.Mon_Feb_02.Net_Total",
    "... (28 paths)"
  ],
  "group_name": "pavilion_feb_gross_revenue",
  "to_column": "gross_revenue",
  "reason": "Daily net sales — aggregate to monthly gross",
  "confidence": 0.94,
  "status": "pending"
}
```

**Resolved view contribution (if accepted):**
```json
{ "gross_revenue": { "pavilion_feb_gross_revenue": 63932.15 } }
```

The resolved view sums all tiles in the group. The individual daily values remain intact in the original JSON.

---

### `flag(path, question)`

**Goal:** park a tile that needs client input before it can be categorized.

Use when the agent cannot determine the correct category or split ratio without more information. Flagged items flow directly into p3 (client Q&A).

**Input tile:** `Expenses.RENTAL.Internet_and_TV` = 2234.77

The agent queries p2a and gets back: *"deductible as business expense under IRC § 162, but only the business-use portion if line is shared with personal use."* The agent has no client memory for this item — doesn't know the personal/business ratio.

**Agent calls:**
```python
flag(
    path="Expenses.RENTAL.Internet_and_TV",
    question="Is the $2,234.77 Internet/TV bill 100% for the rental property, or is there personal use on the same line?"
)
```

**Operation emitted:**
```json
{
  "op_id": "op_003",
  "tool": "flag",
  "path": "Expenses.RENTAL.Internet_and_TV",
  "question": "Is the $2,234.77 Internet/TV bill 100% for the rental property, or is there personal use on the same line?",
  "rule_citation": "IRC § 162; partial deduction if mixed personal/business use",
  "confidence": 0.40,
  "status": "pending"
}
```

**What happens next (p3):** client answers "80% rental, 20% personal." The system records a split as the resolution of this flag — see Split below.

---

### `tag(path, tags)`

**Goal:** attach a reconciliation signal to a tile without moving it.

Use when the tile can be categorized but also needs to be cross-checked against another source (1099, payroll register, bank statement) before the value is trusted.

**Input tile:** `Income.INCOME.REAL_ESTATE_1099` = 31530.00

The agent moves it to `schedule_e_income`, then tags it for reconciliation:

```python
move(
    path="Income.INCOME.REAL_ESTATE_1099",
    to_column="schedule_e_income",
    reason="1099 real estate income — Schedule E"
)
tag(
    path="Income.INCOME.REAL_ESTATE_1099",
    tags=["reconcile_against_1099_misc", "verify_payer_amount"]
)
```

**Operations emitted:** a `move` op + a `tag` op on the same path. The tag does not change the tile's column — it adds metadata that the reconciliation check pass reads after categorization is complete.

**Reconciliation check output (if mismatch found):**
```json
{
  "check": "1099_income_vs_recorded",
  "path": "Income.INCOME.REAL_ESTATE_1099",
  "recorded": 31530.00,
  "expected_from_1099": 32000.00,
  "delta": 470.00,
  "action": "flag — amount mismatch, confirm with client"
}
```

---

## Split — Resolution Action, Not Agent Tool

`split` is not called by the agent. It is recorded by the system when a flagged item is resolved with a partial-use answer from the client.

**Why it exists:** the "no value mutation" constraint means a $2,234.77 tile cannot be broken into two tiles of $1,787.82 and $446.95. `split` records proportional weights so the resolved view can compute the allocations without touching the original value.

**Why it is not an agent tool:** the agent never knows the ratio upfront — that's exactly why it flags. The ratio comes from the client in p3. Treating split as a resolution action (not an agent action) keeps the agent's tool surface clean and makes the flow explicit: flag → client answers → split recorded as resolution.

**Resolution flow:**
```
op_003 (flag) — status: pending
  → p3 sends question to client
  → client replies: "80% rental, 20% personal"
  → system resolves op_003:

{
  "op_id": "op_003",
  "tool": "flag",
  "status": "resolved",
  "resolution": {
    "type": "split",
    "splits": [
      { "column": "schedule_e_expenses", "pct": 0.80 },
      { "column": "non_deductible",      "pct": 0.20 }
    ]
  }
}
```

**Resolved view contribution:**
```json
{
  "schedule_e_expenses": { "internet_tv_rental_share": 1787.82 },
  "non_deductible":      { "internet_tv_personal_share": 446.95 }
}
```

**Exception — agent CAN suggest a split:** if client memory contains a confirmed prior-year ratio, the agent emits a `move` with a split suggestion pre-filled, and the user can accept without going to p3:
```python
move(
    path="Expenses.RENTAL.Internet_and_TV",
    to_column="schedule_e_expenses",
    reason="80% rental share — ratio confirmed in prior year",
    suggested_split={"schedule_e_expenses": 0.80, "non_deductible": 0.20}
)
```

---

## Board Columns

| Column | Tax meaning |
|--------|-------------|
| `schedule_c_income` | Sole prop gross receipts |
| `schedule_c_expenses` | Sole prop deductible expenses |
| `schedule_e_income` | Rental / pass-through income |
| `schedule_e_expenses` | Rental expenses |
| `cogs` | Cost of goods sold |
| `gross_revenue` | Top-line revenue before sub-categorization |
| `owner_draws` | Non-deductible owner distributions |
| `non_deductible` | Confirmed non-deductible items |
| `capital_expenditure` | Depreciable assets — not expensed |
| `flagged` | Needs client confirmation (→ p3) |
| `unassigned` | Default starting column for all tiles |

Agent may create client-specific columns for unusual items.

---

## Operation Log Schema

```json
{
  "op_id": "op_003",
  "tool": "flag",
  "path": "Expenses.RENTAL.Internet_and_TV",
  "question": "Is the $2,234.77 Internet/TV bill 100% for the rental property?",
  "rule_citation": "IRC § 162; partial deduction if mixed personal/business use",
  "confidence": 0.40,
  "status": "pending",
  "resolution": null,
  "created_at": "2026-06-27T10:00:00Z",
  "resolved_at": null,
  "resolved_by": null
}
```

`status`: `pending` → `accepted` | `rejected` | `resolved`
`resolved_by`: `"human"` or `"agent"` (auto-accepted on high confidence + prior memory)

---

## Agent Processing Strategy

The agent thinks in **pattern clusters**, not tile-by-tile:

```
1. Scan all leaf paths in the input JSON
2. Skip TOTAL/Subtotal rows — these are computed, not source tiles
3. Group by pattern:
   - Same payee / outlet name
   - Recurring same amount
   - Same description pattern
4. Per cluster → one operation (move or group)
5. Outliers within a cluster → individual flag
```

This collapses a large JSON into a manageable operation queue. The 28 daily PAVILION entries become one `group` op. The mike-a expense list (~12 items) becomes ~4 `move` ops + ~2 `flag` ops.

### p2a rule lookups

On ambiguous tiles the agent calls p2a before deciding:
```python
rule = lookup_tax_rule(
    description="Internet and TV expense, rental property",
    entity_type="individual",
    tax_year=2024,
    state="ID"
)
```
High-confidence rule → `move`.
Low-confidence or mixed-use signal → `flag` with the specific uncertainty as the question.

---

## Memory Layers

**Per-client** (persists across tax years):
- Confirmed payee → category mappings
- Confirmed split ratios for recurring mixed-use items
- Prior-year categorization patterns

**Cross-client** (anonymized, opt-in):
- Common payee → category patterns
- Industry patterns (e.g., cafe POS data shape → revenue recognition approach)

Client memory is checked before the agent runs. Known patterns emit pre-filled operations at high confidence. Human corrections write back to client memory immediately.

---

## Reconciliation Checks

Run as a second pass after initial categorization. Emit `flag` operations for anything that doesn't add up.

| Check | Signal |
|-------|--------|
| 1099 cross-check | Tagged income tiles vs. 1099-K / 1099-NEC amounts |
| Missing months | Category active 11 months → flag the gap |
| Round-number transactions | Potential owner draw or manual transfer |
| Duplicate amount on same date | Flag for review |
| POS payment method totals | AMEX+CASH+MASTER+... should equal Net Total |
| Personal expense signals | Known personal-use payees in business expenses |

---

## Output

### Operation log
Primary output — consumed by the UI for accept/reject flow and by p3 to generate client questions from flagged items.

### Resolved view (computed, read-only)
Derived from original JSON + accepted operations. Input to p4 (Drake data entry).

```json
{
  "client": "mike-a",
  "tax_year": 2024,
  "entity_type": "individual",
  "resolved": {
    "schedule_e": {
      "income": {
        "gross_rents": 25163.22,
        "real_estate_1099": 31530.00
      },
      "expenses": {
        "repairs_tools_parts": 1727.00,
        "water_sewer_garbage": 652.18,
        "idaho_power": 843.38,
        "intermountain_gas": 351.61,
        "lawn_maintenance": 70.00,
        "cleaning": 545.00,
        "other_maintenance": 337.00,
        "irrigation": 45.00,
        "supplies": 337.00,
        "homeowners_insurance": 608.00,
        "property_taxes": 1769.00,
        "internet_tv_rental_share": null
      }
    },
    "non_taxable": {
      "social_security": 36400.40
    }
  },
  "pending_flags": 2,
  "operation_log": "operations.json"
}
```

`internet_tv_rental_share` is null until the flag is resolved with a client-confirmed split ratio.

---

## Interface

```python
run_trans_cat(
    p1_output: dict,
    client_id: str,
    tax_year: int,
    entity_type: str,   # "individual" | "sole_prop" | "s_corp" | "partnership"
    state: str | None,
) -> OperationStream    # async generator of Operation objects
```

---

## Build Sequence

1. **Board data model + operation log schema** — foundation for everything else
2. **Four agent tools** (move, group, flag, tag) with JSON path resolution
3. **Split resolution mechanism** — recorded on flag resolution, not agent-initiated
4. **Agent + system prompt** wired to the four tools, processes p1 output
5. **p2a integration** — rule lookup on ambiguous tiles
6. **Client memory layer** — per-client payee → category cache + split ratio cache
7. **Reconciliation checks** — second-pass after categorization
8. **Resolved view computation** — joins original JSON + accepted ops
9. **Cross-client memory** — post-MVP

---

## Non-Goals

- No value mutation — ever
- No UI in this phase (UI is a separate layer consuming the operation stream)
- No Drake integration (that is p4)
- No multi-currency handling in v1
