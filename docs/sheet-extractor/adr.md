# Architecture Decision Records

Decisions made during design of the accounting sheet extraction system.
Each entry is a snapshot of what was decided, why, and what was ruled out.
Append new log entries under the relevant subtopic — do not overwrite past entries.

Format per entry:

> **Status** — `accepted` | `deferred` | `revised`
> **Log** — append new entries below each decision as things change

---

## Topic 1 — AI Role & Trust Boundary

### 1.1 AI must never emit values — only coordinates

**Status:** accepted

**Context:**
Needed to extract accounting data with zero risk of AI hallucinating or
paraphrasing a number. Initial instinct was to let AI produce the JSON directly.

**Decision:**
AI outputs cell addresses (coordinates) only. It decides *where to look*,
never *what the value is*. All values are copied by deterministic code from
the fidelity read.

**Rationale:**
A coordinate guess is verifiable — it either points at a real cell or it
errors. A value guess is not — AI could transcribe `$1,234.50` as `$1,234`
or invent it entirely. By constraining AI output to addresses, hallucination
is structurally impossible rather than just unlikely.

**Ruled out:**

- AI produces the full JSON (values included) — rejected, hallucination risk
- AI normalises or reformats values — rejected, same risk
- Round-trip prompt asking AI to verify its own output — rejected, same model
checking its own guess is not a real check

**Log:**

- 2026-06-26 — Initial decision. Agreed: AI = where to look, code = what is there.

---

### 1.2 AI sees structural summary, not raw cell values

**Status:** accepted

**Context:**
Needed to decide what to send AI: the full verbatim cell dump, or something
smaller.

**Decision:**
AI receives only a structural summary produced by the pre-pass (Step 2) —
column type profiles, header row locations, section breaks, format groups.
It never receives the actual cell values.

**Rationale:**

- Enforces the 1.1 boundary: if AI never sees values, it cannot echo or
hallucinate them.
- Reduces token cost and noise — a 500-row sheet compressed to a 20-line
structural summary.
- Better accuracy: AI reasons about shape, not content.

**Ruled out:**

- Sending the full raw cell dump to AI — rejected (cost, values visible to AI)

**Log:**

- 2026-06-26 — Initial decision. Inspired by SpreadsheetLLM compression concept
(Microsoft Research, 2024) but applied specifically to remove values from AI input.

---

## Topic 2 — Data Reading & Fidelity

### 2.1 openpyxl dual-pass as the fidelity reader

**Status:** accepted

**Context:**
Needed a way to read Excel files without losing information that a human
reading the sheet would see.

**Decision:**
Use `openpyxl` with two passes:

- `data_only=False` → captures formula text
- `data_only=True` → captures last cached computed value

Per cell, capture: address, value, type, number format string, formula,
merged cell span.

**Rationale:**
Naive readers (pandas `read_excel`, CSV export) silently drop:

- Number format strings → `125000` instead of `$125,000`
- Merged cells → blank cells where labels should be
- Cell types → `1000` and `"1,000"` become indistinguishable
- Formula vs cached value distinction

openpyxl exposes all of these. Dual-pass is needed because a single pass
can only give formula text OR cached value, not both.

**Ruled out:**

- CSV as intermediate format — rejected (loses types, formats, merges,
multi-sheet structure, leading zeros)
- pandas `read_excel` alone — rejected (no format strings, no merge info)
- Screenshot / vision-based read — rejected (worst fidelity for numbers)

**Log:**

- 2026-06-26 — Initial decision.

---

### 2.2 Number format string kept alongside raw value

**Status:** accepted

**Context:**
Accounting values are stored as plain numbers in Excel but displayed with
formatting (`$`, `%`, date patterns). Need to know what a human would have
read/typed.

**Decision:**
Store both the raw value (e.g. `125000`) and the rendered form derived from
the cell's number format string (e.g. `"$125,000"`). Both appear in output
as `value` and `value_formatted`.

**Rationale:**
A human data-entry clerk reads `$125,000` off the screen, not `125000`.
The format string is the only way to reproduce that without AI guessing.
Keeping both lets downstream consumers choose which representation to use.

**Log:**

- 2026-06-26 — Initial decision.

---

## Topic 3 — Pre-Processing (Structural Pre-Pass)

### 3.1 Structural pre-pass runs before AI, produces summary only

**Status:** accepted

**Context:**
Need to prepare input for AI. Options were: send raw cells, or pre-process
first.

**Decision:**
A deterministic pre-pass (Step 2) analyses the cell store and outputs a
structural summary containing:

- Column type profiles (string / number / mixed)
- Header row candidates (rows where most/all cells are strings)
- Section break rows (blank rows or merged single-label rows)
- Merged cell anchors
- Number format groups

This summary — not the cell store — is what AI receives.

**Rationale:**
See 1.2. Also: column type profiles and header detection are purely
mechanical (count types per row/col) and don't need AI. Doing this in code
is cheaper, faster, and deterministic.

**Trade-offs:**
Pre-pass adds a step. If it mis-classifies a header row, AI gets wrong
signal. Mitigated by keeping the pre-pass conservative (flags candidates,
doesn't assert).

**Log:**

- 2026-06-26 — Initial decision.

---

## Topic 4 — AI Classification Strategy

### 4.1 Dynamic relationship prediction, not fixed template menu

**Status:** accepted

**Context:**
Early design used a fixed template registry (horizontal_kv, vertical_kv,
accounting_multicol, etc.). AI's job was to pick one template and fill
params. This was revised.

**Decision:**
AI predicts the full cell relationship map dynamically — which cells are
keys, which are values, how they pair, what the date dimension is, where
section boundaries are. Output is a bespoke address map per sheet, not a
template selection.

Specs (the address maps) are still saveable and reusable per client/template
to avoid re-classifying the same sheet shape every time.

**Rationale:**

- More flexible: handles novel layouts without adding a new template to code
- AI's output is still only addresses — trust boundary unchanged
- Fixed templates become emergent labels on saved specs rather than
prescribed code paths

**Ruled out:**

- Fixed template registry with AI picking from menu — rejected as too rigid
for varied real-world accounting layouts

**Log:**

- 2026-06-26 — Revised from initial fixed-template design during planning.
- 2026-06-26 — Schema shape made table-centric (see 4.3). The "address map" is now
  a `tables[]` structure rather than a flat `pairs[]` list, but the principle —
  dynamic, addresses-only — is unchanged.

---

### 4.3 Relationship schema is the contract between AI and executor

**Status:** accepted

**Context:**
The pipeline splits into three parts: fidelity read (code), relationship prediction
(AI), and execution (code). Parts 2 (AI) and 3 (executor) must agree on exactly one
data structure — the AI emits it, the executor consumes it. Needed to define that
structure precisely so the two halves compose like one function.

**Decision:**
The AI emits a single **relationship schema** object, table-centric:

```json
{ "table_count": 4,
  "tables": [
    { "title": { "text_from_cell": "A1" },
      "key_column":   { "header_cell": "A2", "label": "Item" },
      "value_columns": [ { "header_cell": "B2", "label": "RM" } ],
      "data_rows": ["A3","A4","A5"] }
  ] }
```

The executor is `execute(schema, cell_store) -> records` — a pure interpreter of
this schema. The schema *type* is the seam: one place defines it, AI produces it,
executor consumes it.

**Rationale:**

- A sheet tab routinely holds **multiple tables** (e.g. four monthly Item/RM tables).
  A flat `pairs[]` list couldn't express "4 distinct tables, each with its own title
  and key/value columns." `tables[]` does.
- Making the contract explicit and table-shaped lets the executor stay a dumb,
  deterministic interpreter — all difficulty is pushed into the AI's shape reading
  (Part 2), where it can be reviewed and arithmetic-verified.
- Even the table title is a coordinate (`text_from_cell`), not a string — keeps the
  1.1 boundary intact (AI never carries a value, not even a title).

**Ruled out:**

- Flat `pairs[]` map — rejected, can't represent multiple tables per tab.
- AI emitting the title string directly — rejected, violates 1.1.

**Log:**

- 2026-06-26 — Initial decision. Driven by the multi-table-per-tab case.

---

### 4.4 Value cells derived from key row + value column, not enumerated

**Status:** accepted

**Context:**
The schema (4.3) lists `data_rows` by their key-cell addresses and `value_columns`
by header. Needed to decide whether the AI also enumerates every value cell, or the
executor derives them.

**Decision:**
The executor **derives** each value cell as *(key cell's row, value column's letter)*
— e.g. key `A3` + value column `B` → `B3`. The AI does not list value cells.

**Rationale:**

- Less for the AI to emit and get wrong — fewer coordinates, fewer chances to
  mispair.
- Assumes values sit on the same row as their key — true for standard column-oriented
  accounting tables (the in-scope layouts).

**Trade-offs / ruled out:**

- Transposed tables (values on the same column as a row-key) break the assumption.
  Deferred with the other out-of-scope layouts; if needed later, the schema gains an
  explicit `value_cell` per pair and the executor stops deriving.

**Log:**

- 2026-06-26 — Initial decision. Derivation chosen for column-oriented layouts.

---

### 4.5 ind var / de var model; multi-layer headers via header stacks

**Status:** accepted

**Context:**
The relationship schema (4.3) originally modelled `key_column` + `value_columns` with
a single `header_cell` each. Real accounting tables stack headers several rows deep
(e.g. year › half › measure › unit), so one row label can map to many value series.
Needed a vocabulary and a schema shape that scale to that.

**Decision:**

- Adopt **ind var / de var** terminology throughout the design: the key column is the
  **independent variable**; each value column is a **dependent variable**. A table is
  "one ind var → N de vars." Schema fields renamed `key_column` → `ind_var`,
  `value_columns` → `de_vars`.
- `header_cell` (single) → **`header_cells` (a list)**, top layer first, leaf last. A
  flat header is a one-element list; a stacked header lists every layer. Part 3 builds
  the de var's composite label by reading and joining the stack (e.g.
  `"2024 › H1 › Bud › RM"`).
- The AI still emits no labels for stacked de vars — only the header-cell coordinates.
  The composite name is assembled by code from copied values, preserving 1.1.

**Rationale:**

- Multi-layer headers are the general case; the flat Item/RM table is just depth-1.
  Modelling the header as a stack means N header layers = N-part de var name with no
  schema change.
- Merged upper-layer cells (one `2024` over two child columns) fan down to each child
  de var via `merged_span` from the fidelity store — geometry, not guessing.
- ind/de var framing makes the one-to-many relationship explicit and matches how the
  data is actually reasoned about.

**Ruled out:**

- Single `header_cell` per column — rejected, can't express stacked headers.
- AI emitting the assembled composite label — rejected, violates 1.1 (would carry
  values).

**Log:**

- 2026-06-26 — Adopted ind/de var model and header-stack schema. Supersedes the
  single-`header_cell` shape shown in 4.3's initial example.

---

### 4.2 Low-confidence: fail loud, flag for human review

**Status:** accepted

**Context:**
Need a policy for when AI cannot confidently predict cell relationships.

**Decision:**
When AI confidence is low, the pipeline errors and flags the sheet for
human review. It does not guess silently or fall back to a raw dump.

**Rationale:**
For accounting data, a wrong extraction is worse than no extraction. A raw
dump fallback would produce output that looks valid but may be incorrectly
paired — harder to catch than an explicit error.

**Ruled out:**

- Fall back to raw verbatim grid dump — rejected (silent wrong pairing risk)
- Let AI guess anyway — rejected

**Log:**

- 2026-06-26 — Initial decision.

---

## Topic 5 — Output Schema

### 5.1 Every record carries full provenance

**Status:** accepted

**Context:**
Need to decide what metadata to attach to each output KV pair.

**Decision:**
Every output record carries `source` containing the sheet name and the cell
address of every field (key cell, value cell, date cell if applicable).
Nothing is anonymous.

**Rationale:**
Accounting data must be auditable. Any extracted value should be one lookup
from its origin cell. Provenance also makes it possible to detect extraction
errors post-hoc — if a number looks wrong, the source cell is right there.

**Log:**

- 2026-06-26 — Initial decision.

---

### 5.2 Date as a first-class output field

**Status:** accepted

**Context:**
Accounting sheets frequently have period/date column headers (Q1 2024,
Jan, FY2023). Need to decide whether to embed the date in the key or
treat it separately.

**Decision:**
`date` is a separate top-level field, populated from the column header cell
of the value column (not from within the row). The key stays as the row
label only.

**Rationale:**
Embedding the date in the key (e.g. `"Revenue Q1 2024"`) makes the key
brittle and hard to query. Keeping it separate allows downstream grouping
by period without string parsing.

The date value is copied from the column header cell — `date_cell` is
tracked in `source` accordingly.

**Log:**

- 2026-06-26 — Initial decision.

---

### 5.3 Multi-column records use named value slots

**Status:** accepted

**Context:**
accounting_multicol layout has multiple value columns per row (e.g.
current / prior / change). Need to decide output shape.

**Decision:**
Multi-column records use a `values` object keyed by column name, each slot
carrying its own `value`, `value_formatted`, and `source_cell`.

```json
"values": {
  "current": { "value": 142000, "value_formatted": "$142,000", "source_cell": "B3" },
  "prior":   { "value": 138000, "value_formatted": "$138,000", "source_cell": "C3" }
}
```

**Rationale:**
Keeps all columns in one record (matches the human reading of the row) while
maintaining per-column provenance. Flat output would require duplicate key
records distinguished only by a column label field, making grouping harder.

**Log:**

- 2026-06-26 — Initial decision.

---

## Topic 6 — Supported Layouts

### 6.1 Five layouts in initial scope

**Status:** accepted

**Context:**
Need to decide which sheet layouts to support in the first version.

**Decision:**
Five layouts in scope: `horizontal_kv`, `vertical_kv`, `accounting_multicol`,
`section_kv`, `cross_tab`.

Explicitly deferred: waterfall/bridge tables (sign embedded in label),
side-by-side independent tables, footnote/annotation cells.

**Rationale:**
The five cover the dominant shapes in standard accounting reports (P&L,
balance sheet, trial balance, budget vs actual). The deferred cases are
less common and require non-trivial additional logic (sign parsing,
table boundary detection).

**Log:**

- 2026-06-26 — Initial scope set. Waterfall/bridge explicitly deferred.

---

## Topic 7 — Verification & Guardrails

### 7.1 Arithmetic verifier as post-extraction check

**Status:** accepted

**Context:**
Need a way to catch wrong AI pairings programmatically.

**Decision:**
After extraction, a verifier checks rows labelled Total / Subtotal / Net:
sums the constituent rows in the same section and asserts the result matches
the total cell's extracted value. Mismatches are flagged (not silently
dropped and not auto-corrected).

**Rationale:**
Accounting sheets self-document their arithmetic. If AI paired a value to
the wrong row, the totals won't add up. This gives a second, data-driven
signal of a bad extraction, separate from AI confidence.

The verifier never alters values — it only flags. Alteration would violate
the verbatim principle.

**Log:**

- 2026-06-26 — Initial decision.

---

### 7.2 Extractor fails loud on missing or empty cells

**Status:** accepted

**Context:**
Need a policy when an AI-predicted address points at a cell that is empty
or does not exist.

**Decision:**
Hard error. The extractor raises an exception identifying the bad address.
It does not skip, substitute, or default.

**Rationale:**
A silent skip produces output that looks complete but has holes. For
accounting, a missing value is worse than a visible error. Failing loud
forces the issue to be resolved — either the AI pairing was wrong, or the
sheet has an unexpected structure.

**Log:**

- 2026-06-26 — Initial decision.

---

## Topic 8 — Input Format Strategy

### 8.1 Start with xlsx only; other formats are future loaders

**Status:** accepted

**Context:**
Clients may send data in various forms: native Excel, PDF of a spreadsheet,
Word doc with a table, CSV export. Need to decide what to support first and
how to structure for future expansion.

**Decision:**
`.xlsx` is the canonical first-class format. Other formats are future
*loaders* — components that read the source file and produce the same
normalized cell store that Step 1 produces for xlsx. Nothing in Steps 2–5
changes when a new loader is added.

**Rationale:**
xlsx is the highest-fidelity source: it preserves types, formats, formulas,
merged cells, and multiple sheets. Starting here means the pipeline is built
against the best possible input. Adding a PDF loader later means writing
one new component, not redesigning the pipeline.

**Ruled out:**

- CSV as first format — rejected (see 2.1)
- PDF first — rejected (lower fidelity, harder to start with)

**Log:**

- 2026-06-26 — Initial decision. PDF/Word/CSV loaders explicitly deferred.

---

## Topic 9 — Human-in-the-Loop

### 9.1 Human confirmation layer — design accepted, implementation deferred

**Status:** deferred

**Context:**
AI relationship prediction may be wrong. Need a mechanism for a human to
catch and correct bad pairings before extraction runs.

**Decision (design):**
A confirmation step sits between Step 3 (AI prediction) and Step 4
(extraction). It presents a colour-coded preview of predicted pairings
(green = key cell, blue = value cell, grey = ignored). Human can reassign
or remove pairings. Confirmed spec is saved before extraction runs.

**Implementation:** deferred — build extraction pipeline first, add UI later.

**Rationale:**
For recurring client templates, human confirms once and the spec is reused.
For one-off sheets, human reviews the full pairing. Either way, the
extraction that runs is always against a human-confirmed address map.

**Log:**

- 2026-06-26 — Design agreed. Implementation deferred pending working extraction pipeline.

---

## Topic 10 — Technology Choices

### 10.1 Python as implementation language

**Status:** accepted

**Context:**
Need to choose a language for the extraction pipeline.

**Decision:** Python.

**Rationale:**
Best library support for Excel (openpyxl), JSON handling, and Claude API
integration. Widely readable for non-engineers who may need to audit or
maintain the rules.

**Log:**

- 2026-06-26 — Initial decision.

---

### 10.2 Claude API for AI classification step

**Status:** accepted

**Context:**
Need an LLM for the relationship prediction step (Step 3).

**Decision:** Claude API.

**Rationale:**
Strong instruction-following makes it reliable at outputting constrained
structured JSON (addresses only, no values). Easily swappable — the prompt
and output parser are isolated in Step 3; swapping models doesn't touch the
extractor or verifier.

**Log:**

- 2026-06-26 — Initial decision.

---

### 10.3 Existing tools evaluated — building custom pipeline

**Status:** accepted

**Context:**
Researched whether existing open-source tools could replace the custom build.

**Findings:**

- **SpreadsheetLLM** (Microsoft, 2024) — good compression concept for pre-pass,
but focused on encoding for LLM Q&A, not on deterministic extraction or provenance.
- **TWIX** (UC Berkeley, 2025) — good template-learning approach, but targets
PDF/templatized docs, not Excel-native with accounting-specific layouts.
- **openpyxl / pandas / excel2json** — flat readers, no structure understanding.
- Commercial tools (Unstract, Docsumo) — SaaS, AI touches values, no provenance.

**Decision:**
Build custom pipeline using openpyxl as the reader. Borrow SpreadsheetLLM's
compression concept for the pre-pass design. No existing tool provides the
full combination: verbatim fidelity + AI coordinates only + arithmetic
verification + full provenance.

**Log:**

- 2026-06-26 — Evaluated after research. Custom build confirmed necessary.

---

## Topic 11 — Pipeline Decomposition

### 11.1 Three parts: fidelity read → AI schema → execution

**Status:** accepted

**Context:**
The five-step pipeline (spec §4) groups naturally into three responsibilities with
two clean code/AI boundaries. Needed a framing that makes the trust boundary obvious
and lets the parts be built and tested independently.

**Decision:**
Treat the system as three parts, documented in
[`design-sheet-extraction.md`](./design-sheet-extraction.md):

1. **Fidelity read** (code) — `.xlsx` → cell store. Copies, never interprets.
2. **AI relationship schema** (AI) — shape summary → relationship schema (4.3).
   Coordinates and structure only.
3. **Execution** (code) — `execute(schema, store)` interprets the schema, copies
   values verbatim, fails loud. The structural pre-pass (Topic 3) and arithmetic
   verifier (Topic 7) sit inside parts 2's input prep and 3's output check
   respectively.

Composed: `extract(sheet) = execute(ai_schema(fidelity(sheet)), fidelity(sheet))`.

**Rationale:**

- Parts 2 and 3 share exactly one structure (the schema, 4.3), so they compose like
  one function and can be tested against fixture schemas independently.
- The fidelity read is the only component touching the file; the executor is the only
  component touching values. Each boundary is a single, auditable seam.

**Log:**

- 2026-06-26 — Decomposition formalized alongside the design doc.


---

## Topic 12 — Output Projection

### 12.1 Clean output is a separate Part 4 projection, not a restructured Part 3

**Status:** accepted

**Context:**
Consumers want a clean map — `{ "INCOME": { "SOCIAL SECURITY": 36400.40, … } }` —
not the verbose Part 3 records (which carry `source_cell`, `value_formatted`,
`warnings`, verification per value). Question: collapse Part 3 into the clean shape, or
add a phase that projects from it.

**Decision:**
Add **Part 4 — clean projection**. Part 3 stays the rich, provenance-bearing source of
truth. Part 4 is pure code that reads the Part 3 artifact and flattens each table to
`{ table_title : { ind_var_value : value } }`, written to `4_clean.json`.

Rules: single de var → bare number; multiple de vars → nested dict keyed by de var
name; raw numbers by default (flag for `value_formatted`); titleless tables fall back
to ind var label / `table_N`; duplicate keys suffixed.

**Rationale:**

- Part 3 is the **audit artifact** — provenance is what makes tax output defensible;
  collapsing it would discard the trail. Part 4 is a **lossy presentation view**.
- Part 4 is deterministic and **re-runnable from the saved `3_result.json` with no
  model call** — the Part 2 AI step can take minutes, so decoupling lets the output
  shape be iterated at zero API cost.
- Decouples extraction *correctness* (P3) from output *shape* (P4); future shapes
  (matrix / blocks / reconciliation, see test-hypo P4) become additional projectors,
  not changes to the extractor.

**Ruled out:**

- Restructuring Part 3 to emit the clean map — rejected, loses provenance and couples
  two concerns.

**Log:**

- 2026-06-26 — Accepted. Part 4 added as a pure-code projection over Part 3.

---

## Topic 13 — Clean Output Structure

### 13.1 Clean output nested by sheet → table → key, not a flat title map

**Status:** accepted

**Context:**
The original Part 4 clean output was a flat dict keyed by table title:
`{ "INCOME": { "SOCIAL SECURITY": 36400.4 }, "RENTAL PROPERTY EXPENSES": {...} }`.
When a workbook has multiple sheets, this loses the tab name and makes it impossible
to know which sheet a table came from.

**Decision:**
Part 4 output is nested by sheet/tab name first:
`{ sheet_name: { table_title: { key: value } } }`.

The top-level `file` field (already present in the JSON envelope) provides the
workbook name. The second level is the sheet/tab name. The third level is the table
title. This gives the user file → tab → table provenance in the data shape itself.

**Rationale:**
Users need to know the source at three levels: file name, tab name, and table title.
The flat shape required cross-referencing the `file` envelope field with out-of-band
knowledge of which tables belonged to which sheet.

**Ruled out:**
- Adding a `sheet` field to each entry in the flat map — more verbose and still not
  human-scannable. Nesting is more readable.

**Log:**
- 2026-06-26 — Adopted. `project_sheets` restructured to nest by sheet name.

---

### 13.2 Single-row titleless tables promoted to sheet level

**Status:** accepted

**Context:**
When a TOTAL row has its label/value in a different column from the main data, Part 2
creates a separate one-row table for it (no title). Without promotion, this appeared
as `"table_2": { "TOTAL RENTAL PROPERTY EXPENSES": 9519.94 }` — the `table_2` key is
meaningless noise.

**Decision:**
In `project_sheets`, a table that has no explicit title AND contains exactly one row
is "promoted": its single key/value pair is placed directly in the sheet's namespace,
bypassing the intermediate table-title key.

**Rationale:**
The `table_N` fallback exists for disambiguation, not as a permanent label. A
single-row orphan table is almost always a TOTAL or summary row; its row key
(e.g. "TOTAL RENTAL PROPERTY EXPENSES") is the meaningful label. Promotion collapses
the nesting: `{ "TOTAL RENTAL PROPERTY EXPENSES": 9519.94 }` at sheet level instead of
`{ "table_2": { "TOTAL RENTAL PROPERTY EXPENSES": 9519.94 } }`.

**Log:**
- 2026-06-26 — Adopted. Part 4 `project_sheets` checks `has_explicit_title and len(rows)==1`.

---

## Topic 14 — Formula Evaluation

### 14.1 Part 1 evaluates uncached =SUM formulas post-read

**Status:** accepted

**Context:**
`.xlsx` files that were produced or saved without formula recalculation (e.g. some
Python/openpyxl writes, or exported POS reports) have `value = None` for formula cells
even though the formula text (pass 1) reads fine. TOTAL rows with `=SUM(...)` formulas
were returning `null` in the clean output.

**Decision:**
After the dual-pass fidelity read, a third post-pass evaluates cells that have
`value == None` and a formula matching `=SUM(col:row:col:row)`. It sums the values
already in the store, snaps the result to 2 decimal places when floating-point
accumulation is the only difference (`abs(round2 - total) < 1e-9`), and updates
`value`, `type`, and `value_formatted` in place.

**Rationale:**
`=SUM(range)` is the dominant formula type in accounting sheets. Evaluating it in
pure code is deterministic, dependency-free, and has no hallucination risk. More
complex formulas (cross-sheet refs, IF, etc.) are left as `null` — an explicit gap
is better than a wrong computed value.

**Ruled out:**
- Telling Part 3 to flag formula-cells-with-null as warnings and leave them null —
  rejected: the user's primary complaint was that TOTAL was null, not that it was
  unflagged. Evaluating the formula verbatim is strictly more correct.
- Using `openpyxl`'s formula evaluation library — adds a dependency and is incomplete
  for complex formulas anyway; not worth it when `=SUM` covers 95 % of the cases.

**Log:**
- 2026-06-26 — `_eval_sum_formulas` added to `part1_fidelity.py`.

---

## Topic 15 — Pre-Pass Signals

### 15.1 Dimension labels detected in the pre-pass and excluded from title candidates

**Status:** accepted

**Context:**
In mike-a.xlsx, sheet "Income":

```
A1  = "YEAR "      (dimension label — "YEAR" next to the tax year number)
A2  = 2024         (numeric — the actual year value)
A4  = "INCOME"     (section header — the real table title)
```

The AI was picking A1 "YEAR " as the table title, producing `"YEAR ": {...}` in
clean output instead of the correct `"INCOME": {...}`.

**Root cause:**
The structural pre-pass summary listed A1 as a `text_anchor_cell` with no additional
signal to distinguish it from a real section header. The AI saw two candidates
("YEAR " at A1, "INCOME" at A4) with no guidance on which to prefer.

**Attempt 1 — add a prompt rule (insufficient alone):**
Added to the AI system prompt: "Prefer the first text-only row above the data block
as the title; do not pick cells that appear to label a numeric/date value (like YEAR
or PERIOD)." The AI sometimes followed this but was inconsistent — on repeated runs
it would still pick "YEAR " because it appeared earlier in the sheet and the prompt
guidance was a soft preference, not a hard structural signal.

**Decision — two-part fix:**

1. **Pre-pass structural signal** (`part2_prepass.py`): detect `dimension_labels` —
   text cells in a row with ≤ 3 populated cells where at least one other cell in
   that row is numeric and in an adjacent column. These cells are emitted in the
   `dimension_labels` list in the summary.

2. **Prompt hard rule** (`part2_schema.py`): "Do NOT pick a title from
   `dimension_labels`. Those are axis/period labels, not section headers."

The structural detection provides a reliable, values-free signal. The prompt
rule converts that signal into an explicit exclusion the AI can act on.

**Rationale:**
A text cell adjacent to a number in a sparse row is structurally distinct from a
section header above a data block. The detection heuristic (small row + adjacent
number) is cheap and catches the common pattern (YEAR, DATE, PERIOD, MONTH).
Giving the AI an explicit exclusion list is more reliable than a soft preference rule.

**Ruled out:**
- Prompt rule alone — too soft; AI was inconsistent without a structural signal to
  ground the exclusion (Attempt 1).
- Hard-coding "YEAR" / "DATE" as excluded keywords — brittle, doesn't generalise.

**Log:**
- 2026-06-26 — Attempt 1: prompt preference rule added, observed inconsistency.
- 2026-06-26 — Decision: `dimension_labels` detection added to `build_summary`;
  AI prompt updated with hard exclusion rule. Both parts needed together.

---

## Topic 16 — Blank-Key Fallback in Execution

### 16.1 Blank ind-var cells fall back to nearest populated text cell in the same row

**Status:** accepted

**Context:**
In mike-a.xlsx the TOTAL row for "RENTAL PROPERTY EXPENSES" had this layout:

```
A14 = " " (single space — visually blank)
B14 = "TOTAL RENTAL PROPERTY EXPENSES"
D14 = 9519.94  (different column from main data in C)
```

The AI correctly identified A14 as the ind_var key cell and B14 as a label it was
aware of (it appeared in `text_anchor_cells`). However the extracted row key came out
as `" "` — a single space. Part 4 stripped it to empty string and fell back to
`"(A14)"` as the display key, so the clean output showed `"(A14)": 9519.94` instead
of `"TOTAL RENTAL PROPERTY EXPENSES": 9519.94`.

**Attempt 1 — AI prompt guidance (insufficient):**
Added a rule to the AI system prompt: "If a row's ind_var address is blank or
whitespace, prefer the nearest adjacent text cell in that row as the `data_row`
address instead." The AI acknowledged it in the schema and sometimes followed it,
but was not consistent — across multiple runs it sometimes still picked A14. The
issue is that the AI sees only the summary (a text description of coordinates), not
the actual cell values, so it cannot reliably detect that A14 is a space while B14
is meaningful. Prompt guidance for a judgment call the AI cannot ground in values
is inherently unreliable.

**Decision (implemented):**
In `_run_table` (Part 3), after resolving the key cell via the schema, add a
deterministic fallback: if `key_cell.value` is `None` or a whitespace-only string,
scan all other cells in the same row, find the first populated text cell, and
substitute it as the key. Append a warning `"{orig_addr} key was blank; using
{new_addr} as label instead"` so the substitution is auditable.

**Why this is better:**
The executor has the full cell store and can inspect actual values. A whitespace-only
ind_var key is *never* intentional — a human would never label a total row with a
space. The scan is row-local and bounded. The fix is structurally certain rather than
probabilistically correct.

**Ruled out:**
- Fixing solely in Part 4 clean — Part 4 only has the serialized row dict; it cannot
  scan the cell store for a same-row fallback.
- Fixing solely via AI prompt — AI cannot see values so it cannot detect blank-vs-
  meaningful labels reliably. Tried and was inconsistent (see Attempt 1 above).

**Log:**
- 2026-06-26 — Attempt 1: AI prompt guidance added, observed inconsistency across runs.
- 2026-06-26 — Decision: deterministic blank-key scan added to `part3_execute.py`
  `_run_table`. AI prompt rule kept as a hint but the code fallback is the guarantee.

---

## Topic 17 — De-Var Header Cell Constraint

### 17.1 De-var header_cells must not overlap with ind_var cells

**Status:** accepted

**Context:**
After fixing the YEAR→INCOME title bug (15.1), a second run of the Income table
produced all-null values for every row. Diagnosis revealed the AI had emitted:

```json
{ "ind_var": { "header_cells": ["A2", "A4"], "label": "Item" },
  "de_vars": [ { "header_cells": ["A2", "A4"] } ] }
```

The de_var `header_cells` were identical to the ind_var's header cells (both pointing
at column A). The executor derives the value column from the de_var's header column
letter, so it looked for values in column A — the same column as the keys. Since keys
are text and there are no numbers in column A, every value came back null.

**Root cause:**
The AI was confused about what "de_var header" means. It saw "A2" and "A4" as the
most prominent label cells near the data block and reused them for both axes. The
system prompt did not explicitly forbid this.

**Attempt 1 — add a note in the prompt (partial):**
Added "de_var header_cells indicate the column header, not the row label." This
reduced but did not eliminate the error — the AI sometimes still picked the ind_var
cells when a table had no explicit column header row.

**Decision — two rules added to the AI prompt:**

1. **Explicit prohibition**: "De_var `header_cells` must point at cells in the VALUE
   columns, never at cells already used as `ind_var` header_cells."
2. **Empty-list is valid**: "When a table has no column header (e.g. a single-column
   table where the values have no label), set `header_cells: []`. The executor will
   infer the column from the data row positions. Do not invent a header cell."

**Rationale:**
The empty-list rule is essential: if the AI cannot use ind_var cells but there are no
real column headers, it needs a valid escape — `[]`. Without it, forcing a different
cell often made it pick the wrong column anyway. With `[]`, the executor scans the
row for the first numeric cell that is not in the ind_var column.

**Ruled out:**
- Detecting the overlap in Part 3 and auto-correcting — the executor cannot know
  which column the AI intended; it can only error. Better to fix the signal.
- Inferring "no header" automatically from an empty string header label — the AI
  was still emitting wrong coordinates rather than empty strings.

**Log:**
- 2026-06-26 — Observed all-null values after 15.1 fix; traced to de_var/ind_var
  header overlap.
- 2026-06-26 — Two prompt rules added: prohibition + `[]` valid escape. Both are
  needed together — the prohibition without the escape causes a different bad pick.

---

## Topic 18 — TOTAL Row Separation

### 18.1 TOTAL rows in a different column produce a separate one-row table; same column stays in the parent table

**Status:** accepted

**Context:**
mike-a.xlsx "Expenses" sheet:

```
A3:A13  = expense line items (ind_var), C3:C13 = amounts (de_var, column C)
A14     = " " (blank), B14 = "TOTAL RENTAL PROPERTY EXPENSES", D14 = 9519.94
```

The TOTAL value is in column D — different from the data values in column C. A blank
row (row 8) between the expense items caused the AI to first split the table in two,
and then put the TOTAL row in yet another separate table. The clean output showed
three fragments instead of one coherent table.

**Decision — two-part rule in the AI prompt:**

1. **Same column**: If a TOTAL/SUBTOTAL row's value cell is in the same column as the
   de_var data, include it in the same table as a regular data_row.
2. **Different column**: If the TOTAL value cell is in a different column, create a
   separate one-row table. Use the most meaningful non-blank/non-whitespace text cell
   in that row as the data_row address (not the blank ind_var cell).

This means Part 4's "single-row titleless table promotion" (13.2) handles display:
the one-row table gets promoted to sheet level, resulting in a flat
`"TOTAL RENTAL PROPERTY EXPENSES": 9519.94` entry.

**Rationale:**
The different-column case is real: some accounting templates put TOTAL in a "check"
column or a subtly shifted column. Forcing it into the parent table would require the
executor to handle variable value columns per row — a significant schema complication.
Keeping it as a separate one-row table and relying on Part 4 promotion is cleaner.

**Ruled out:**
- Merging all TOTAL rows into the parent regardless of column — the executor's
  column-derivation model (key row + de_var column = value cell) would return the
  wrong cell for the TOTAL.
- Leaving blank rows as table separators without exception — blank row 8 (mid-expense
  list) would permanently split the expense table in two.

**Log:**
- 2026-06-26 — AI prompt rules added. Blank row mid-table and different-column TOTAL
  were separate sub-problems handled by the same two-part rule.

---

## Topic 19 — Period Anchors as Valid Data Rows

### 19.1 data_rows may reference period_anchors (dates), not just text_anchor_cells

**Status:** accepted

**Context:**
Sheets where dates are the row keys (e.g. SINOPAY MERCHANT STATEMENT with A2-A200+
being date cells) caused the AI to refuse because the prompt said data_row addresses
must be in `text_anchor_cells`, and date cells are not text cells.

**Decision:**
The AI prompt was updated: data_row addresses must be in either `text_anchor_cells`
OR `period_anchors`. Both are valid key cells. The AI should not refuse a date-keyed
table just because dates are not text.

**Rationale:**
Date keys are a first-class layout (accounting_multicol with dates as the ind_var).
The `period_anchors` field was already present in the summary specifically to signal
this. The constraint was too strict.

**Log:**
- 2026-06-26 — AI prompt updated. SINOPAY refusal was due to this over-constraint.
