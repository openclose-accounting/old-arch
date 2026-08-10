# Design — Accounting Sheet Data Extraction

Companion to [`p1-spec.md`](./p1-spec.md). The spec defines *what* the pipeline
produces and the trust boundary. This document is the **design**, organized into
the three parts the system actually breaks into:

1. **Fidelity read** — pure code reads the `.xlsx` into a faithful cell store.
2. **AI relationship schema** — the LLM is shown the sheet's real cell values and
   emits **instructions only**: which cells are table titles, which columns are
   keys vs values, how many tables there are. It never emits a value itself,
   even though it was shown real ones.
3. **Execution** — pure code takes the Part 2 instructions + the Part 1 cell store
  and converts them into the final JSON. A deterministic "instruction interpreter."

The whole design hinges on **Parts 2 and 3 sharing one exact schema** — Part 2
*emits* it, Part 3 *consumes* it. They are two halves of one function:

```
extract(sheet) = execute( snapshot_schema( fidelity(sheet) ),  fidelity(sheet) )
                 └── Part 3 ──┘ └──── Part 2 ────┘ └ Part 1 ┘    └── Part 1 ──┘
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

**Goal:** the LLM is shown the sheet's real cell values and produces
**instructions** that describe the table structure — number of tables, each
table's title cell, which column is the **ind var** (key axis) and which
columns are the **de vars** (value series). **It outputs coordinates and
structure only. Never a value — even though it was shown real ones.**

This is the "map the table headers, sub-headers, and how rows/columns relate" step —
i.e. find the one ind var and its N de vars per table. Implemented as a single LLM
call per sheet in `sheet_extractor/part2_snapshot.py` (`build_snapshot` +
`snapshot_schema`); see `docs.md` (in `backend/services/p1-sheet-extractor/`) for the working
log of how this design was arrived at, and
[`p1-adr.md`](./p1-adr.md) Topic 31 for why it replaced an earlier, values-free
version of Part 2.

## 2.1 Input to the AI — a full-sheet snapshot, real values included

Part 1's cell store is turned into a snapshot of the sheet's actual content — every
populated cell's real value, plus every merge range and every formula (deduped by
shape) — so the model reasons about the sheet the way a person opening the file
would, using real headers, real preamble text, and real gaps, not a lossy
values-free proxy for them. Cells in hidden rows/columns are removed first (Part 3
excludes them from the final output unconditionally, so showing them to the model
is pure downside — see §3.2's period-block/hidden-row notes).

For the running example (Jan-25/Feb-25 side by side, a blank column C as the
gutter), `build_snapshot` produces:

```json
{
  "sheet": "Expenses",
  "dims": { "rows": [1, 5], "cols": ["A", "E"] },
  "cells": {
    "A1": "Jan-25", "D1": "Feb-25",
    "A2": "Item", "B2": "RM", "D2": "Item", "E2": "RM",
    "A3": "Rent", "B3": 2000, "D3": "Rent", "E3": 2000,
    "A4": "Utilities", "B4": 350, "D4": "Utilities", "E4": 410,
    "A5": "Supplies", "B5": 120, "D5": "Supplies", "E5": 95
  },
  "truncated": false,
  "last_shown_row": 5,
  "hidden_rows": [],
  "hidden_cols": [],
  "merges": [],
  "formulas": {},
  "_note": "Whole sheet shown; nothing truncated."
}
```

From this the model can directly read: A1/D1 are section titles sitting above real
column headers ("Item"/"RM"), C is a blank gutter separating two side-by-side
blocks, and the Rent/Utilities/Supplies rows repeat under each — *this is two
tables, same shape*. No structural signal has to be pre-computed and named for the
model to notice this; it reasons over the values directly.

> **Size safety valve, not a design choice.** If the (visible) value dump would
> exceed `P1_SNAPSHOT_CHAR_CAP` characters (default 20,000), `build_snapshot`
> falls back to a capped, reading-order sample from the top-left instead of
> sending everything, and reports the exact cutoff as `last_shown_row` so the
> model knows to extend a table past it rather than stopping there. This exists
> because an early version of this design sent one sheet's whole merges/formulas
> dump untruncated and triggered HTTP 429s on the sheets right after it — see
> `docs.md` for the incident. `merges` (capped at `P1_SNAPSHOT_MERGE_CAP`, default
> 40) and `formulas` (deduped by shape, at most a few examples per column) have
> their own, smaller caps for the same reason. On every real file with a normal
> cell count this has been tested against, none of these caps engage — the whole
> sheet goes through untouched.

## 2.2 Output — the relationship schema (THE CONTRACT)

There are two shapes worth distinguishing here, since they look different but are
the same information:

- **The internal contract** — `RelationshipSchema`/`TableSchema`/`Axis`
  (`sheet_extractor/models.py`) — is the exact object Part 3 consumes. It has not
  changed since before this design's real-values input: `de_vars` is a flat list,
  one `Axis` per value column.
- **The LLM's raw JSON output** (what actually lands in `5_llm_out.json`) is a
  *different* shape — `de_vars` is a dict NESTED by header group name, mirroring
  the sheet's own header hierarchy, plus an informational `table_name` field (see
  §2.2b). `part2_snapshot.py`'s `_parse_response`/`_flatten_de_vars` convert this
  into the flat internal contract below — Part 3 never sees the nested shape.

The internal contract (what Part 3 actually consumes):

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

### 2.2b What the LLM actually emits — a nested `de_vars` dict, per sheet

The `_SYSTEM` prompt in `part2_snapshot.py` asks for `de_vars` shaped as a dict
nested by header GROUP name, not the flat list above — this makes a merged group
header with individually-labeled sub-columns (e.g. "DEBIT" merged over
GENERAL/CASHIER/Total) directly legible in the prompt's own worked example, instead
of describing the grouping in prose only:

```json
{
  "table_name": { "REPORT": "CASH IN HAND", "MONTH": "FEBRAUARY'26" },
  "title": null,
  "ind_var": { "header_cells": ["A5"], "label": "DATE" },
  "de_vars": {
    "BAL B/F": { "header_cells": ["C6"] },
    "DEBIT": {
      "GENERAL": { "header_cells": ["D5", "D6"] },
      "CASHIER (RM)": { "header_cells": ["D5", "E6"] }
    }
  },
  "data_rows": ["A8", "A35"]
}
```

`_flatten_de_vars` recurses through this and turns it back into the flat
`list[Axis]` shown above — a leaf's own key becomes the Axis label (joined with
" > " for a nested leaf, e.g. `"DEBIT > GENERAL"`, unless the model supplied its
own `label`), and nesting depth is unbounded. `Axis.header_cells` was always
capable of holding a multi-level path (§2.4), so nothing about the internal
contract needed to change — only the LLM-facing JSON shape and its parser did.
`table_name` is real in `5_llm_out.json` (the sheet's own preamble key:value pairs,
taken verbatim, or a short descriptive string when the sheet has no such
metadata) but is informational only — it doesn't reach `TableSchema` and Part 3
never reads it.

## 2.3 Why this schema, and not "just give me the JSON"

If the AI emitted finished records it would be *generating* the numbers — the exact
failure mode the trust boundary forbids. By emitting **only this map**, the AI's job
is reduced to a geometry problem ("which cells relate to which"), and the actual
2,000 in B3 is touched only by code in Part 3. This holds regardless of what the AI
was shown as *input* — §1.1/§2.1 changed what the model gets to look at, not what
it's allowed to say back.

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

Internal contract (`header_cells` carries the whole stack per de var, top layer first):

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

The LLM itself never emits the flat form above — per §2.2b, it would express this
same 4-layer stack as `de_vars` NESTED 4 levels deep (`{"2024": {"H1": {"Bud":
{"RM": {"header_cells": [...]}}}}}`, and so on for the other three columns), and
`_flatten_de_vars` walks arbitrarily many nesting levels, not just the 2 shown in
§2.2b's worked example — this 4-layer case is the same mechanism, just deeper.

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

**Additional safety checks, added after real files exposed gaps the algorithm above
doesn't show** (each is a mechanical, value-aware code check — no AI involvement;
worked examples from when each was added, including the ones that predate this
design's real-values input, are in `old-p1-patterns.md`; ADR references in
`p1-adr.md` Topics 20-25 and 31):

- **Hidden row/column exclusion** — cells in an Excel-hidden row/column
  (`CellStore.hidden_rows`/`hidden_cols`, populated in Part 1) are filtered out
  ONCE at the very top of `execute()` (`_visible_store`), before any table-building
  logic runs — a no-op when a sheet has none. openpyxl returns a hidden cell's
  value like any other, so without this a hidden supporting-detail block (e.g. a
  hidden 682-row daily log behind a visible monthly summary) would leak into the
  final output.
- **Row-block bridging across a hidden gap** — `_row_blocks` (used to bound
  row-completion, below) normally splits on any blank row, but bridges a gap into
  ONE block when every row in it is confirmed hidden — a real blank-row gap (no
  hidden row explains it) still splits as before. Without this, filtering hidden
  cells out would strand a table's header from its own visible continuation
  across the hidden section, mistaking a cosmetic collapse for a real table
  boundary.
- **Stranded-table dropping** — a declared table whose FIRST data row can't be
  pinned to a real (post-hidden-filter) row-block, even after snapping up to
  `_ANCHOR_SNAP_MAX` rows toward the data, is dropped rather than left to emit a
  mis-anchored fragment (its cells are still caught by the coverage safety-net
  below). A stranded LAST row is milder and stays handled row-by-row instead.
- **Period-block tables** — a layout where each logical mini-table is introduced
  by a date cell heading a group of label:value rows beneath it (a stacked
  monthly/period log) is detected directly from the cell store, independent of
  whatever the schema declares — the AI maps this layout unreliably (it tends to
  key every line item on the date). Each block becomes one table, titled by its
  date, with total/difference cells named from their own formula (`=SUM(...)` →
  "Total", `A-B` → "Difference") since the AI never sees formulas.
- **Duplicate-column collapse** — if two de_vars resolve to the identical source
  column (the AI declared more de_vars than the table has real value columns), the
  later one is dropped, not presented as a second value under a different label.
- **Sparse-column warning gating** — a "missing value" warning only fires for a
  column that's normally populated across the whole table (fill rate ≥ 0.5); a
  column that's sparse by construction (one channel in a payment-method matrix)
  doesn't spam a warning on every row where it's legitimately blank.
- **Header/title data-loss detection** — if a header or title cell the AI declared
  also carries a real value in one of the table's own de_var columns (and isn't
  itself a listed data row), that's very likely a genuine data row mistaken for a
  structural label — warned loudly, not silently dropped and not auto-corrected
  (Part 3 doesn't invent structure the AI didn't declare).
- **Merged multi-column header expansion** — a de_var header anchoring a same-row
  merge across multiple columns (no sub-header row naming them) is expanded
  positionally into one de_var per spanned column, rather than collapsed to one or
  refusing the table. A same-row column just past the merge whose formula derives
  from two columns already inside the span (e.g. a second Gross/Fee/Net triplet
  with no header of its own) extends the span automatically.
- **Row-completion** — the AI declares the data extent (first/last key cell); the
  executor enumerates every row in that span mechanically, so an under-listed
  schema still yields every row (P-20).
- **de_var-completion** — every numeric column inside a table's column band and
  row-span becomes a value column, even ones the AI didn't map or that have no
  header (P-21) — the column analogue of row-completion (cf. P-11).
- **Fragment merge** — tables the AI split within one row-block/column-band (or a
  matrix where it mistook value columns for keys) are merged onto the leftmost key
  column, rows unioned so nothing is double-counted (P-22).
- **Coverage safety-net** — any populated numeric cell no table captured is
  recovered into a clearly-marked `(uncaptured cells)` table with a loud warning;
  silent when coverage is already complete (P-23). This is the "nothing silently
  dropped" guarantee.

Together these make Part 3 the completeness authority: **Part 2 maps structure,
Part 3 guarantees every value is either placed in a table or surfaced as
uncaptured — never lost.** A large sheet is handled by Part 2's own size-capped
snapshot (§2.1) — Part 3's algorithm itself doesn't change based on sheet size.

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
        ▼  full-sheet snapshot (REAL values, per §2.1)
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

> **This example shows the intended shape, not a guarantee of today's AI output.**
> On mike-a's real `Expenses` sheet, the AI has (non-deterministically, on some
> runs) used `"Repairs, tools and parts"` — a genuine line item worth 1727, not a
> section title — as the table's `ind_var` header instead of a data row, silently
> dropping its value from the output entirely on that run. Part 3 now warns loudly
> when this happens (it doesn't auto-correct — see §3.2's "header/title data-loss
> detection" and `old-p1-patterns.md` P-18) rather than staying silent about it, but
> the underlying AI schema-quality issue is not yet fixed. Treat this example as
> the target shape when the schema is correct, and check `3_result.json`'s
> `warnings` for this specific pattern on any new file.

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
- **Header-group nesting** — a de var name containing `" > "` (how
  `part2_snapshot.py`'s `_flatten_de_vars`, §2.2b, encodes a merged header GROUP
  path, since Part 3's `Record`/`TableResult` have no nesting concept of their
  own) is split back into a nested dict here — the only place that grouping
  becomes visible again: `"DEBIT > GENERAL"` → `{"DEBIT": {"GENERAL": ...}}`. A
  name with no `" > "` is unaffected.
- **Scalar-vs-dict is decided once per table, not per row** — from the table's total
  distinct de_var count, not from how many of a given row's de_vars happen to be
  populated. A sparse table (e.g. one de_var per payment channel, plus an
  always-populated TOTAL) still has plenty of rows where only one column is
  filled — those rows render as `{"TOTAL": 0}`, not a bare `0`, so every row in the
  table has the same JSON type regardless of that row's own sparsity (ADR Topic 25).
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

Each needs a fixture sheet + expected outcome (extract / flag / refuse). Checked
items are covered either by a dedicated test in `tests/test_pipeline.py` or by
concrete verification against a real client file this session (noted inline);
unchecked items are still genuinely open.

- [x] Single table, Item/RM — the happy path (`test_verbatim_values_and_provenance`)
- [ ] 4 tables in one tab, monthly titles — the running example (real files exercise
      2 tables (chua-a `SUMMARY`) and 23 tables (chua-a `CR`) in one tab, but no
      controlled fixture pins the exact "4 tables, same layout" case)
- [x] Multiple de vars (Item / Budget / Actual) (`test_part4_multi_de_var_nested`;
      real multi-de_var tables confirmed on chua-b and chua-a's payment matrices)
- [ ] Multi-layer headers — 2, 3, 4 layers deep → de var names assembled from the
      stack (no real file seen yet needs more than one header layer; `_assemble_name`
      exists and is exercised by real 1-layer headers, but the stacked case per §2.4
      is untested)
- [ ] Merged upper-layer header (one `2024` over two child columns) fans **down** to
      child de vars per §2.4's vertical stacking — distinct from the *horizontal*
      merge-span expansion (§3.2, ADR Topic 22) real files actually exercised
      (SINOPAY/MBB's same-row multi-column merges). The vertical case is untested.
- [ ] Merged title cell spanning table width (chua-b's `A8` merge was used as a
      title in one run, but not asserted as a dedicated fixture case)
- [x] Subtotal row that reconciles; and one that doesn't → flag
      (`test_total_reconciles_and_float_tolerance`, `test_total_mismatch_flagged`)
- [x] Blank separator column between two tables — two side-by-side blocks sharing
      row numbers, separated by a blank-column gap, never bleed into each other
      (`test_side_by_side_no_column_bleed`); a single cosmetic gutter column
      (label | blank | value) IS bridged (`test_single_gutter_still_bridged`)
- [x] Currency / % / date / negative `(1,234)` formatting round-trips
      (`test_value_formatted_currency_percent_date`, `test_accounting_negative_parentheses`)
- [x] Formula cell with cached value; and with cached value `null` — validated
      against mike-a's real `D9`/`D14` `=SUM(...)` cells (both had null cached
      values and were correctly computed), not a synthetic fixture
- [x] "Total" label case/whitespace variants — `_TOTAL_RE` is case-insensitive;
      as of the 2026-07-04 generalization audit, non-English labels also fall back
      to structural detection (ADR Topic 26) rather than failing silently
- [x] Number stored as text in a numeric column → data-quality flag
      (`test_number_stored_as_text_flagged`)
- [x] Schema references a cell not in the store / empty value cell → fail loud
      (`test_fail_loud_on_missing_title_coordinate`, `test_missing_data_row_skipped_not_fatal`)
- [x] Ambiguous multi-table boundary → Part 2 refuses with reason
      (parser-level: `test_parse_response_handles_refusal` asserts a `"refused":
      true` LLM response becomes a refused `RelationshipSchema`; the model's
      actual decision to refuse is prompt-driven, per `_SYSTEM` in
      `part2_snapshot.py`, and not independently unit-tested — there is no
      no-LLM backend to test refusal against deterministically)
- [ ] Formula-only sheet → refuse with reason