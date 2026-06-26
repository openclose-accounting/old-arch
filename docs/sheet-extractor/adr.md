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
