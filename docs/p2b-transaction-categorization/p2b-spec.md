# p2b — Categorization Agent

## Purpose

Read `shape.json` and `board.json` from p2a, reason about tax treatment for each item, and populate the board by moving paths from `unassigned` into the correct category columns. Output a filled `board.json` and a derived `position_map.json`.

The agent works at the category level, not the value level. It never sees transaction amounts.

---

## Inputs

- `shape.json` — compact path tree (from p2a)
- `position_map.json` — skeleton with all paths present, fields null (from p2a)
- `board.json` — initialized workspace with all paths in `unassigned` (from p2a)
- Context: `client_id`, `tax_year`, `entity_type`, `state`

---

## Agent Reasoning Flow

```
1. Read shape — understand what groupings exist
   (e.g., "there is a RENTAL_PROPERTY_EXPENSES section → this is a Schedule E client")

2. Decide which standard columns apply for this entity/context
   (individual with rental → schedule_e_income + schedule_e_expenses)

3. For each path in unassigned:
   a. Infer tax treatment from label + parent grouping
   b. Call p2c (regulation lookup) if treatment is ambiguous
   c. Move path to the right column OR to flagged

4. Output filled board + position_map
```

The agent works top-down through the shape tree. Parent groupings carry strong signal — if the parent says `RENTAL_PROPERTY_EXPENSES`, every child is presumptively a Schedule E expense unless there's a reason to deviate (personal use signal, capital expenditure, etc.).

---

## Agent Tool: `assign(transaction_id, position, confidence, flag, note)`

The only write action the agent takes. Writes the position fields on the position_map record. The board column is derived automatically from the position (e.g. `schedule_e.expenses.*` → `schedule_e_expenses`).

```python
assign(
    transaction_id="a1b2c3d4",
    position="schedule_e.expenses.insurance",
    confidence=0.97,
    flag=None,
    note=None
)

assign(
    transaction_id="e5f6g7h8",
    position="schedule_e.expenses.utilities",
    confidence=0.55,
    flag="Personal/business split unknown — confirm % with client",
    note=None
)

assign(
    transaction_id="i9j0k1l2",
    position=None,
    confidence=1.0,
    flag=None,
    note="Computed total — no direct tax entry"
)
```

Every transaction_id gets exactly one `assign` call. The agent must assign all — nothing stays in `unassigned`. The agent resolves what each transaction_id refers to by cross-referencing the shape tree (the board uses ids; the shape has the labels).

---

## Agent Tool: `lookup_tax_rule(description, entity_type, tax_year, state)` — p2c

Called when a label is ambiguous. Returns a rule summary, citation, suggested column/position, and confidence. (p2c spec covers implementation.)

```python
rule = lookup_tax_rule(
    description="Internet and TV expense, rental property",
    entity_type="individual",
    tax_year=2024,
    state="ID"
)
# → { suggested_column, suggested_position, confidence, citation, caveats }
```

High-confidence result → use it directly in `assign`.
Low-confidence or mixed → assign to `flagged` with the caveat as the note.

---

## Output 1: `board.json` (filled)

Same structure as p2a's initialized board, with columns now populated:

```json
{
  "source_file_name": "mike-a.xlsx",
  "client_id": "mike-a",
  "tax_year": 2024,
  "status": "agent_complete",
  "columns": {
    "unassigned": [],
    "schedule_e_income": [
      "Income.INCOME.RENTAL_INCOME",
      "Income.INCOME.REAL_ESTATE_1099"
    ],
    "form_1040_other": [
      "Income.INCOME.SOCIAL_SECURITY"
    ],
    "schedule_e_expenses": [
      "Expenses.RENTAL_PROPERTY_EXPENSES.Repairs_tools_parts",
      "Expenses.RENTAL_PROPERTY_EXPENSES.Idaho_Power",
      "Expenses.RENTAL_PROPERTY_EXPENSES.Intermountain_Gas",
      "Expenses.RENTAL_PROPERTY_EXPENSES.Lawn_Maint",
      "Expenses.RENTAL_PROPERTY_EXPENSES.Cleaning",
      "Expenses.RENTAL_PROPERTY_EXPENSES.Other_Maint",
      "Expenses.RENTAL_PROPERTY_EXPENSES.Irrigation",
      "Expenses.RENTAL_PROPERTY_EXPENSES.Supplies",
      "Expenses.RENTAL_PROPERTY_EXPENSES.Insurance",
      "Expenses.RENTAL_PROPERTY_EXPENSES.Property_Taxes"
    ],
    "flagged": [
      "Expenses.RENTAL_PROPERTY_EXPENSES.Internet_and_TV"
    ],
    "skip": [
      "Income.INCOME.TOTAL"
    ],
    "schedule_c_income": [],
    "schedule_c_expenses": [],
    "non_deductible": []
  },
  "generated_at": "2026-06-30T10:05:00Z"
}
```

---

## Output 2: `position_map.json` (filled)

The skeleton from p2a, now fully populated. Every path that was null is now assigned. This is what downstream steps (human review, p4 Drake entry) actually consume.

```json
[
  {
    "transaction_id": "a1b2c3d4",
    "client_id": "mike-a",
    "source_file_name": "mike-a.xlsx",
    "source_tab": "Income",
    "source_infile_path": "INCOME.RENTAL_INCOME",
    "board_position": "schedule_e.income.gross_rents",
    "flag": null,
    "edit_log": [{ "by": "agent", "at": "2026-06-30T10:05:00Z" }],
    "confidence": 0.97,
    "note": null,
    "created_at": "2026-06-30T10:00:00Z",
    "updated_at": "2026-06-30T10:05:00Z"
  },
  {
    "transaction_id": "e5f6g7h8",
    "client_id": "mike-a",
    "source_file_name": "mike-a.xlsx",
    "source_tab": "Expenses",
    "source_infile_path": "RENTAL_PROPERTY_EXPENSES.Internet_and_TV",
    "board_position": "schedule_e.expenses.utilities",
    "flag": "Personal/business split unknown — confirm % with client",
    "edit_log": [{ "by": "agent", "at": "2026-06-30T10:05:00Z" }],
    "confidence": 0.55,
    "note": null,
    "created_at": "2026-06-30T10:00:00Z",
    "updated_at": "2026-06-30T10:05:00Z"
  },
  {
    "transaction_id": "i9j0k1l2",
    "client_id": "mike-a",
    "source_file_name": "mike-a.xlsx",
    "source_tab": "Income",
    "source_infile_path": "INCOME.TOTAL",
    "board_position": null,
    "flag": null,
    "edit_log": [{ "by": "agent", "at": "2026-06-30T10:05:00Z" }],
    "confidence": 1.0,
    "note": "Computed total — no direct tax entry",
    "created_at": "2026-06-30T10:00:00Z",
    "updated_at": "2026-06-30T10:05:00Z"
  }
]
```

### Field notes

| Field | Description |
|-------|-------------|
| `board_position` | Tax form position (e.g. `schedule_e.expenses.utilities`). Null for skipped items. |
| `flag` | Plain-English explanation of why this item needs attention. Null means no issue. |
| `edit_log` | Ordered list of edits — each entry is `{ "by": "agent" \| human name, "at": ISO 8601 }`. Append-only. |
| `note` | Additional context that isn't a flag — e.g. why an item was skipped |

---

## Position Registry

Positions use dot-path notation: `<form>.<section>.<line>`.

| Position | Form line | Description |
|----------|-----------|-------------|
| `schedule_e.income.gross_rents` | Sch E, line 3 | Gross rents received |
| `schedule_e.expenses.advertising` | Sch E, line 5 | Advertising |
| `schedule_e.expenses.insurance` | Sch E, line 9 | Insurance |
| `schedule_e.expenses.legal` | Sch E, line 10 | Legal / professional fees |
| `schedule_e.expenses.repairs` | Sch E, line 14 | Repairs |
| `schedule_e.expenses.supplies` | Sch E, line 15 | Supplies |
| `schedule_e.expenses.taxes` | Sch E, line 16 | Taxes |
| `schedule_e.expenses.utilities` | Sch E, line 17 | Utilities |
| `schedule_e.expenses.depreciation` | Sch E, line 18 | Depreciation |
| `schedule_e.expenses.other` | Sch E, line 19 | Other expenses |
| `schedule_c.income.gross_receipts` | Sch C, line 1 | Gross receipts |
| `schedule_c.expenses.advertising` | Sch C, line 8 | Advertising |
| `schedule_c.expenses.utilities` | Sch C, line 25 | Utilities |
| `form_1040.line_6a` | 1040, line 6a | Social Security benefits |

The registry lives in a versioned JSON file. The agent picks from it; if no entry fits, it uses the closest match and notes it for human review.

---

## Human Review

After p2b runs, a human reviews `position_map.json` via the UI. For each item they can:

- **Accept** — no change to `edit_log`
- **Override position** — update `board_position`; append `{ "by": "shannon", "at": "..." }` to `edit_log`
- **Resolve a flag** — clear `flag`; append to `edit_log`

Confirmed human assignments carry forward to next year via prior-year pre-fill in p2a.

---

## Interface

```python
def run(
    shape: dict,             # shape.json from p2a
    position_map: dict,      # position_map.json skeleton from p2a
    board: dict,             # board.json from p2a
    client_id: str,
    tax_year: int,
    entity_type: str,
    state: str | None,
) -> tuple[dict, dict]:      # (filled board, filled position_map)
```

---

## Build Sequence

1. **Agent + system prompt** — takes shape + board, calls `assign` for every path
2. **`assign` tool handler** — validates path exists in board, moves it, records position metadata
3. **`lookup_tax_rule` tool stub** — returns mock data first; wire to p2c when ready
4. **`derive_position_map(board)`** — deterministic transform from filled board → position_map.json
5. **Position registry JSON** — static file, Schedule E + C lines to start
6. **Human override write-back** — update position_map + client memory on human edits

---

## Non-Goals

- No value access — agent never reads amounts from 4_clean.json
- No UI — UI consumes position_map.json as input
- No Drake entry — that is p4
- No splitting math — if a split is needed (e.g. 80/20 personal/business), it is flagged and resolved in human review; p2b only notes that a split is required
