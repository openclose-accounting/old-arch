# Spec — Accounting Sheet Data Extraction

> See [`design-sheet-extraction.md`](./design-sheet-extraction.md) for the design
> broken into its three parts (fidelity read → AI relationship schema → execution)
> with worked scenarios. This spec defines the contract; the design shows how the
> parts gel.

## Scope

This spec covers **extraction only**: reading an Excel accounting sheet and
producing a structured, verbatim JSON output. Downstream processing, data
entry, and storage are out of scope here.

---

## 1. Input

### Supported format (now)
- **`.xlsx`** files only — native Excel workbooks.
- Other formats (PDF of a sheet, Word table, CSV) are future loaders; nothing
  in the extraction pipeline changes when they are added.

### Supported layouts

The extractor handles these sheet patterns:

| Layout | Description | Example |
|---|---|---|
| `horizontal_kv` | Key left, value right | Form-style: "Company Name \| Acme Corp" |
| `vertical_kv` | Key row on top, value row below | Label row then data row |
| `accounting_multicol` | Row label + multiple numeric columns, often with date/period headers | P&L with Q1/Q2/Q3 columns |
| `section_kv` | Grouped blocks under section headers | Balance sheet: Assets … / Liabilities … |
| `cross_tab` | Keys on both row and column axes; value at intersection | Budget vs Actual by month |

Out of scope for now: waterfall/bridge tables, side-by-side independent
tables, footnote cells, formula-only sheets.

### What the sheet can contain
- Plain string labels
- Numbers (integer or decimal)
- Currency values (stored as numbers, rendered by format string)
- Percentage values
- Dates (stored as Excel serial numbers)
- Formulas — captured as both formula text and last cached value
- Merged cells (common in accounting headers)
- Section header rows (single label spanning multiple columns, no value)
- Blank rows used as visual separators

---

## 2. Output

### 2.0 Phase outputs

The pipeline writes four JSON files per run under `tests/output/r_<name>/`:

| File | Contents |
|---|---|
| `1_fidelity.json` | Verbatim cell store with types, formats, formulas, merged spans |
| `2_schema.json` | Structural summary + relationship schema (coordinates only) |
| `3_result.json` | Full records with provenance, warnings, verification results |
| `4_clean.json` | **Consumable shape** — nested by sheet → table → key → value |

### 2.1 Clean output shape (`4_clean.json`)

The clean output is nested by **file → sheet → table title → key → value**. The file
name appears in the JSON envelope (`"file": "mike-a.xlsx"`); the data is nested below:

```json
{
  "file": "mike-a.xlsx",
  "data": {
    "Income": {
      "INCOME": {
        "SOCIAL SECURITY": 36400.4,
        "REAL ESTATE 1099": 31530,
        "RENTAL INCOME": 25163.22,
        "TOTAL": 93093.62
      }
    },
    "Expenses": {
      "RENTAL PROPERTY EXPENSES": {
        "Repairs, tools and parts": 1727,
        "Internet and TV": 2234.77
      },
      "TOTAL RENTAL PROPERTY EXPENSES": 9519.94
    }
  }
}
```

Source provenance at each level:
- **File name** — `file` field in the JSON envelope
- **Tab / sheet name** — first level key inside `data`
- **Table title** — second level key (the section header from the sheet)
- **Row key → value** — the extracted data

Single-row titleless tables (e.g. an orphan TOTAL row) are promoted to the sheet
level, bypassing the `table_N` intermediate key.

### 2.2 Rich record shape (`3_result.json`)

Every extracted record carries full provenance. Fields:

| Field | Always present | Description |
|---|---|---|
| `key` | Yes | Label — copied verbatim from key cell |
| `value` | Yes | Raw value — number, string, or date as stored |
| `value_formatted` | Yes | What a human sees — value + number format applied |
| `value_type` | Yes | `currency`, `percentage`, `date`, `integer`, `text` |
| `section` | If sheet has sections | Parent group (e.g. `Assets`, `Operating Expenses`) |
| `date` | If column headers are periods | Time dimension — copied from header cell |
| `source` | Yes | Cell addresses for every field — full audit trail |

For `accounting_multicol` (multiple value columns per row), values are
grouped under their column labels:

```json
{
  "key":     "Revenue",
  "section": "Income",
  "values": {
    "current": { "value": 142000, "value_formatted": "$142,000", "source_cell": "B3" },
    "prior":   { "value": 138000, "value_formatted": "$138,000", "source_cell": "C3" },
    "change":  { "value": 4000,   "value_formatted": "$4,000",   "source_cell": "D3" }
  },
  "source": { "sheet": "Income Statement", "key_cell": "A3" }
}
```

**Core rule: values are only ever copied from cells, never generated,
inferred, or paraphrased. AI touches coordinates, not values.**

---

## 3. Tech stack

| Component | Tool |
|---|---|
| Excel reading | `openpyxl` (Python) |
| AI classification | Claude API (cell relationship prediction) |
| Extractor / verifier | Pure Python — no AI |
| Output | JSON |

---

## 4. Architecture — the extraction pipeline

```
.xlsx file
    │
    ▼
┌─────────────────────────────────────────────────┐
│ Step 1 — Fidelity read  (pure code)             │
│                                                 │
│ openpyxl dual-pass:                             │
│   pass 1: data_only=False → formula text        │
│   pass 2: data_only=True  → cached values       │
│                                                 │
│ Per cell captures:                              │
│   address, value, type, number_format           │
│   formula (if any), merged span (if any)        │
│                                                 │
│ Output: cell store  { "B3": { value, type, … }} │
└─────────────────────────────────────────────────┘

> **Caveat — cached formula values.** `data_only=True` returns a value
> only if the workbook was last saved by an app that writes computed
> results (Excel, LibreOffice). `.xlsx` files produced by libraries that
> don't evaluate formulas (e.g. some `openpyxl`/pandas writes) will have
> `value == None` for a formula cell even though the formula text (pass 1)
> reads fine. When a cell has formula text but a `None` cached value, the
> Step 4 extractor must **flag it, not error** — this is a known data
> limitation, distinct from a bad AI coordinate pointing at an empty cell.
    │
    ▼
┌─────────────────────────────────────────────────┐
│ Step 2 — Structural pre-pass  (pure code)       │
│                                                 │
│ Analyses cell store to produce compact summary: │
│   - column type profiles (all strings / nums)   │
│   - header row candidates (rows of all strings) │
│   - section break rows (blank rows)             │
│   - merged cell anchors                         │
│   - number format groups (currency / % / date)  │
│                                                 │
│ Output: structural summary JSON  (no values,    │
│         just shape — this is what AI sees)      │
└─────────────────────────────────────────────────┘
    │
    ▼
┌─────────────────────────────────────────────────┐
│ Step 3 — AI relationship prediction  (Claude)   │
│                                                 │
│ Input:  structural summary (no values)          │
│ Task:   predict which cells are keys, which are │
│         values, and how they pair               │
│                                                 │
│ Output: relationship schema — addresses only    │
│ (THE CONTRACT consumed verbatim by Step 4)      │
│                                                 │
│  { "table_count": 4,                            │
│    "tables": [                                  │
│      { "title": { "text_from_cell": "A1" },     │
│        "ind_var": { "header_cells": ["A2"],     │
│                     "label": "Item" },          │
│        "de_vars": [                             │
│          { "header_cells": ["B1","B2"] } ],     │
│        "data_rows": ["A3","A4","A5"] },         │
│      { … table 2 … }                            │
│    ] }                                          │
│                                                 │
│ ind_var = key axis; de_vars = value series.     │
│ header_cells is a stack (multi-layer headers)   │
│ → one ind var can fan into many de vars.        │
│ Even the title is a coordinate, not a string.   │
│ AI never outputs a value. Coordinates only.     │
└─────────────────────────────────────────────────┘
    │
    ▼
┌─────────────────────────────────────────────────┐
│ Step 4 — Deterministic extractor  (pure code)   │
│                                                 │
│ Reads relationship map from Step 3.             │
│ For every pair: looks up each address in the    │
│ Step 1 cell store, copies value verbatim.       │
│                                                 │
│ Fails loud if:                                  │
│   - address doesn't exist in the sheet          │
│   - cell is empty when a value was expected     │
│ (bad AI coordinate → error, not silent wrong)   │
│                                                 │
│ Output: JSON records (see §2)                   │
└─────────────────────────────────────────────────┘
    │
    ▼
┌─────────────────────────────────────────────────┐
│ Step 5 — Arithmetic verifier  (pure code)       │
│                                                 │
│ For any row labelled Total / Subtotal / Net:    │
│   sum the constituent rows in the same section  │
│   assert result == the total cell's value       │
│   if mismatch: FLAG (don't alter, just warn)    │
│                                                 │
│ Catches: wrong pairing, wrong section grouping, │
│          or genuine sheet discrepancy.          │
└─────────────────────────────────────────────────┘
    │
    ▼
 JSON output  (verbatim values, full provenance)
```

### Trust boundary (one rule)

```
AI  →  coordinates only  (where to look)
Code →  values only       (what is there)

These never cross.
```

---

## 5. Guardrails

- **Fail loud** — extractor errors on missing/empty cell, never silently skips
- **Full provenance** — every output value carries its `source_cell`
- **Arithmetic verification** — totals checked programmatically post-extraction
- **Human confirmation** *(optional, later)* — show colour-coded cell map before
  extraction runs; human corrects AI's pairing before code copies anything

---

## 6. Open (deferred)

- Additional input loaders: PDF, Word table, CSV → same pipeline from Step 1
- Human-in-the-loop confirmation UI
- Downstream: storage target, data entry, processing rules
