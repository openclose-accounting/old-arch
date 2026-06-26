# Design — Accounting Sheet Data Extraction

Companion to `[spec-sheet-extraction.md](./spec-sheet-extraction.md)`. The spec
defines *what* the pipeline produces and the trust boundary. This document is the
**design**, organized into the three parts the system actually breaks into:

1. **Fidelity read** — pure code reads the `.xlsx` into a faithful cell store.
2. **AI relationship schema** — the LLM looks at the *shape* and emits **instructions
  only**: which cells are table titles, which columns are keys vs values, how many
   tables there are. No values, ever.
3. **Execution** — pure code takes the Part 2 instructions + the Part 1 cell store
  and converts them into the final JSON. A deterministic "instruction interpreter."

The whole design hinges on **Parts 2 and 3 sharing one exact schema** — Part 2
*emits* it, Part 3 *consumes* it. They are two halves of one function:

```
extract(sheet) = execute( ai_schema( fidelity(sheet) ),  fidelity(sheet) )
                 └── Part 3 ──┘ └─ Part 2 ─┘ └ Part 1 ┘    └── Part 1 ──┘
```

## Terminology — ind var / de var

We describe every table in terms of variables:

- **ind var** (independent variable) — the **key column**: the row labels you look a
value up *by*. In an Item / RM table, `Item` is the ind var.
- **de var** (dependent variable) — a **value column**: a series that depends on the
ind var. `RM` is a de var. A row pairs *one ind var value* with *one or more de var
values*.

A table is therefore "one ind var → N de vars." A simple Item/RM table has 1 de var.
A Budget/Actual table has 2. **Multi-layer headers (§2.4) are how a table grows to
many de vars** — each leaf column under a stack of headers is its own de var, and the
header stack is that de var's full name.

Scope: `**.xlsx` only, extraction only.** No PDFs, no other formats.

---

# Part 1 — Fidelity read

**Goal:** turn the workbook into a complete, lossless cell store. Pure code, no AI.
This is the only component that ever reads the real file, and it copies, never
interprets.

## 1.1 Input

A `.xlsx` file. Read twice with `openpyxl`:

- pass 1 — `data_only=False` → formula **text** (e.g. `=B3+B4`)
- pass 2 — `data_only=True`  → last cached **value**

## 1.2 Output — the cell store

Every populated cell, keyed by address. Each entry:


| Field             | Meaning                                                     |
| ----------------- | ----------------------------------------------------------- |
| `value`           | raw stored value (number, string, or date serial)           |
| `type`            | `number` / `text` / `date` / `bool` / `empty`               |
| `number_format`   | the Excel format string (`$#,##0`, `0.0%`, `yyyy-mm-dd`, …) |
| `value_formatted` | value with the format applied — what a human sees           |
| `formula`         | formula text if the cell has one, else absent               |
| `merged_span`     | e.g. `"A2:C2"` if this cell anchors a merge, else absent    |


### Worked example

Sheet (one tab) with **four monthly tables** side by side or stacked — the running
example for the whole doc:

```
Jan-25                 Feb-25
Item        RM         Item        RM
Rent        2,000      Rent        2,000
Utilities     350      Utilities     410
Supplies      120      Supplies      ...
```

Fidelity output (abbreviated — just the Jan-25 table's top-left):

```json
{
  "A1": { "value": "Jan-25",    "type": "text",   "number_format": "General" },
  "A2": { "value": "Item",      "type": "text" },
  "B2": { "value": "RM",        "type": "text" },
  "A3": { "value": "Rent",      "type": "text" },
  "B3": { "value": 2000,        "type": "number", "number_format": "#,##0",
          "value_formatted": "2,000" },
  "A4": { "value": "Utilities", "type": "text" },
  "B4": { "value": 350,         "type": "number", "number_format": "#,##0",
          "value_formatted": "350" }
}
```

**Part 1 is done.** It has no opinion about tables, titles, or relationships. It
just guarantees: every value Part 3 will ever copy is sitting here, verbatim, with
provenance.

---

# Part 2 — AI relationship schema

**Goal:** the LLM looks at the sheet's *shape* and produces **instructions** that
describe the table structure — number of tables, each table's title cell, which
column is the **ind var** (key axis) and which columns are the **de vars** (value
series). **It outputs coordinates and structure only. Never a value.**

This is the "map the table headers, sub-headers, and how rows/columns relate" step —
i.e. find the one ind var and its N de vars per table.

## 2.1 Input to the AI — shape summary (no values)

Part 1's cell store is reduced to a values-free summary so the model reasons over
geometry, not content:

```json
{
  "columns": {
    "A": "all_text", "B": "all_numeric",
    "D": "all_text", "E": "all_numeric"
  },
  "text_anchor_cells": ["A1", "A2", "B2", "D1", "D2", "E2"],
  "blank_columns": ["C"],
  "blank_rows": [],
  "merged_anchors": [],
  "number_format_groups": { "currency": ["B3","B4","E3","E4"] }
}
```

From this the model infers: column A is labels, B is numbers, there's a blank
column C, then another text/number pair D/E — *looks like repeated table blocks*,
and A1 / D1 sit above the column headers → those are **table titles**.

## 2.2 Output — the relationship schema (THE CONTRACT)

This is the exact object Part 3 consumes. It is the heart of the design.

```json
{
  "sheet": "Expenses",
  "table_count": 4,
  "tables": [
    {
      "title": { "text_from_cell": "A1" },
      "ind_var":  { "header_cells": ["A2"], "label": "Item" },
      "de_vars": [
        { "header_cells": ["B2"], "label": "RM" }
      ],
      "data_rows": ["A3", "A4", "A5", "A6"]
    },
    {
      "title": { "text_from_cell": "D1" },
      "ind_var":  { "header_cells": ["D2"], "label": "Item" },
      "de_vars": [
        { "header_cells": ["E2"], "label": "RM" }
      ],
      "data_rows": ["D3", "D4", "D5", "D6"]
    }
    // ... tables 3 and 4
  ]
}
```

Read it in plain English: *"There are 4 tables. Table 1's title is whatever is in
cell A1. Its ind var is column A (header 'Item' at A2). It has one de var, 'RM',
headed at B2. Its data rows are anchored at A3–A6."*

### Rules the schema obeys (so Part 3 can trust it blindly)

- **Only coordinates and labels.** `title.text_from_cell: "A1"` says *go read A1* —
it does **not** contain the string `"Jan-25"`. Even the title is fetched by Part 3.
- `**ind_var` + `de_vars*`* define the relationship: each data row pairs its ind var
value (from `ind_var`) with one value per de var.
- `**header_cells` is always a list** — top layer first, leaf header last. A flat
single-layer header is a one-element list (`["B2"]`); a stacked header is many
(`["B1","B2","B3"]`, see §2.4). Part 3 builds the column's `label` by reading and
joining the stack.
- `**data_rows`** are listed by their **ind-var-cell** (key-cell) addresses; the de
var value cells are derived by Part 3 (same row, the de var column's letter).
- A multi-de-var table (e.g. Item / Budget / Actual) just has more entries in
`de_vars` — the schema shape doesn't change.
- The model may emit `"confidence"` per table and a `"warnings"` array (e.g.
*"table 3 has a blank value cell at B12"*) for Part 3 / humans to act on.

## 2.3 Why this schema, and not "just give me the JSON"

If the AI emitted finished records it would be *generating* the numbers — the exact
failure mode the trust boundary forbids. By emitting **only this map**, the AI's job
is reduced to a geometry problem ("which cells relate to which"), and the actual
2,000 in B3 is touched only by code in Part 3.

## 2.4 Multi-layer headers — one ind var, many de vars

Real accounting tables stack headers several rows deep. One ind var (the row label)
then fans out into many de vars, and **each de var's name is the path down the header
stack**. This is the general case; the Item/RM table is just the depth-1 version.

What a human sees — ind var `Item`, headers stacked **4 layers** deep:

|        | 2024 | 2024 | 2025 | 2025 |  ← header layer 1 (year)    |
|--------|------|------|------|------|  ← header layer 2 (half)    |
|        | H1   | H2   | H1   | H2   |                             |
|        | Bud  | Bud  | Act  | Act  |  ← header layer 3 (measure) |
|        | RM   | RM   | RM   | RM   |  ← header layer 4 (unit)    |
| **Item** | … | … | … | … |  ← ind var column + de var values |
| Rent   | 2000 | 2100 | 2050 | 2200 |                             |

Each of the four value columns is **one de var**, and its full identity is the stack
read top→bottom: `2024 › H1 › Bud › RM`. So this single table has **1 ind var (Item)
and 4 de vars**, exactly the "4 dependent vars to one independent var" case.

Schema — `header_cells` carries the whole stack per de var (top layer first):

```json
{
  "title": { "text_from_cell": "A1" },
  "ind_var": { "header_cells": ["A5"], "label": "Item" },
  "de_vars": [
    { "header_cells": ["B1","B2","B3","B4"] },
    { "header_cells": ["C1","C2","C3","C4"] },
    { "header_cells": ["D1","D2","D3","D4"] },
    { "header_cells": ["E1","E2","E3","E4"] }
  ],
  "data_rows": ["A6", "A7"]
}
```

Notice the de vars have **no `label`** — Part 3 builds it by reading the stack and
joining (`"2024 › H1 › Bud › RM"`). The AI only points at the header cells; even the
composite name is assembled from copied values, never written by the AI. Merged cells
in upper layers (a single `2024` spanning B1:C1) are resolved via `merged_span` from
the fidelity store, so both B and C inherit `2024` as layer 1.

---

# Part 3 — Execution (schema → JSON)

**Goal:** a pure function that takes the Part 2 schema + the Part 1 cell store and
produces the final records. No AI. This is a **deterministic interpreter of the
schema** — it does exactly what the coordinates say, copies values verbatim, and
fails loud on anything inconsistent.

## 3.1 Signature — how Parts 2 and 3 gel

```python
def execute(schema: RelationshipSchema, store: CellStore) -> list[Record]:
    ...
```

`schema` is the Part 2 contract object; `store` is the Part 1 cell store. Same
schema type Part 2 emits — that shared type *is* the seam. If Part 2 adds a field,
Part 3's interpreter is the one place that consumes it.

## 3.2 Algorithm

For each `table` in `schema.tables`:

1. **Title** — read `title.text_from_cell` from the store, copy verbatim → `table_title`.
2. **de var names** — for each de var, read its `header_cells` stack from the store
  top→bottom and join the copied values into the de var label (e.g.
  `["B1","B2","B3","B4"]` → `"2024 › H1 › Bud › RM"`). Resolve merged upper-layer cells
  via `merged_span`. The AI supplied no name — it is assembled here from copied values.
3. For each `ind_var_cell` (key cell) in `data_rows`:
  - read the **ind var** value from the store at that cell (copy verbatim).
  - for each de var, compute the value cell = *(ind var cell's row, de var column's
  letter)* — e.g. ind var cell `A6` + de var column `B` → `B6` — and read its value,
  type, and `value_formatted` from the store.
  - emit one record (see §3.3).
4. **Fail loud** if: an address isn't in the store, a value cell expected to hold a
  number is empty, or `ind_var`/`de_vars` letters disagree with the `data_rows`
   addresses. A bad coordinate becomes an **error**, never a silent wrong value.
5. **Surface warnings** from the schema and any found here (e.g. blank value cell) on
  the output, don't drop them.

## 3.3 Output — final JSON

For the running 4-table example, table 1 (Jan-25) yields:

```json
{
  "table_title": "Jan-25",
  "key_label": "Item",
  "rows": [
    {
      "key": "Rent",
      "values": { "RM": { "value": 2000, "value_formatted": "2,000", "source_cell": "B3" } },
      "source": { "sheet": "Expenses", "key_cell": "A3" }
    },
    {
      "key": "Utilities",
      "values": { "RM": { "value": 350, "value_formatted": "350", "source_cell": "B4" } },
      "source": { "sheet": "Expenses", "key_cell": "A4" }
    }
  ],
  "source": { "title_cell": "A1" }
}
```

The full output is an array of four such table objects (`Jan-25` … `Apr-25`).

For the **multi-layer header** table (§2.4), one ind var row carries all four de vars,
each keyed by its assembled stack name:

```json
{
  "table_title": "Budget vs Actual",
  "ind_var_label": "Item",
  "rows": [
    {
      "key": "Rent",
      "values": {
        "2024 › H1 › Bud › RM": { "value": 2000, "value_formatted": "2,000", "source_cell": "B6" },
        "2024 › H2 › Bud › RM": { "value": 2100, "value_formatted": "2,100", "source_cell": "C6" },
        "2025 › H1 › Act › RM": { "value": 2050, "value_formatted": "2,050", "source_cell": "D6" },
        "2025 › H2 › Act › RM": { "value": 2200, "value_formatted": "2,200", "source_cell": "E6" }
      },
      "source": { "sheet": "Expenses", "ind_var_cell": "A6" }
    }
  ],
  "source": { "title_cell": "A1" }
}
```

## 3.4 The round-trip, end to end

```
A1 "Jan-25"            ┐
A2 "Item"  B2 "RM"     │  Part 1 fidelity read
A3 "Rent"  B3 2000     │  → cell store (values present)
                       ┘
        │
        ▼  shape summary (NO values)
Part 2 AI  → schema: { table_count: 4, tables:[ {title:A1, key:A2, value:[B2], rows:[A3,A4,..] }, ... ] }
        │
        ▼  schema + cell store
Part 3 execute()  → reads A1→"Jan-25", A3→"Rent", B3→2000 ...  copies verbatim
        │
        ▼
final JSON  (4 tables, every value carrying its source_cell)
```

The AI decided **A1 is a title, A is keys, B is values, there are 4 tables**. Code
did **all the reading**. That split is the entire safety story.

---

# Part 4 — Clean projection (presentation)

**Goal:** collapse the rich, provenance-bearing Part 3 records into the simple,
human/downstream-friendly shape people actually want to consume:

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
      "Repairs, tools and parts": 1727,
      "Internet and TV": 2234.77
    },
    "TOTAL RENTAL PROPERTY EXPENSES": 9519.94
  }
}
```

The nesting is: **sheet/tab name → table title → row key → value**. This gives the
reader instant source provenance: which file (from the JSON envelope), which tab (first
nesting level), which table (second level), and which data row (third level).

Pure code, no AI. Reads the Part 3 artifact and **projects** — it does not re-extract.

## 4.1 Why this is a separate phase (not a restructured Part 3)

Part 3 and Part 4 serve different consumers and must stay decoupled:

- **Part 3 is the audit artifact** — every value carries `source_cell`,
  `value_formatted`, `warnings`, verification. This is what makes the output
  defensible for tax work. It is never discarded.
- **Part 4 is a lossy presentation projection** — clean and computable, but with the
  provenance stripped. It is deterministic and **re-runnable from the saved
  `3_result.json` without re-calling the model** (which matters: the AI step in Part 2
  can take minutes). Tweak the output shape freely at zero API cost.

Welding the clean shape into Part 3 would couple extraction *correctness* to output
*shape* and throw away the audit trail. So: P3 = source of truth, P4 = projector.

## 4.2 Projection rules

For each table, emit `{ sheet_name: { table_title : { ind_var_value : value } } }`:

- **Single de var** (Income, Expenses) → the value is the bare number.
- **Multiple de vars** (Budget/Actual, multi-layer headers) → can't collapse to one
  number, so the value is a nested dict keyed by de var name:
  `"Revenue": { "Budget": 100, "Actual": 90 }`.
- **Raw vs formatted** — default to **raw numbers** (computable); a flag switches to
  `value_formatted` (`"$36,400.40"`). Both already live in Part 3.
- **Title fallback** — a table with no title is keyed by its ind var label, or
  `table_1`, `table_2`… so nothing is dropped.
- **Single-row titleless promotion** — a table with no explicit title AND exactly one
  row is promoted: its row key/value is placed directly in the sheet namespace, not
  nested under a `table_N` intermediate. Handles orphan TOTAL rows cleanly.
- **Key collisions** — duplicate ind var values within a table are suffixed (and the
  Part 3 warning that flagged them is preserved upstream).
- **Whitespace normalisation** — row keys are stripped of leading/trailing whitespace.
  Sheet names are stripped too. An empty key after stripping falls back to `(source_cell)`.

Output file: `tests/output/r_<name>/4_clean.json`.

---

# What's hard-but-doable vs out of scope

Difficulty lives almost entirely in **Part 2** — can the AI read the shape correctly?
Parts 1 and 3 are mechanical once the schema is right.

### 🟡 Hard but doable (Part 2 can map it; Part 3 + verifier catch mistakes)

- **Multiple tables in one tab** (the running example) — repeated text/number column
pairs separated by blank columns/rows. AI emits `table_count` > 1.
- **Multiple de vars** — Item / Budget / Actual → more entries in `de_vars`.
- **Multi-layer headers (one ind var → many de vars)** — stacked headers (year › half
› measure › unit); each leaf column is a de var named by its `header_cells` stack
(§2.4). Part 3 assembles the composite name from copied values.
- **Merged title/header cells** — title or an upper header layer spanning the table
width; `merged_span` in the store lets Part 2 anchor the title and lets Part 3 fan a
merged upper-layer header down to each child de var.
- **Subtotal rows** — a `Total` row inside `data_rows`; the arithmetic verifier checks
it against the other rows and flags mismatches.
- **Blank separator rows/columns** — used by Part 2 as table boundaries, never emitted
as data.
- **Missing cached formula value** — Part 3 flags (formula text kept), doesn't error.
- **Dirty labels / numbers-as-text** — keys copied verbatim; data-quality warnings
raised, no silent coercion.

### 🔴 Out of scope (Part 2 should refuse, not guess)

- **Ambiguous table boundaries** Part 2 can't separate confidently → refuse with reason,
rather than mis-counting tables.
- **Waterfall / bridge tables** — value depends on running total above; the key→value
model doesn't describe it.
- **Footnote / annotation linkage** — semantic, not geometric; marker stays in the
verbatim string, linkage not extracted.
- **Formula-only sheets** — nothing to copy verbatim.
- **Charts, images, pivot caches** — not cell data; ignored.

**Invariant across everything:** a value is either copied verbatim from a cell with
full provenance, or it is flagged/refused. There is no path where the system emits a
number it cannot point to.

---

# Edge-case checklist (test fixtures)

Each needs a fixture sheet + expected outcome (extract / flag / refuse):

- [ ] Single table, Item/RM — the happy path
- [ ] 4 tables in one tab, monthly titles — the running example
- [ ] Multiple de vars (Item / Budget / Actual)
- [ ] Multi-layer headers — 2, 3, 4 layers deep → de var names assembled from the stack
- [ ] Merged upper-layer header (one `2024` over two child columns) fans down correctly
- [ ] Merged title cell spanning table width
- [ ] Subtotal row that reconciles; and one that doesn't → flag
- [ ] Blank separator column between two tables
- [ ] Currency / % / date / negative `(1,234)` formatting round-trips
- [ ] Formula cell with cached value; and with cached value `null`
- [ ] "Total" label case/whitespace variants
- [ ] Number stored as text in a numeric column → data-quality flag
- [ ] Schema references a cell not in the store / empty value cell → fail loud
- [ ] Ambiguous multi-table boundary → Part 2 refuses with reason
- [ ] Formula-only sheet → refuse with reason