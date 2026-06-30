# Shape — `5_shape.json`

## What It Is

A flat index of the structure of `4_clean.json` — keys only, no values.

Each entry maps a dotted path (pointing to a non-leaf node in `4_clean`) to the list of that node's direct children. Leaf nodes (actual numeric/string values) never appear as keys — only as items in a parent's child list.

The p2b agent reads this before looking at any values. It reasons about what categories exist and how they're grouped, then decides how to build the board and where transactions will go — all without processing the actual numbers.

---

## Format

```
{ "<dotted.path>": ["<child_key>", "<child_key>", ...] }
```

- Keys are dotted paths from the root of `4_clean.data`, excluding the root itself
- Values are arrays of the direct children at that path
- Order matches the original `4_clean` key order
- Leaf siblings appear in their parent's list but have no key of their own

---

## Example — mike-a (individual, rental property)

`4_clean.json` data:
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
      "Idaho Power": 843.38,
      "Intermountain Gas": 351.61,
      "Lawn Maint": 70.00,
      "Cleaning": 545.00,
      "Other Maint": 337.00,
      "Irrigation": 45.00,
      "Supplies": 337.00,
      "Homeowners Insurance": 608.00,
      "Property Taxes": 1769.00
    },
    "TOTAL RENTAL PROPERTY EXPENSES": 9519.94
  }
}
```

`5_shape.json` shape:
```json
{
  "Income": ["INCOME"],
  "Income.INCOME": ["SOCIAL SECURITY", "REAL ESTATE 1099", "RENTAL INCOME", "TOTAL"],
  "Expenses": ["RENTAL PROPERTY EXPENSES", "TOTAL RENTAL PROPERTY EXPENSES"],
  "Expenses.RENTAL PROPERTY EXPENSES": [
    "Repairs, tools and parts",
    "Internet and TV",
    "Idaho Power",
    "Intermountain Gas",
    "Lawn Maint",
    "Cleaning",
    "Other Maint",
    "Irrigation",
    "Supplies",
    "Homeowners Insurance",
    "Property Taxes"
  ]
}
```

Note: `"TOTAL RENTAL PROPERTY EXPENSES"` is a leaf (a number in `4_clean`), so it appears in `Expenses`'s child list but has no key of its own in the shape.

---

## Example — chua-b (cafe, daily POS data)

`5_shape.json` shape (abbreviated):
```json
{
  "Sheet1": ["Outlet: PAVILION-Harriston Chocolatier Cafe"],
  "Sheet1.Outlet: PAVILION-Harriston Chocolatier Cafe": [
    "Sun Feb 01 2026 08:00:00 GMT+0800 (Malaysia Time)",
    "Mon Feb 02 2026 08:00:00 GMT+0800 (Malaysia Time)",
    "...",
    "Sat Feb 28 2026 08:00:00 GMT+0800 (Malaysia Time)",
    "Subtotal"
  ],
  "Sheet1.Outlet: PAVILION-Harriston Chocolatier Cafe.Sun Feb 01 2026 08:00:00 GMT+0800 (Malaysia Time)": [
    "Net Total", "AMEX", "CASH", "CV50", "MASTER", "MYDEBIT", "ONLINETRANSFER", "TNG", "VISA"
  ],
  "Sheet1.Outlet: PAVILION-Harriston Chocolatier Cafe.Subtotal": [
    "Net Total", "AMEX", "CASH", "CV50", "MASTER", "MYDEBIT", "ONLINETRANSFER", "TNG", "VISA"
  ]
}
```

The agent sees immediately:
- One outlet, 28 days + a subtotal
- Each day has the same 9 payment method columns
- `Subtotal` is a computed row (agent will skip it in the assignment)

---

## Key Properties

- **No values** — safe to pass to the agent without exposing financial data
- **Compact** — a 300-entry `4_clean` file produces a shape with ~10–20 entries
- **Self-describing** — the agent infers category relationships from path depth and key names alone
- **Stable** — re-running p1 on the same file always produces the same shape

---

## Generation

Produced by `p1-sheet-extractor/sheet_extractor/part5_shape.py` as part of the p1 pipeline. Written to `tests/output/r_<name>/5_shape.json`.

Input: `4_clean.data` dict  
Algorithm: recursive walk — for each dict node, record `dotted_path → list(node.keys())`; skip root level
