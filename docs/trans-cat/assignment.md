# Assignment Map — `6_assignment.json`

## What It Is

The position assignment map. Produced empty by p1, filled in by the p2b agent.

Each entry maps a leaf path from `4_clean.json` to a categorization decision: where the transaction goes on the tax board, whether it needs a flag, and who made the decision.

This is the primary output of p2b. The board and the resolved tax view are both derived from it.

---

## Key Format

```
"<file_name>/<dotted.path.to.leaf>"
```

- `file_name` — the source Excel file (e.g. `mike-a.xlsx`)
- `dotted.path.to.leaf` — the full path from the root of `4_clean.data` to the leaf node

Example: `"mike-a.xlsx/Expenses.RENTAL PROPERTY EXPENSES.Idaho Power"`

The file prefix scopes entries so multiple source files for the same client can be merged into one assignment map without key collisions.

---

## Entry Format

```json
{
  "position": "<board_path> | skip | null",
  "flag": "<reason_string> | null",
  "set_by": "agent | human | null",
  "confidence": 0.0–1.0 (agent only) | null,
  "note": "<free text> | null"
}
```

### Fields

**`position`**
Where this transaction goes on the tax board. A dotted board path (e.g. `schedule_e.expenses.utilities.electric`), the special value `"skip"`, or `null` if not yet assigned.

- Board paths reference nodes in the board structure (Level 1 = tax form template, Level 2+ = agent-created sub-nodes)
- `"skip"` means this leaf is a computed total, subtotal, or otherwise not a source transaction — excluded from the board
- `null` means the agent hasn't processed this entry yet

**`flag`**
A question or issue requiring human or client input. Independent of `position` — both can be set simultaneously.

- String: the specific question (fed into p3 for client Q&A)
- `null`: no issue

**`set_by`**
Who last wrote this entry.

- `"agent"` — filled by the p2b agent; can be overwritten on re-runs
- `"human"` — set by a human reviewer; **never overwritten by the agent**
- `null` — not yet assigned

**`confidence`**
Agent's confidence in the `position` assignment. `0.0`–`1.0`. `null` for human entries.

**`note`**
Free-text annotation. Used for human explanations, client confirmations, or audit notes.

---

## The Four States

| `position` | `flag` | Meaning |
|-----------|--------|---------|
| board path | `null` | Confident assignment — done |
| board path | reason | Best-guess assignment — needs confirmation |
| `null` | reason | No idea — needs client input before categorizing |
| `"skip"` | `null` | Computed total or irrelevant row — excluded from board |

---

## Example — mike-a

Empty map as produced by p1:
```json
{
  "mike-a.xlsx/Income.INCOME.SOCIAL SECURITY":                       { "position": null, "flag": null, "set_by": null, "confidence": null, "note": null },
  "mike-a.xlsx/Income.INCOME.REAL ESTATE 1099":                      { "position": null, "flag": null, "set_by": null, "confidence": null, "note": null },
  "mike-a.xlsx/Income.INCOME.RENTAL INCOME":                         { "position": null, "flag": null, "set_by": null, "confidence": null, "note": null },
  "mike-a.xlsx/Income.INCOME.TOTAL":                                 { "position": null, "flag": null, "set_by": null, "confidence": null, "note": null },
  "mike-a.xlsx/Expenses.RENTAL PROPERTY EXPENSES.Repairs, tools and parts": { "position": null, "flag": null, "set_by": null, "confidence": null, "note": null },
  "mike-a.xlsx/Expenses.RENTAL PROPERTY EXPENSES.Internet and TV":   { "position": null, "flag": null, "set_by": null, "confidence": null, "note": null },
  "mike-a.xlsx/Expenses.RENTAL PROPERTY EXPENSES.Idaho Power":       { "position": null, "flag": null, "set_by": null, "confidence": null, "note": null },
  "mike-a.xlsx/Expenses.RENTAL PROPERTY EXPENSES.Intermountain Gas": { "position": null, "flag": null, "set_by": null, "confidence": null, "note": null },
  "mike-a.xlsx/Expenses.RENTAL PROPERTY EXPENSES.Lawn Maint":        { "position": null, "flag": null, "set_by": null, "confidence": null, "note": null },
  "mike-a.xlsx/Expenses.RENTAL PROPERTY EXPENSES.Cleaning":          { "position": null, "flag": null, "set_by": null, "confidence": null, "note": null },
  "mike-a.xlsx/Expenses.RENTAL PROPERTY EXPENSES.Other Maint":       { "position": null, "flag": null, "set_by": null, "confidence": null, "note": null },
  "mike-a.xlsx/Expenses.RENTAL PROPERTY EXPENSES.Irrigation":        { "position": null, "flag": null, "set_by": null, "confidence": null, "note": null },
  "mike-a.xlsx/Expenses.RENTAL PROPERTY EXPENSES.Supplies":          { "position": null, "flag": null, "set_by": null, "confidence": null, "note": null },
  "mike-a.xlsx/Expenses.RENTAL PROPERTY EXPENSES.Homeowners Insurance": { "position": null, "flag": null, "set_by": null, "confidence": null, "note": null },
  "mike-a.xlsx/Expenses.RENTAL PROPERTY EXPENSES.Property Taxes":    { "position": null, "flag": null, "set_by": null, "confidence": null, "note": null },
  "mike-a.xlsx/Expenses.TOTAL RENTAL PROPERTY EXPENSES":             { "position": null, "flag": null, "set_by": null, "confidence": null, "note": null }
}
```

After p2b agent runs:
```json
{
  "mike-a.xlsx/Income.INCOME.SOCIAL SECURITY":                       { "position": "non_taxable.social_security",                          "flag": null,                                                                 "set_by": "agent", "confidence": 0.97, "note": null },
  "mike-a.xlsx/Income.INCOME.REAL ESTATE 1099":                      { "position": "schedule_e.income.real_estate_1099",                    "flag": null,                                                                 "set_by": "agent", "confidence": 0.95, "note": null },
  "mike-a.xlsx/Income.INCOME.RENTAL INCOME":                         { "position": "schedule_e.income.gross_rents",                         "flag": null,                                                                 "set_by": "agent", "confidence": 0.97, "note": null },
  "mike-a.xlsx/Income.INCOME.TOTAL":                                 { "position": "skip",                                                  "flag": null,                                                                 "set_by": "agent", "confidence": 1.0,  "note": "Computed total" },
  "mike-a.xlsx/Expenses.RENTAL PROPERTY EXPENSES.Repairs, tools and parts": { "position": "schedule_e.expenses.repairs_maintenance.general", "flag": null,                                                                 "set_by": "agent", "confidence": 0.88, "note": null },
  "mike-a.xlsx/Expenses.RENTAL PROPERTY EXPENSES.Internet and TV":   { "position": "schedule_e.expenses.utilities.internet",                "flag": "Personal/business split unknown — is this 100% for rental property?", "set_by": "agent", "confidence": 0.55, "note": null },
  "mike-a.xlsx/Expenses.RENTAL PROPERTY EXPENSES.Idaho Power":       { "position": "schedule_e.expenses.utilities.electric",                "flag": null,                                                                 "set_by": "agent", "confidence": 0.95, "note": null },
  "mike-a.xlsx/Expenses.RENTAL PROPERTY EXPENSES.Intermountain Gas": { "position": "schedule_e.expenses.utilities.gas",                     "flag": null,                                                                 "set_by": "agent", "confidence": 0.95, "note": null },
  "mike-a.xlsx/Expenses.RENTAL PROPERTY EXPENSES.Cleaning":          { "position": "schedule_e.expenses.repairs_maintenance.cleaning",       "flag": null,                                                                 "set_by": "agent", "confidence": 0.92, "note": null },
  "mike-a.xlsx/Expenses.RENTAL PROPERTY EXPENSES.Property Taxes":    { "position": "schedule_e.expenses.taxes",                             "flag": null,                                                                 "set_by": "agent", "confidence": 0.97, "note": null },
  "mike-a.xlsx/Expenses.TOTAL RENTAL PROPERTY EXPENSES":             { "position": "skip",                                                  "flag": null,                                                                 "set_by": "agent", "confidence": 1.0,  "note": "Computed total" }
}
```

After human resolves the Internet and TV flag:
```json
{
  "mike-a.xlsx/Expenses.RENTAL PROPERTY EXPENSES.Internet and TV": {
    "position": "schedule_e.expenses.utilities.internet",
    "flag": null,
    "set_by": "human",
    "confidence": null,
    "note": "Client confirmed 100% rental use on 2026-06-30"
  }
}
```

---

## Agent Re-run Rules

On any re-run of the p2b agent:
- Entries where `set_by == "human"` are **never touched**
- Entries where `set_by == "agent"` may be updated if the agent's reasoning changes
- Entries where `set_by == null` are filled in fresh

---

## Generation

Empty map produced by `p1-sheet-extractor/sheet_extractor/part6_assignment.py` as part of the p1 pipeline. Written to `tests/output/r_<name>/6_assignment.json`.

Input: `4_clean.data` dict + source file name  
Algorithm: recursive walk — for each leaf node (non-dict value), emit `"<file_name>/<dotted_path>"` → empty entry  
Output: every leaf path pre-populated with all-null fields, ready for the p2b agent

---

## Relationship to Other Artifacts

| Artifact | Role |
|----------|------|
| `4_clean.json` | Source of truth — values never change |
| `5_shape.json` | Agent reads this first to understand structure |
| `6_assignment.json` | Agent fills this in — primary p2b output |
| Board | Derived from `6_assignment.json` + `4_clean.json` values |
| p3 questions | Generated from entries where `flag != null` |
| p4 Drake input | Generated from entries where `position != null` and `position != "skip"` |
