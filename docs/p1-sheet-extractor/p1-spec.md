# Spec — Accounting Sheet Data Extraction

> See [`p1-design.md`](./p1-design.md) for the design broken into its three parts
> (fidelity read → AI relationship schema → execution) with worked scenarios. This
> spec defines the contract; the design shows how the parts gel.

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
| `2_schema.json` | Full-sheet snapshot (real values, per `p1-design.md` §2.1) + relationship schema (coordinates only) |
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

> **This example shows the intended shape, not a guarantee of today's AI output.**
> The AI has (non-deterministically, on some runs) used `"Repairs, tools and
> parts"` — a genuine line item worth 1727, not a section title — as the
> `ind_var`'s header instead of a data row, dropping its value from the output on
> that run. Part 3 now warns loudly when this happens rather than staying silent
> (see `old-p1-patterns.md` P-18) but does not auto-correct the schema. Check
> `3_result.json`'s `warnings` on any new file for this pattern before trusting
> `4_clean.json` matches this shape exactly.

### 2.2 Rich record shape (`3_result.json`)

Every extracted record carries full provenance. The actual shape (see
`sheet_extractor/models.py`'s `Record` / `ValueSlot` dataclasses — this section
previously documented `value_type`/`section`/`date` fields that were never
implemented; corrected below to match reality):

| Field | Always present | Description |
|---|---|---|
| `key` | Yes | Label — copied verbatim from the ind_var (key) cell |
| `values` | Yes | Dict of de_var name → `ValueSlot` (see below) — one entry per de_var populated on this row |
| `source` | Yes | `{"sheet": ..., "ind_var_cell": ...}` — the key cell's coordinates |

Each `ValueSlot` inside `values`:

| Field | Always present | Description |
|---|---|---|
| `value` | Yes | Raw value — number, string, or date as stored (numbers-as-text are parsed to float, see P-05) |
| `value_formatted` | Yes | What a human sees — value + number format applied |
| `source_cell` | Yes | The value cell's own address — full audit trail |

A `TableResult` wraps a table's rows with `table_title`, `ind_var_label`,
`rows: [Record, ...]`, `source`, and `warnings` (data-quality flags, arithmetic
verification results, and — since 2026-07-04 — structural anomaly warnings like
`COLUMN COLLISION` and header/title data-loss detection; see `old-p1-patterns.md`
P-17/P-18).

For `accounting_multicol` (multiple value columns per row), values are
grouped under their de_var names inside `values`:

```json
{
  "key": "Revenue",
  "values": {
    "current": { "value": 142000, "value_formatted": "$142,000", "source_cell": "B3" },
    "prior":   { "value": 138000, "value_formatted": "$138,000", "source_cell": "C3" },
    "change":  { "value": 4000,   "value_formatted": "$4,000",   "source_cell": "D3" }
  },
  "source": { "sheet": "Income Statement", "ind_var_cell": "A3" }
}
```

There is no `section` field — grouping by section happens one level up, via
Part 4's sheet → table-title nesting (§2.1), not as a per-record field. There is
no `date` field — a period/date axis is just an ind_var or de_var like any
other; see `old-p1-patterns.md` P-07 for how date-typed and date-string-typed keys
are handled.

**Core rule: values are only ever copied from cells, never generated,
inferred, or paraphrased. AI touches coordinates, not values.**

---

## 3. Tech stack

| Component | Tool |
|---|---|
| Excel reading | `openpyxl` (Python) |
| AI classification | Two interchangeable backends, selected via `--backend`: Claude API (`ai`, Anthropic SDK) and any OpenAI-compatible Chat Completions endpoint (`openai` — this is what every real run in this project has used). Both call the same single-call full-sheet-snapshot design (`part2_snapshot.py`); there is no no-key backend — every run calls an LLM |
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
│ Step 2 — Build full-sheet snapshot (pure code)  │
│                                                 │
│ `build_snapshot` turns the cell store into the  │
│ AI's entire input — every populated cell's REAL │
│ value (address=value), plus:                    │
│   - every merge range (capped)                  │
│   - every formula, deduped by shape             │
│   - hidden rows/cols removed first (Part 3      │
│     excludes them from output regardless)       │
│                                                 │
│ Size safety valve, not a design choice: past a  │
│ char cap, falls back to a capped reading-order  │
│ sample and reports the exact cutoff as          │
│ `last_shown_row` — see `p1-design.md` §2.1.     │
│                                                 │
│ Output: snapshot JSON (REAL values — this is    │
│         what the AI sees)                       │
└─────────────────────────────────────────────────┘
    │
    ▼
┌─────────────────────────────────────────────────┐
│ Step 3 — AI relationship prediction (ai/openai) │
│                                                 │
│ Input:  the full-sheet snapshot (real values)   │
│ Task:   find every table, predict which cells   │
│         are keys, which are values, how they    │
│         pair — never emit a value itself, even  │
│         though real ones were shown             │
│                                                 │
│ Raw output: de_vars NESTED by header group name │
│ (mirrors the sheet's own header hierarchy) plus │
│ an informational `table_name` field. Parsed and │
│ flattened into the relationship schema below —  │
│ THE CONTRACT consumed verbatim by Step 4:       │
│                                                 │
│  { "table_count": 4,                            │
│    "tables": [                                  │
│      { "title": { "text_from_cell": "A1" },     │
│        "ind_var": { "header_cells": ["A2"],     │
│                     "label": "Item" },           │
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
│ Full detail: `p1-design.md` §2.2/§2.2b.         │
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
