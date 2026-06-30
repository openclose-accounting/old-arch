# p2b — Transaction Categorization Agent

## Purpose

Take the structured JSON output from p1 and produce a set of **categorization operations** — moves that assign each item to the correct tax category. The agent streams operations one at a time; the user accepts or rejects each. Values are never mutated.

---

## Core Design Principle: Tile Board

The p1 JSON is treated as an immutable board of tiles. Each node in the JSON tree is a tile identified by its **path**. The agent does not rewrite JSON — it calls tools that move path references between category columns.

```
ORIGINAL JSON (immutable)          BOARD OVERLAY (references only)
─────────────────────────          ────────────────────────────────
Income.INCOME.RENTAL_INCOME        unassigned:      [all paths]
  → 25163.22                       schedule_e_income: []
                                   schedule_e_expenses: []
Expenses.RENTAL.Internet_and_TV    flagged:         []
  → 2234.77                        non_deductible:  []
```

After the agent runs, the board overlay records where each tile was moved. The resolved view is computed by joining the original JSON values with accepted operations — the source file is never touched.

---

## Input

Output of p1 (phase 4 clean JSON). Examples:

**Aggregated labeled data** (mike-a style):

```json
{
  "data": {
    "Income": { "INCOME": { "RENTAL_INCOME": 25163.22, ... } },
    "Expenses": { "RENTAL PROPERTY EXPENSES": { "Internet and TV": 2234.77, ... } }
  }
}
```

**Raw daily sales by payment method** (chua-b style):

```json
{
  "data": {
    "Sheet1": {
      "Outlet: PAVILION-Harriston": {
        "Sun Feb 01 2026 ...": { "Net Total": 2554.10, "CASH": 280.20, ... },
        ...
        "Subtotal": { "Net Total": 63932.15, ... }
      }
    }
  }
}
```

The agent must handle both: data that's already labeled with human category names, and raw transactional data that requires aggregation reasoning.

---

## Agent Tool Set

The agent may only call these five tools. It cannot read or write the original JSON.

### `move(path, to_column, reason)`

Move a single tile to a category column.

```python
move(
    path="Income.INCOME.RENTAL_INCOME",
    to_column="schedule_e_income",
    reason="Gross rents received — Schedule E line 3"
)
```

### `group(paths, group_name, relationship, to_column, reason)`

Collect a set of tiles into a named group, applying a defined relationship across them. `group_name` must be taken directly from the input data (e.g. a parent key or label already present in the JSON) — the agent must not invent or generate it. `relationship` defines how the tiles combine; currently only `"sum"` is supported.

```python
group(
    paths=["Sheet1.Outlet_PAVILION.*.Net_Total"],
    group_name="Outlet: PAVILION-Harriston",   # taken verbatim from input data
    relationship="sum",
    to_column="gross_revenue",
    reason="Daily net sales — sum to monthly gross for Schedule C line 1"
)
```

### `split(path, splits)`

Record a proportional split across columns without changing the value. The resolved view does the math.

```python
split(
    path="Expenses.RENTAL.Internet_and_TV",
    splits=[
        {"column": "schedule_e_expenses", "pct": 0.80, "reason": "Rental property share"},
        {"column": "non_deductible", "pct": 0.20, "reason": "Personal use — confirm with client"}
    ]
)
```

### `flag(path, question)`

Park a tile in the flagged column and attach a specific client question. These flow directly into p3 (client Q&A).

```python
flag(
    path="Expenses.RENTAL.Internet_and_TV",
    question="Is the $2,234.77 Internet/TV bill 100% for the rental property, or is there any personal use?"
)
```

### `tag(path, tags)`

Attach metadata without moving. Used for reconciliation signals.

```python
tag(
    path="Income.INCOME.REAL_ESTATE_1099",
    tags=["reconcile_against_1099", "verify_1099_amount"]
)
```

---

## Board Columns

Standard columns. The agent may also create client-specific columns for unusual items.


| Column                | Tax meaning                            |
| --------------------- | -------------------------------------- |
| `schedule_c_income`   | Sole prop gross receipts               |
| `schedule_c_expenses` | Sole prop deductible expenses          |
| `schedule_e_income`   | Rental / pass-through income           |
| `schedule_e_expenses` | Rental expenses                        |
| `cogs`                | Cost of goods sold                     |
| `gross_revenue`       | Top-line revenue before categorization |
| `owner_draws`         | Non-deductible owner distributions     |
| `non_deductible`      | Confirmed non-deductible items         |
| `capital_expenditure` | Depreciable assets, not expensed       |
| `flagged`             | Needs client confirmation (→ p3)       |
| `unassigned`          | Default starting column for all tiles  |


---

## Operation Log Schema

```json
{
  "op_id": "op_003",
  "tool": "flag",
  "path": "Expenses.RENTAL.Internet_and_TV",
  "question": "Is the $2,234.77 Internet/TV bill 100% for the rental property?",
  "rule_citation": "IRC § 162; partial deduction if mixed personal/business use",
  "confidence": 0.55,
  "status": "pending",
  "created_at": "2026-06-27T10:00:00Z",
  "resolved_at": null,
  "resolved_by": null
}
```

`status` values: `pending` → `accepted` | `rejected` | `modified`
`resolved_by`: `"agent"` (auto-accepted high-confidence) or `"human"`

---

## Agent Processing Strategy

The agent does not process tile-by-tile. It thinks in **pattern clusters**:

```
1. Scan all paths in the input JSON
2. Group by semantic similarity:
   - Same payee / outlet
   - Recurring amounts (subscriptions, payroll)
   - Matching description patterns
3. Per cluster: make ONE categorization decision → emit ONE operation
4. Flag outliers within a cluster individually
```

This collapses hundreds of line items into a manageable operation queue. Example: 28 daily Net_Total entries for one outlet → one `group` operation.

### Agent calls p2a for rule lookups

When the agent encounters an ambiguous tile, it calls p2a:

```python
rule = lookup_tax_rule(
    description="Internet and TV expense, rental property",
    entity_type="individual",
    tax_year=2024,
    state="ID"
)
# Returns: rule summary, citation, deductibility, caveats, confidence
```

High-confidence rule matches → `move` with citation attached.
Low-confidence or ambiguous → `flag` with the specific uncertainty as a question.

---

## Memory Layers

### Per-client memory

Stored per client, persists across tax years:

- Payee → category mappings confirmed by human
- Known recurring items (rent, payroll, subscriptions)
- Prior-year categorization patterns

### Cross-client memory

Aggregated patterns across clients (anonymized):

- Common payee → category mappings
- Industry-specific patterns (e.g., cafe POS data → revenue recognition approach)

On each run, client memory is checked first. Known patterns skip the agent and emit pre-filled operations at high confidence. Human corrections are written back to client memory immediately.

---

## Reconciliation Checks

Run after initial categorization. Flags are emitted as `flag` operations.


| Check                               | Signal                                                          |
| ----------------------------------- | --------------------------------------------------------------- |
| 1099 income vs. recorded revenue    | Tag income tiles for cross-check against 1099-K / 1099-NEC      |
| Missing months                      | If a category has 11 months of activity, flag the gap           |
| Round-number transactions           | Flag as potential owner draw or manual transfer                 |
| Duplicate amounts on same date      | Flag for review                                                 |
| Payment method totals vs. Net Total | For POS data: AMEX+CASH+MASTER+VISA+... should sum to Net Total |
| Personal expense signals            | Flag payees that commonly indicate personal spend               |


---

## Output

### Operation log

The primary output — a list of operations with statuses. Consumed by the UI for accept/reject flow and by p3 for question generation.

### Resolved view (computed)

Derived from original JSON + accepted operations. Structured by tax form/schedule. Used as input to p4 (Drake data entry).

```json
{
  "client": "mike-a",
  "tax_year": 2024,
  "entity_type": "individual",
  "resolved": {
    "schedule_e": {
      "income": { "gross_rents": 25163.22 },
      "expenses": {
        "repairs": 1727.00,
        "utilities": 652.18,
        ...
      }
    }
  },
  "pending_flags": 3,
  "operation_log": "operations.json"
}
```

---

## Interface

```python
run_trans_cat(
    p1_output: dict,          # parsed 4_clean.json from p1
    client_id: str,
    tax_year: int,
    entity_type: str,         # "individual" | "sole_prop" | "s_corp" | "partnership"
    state: str | None,
) -> OperationStream          # async generator of Operation objects
```

---

## Build Sequence

1. **Board data model + operation log schema** — foundation for everything else
2. **Five agent tools** (move, group, split, flag, tag) with path resolution
3. **Agent + system prompt** wired to the five tools, processes p1 output
4. **p2a integration** — rule lookup on ambiguous tiles
5. **Client memory layer** — per-client payee → category cache
6. **Reconciliation checks** — post-categorization pass
7. **Resolved view computation** — joins original JSON + accepted ops
8. **Cross-client memory** — post-MVP

---

## Non-Goals

- No value mutation — ever
- No UI in this phase (UI is a separate layer that consumes the operation stream)
- No Drake integration here (that is p4)
- No multi-currency handling in v1

