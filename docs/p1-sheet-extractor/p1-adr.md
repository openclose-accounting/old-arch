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
- 2026-07-06 — See Topic 31.1: the sibling INPUT-side rule this entry's
  rationale leaned on (1.2, "AI sees structural summary, not raw cell
  values") was superseded there — the AI is now shown real cell values. This
  entry's own OUTPUT-side decision (AI emits coordinates, never a value) is
  unchanged and still enforced by the current prompt.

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
- 2026-07-06 — Superseded by Topic 31.1: the AI is now shown every populated
  cell's real value directly (the pattern-catalog approach this decision
  enabled hit a generalization ceiling on real files) — see that entry. AI
  *output* is still coordinates-only (1.1's constraint is unchanged); it is
  only the *input* side this entry governed that changed.

---

### 1.3 Sanitized formula text may be surfaced to the AI, as a read-only structural signal

**Status:** accepted

**Context:**
Considered sending the AI a sample of raw cell values (first/last N rows or
columns, "full fidelity") to give it more concrete context for ambiguous sheets
(e.g. chua-a's SUMMARY, whose tables are small and scattered rather than one
uniform block). Rejected outright — this is exactly what 1.2 already ruled out
("sending the full raw cell dump... rejected, values visible to AI"); "first N
rows/cols" is also a count-based threshold of the kind Rule 3 (old-p1-patterns.md)
warns against. Formula TEXT is a different case worth re-examining separately: a
formula like `=SUM(C2:C13)` or `=+F12-G12` is itself a coordinate expression — it
references other cells, not literal data — so surfacing it doesn't hand the AI a
number to transcribe the way a raw value would.

**Decision:**
A region-scoped `formulas` field is added to the Part 2 prepass summary:
`{col: {count, sample: {addr: formula}}}`, a SAMPLE of each column's formula
pattern (not every row — a formula copied down a column repeats the same shifted
shape, so identical shapes truncate to 3 examples; see `_FORMULA_SAMPLE_CAP` in
`part2_prepass.py`). Every formula is run through `_sanitize_formula` first: any
literal numeric constant NOT part of a cell reference (e.g. the `0.005` fee rate
inside `=ROUND(F12*0.005,2)`) is replaced with `#` before it ever reaches the
prompt. Cell references (`F12`, `AB100`) are left untouched — a digit run
immediately preceded by a letter is a coordinate, never a bare constant.

The `_SYSTEM` prompt (`part2_schema.py`) is told to use `formulas` for exactly one
purpose: recognising that a column is COMPUTED (`=SUM(...)` → a total;
`=+colA-colB` → derived from two other columns) rather than raw-entered — a
computed column is still real de_var data. It is explicitly told NOT to use
`formulas` to decide which columns belong to which merged group or to extend a
merge span — that question is answered deterministically downstream instead (see
new Topic 27), where the executor has the full, unsanitized formula and doesn't
need to guess from a sample.

**Rationale:**
Formula reference structure is coordinates, the same category of information
`header_rows` and `key` labels already surface — it doesn't cross the 1.1/1.2
boundary as long as any embedded literal is stripped first. Sampling (rather than
enumerating) keeps the summary small by construction, the same principle Topic
3.1 and the region rewrite already rely on. Scoping the AI's use of this field to
"is this column computed" and explicitly forbidding it from reasoning about group
membership keeps Rule 4/8 intact: a deterministic code check (Part 3, Topic 27)
resolves the structural question that formulas *could* answer, rather than asking
the AI to infer it probabilistically from a truncated sample.

**Ruled out:**
- **Raw cell values for a sample of rows/columns** — the original proposal;
  rejected as a direct reversal of 1.2, and a count-based ("first N") threshold
  Rule 3 already warns against.
- **Unsanitized formula text** — rejected; a formula can embed a literal value
  (a fee-rate multiplier, an adjustment constant) that would leak exactly the
  kind of number 1.1/1.2 exist to keep the AI from seeing.
- **Also asking the AI to use `formulas` to extend merge spans** — rejected;
  Rule 4 (old-p1-patterns.md) prefers deterministic code for a structural check the
  executor can already make with certainty from the real (unsanitized) formula.

**Log:**
- 2026-07-05 — Added, alongside Topic 27's Part 3 fix, after observing MBB
  MERCHANT STATEMENT's column K (a second Net = Gross - Fee pair completing the
  "DEBIT CARD (DR)" group) come out named `col_K` instead of `DEBIT CARD (DR) #6`.
- 2026-07-06 — See Topic 31.1: once real cell VALUES are shown to the AI
  (1.2 superseded), sanitizing formula text specifically became inconsistent
  with the rest of the input, so `part2_snapshot.py` shows the AI real,
  unsanitized formula text — the `_sanitize_formula` step this entry describes
  is not part of the current design. The underlying use this entry identified
  (formulas as a read-only structural signal, never used to guess merge
  membership) is still honored: the current `_SYSTEM` prompt still tells the
  AI never to emit a value, and Part 3 still resolves merge-span questions
  deterministically from the real formula, not from AI guesswork.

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
- 2026-07-06 — Superseded by Topic 31.1, alongside 1.2 (which this entry's
  Rationale explicitly leans on): there is no structural pre-pass step
  anymore. Part 2 (`part2_snapshot.py`) sends the AI the sheet's real cell
  values directly; Step 2 in the current pipeline builds that full-sheet
  snapshot, not a values-free summary.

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
- 2026-07-06 — Never actually implemented this way. The shipped `Record`/
  `ValueSlot` (`sheet_extractor/models.py`) have no `date`/`date_cell` field —
  a date/period axis is just an `ind_var` or `de_var` like any other, per
  `p1-spec.md` §2.2's correction. Left as originally written for history;
  does not describe current output.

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
[`p1-design.md`](./p1-design.md):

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
- 2026-07-06 — The three-part split, and Parts 2/3 sharing one schema type,
  are unchanged. What "Part 2's input prep" means changed (Topic 31.1): there
  is no structural pre-pass (Topic 3, superseded) feeding a values-free shape
  summary — Part 2's input prep is now `build_snapshot`, producing a
  full-sheet snapshot of real values.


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

### 14.2 Part 1 falls back to a LibreOffice recalculation for non-`=SUM` uncached formulas

**Status:** accepted

**Context:**
14.1's gap turned out to matter in practice: `chua-a-CASH-IN-HAND-REPORT-(PAV)-022026.xlsx`
had uncached `SUBTOTAL(9,...)`, direct cell refs (`=E8`), and running-balance chains
(`=L7+F8-J8`) — none matched `_SUM_RE`, so `DEBIT > Total(RM)`, `CREDIT > BANK IN (P)`,
and `CREDIT > Total (RM)` all came out `null` in `4_clean.json` even though they were
fully derivable from cells already in the store (columns `D`/`I` are empty, so `F`/`H`/`J`
only ever depend on `E`, which Part 1 already had).

**Decision:**
A second post-pass, `_eval_via_recalc`, runs after `_eval_sum_formulas`. If any formula
cell is still `null`, it shells out to `soffice --headless --convert-to xlsx` to produce
a recalculated **copy** of the file in a temp dir, loads that copy `data_only=True`, and
borrows `value`/`type`/`value_formatted` — nothing else — for any cell still null in the
original store. The original file Part 1 reads from is never touched or overwritten; the
recalculated copy is discarded after use. No-ops silently (no subprocess call at all) if
nothing is left to fill, or if LibreOffice isn't installed on the host — this is strictly
additive enrichment on top of 14.1, never a hard dependency.

Cells with no upstream seed value at all (e.g. `BAL B/F`/`BAL C/F` on this same file —
opening balance row 7 was never filled in the source, so the `=L7+F8-J8` chain has
nothing to start from) must stay `null` even after a full recalculation — LibreOffice
itself treats the missing seed as `0` and silently produces a wrong-looking "correct"
running balance (confirmed: it computed `L8 = 0` on the real file). `_apply_recalced_values`
guards against this explicitly via `_carries_forward_unresolved_seed`: before trusting a
recalculated value, it checks whether the cell's formula is a same-column,
previous-row carry-forward (`L8` referencing `L7`) and, if so, whether that seed cell
is present in the store with a real value. If the seed is missing, the cell is left
`null` — and because cells are patched in row order and the check reads the *current*
store state, an unresolved seed at row 7 propagates down the entire column for free
(row 8 stays null, so row 9's same check against row 8 also fails, and so on) with no
dependency graph needed. This check is deliberately narrow: a `SUBTOTAL` range or
cross-column diff referencing a blank cell is trusted as-is, since a genuinely empty
*data* column (e.g. an unused `GENERAL` debit column) legitimately sums to `0` and
isn't a fabricated number — only the same-column/previous-row carry-forward shape is
suspect. That gap is a source-data problem, not something any formula engine (ours or
LibreOffice's) can close — it needs a human to go back to the client for the real
opening balance.

**Rationale:**
A real spreadsheet engine's recalculation is deterministic and no more of a
hallucination risk than 14.1's hand-rolled `=SUM` evaluator — it's arguably *more*
faithful to actual Excel semantics than a partial Python reimplementation would be,
since it's the same class of engine the file's author used to produce it. Restricting
what's borrowed to `value`/`type`/`value_formatted` (never `number_format`, `formula`,
`merged_span`, hidden rows/cols — all still read from the original, untouched file)
means a LibreOffice round-trip quirk (font substitution, format-string drift, merge
edge cases on re-save) can never leak into anything Part 1 guarantees elsewhere; the
recalculated copy is a values-only oracle, never a replacement source of record.

**Ruled out:**
- A general Python formula-evaluation library (`formulas`, `pycel`, `xlcalculator`) —
  this is exactly what 14.1 already rejected, for the same reason: incomplete,
  independent reimplementations of Excel semantics, not worth the dependency.
  LibreOffice is different in kind, not degree — it's a real spreadsheet engine, not
  a partial parser, so it doesn't reopen 14.1's objection.
- Overwriting/replacing the original file with the recalculated copy — rejected;
  would risk exactly the format/merge/font drift a round-trip through a different
  application can introduce, contaminating everything downstream, not just the
  handful of cells actually missing a cached value.
- Silently computing `BAL B/F`/`BAL C/F` from a `0` opening balance — rejected; a
  confidently-wrong number is worse than an explicit `null` in an audit context,
  same principle as 14.1's original rationale. (This was almost shipped by mistake:
  the first version of `_apply_recalced_values` had no seed check and did fill `L8`
  with LibreOffice's `0` on the real file — caught by manually inspecting the recalced
  output before relying on it, not by the test suite, since the original tests never
  exercised a carry-forward formula. `_carries_forward_unresolved_seed` was added in
  response, plus two tests that pin both sides of it — see Log.)
- Hard-requiring LibreOffice (failing the run if it's missing) — rejected; this file
  format's `=SUM` cases (the majority, per 14.1) already work without it, and the tool
  is meant to run with a plain `pip install`, no system dependency, on any machine.

**Log:**
- 2026-07-13 — `_recalc_workbook` / `_apply_recalced_values` / `_eval_via_recalc` added
  to `part1_fidelity.py`, called from `read_sheet` after `_eval_sum_formulas`. Covers
  `SUBTOTAL`, direct cell refs, and arithmetic chains that 14.1 didn't.
- 2026-07-13 — `_carries_forward_unresolved_seed` added after the gap above was caught.
  Verified end-to-end with LibreOffice actually installed, on the real file:
  `F8`/`H8`/`J8` now read `280.2` (correctly derived from `E8`, since `D8`/`I8` are
  empty), while `L7` through `L35` (`BAL C/F`, and `BAL B/F`/`C6:C35` likewise) all
  stay `null` — no fabricated opening balance anywhere in the chain. Tests:
  `test_apply_recalced_values_fills_null_formula_cell`,
  `test_apply_recalced_values_leaves_non_formula_cells_untouched`,
  `test_apply_recalced_values_skips_running_balance_with_unresolved_seed`,
  `test_apply_recalced_values_fills_running_balance_when_seed_resolved`,
  `test_eval_via_recalc_noop_without_libreoffice` in `tests/test_pipeline.py` (37/37
  passing, both the plain-Python runner and `pytest`).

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
- 2026-07-06 — `build_summary`/`dimension_labels` were part of the deleted
  values-free pre-pass (Topic 31.1) and no longer exist. The AI now sees a
  cell like "YEAR " next to "2024" directly, as real values, rather than via a
  pre-computed exclusion list — this specific title-vs-metadata-label
  confusion has not been re-observed since the redesign, but is also not
  independently re-verified against a fixture built for this exact case.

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
- 2026-07-06 — These exact prompt sentences lived in `part2_schema.py`'s
  `_SYSTEM` (deleted, Topic 31.1); `part2_snapshot.py`'s `_SYSTEM` is a
  from-scratch rewrite for the nested `de_vars` shape and doesn't carry this
  wording verbatim. The empty-`header_cells`-is-valid escape is still true of
  the current prompt/contract (Part 3's headerless-column inference, Topic 30,
  is unchanged and still depends on it) — not independently re-verified
  whether the AI still ever confuses an ind_var header cell for a de_var one
  on the new input.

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
- 2026-07-06 — These prompt sentences lived in `part2_schema.py`'s `_SYSTEM`
  (deleted, Topic 31.1). The current `_SYSTEM` (`part2_snapshot.py`) has its
  own rule for the blank-row half of this ("a gap ends a table only when the
  other side is structurally different" — see its second worked example), so
  that sub-problem is still explicitly covered. The different-column TOTAL
  case has no directly equivalent current prompt rule; Part 4's single-row
  titleless promotion (13.2) this decision relies on is unchanged either way.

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
- 2026-07-06 — `text_anchor_cells`/`period_anchors` are fields of the deleted
  values-free summary (Topic 31.1) and no longer exist. The underlying
  principle (a date-keyed table's `ind_var` is a completely normal, first-class
  case, not a refusal trigger) still holds in the current design — the AI is
  simply shown the real date values directly and has never been observed to
  refuse a date-keyed table for this reason since the redesign (SINOPAY, MBB,
  CR, CBSB - all date-keyed, all extract cleanly per `docs.md`).

---

## Topic 20 — Dimension-Label Detection: Repetition Over Cell-Count

### 20.1 A (text, number) pairing is a one-off metadata label only if it does not repeat within its block; a fixed cell-count ceiling was removed

**Status:** accepted (supersedes part of 15.1's original ≤3-cell rule)

**Context:**
Topic 15's `dimension_labels` heuristic (mike-a's `"YEAR "`|`2024`) used two
conditions together: the row has ≤ 3 populated cells, AND a text cell sits
exactly one column from a number. Re-running the full pipeline against
chua-a's `SUMMARY` sheet exposed the ceiling's failure mode directly: a
genuine repeating label:value table (`AMEX`|109.26, `DCARD`|476.81,
`CCARD`|2760.21, `TNG`|69.1 — four real line items, each its own row) was
misclassified as four separate one-off metadata labels, because each row
individually has only 3 populated cells. The AI, told to exclude all four
from title candidacy AND left with no other row-label signal, fell back to
using the block's date cell as the row key for the *entire* group — losing
three of the four line items' values entirely (only the first survived).

**Decision:**
Replace the cell-count ceiling with block-level repetition detection.
Contiguous runs of populated rows (a gap of ≥ 1 fully blank row splits two
"blocks") are computed once. For every (text_col, number_col) pairing found
anywhere in a block (adjacency still exactly one column, unchanged from
15.1), count how many rows in that block exhibit the *same* pairing. A
pairing that occurs more than once in its block is a real repeating table,
not a one-off label — none of its rows are added to `dimension_labels`. A
pairing occurring exactly once is still treated as a one-off metadata label,
same as before.

**Rationale:**
The cell-count ceiling was only ever a proxy for "this looks like a
sparse, one-time label," tuned to mike-a's specific 2-cell row. Repetition
is the actual defining property: a one-off metadata pair inherently cannot
repeat (there's only one `"YEAR "`/`2024` pair in the sheet), while a real
table's rows inherently do repeat the same column shape. Testing directly
for the real property, instead of a cell-count that only approximated it in
one file, generalizes to any sheet regardless of how many incidental cells
a repeating table's rows happen to carry.

**Ruled out:**
- **Raising the cell-count ceiling** (e.g. ≤ 5 instead of ≤ 3) — still a
  number tuned to whatever files exist today; the next client's table with
  6 incidental columns per row would break it the same way.
- **Widening adjacency from "exactly 1 column" to "nearest number in the
  row, any distance"** — tried, to also address 15.1's untested "gapped
  label" hypothetical (`"TAX YEAR"`|gap|`2024`). Reverted: verified against
  all three real fixtures before accepting, and it introduced two concrete
  regressions on mike-a's actual `Expenses`/`Income` sheets (their TOTAL
  rows' blank/label cells got wrongly paired with a value 2-3 columns away
  and flagged as one-off, purely because the TOTAL row's own column shape
  differs from its table's regular rows). A demonstrated regression on real
  data outweighs an undemonstrated hypothetical; adjacency stays exactly 1.
  See old-p1-patterns.md's Generalization Audit for the full before/after.

**Log:**
- 2026-07-04 — Repetition-based detection replaces the cell-count ceiling
  (P-12 in old-p1-patterns.md). Adjacency-widening attempted and reverted same
  day after fixture verification (see Ruled out).
- 2026-07-06 — `dimension_labels`/`build_summary` were part of the deleted
  values-free pre-pass (Topic 31.1) and no longer exist; this specific
  AI-exclusion-list mechanism is gone. The exact scenario this topic was
  fighting — chua-a `SUMMARY`'s AMEX/DCARD/CCARD/TNG rows under a date — is
  now handled entirely differently, in Part 3, not Part 2: `_period_block_tables`
  detects and builds this stacked-period layout directly from the cell store,
  deterministically, with no AI classification of any row as a "label" at all.
  SUMMARY now extracts as 4 clean tables/20 rows (see `docs.md`,
  `p1-task.md`'s "2b" note).

---

## Topic 21 — Sparse-Matrix Warning Gating by Column Fill Rate

### 21.1 "Missing value" warnings are gated per de_var by that column's fill rate across the whole table, not by whether any OTHER cell in the same row happens to be populated

**Status:** accepted

**Context:**
Topic (part of the executor's "empty-cell nuance," originally: warn only
when *some* de_vars in a row are filled and others aren't, since an
entirely-blank row is a normal zero-activity/separator row). This works for
dense multi-metric tables (Budget/Actual, both expected on every real row)
but breaks down on a genuinely sparse allocation matrix — one row per date,
one column per payment channel, plus a channel-agnostic TOTAL column that's
*always* populated (even as 0 on a zero-activity day). Because TOTAL is
always present, the "some filled, some not" trigger fired on nearly every
row of chua-a's `CBSB - CIH` (1109 warnings for 702 rows), `MBB MERCHANT
STATEMENT` (2920 warnings), and `CR` — genuinely correct, expected sparse
data, buried under warning volume that made a real anomaly indistinguishable
from routine noise.

**Decision:**
Before the row loop, compute each de_var's fill rate — the fraction of
`data_rows` where that specific column has a non-null cell — once per table.
A "missing value" warning only fires for a given (row, column) when: the row
has at least one de_var populated (unchanged trigger, still excludes
all-blank separator rows) AND that specific column's fill rate across the
*whole table* is ≥ 0.5 (i.e. the column is normally populated, so this row's
absence is the outlier, not the norm).

**Rationale:**
0.5 is a majority threshold, not a count tuned to one file's row length —
it describes "is this column usually present," a property that holds
regardless of how many rows or columns a future client's table has. A
sparse allocation column (any individual payment channel, typically
populated on a minority of days) never crosses 0.5 and stops generating
per-row noise; a column that's normally dense (like TOTAL, or a Budget/
Actual pair) still triggers correctly the moment it goes unexpectedly blank.

**Ruled out:**
- **Excluding only columns whose *name* matches `/total/i`** — fixes the
  TOTAL-column case specifically but not the general sparse-matrix pattern;
  a payment-channel column that's merely sparse (not a total) would still
  spam warnings on every day it wasn't used.
- **Suppressing all missing-value warnings on tables above some row count**
  — a size-based cutoff, not a structural one; would silence a genuine
  anomaly on a large table just as readily as real noise.

**Log:**
- 2026-07-04 — Fill-rate gating added (P-13 in old-p1-patterns.md). Reduced
  CBSB-CIH from 1109 to single digits, MBB from 2920 to comparable levels,
  with no loss of genuine anomaly detection (verified: a de_var that's
  normally 100% filled still warns correctly when blank on one row).

---

## Topic 22 — Merged Multi-Column Header Expansion

### 22.1 A de_var header cell anchoring a same-row, multi-column merge is expanded into one de_var per spanned column, positionally, without asking the AI to name the sub-columns

**Status:** accepted

**Context:**
Some payment-method matrices (SINOPAY, MBB) merge a single label (e.g. a
payment channel name) across 2-3 columns with no sub-header row naming the
individual sub-columns (Gross / Fee / Net, say). The AI, given no text to
disambiguate them and told not to reuse the ind_var column, either
collapsed the group to a single de_var (silently dropping the other
columns' values) or refused the table entirely rather than guess which
spanned column was which — losing every other column's data too, not just
the ambiguous group's.

**Decision:**
The `_SYSTEM` prompt tells the AI: map exactly ONE de_var to the merge's
anchor cell, regardless of how many columns it spans, and never refuse a
table solely because one header group has unlabeled sub-columns. Part 3
detects (from `Cell.merged_span`, already captured in Part 1) that a
de_var's header cell anchors a same-row, multi-column merge, and expands it
positionally into one de_var per spanned column, named `"<base name> #1"`,
`"<base name> #2"`, … A merge spanning multiple *rows* (a vertical merge) or
a single column is left alone — this only expands the horizontal
group-header pattern.

**Rationale:**
The AI cannot see values, so it has no way to know whether the first
spanned column is Gross or Fee — asking it to guess would mean it is
implicitly reasoning about content, not coordinates (Topic 1's trust
boundary). But refusing the whole table over one ambiguous header group
throws away every other column's real data along with it. Positional
expansion is a Part 3 (code) decision, made deterministically from a
structural fact already in the cell store (the merge span) — it names the
sub-columns generically (`#1`/`#2`/`#3`) rather than inventing meaningful
labels the AI never provided, and a human can rename them from the
`source_cell` addresses already attached to each value.

**Ruled out:**
- **AI guesses the sub-column semantics from position** (leftmost = Gross,
  etc.) — a content judgment disguised as a coordinate, the exact failure
  mode Topic 1 exists to prevent.
- **Refuse tables with unlabeled merged sub-columns** — the original
  behavior; loses every mappable column in the table over one ambiguous
  group, a disproportionate cost.

**Log:**
- 2026-07-04 — Merge-span expansion added (P-14 in old-p1-patterns.md). SINOPAY
  went from a full refusal to a clean extraction; MBB's sparse-matrix
  columns behind merged headers now all resolve.

---

## Topic 23 — Duplicate De-Var Collision Handling

### 23.1 Two de_vars that resolve to the identical source column are collapsed to one, not presented as two identically-valued fields

**Status:** accepted

**Context:**
The AI can declare more de_vars than a table has real, inferrable value
columns — observed on mike-a's `Income` sheet, where the schema declared
two headerless de_vars both labeled `"Amount"` over a table with exactly one
real value column. The first claims the one real inferred column; the
second, with no column left to infer, falls through to the positional
fallback (`ind_var column + 1 + index`) — which, for this table's geometry,
coincidentally re-derived the *same* column the first de_var already
claimed. The existing same-*name* collision handling (Topic on de_var
naming) renamed them to `"Amount #1"`/`"Amount #2"` and warned — but the
underlying values were byte-identical, since both fields were reading the
same cell. The warning explained the name clash; nothing explained that the
data itself was duplicated, and a de_var pair with genuinely *different*
labels landing on the same column by the same mechanism would have produced
the duplication with no warning at all.

**Decision:**
After resolving every de_var's column (via explicit header, headerless
inference, or merge-span expansion), scan the resolved columns for repeats.
A later de_var whose column matches an earlier one is dropped — not
renamed, not kept alongside the first — with a `COLUMN COLLISION` warning
naming both de_vars and the shared column. This runs before the
same-name disambiguation step, since by the time names are disambiguated
the fact that two entries came from the same cell is no longer visible.

**Rationale:**
Two fields reading the identical cell are not two values — they are one
value shown twice under different labels, which misrepresents the data as
richer than it is. This is a Part 3 (code) concern: it needs the fully
resolved column list, which only exists after inference and merge-expansion
have both run, and it's a mechanical check (do two entries share a column?)
with no AI judgment involved.

**Ruled out:**
- **Rely on the existing same-name warning alone** — only fires when the AI
  happens to reuse an identical label string for both de_vars; a
  coincidence, not a structural guarantee. Two differently-labeled de_vars
  colliding on the same column would produce the duplication silently.

**Log:**
- 2026-07-04 — Column-collision dedup added (P-17 in old-p1-patterns.md).
  Verified against the exact captured mike-a schema that exhibited the bug:
  output changed from `{"Amount #1": 36400.4, "Amount #2": 36400.4}` to a
  single `{"Amount": 36400.4}` with the collision explained in `warnings`.

---

## Topic 24 — Silent Data-Loss Detection: Warn, Don't Auto-Correct

### 24.1 A header/title cell that also carries a real de_var-column value is flagged as a likely mis-scoped data row; Part 3 does not auto-fold it into data_rows

**Status:** accepted

**Context:**
mike-a's `Expenses` sheet: row 2 (`"Repairs, tools and parts"` | `1727`) is
a genuine line item — the sheet's own `=SUM(C2:C13)` TOTAL formula includes
it — but the AI used it as the `ind_var`'s header cell (as if it were a
column label like `"Item"`) rather than a data row. Because header cells
are only ever read to assemble an axis's *name*, never copied as a value,
1727 disappeared from the output with **no warning at all** — the loss was
found only by manually summing the extracted rows and comparing against the
sheet's own TOTAL cell.

**Decision:**
After resolving a table's de_var columns, check every header cell the AI
declared (`ind_var`, any `de_var`, or the title) that is *not* also listed
in `data_rows`. If that cell's own row has a real, non-null value in one of
the table's own de_var columns — and that value isn't just another declared
header/title cell's own label text — emit a warning identifying the
address, the value, and the column. The value is **not** automatically
folded into `data_rows`.

**Rationale (warn, don't auto-correct):**
Part 3 is a deterministic interpreter of what Part 2 (the AI) declared —
inventing a new data_row the AI never listed would mean Part 3 second-
guessing the AI's structural decision on a guess, the same trust-boundary
concern as Topic 1 in reverse (code silently overriding declared structure,
rather than the AI silently inventing a value). A human reviewing the
warning can decide whether the schema needs a re-run with a corrected
`data_rows` list, or whether the row should be added manually — either way,
the decision is visible and attributable, not baked into the pipeline as an
unreviewed heuristic.

**Ruled out:**
- **Auto-include the header's row into data_rows when this pattern is
  detected** — would silently change the AI's declared table shape based on
  a code-level guess; the exact kind of invented structure Rule 8 (see
  old-p1-patterns.md's First Principles) warns against.
- **Ask the AI to double-check its own header picks for adjacent values** —
  requires the AI to reason about cell *content* (does this cell have a
  number next to it?), which it structurally cannot see (Topic 1).

**Log:**
- 2026-07-04 — Warning added (P-18 in old-p1-patterns.md). A bug in the first
  version of this same warning was found and fixed the same day: it
  reported one merged-header group's own label cell as if it were a
  *different* header's dropped value (checking `D1` found `C1`'s own text
  and misattributed it). Fixed by excluding any candidate cell that is
  itself a known header/title address — only a cell that is genuinely
  neither a header nor a title is evidence of a real dropped value.

---

## Topic 25 — Consistent Clean-Projection Shape Per Table, Not Per Row

### 25.1 Whether a table's rows collapse to a bare scalar or a nested dict is decided once per table, from its total de_var count — not per row, from how many of that row's de_vars happen to be populated

**Status:** accepted (refines Topic 12's original projection rule)

**Context:**
Part 4's projection rule ("single de var → bare value, multiple de vars →
nested dict," Topic 12) was implemented by counting each *row's* populated
values, not the table's declared de_var count. For a genuinely single-
de_var table (Income, Expenses) every row always has 0 or 1 populated
values, so the two measurements happen to agree and the distinction was
invisible. On chua-a's `CBSB - CIH` (7 de_vars: 6 sparse payment channels
plus an always-populated TOTAL), a zero-activity day (only TOTAL populated)
collapsed to a bare `0`, while a day with any real transaction (multiple
channels populated) stayed a nested dict — the same 7-column table producing
two different JSON *types* for sibling date keys, depending on that day's
sparsity.

**Decision:**
Collect every de_var name that appears on *any* row in the table first (one
pass). Decide scalar-vs-dict once, from `len(all_de_names)`, and apply it
uniformly to every row regardless of that row's own populated count. A
table with more than one distinct de_var always renders every row as a
dict — even a row where only one of them happens to be populated (e.g.
`{"TOTAL": 0}`, not a bare `0`).

**Rationale:**
The projection rule's own stated intent ("single de var → scalar") is a
property of the *table's schema* (how many value columns does it have?),
not of any individual row's sparsity. Measuring it per-row was an
implementation shortcut that happened to be correct for every table shape
seen until a genuinely sparse multi-column one appeared. A downstream
consumer parsing `4_clean.json` needs to know, once, whether a column
renders as a scalar or a dict — not branch on `isinstance(v, dict)` per row
of the same table.

**Ruled out:**
- **Leave scalar-vs-dict per-row and document the inconsistency** — pushes
  the type-branching burden onto every consumer of `4_clean.json`,
  indefinitely, for a discrepancy Part 4 can resolve once and for all
  cheaply.

**Log:**
- 2026-07-04 — Fixed (P-19 in old-p1-patterns.md). Re-projected chua-a's actual
  captured `3_result.json` via `reproject_file()` (no new AI call needed —
  Part 4 is deterministic and re-runnable from the Part 3 artifact) to
  verify: `CBSB - CIH`'s zero-activity days now render as `{"TOTAL": 0}`,
  matching every other row's shape in the same table.

---

## Topic 26 — Generalization Audit: Eliminating File-Specific Magic Numbers

### 26.1 A cross-cutting review of every threshold/heuristic against "does this describe the pattern, or does it describe today's specific files?" (old-p1-patterns.md's Rule 3)

**Status:** accepted

**Context:**
Requested directly: with the engine now handling three real client files
across two different countries/currencies, is anything in it tuned narrowly
enough that a *new* client's file would silently break it? A full read of
Parts 1-4 against Rule 3 turned up one prompt-level issue and several
code-level ones.

**Decision — fixed:**
1. **The AI-facing `_SYSTEM` prompt itself contained a literal example row
   number** (`"...its row-7 (or header row) cell..."` — chua-b's specific
   header row, sent as if it were a general instruction on *every* sheet,
   every client). Reworded to reference `header_row_candidates` (an actual
   per-sheet field), not a fixed number. This is the most severe of the
   findings: unlike an internal code constant, a hardcoded number inside
   the prompt actively steers the model's reasoning on files it was never
   tuned against.
2. **`dimension_labels`' cell-count ceiling** — removed; see Topic 20.
3. **`_fmt_class()`'s currency-symbol list** (`$`, `RM`, `€`, `£` only) —
   broadened (¥, ₹, ₩, ₱, common 3-letter codes), and a currency-agnostic
   `_GROUPED_RE` regex added (thousands-grouping structure, independent of
   any specific symbol) as a second, symbol-free signal.
4. **`_verify_totals()`'s English-only keyword matching** (`total` /
   `subtotal` / `grand total`) — extended with a language-independent
   structural fallback: when no row's label matches the keywords, treat any
   row whose own values equal the sum of every other row (on ≥ 2
   corroborating de_vars) as a discovered total row.

**Decision — logged, not fixed (no observed failure yet):**
- `ai_schema()`'s hardcoded `max_tokens=4096` (Anthropic backend only) —
  latent truncation risk on a table with hundreds of `data_rows` in the
  expected schema output; not yet exercised since real runs this session
  used `--backend openai`.
- `_verify_totals()`'s absolute `0.01` tolerance — fine at cents scale;
  would misfire on reports in thousands/millions or different minor-unit
  conventions.

**Rationale:**
Rule 3 (old-p1-patterns.md) already states the principle; this was the first
time it was applied as a deliberate audit pass rather than discovered
reactively after a new file broke something. Fixing what's cheap and
demonstrably safe now (symbol lists, keyword lists, the prompt leak) costs
less than waiting for the next client's file to hit them. Logging the
remaining two rather than speculatively fixing them follows the same
discipline the rest of this document applies: don't tune a threshold (or
invent one, like a "reasonable" max_tokens value or relative tolerance)
against zero observed failures — that just relocates the overfitting risk,
it doesn't remove it.

**Ruled out:**
- **Widening `dimension_labels`' adjacency check as part of the same pass**
  — attempted, reverted; see Topic 20's Ruled-out. Kept out of this Topic's
  "fixed" list specifically because it failed verification, unlike the
  other four.
- **Enumerating more total/subtotal keywords in more languages** — treats
  the symptom (this list is missing language X) rather than the cause
  (label-text matching can never be exhaustive); the structural fallback
  generalizes to any language, including none, instead of a longer list
  tuned to whichever languages happen to be known about today.

**Log:**
- 2026-07-04 — Audit performed and four fixes applied; two logged as
  deferred. Full detail, including the exact regression story for the
  reverted adjacency-widening attempt, in old-p1-patterns.md's "Generalization
  Audit — 2026-07-04" section.
- 2026-07-06 — Fixes #1-3 (`header_row_candidates`, `dimension_labels`,
  `_fmt_class`/`_CURRENCY_SYMBOLS`/`_GROUPED_RE`) all lived in the deleted
  values-free pre-pass (Topic 31.1) and no longer exist in any form — not
  moved, not reimplemented, since the AI now sees real values/formats
  directly rather than a pre-classified summary. Fix #4 (`_verify_totals`'s
  language-independent structural fallback, `_sums_other_rows`) is unaffected
  and still present in `part3_execute.py`. Of the two deferred risks: the
  Anthropic backend's `max_tokens` moved from a hardcoded `4096`
  (`ai_schema()`, deleted) to a configurable `ANTHROPIC_MAX_TOKENS` env var
  defaulting to `8192` (`part2_snapshot.py`'s `_call_anthropic`) — a
  different, less constrained ceiling, still not exercised by a real run
  (all real runs still use `--backend openai`). The `0.01` absolute
  verification tolerance is unchanged and still an open risk at non-cents
  scale.

---

## Topic 27 — Merge-Span Extension via Formula Derivation

### 27.1 A merged group header's column span is extended, in Part 3, when the next unclaimed column's formula derives from two columns already inside the span

**Status:** accepted

**Context:**
chua-a's MBB MERCHANT STATEMENT sheet: the "DEBIT CARD (DR)" header merges F1:J1
(Gross₁, Fee₁, Net₁=F-G, Gross₂, Fee₂ — 5 columns), but a 6th column, K, holds a
second Net (`=+I12-J12`, i.e. Gross₂ - Fee₂) with no header and no merge of its
own — the sheet's author only visually merged the first 5 columns of what is
structurally a 6-column group. The existing merge-span expansion (Topic 22,
`_merge_span_cols`) only expands to the columns the merge cell itself reports, so
K fell through to the generic de_var-completion fallback and was named `col_K`
instead of `DEBIT CARD (DR) #6` — the value was never lost (P-11's completion net
still folds it in), but the label gave no indication it belonged to the group.

**Decision:**
`part3_execute.py` adds `_extend_span_by_formula`, called immediately after
`_merge_span_cols` resolves a de_var's span. It extends the span one column at a
time: for the next unclaimed column, if that column carries its own header text
on the group's header row, stop (a real, separately-labeled group must never be
absorbed); otherwise, scan that column's own populated rows in the store for a
formula matching `=<colA><row>-<colB><row>` (optional leading `+`) where both
`colA` and `colB` are columns already inside the (possibly already-extended)
span — if found, absorb the column and continue the loop. `_derives_from_cols`
does the per-cell check; `_GROUP_DIFF_RE` is the formula pattern.

The check deliberately scans the column's OWN populated rows directly from the
store, not the schema's declared `data_rows` — those are only a first/last
sample and, observed on this exact sheet, can be wrong entirely (the AI declared
`data_rows: ["A1", "A705"]`, where A1 is the header row and A705 is past the
sheet's real data). A column's formula shape is a fact about the column itself,
independent of what the AI thought the table's row extent was.

**Rationale:**
This is a Rule 4/5 case (old-p1-patterns.md): a deterministic, values-aware
structural check that Part 3 can already make with certainty, because it has the
full cell store (including unsanitized formulas) — no reason to ask the AI to
guess from a sanitized sample (see new ADR 1.3) when code can verify the fact
directly. The AI is never asked to reason about which columns a merge should
extend to; it still only maps the merge's anchor cell, same as before Topic 22.

**Ruled out:**
- **Ask the AI to extend the merge span using the new `formulas` prepass signal**
  — rejected; Rule 4 prefers the deterministic check Part 3 can already make, and
  asking the AI to guess from a truncated, sanitized sample reintroduces exactly
  the non-determinism Rule 6 warns about for prompt-only fixes.
- **Widen `_merge_span_cols` itself to look past the merge cell's own span** —
  rejected; the merge cell's span is a real, unambiguous structural fact (the
  literal `merged_span` from the fidelity read) and conflating it with an
  inferred extension would make `_merge_span_cols`'s contract fuzzy. Keeping the
  two as separate, composed steps (`_merge_span_cols` then
  `_extend_span_by_formula`) keeps each one's guarantee legible.

**Log:**
- 2026-07-05 — `_extend_span_by_formula`/`_derives_from_cols` added. Verified
  against the exact captured MBB MERCHANT STATEMENT schema that exhibited the
  bug (2026-07-05 chua-a run): column K now resolves to `DEBIT CARD (DR) #6`
  instead of `col_K`, value unchanged (299.89 on the row inspected). New unit
  test `test_merge_span_extended_by_formula` (tests/test_pipeline.py) covers the
  absorption case and confirms a genuinely separate labeled column is not
  swallowed. See old-p1-patterns.md P-31 for the full pattern writeup.

---

## Topic 28 — Merge Membership as a First-Class Structural Fact

### 1.4 `CellStore` tracks every cell address inside a merge, not just its anchor

**Status:** accepted

**Context:**
Excel blanks every cell in a merged range except the top-left anchor — the anchor
holds the value/text, every other member cell has `value=None`. Part 1's fidelity
read only stores POPULATED cells (`Cell` objects), so a non-anchor member with no
value and no formula never enters the `CellStore` at all, and `merged_span` (set
from `ws.merged_cells.ranges`) was only ever looked up for the anchor address. On
chua-a's SINOPAY sheet, a 3-column merged group ("UPI (Customer QR)-Wallet
(EDC)", `I1:K1`) has two always-blank sub-columns (I, J) and one column (K) that
occasionally carries real data. Because K1 itself is blank (I1 is the anchor),
K1 never appears in the CellStore, `_merge_span_cols` (Topic 22/P-14) never
resolves it as part of the group, and the AI — which cannot see values and so
mapped K individually as the only column with numeric presence — left it
completely unable to be traced back to its group. Downstream, K's real data
survived only via `de_var-completion`'s generic `col_K` fallback: the value
wasn't lost, but its name gave no indication it belonged to "UPI ...".

**Decision:**
`CellStore` gains a second field, `merges: dict[str, str]` — every cell ADDRESS
inside any merged range (not just the anchor) mapped to that range's string
("I1:K1" for I1, J1, AND K1 alike). Populated in `part1_fidelity.py` by
`_merged_member_map`, built directly from `ws.merged_cells.ranges` independent of
whether a member cell has a value. `cells` (populated cells only) is untouched —
`merges` is a separate, always-available structural fact about the sheet's
layout, regardless of data.

Two Part 3 functions consume it:
- `_merge_span_cols` (Topic 22) now looks up `store.merges.get(header_cells[-1])`
  instead of a populated Cell's own `merged_span` — so it resolves correctly
  no matter which column of a merged group the AI names, not only the anchor.
- `_merge_anchor_addr` (new) resolves a plain address to its merge's own anchor
  address, for `de_var-completion`'s naming fallback (a column with no header
  text of its own, like K, can still be named from its group's real anchor).

**Rationale:**
The merge's full geometry (every member column, not just the anchor) is
available directly from openpyxl at zero extra read cost — Part 1 already
iterates `ws.merged_cells.ranges` for the anchor map. Exposing every member
address, in a field separate from `cells`, keeps `CellStore`'s "populated cells
only" contract intact for `cells` while making a real, load-bearing structural
fact (which columns move together as one group) available regardless of
whether any of those columns happen to carry data yet. This lets Part 3 resolve
a merged group's identity correctly regardless of which column the AI names —
removing the need to rely on the AI consistently naming the anchor at all
(Rule 4: deterministic code over probabilistic AI for a structural check code
can make with certainty).

**Ruled out:**
- **Widen `_col_band`'s own populated-column scan to treat any merge member as
  "known"** — tried, reverted. `_col_band` determines a TABLE's overall column
  span; letting it bridge purely because of merge membership (rather than a
  short blank gutter) caused two AI-declared table fragments with genuinely
  different shapes (a date-keyed matrix and a separate keyless fragment) to
  have overlapping bands, and reconciling their independently-declared de_vars
  scrambled names elsewhere (a real `TnG-Wallet (EDC) #1` disappeared, stray
  `value_7`/`value_8` reappeared). `_col_band` was reverted to its original,
  populated-cells-only scan; the merge-completion need is instead served by a
  narrower, LOCAL scan-set extension inside `de_var-completion` (see 28.1
  below) that only ever extends from a column already inside a table's own,
  unmodified band, one merge-hop at a time — it can never reach into a
  different table's columns the way widening `_col_band` itself did.

**Log:**
- 2026-07-05 — `CellStore.merges` added; `_merge_span_cols` and
  `_merge_anchor_addr` updated to consult it. Verified against the real
  SINOPAY schema: column K now resolves to `UPI (Customer QR)-Wallet (EDC) #3`
  instead of `col_K`. `_col_band` widening attempted and reverted same day
  after it scrambled a different table's de_var names — see Ruled out.

---

### 28.1 A column's real HEADER (own text, or membership in a labeled merged group) — not whether it happens to carry any data — decides if it's a de_var of the table

**Status:** accepted

**Context:**
Following on from 1.4: even after `_merge_anchor_addr` let `de_var-completion`
name a merge member correctly, most of a merged group's OTHER always-blank
columns (chua-a SINOPAY's WeChat `L1:N1`, Boost `U1:W1` — payment channels never
used in this file, header cell "genuinely a real header, but zero data
anywhere) still never appeared in the output AT ALL — not even as `null`.
Requested directly: "as a rule, all header is extracted, I don't care if there
is a number in there or not, extract all headers. If it's empty put null, never
omit — a sheet can have a payment channel that only begins in 2025, before that
it's all null, doesn't mean you omit it." Traced to two separate places that
required DATA presence, not just a header, to include a column:

1. `de_var-completion`'s own gate: `if not any(_num_present(...)): continue` —
   ran BEFORE the header lookup, so a column with a real header but zero data
   never reached the naming logic at all.
2. Part 4's column-set construction: `[n for n in order_hint if any(n in
   row.values for r in rows)]` — even once Part 3 correctly listed a column in
   `de_var_order`, Part 4 filtered it back OUT if no row ever happened to carry
   a non-null value for it (which, for an always-blank column, is every row).

**Decision:**
1. `de_var-completion` (`part3_execute.py`) now resolves a column's HEADER
   first — its own text, or (checking `_merge_anchor_addr` before a plain text
   check, so an anchor column itself gets the group's positional `#1` suffix
   instead of a bare, un-suffixed name) membership in a merged group whose
   anchor has text. A column with a resolved header is ALWAYS included,
   regardless of data. Only a column with NO header at all still requires real
   data to be included (the original P-11 rule, preserved for genuinely
   headerless value columns that have nothing else identifying them as part of
   the table).
2. The scan set for `de_var-completion` is extended, locally, one merge-hop
   from whatever is already in the table's own `band`: for every column already
   in band, if `store.merges` says it anchors a horizontal merge, every column
   of that merge's span is added to the scan set too. This is what lets
   WeChat's always-blank M/N (never populated, so never part of `_col_band`'s
   populated-cells scan) still get reached, WITHOUT widening `_col_band` itself
   (see 1.4's Ruled out — that caused cross-table bleed).
3. Part 4's `_project_table` (`part4_clean.py`) now trusts `de_var_order`
   as-is, dropping the `any(n in row.values ...)` presence filter. A name Part
   3 lists is real; a downstream consumer must see it as `null` on every row
   rather than have it silently vanish because nothing has been posted through
   it yet.

**Rationale:**
"Has a header" is a fact about the SHEET's own layout (the template defines a
WeChat column whether or not it's ever used); "has data" is a fact about
particular business activity in the period covered. Conflating the two means a
column's presence in the output depends on transaction history rather than on
what the source file actually defines — which breaks exactly the case named:
a channel that starts being used partway through a date range would have its
early, legitimately-null rows silently missing the column, indistinguishable
from "this extractor never knew this channel existed."

**Ruled out:**
- **Widen `_col_band` directly (broaden what counts as "known" for the whole
  table, not just de_var-completion's local scan)** — tried, reverted; see
  1.4's Ruled out. The one-merge-hop local extension achieves the same
  completeness without the table-bleed side effect.

**Log:**
- 2026-07-05 — Both de_var-completion and Part 4 changed together (a fix to
  only one would have left the other silently re-hiding the column). Verified
  against the real SINOPAY schema: WeChat and Boost's full `#1/#2/#3` sets now
  appear, `null`, on every date row. Full test suite 35/35 after the change.
  See old-p1-patterns.md P-33.

---

## Topic 29 — Declared Header Row Treated as a Data Row

### 29.1 A `data_rows` boundary that IS this table's own header row is dropped from the OUTPUT rows, but kept for computing the row-block SPAN

**Status:** accepted

**Context:**
The AI declares `data_rows` as just the table's first/last key-cell address
(Part 2 prompt: "Emit data_rows as the FIRST and LAST key cell"). On both MBB
and SINOPAY, it declared `["A1", "A705"]` — A1 is the ind_var's own HEADER cell
("DATE"), not a real row. Row-completion already excludes header rows from
anything it RECOVERS, but a header row the AI itself DECLARED went through
unfiltered, producing a spurious output record keyed by the header's own text:
`"DATE": {"AMEX (AX) #1": "AMEX (AX)", "DEBIT CARD (DR) #1": "DEBIT CARD (DR)",
...}` — every group's own label text leaking in as if it were a row of values,
because I1 (a group's anchor, populated with real text) reads as a "value" when
its row is mistakenly walked as a data row.

**Decision:**
`_run_table` computes the row-BLOCK span (`_span_rows`) from the UNFILTERED
declared rows (row 1 included) — dropping row 1 before this point was tried
first and caused a real regression: row 1 sits in its own tiny, single-row
block, separate from the main data block, so removing it from the set used for
`min()`/`max()` block-index lookup collapsed the span down to just the LAST
declared row's own block, losing the entire main block (671 rows vanished on
MBB in the attempt). The header row is instead dropped only from `declared` —
the list that becomes actual output rows — AFTER the span calculation already
used it to anchor the block boundary. A warning names the dropped address.

**Rationale:**
A row that IS a table's own header row cannot simultaneously be a row of DATA
in those same columns — the two are mutually exclusive by definition. But the
header row's ADDRESS is still legitimate information for anchoring the block
span (it's often the earliest declared boundary), so the fix has to separate
"used for span calculation" from "becomes an output row" rather than filtering
the header row out of both uses at once.

**Ruled out:**
- **Filter the header row out of `declared_set` before computing the span** —
  the first attempt; reverted after it was found to collapse the row-block
  span for the rest of the table (see Context). The header row's block
  membership and its eligibility as an output row are different questions;
  conflating them broke the first while trying to fix the second.

**Log:**
- 2026-07-05 — Fixed in `_run_table` (`part3_execute.py`). Verified against the
  real MBB/SINOPAY schemas: no `"DATE"`-keyed spurious record in either sheet's
  output, and row counts recovered to 739 (MBB) / 698 (SINOPAY) — both close to
  the sheets' actual ~702 real date rows, confirming the span-collapse
  regression from the first attempt is gone. New test
  `test_declared_header_row_dropped_not_treated_as_data`. See old-p1-patterns.md
  P-34.

---

## Topic 30 — Headerless Positional Inference vs. Explicitly-Declared Columns

### 30.1 Columns already claimed by an EXPLICIT de_var (plain header or merge-span) are excluded from headerless positional inference up front, regardless of declaration order

**Status:** accepted

**Context:**
`_numeric_cols` (headerless-inference's column list) is computed once, before
the de_var loop, and a headerless de_var's `infer_i` walks it in encounter
order. On chua-a SINOPAY's GrabPay/Alipay+/Boost table, the AI declared two
headerless de_vars BEFORE the "Alipay+ - Wallet (EDC)" merge-anchor de_var in
the list. Positional inference has no visibility into what a LATER list entry
will need — it grabbed the earliest available numeric columns, which included
Alipay+'s own anchor column (R). By the time the loop reached the Alipay+
de_var and expanded its merge span (R,S,T), column R was already claimed by a
headerless entry; the merge's own "Alipay+ #1" collided and lost the
collision-dedup, leaving a meaningless "value_3" in its place and a real column
silently mislabeled.

**Decision:**
Before the de_var loop runs, a pre-pass walks the FULL `t.de_vars` list once
(independent of iteration order) and collects every column an EXPLICIT de_var
will resolve to — a plain `_leaf_col`, or a full merge-span (via
`_merge_span_cols` + `_extend_span_by_formula`). `_numeric_cols`'s result is
filtered to exclude this set before any headerless de_var's `infer_i` walk
begins.

**Rationale:**
A column an explicit de_var will use is never a legitimate candidate for
headerless inference, no matter which entry in the AI's list happens to be
processed first — "explicit" should always outrank "positional guess"
regardless of declaration order, the same principle Topic 22/P-14 already
established for merge-span columns specifically, now applied consistently
against EVERY column any explicit de_var (plain or merge) will claim.

**Ruled out:**
- **Reorder the de_var loop to process explicit-header de_vars before
  headerless ones** — would also fix the immediate case, but changes the
  loop's declaration-order-preserving structure elsewhere (de_var_order's
  final left-to-right re-sort, Topic on P-30 naming, already handles output
  order separately) for no added benefit over just reserving the columns
  up front; the reservation approach is a smaller, more local change.

**Log:**
- 2026-07-05 — Fixed via an `explicit_cols` pre-pass before `inferred` is
  computed. Verified against the real SINOPAY schema: `Alipay+ - Wallet (EDC)
  #1` now present, `value_3` gone. New test
  `test_headerless_devar_does_not_steal_later_merge_anchor_column`. One
  existing test's expected name changed as a direct, correct consequence
  (`test_de_vars_ordered_left_to_right_not_declaration_order`'s third column
  now resolves via inference directly instead of failing/colliding and
  falling through to de_var-completion — same value, same order, generic name
  changed from `col_C` to `value_3`). Full suite 35/35. See old-p1-patterns.md
  P-35.

---

## Topic 31 — From a Values-Free Pattern Catalog to a Full-Sheet Value Snapshot

### 31.1 Part 2 shows the AI every real cell value directly, instead of a values-free structural summary reasoned over via a growing pattern catalog

**Status:** accepted

**Context:**
The original architecture (1.1's "AI must never emit values", 1.2's "AI sees
structural summary, not raw cell values", plus 1.3's narrow formula-text
exception) tried to combat messy real-world sheet layouts by giving the AI an
ever-richer, but still values-free, description of each sheet's shape —
column type profiles, header-row text, a sampled key column, a numeric-body
rectangle — and backing that description with a growing, hand-written
catalog of structural detection heuristics (dimension_labels, trailing
anchor cells, display-footer rows, period anchors, and more; see
old-p1-patterns.md, and Topics 15/19/20/26 in this log — Topics 21-24 are
Part 3 code checks, unaffected by this shift) added one at a
time as each new real file exposed a shape the existing summary couldn't
describe.

That approach hit a ceiling. Real accounting/POS sheets come in too many
dynamic, one-off shapes for a fixed pattern catalog to keep up — old-
p1-patterns.md's own running tally (P-01 through P-35 and counting) shows
that almost every new real file needed at least one new pattern, hint field,
or prompt rule before it would extract cleanly. The catalog was chasing
individual files' shapes rather than converging on a stable, general
description, and Rule 3/26.1's own "generalization audit" (this log) was a
direct symptom of that treadmill — a recurring need to double back and ask
whether the latest fix described the pattern or just today's file.

**Decision:**
Part 2 (`part2_snapshot.py`) instead sends the AI every populated cell's
REAL value (`address=value`, size-capped only as a safety valve on very large
sheets — see `docs.md`), plus every merge range and every formula, and asks
it to find and structure every table in ONE pass, per sheet. There is no
intermediate values-free summary and no hand-maintained pattern catalog to
extend: the AI reasons directly about the sheet's actual layout — real
headers, real preamble text, real blank-row/section-break gaps — the same
way a person opening the file would, instead of through a lossy structural
proxy built to withhold that context. This is now the ONLY Part 2 path; the
older prepass/schema backend (`part2_prepass.py` + `part2_schema.py`) is
deleted, not kept as an alternate/comparison backend.

**Rationale:**
A per-file pattern catalog fundamentally cannot outrun the space of real
sheet layouts — every new hand-identified structural signal only covers the
shapes already seen, and 1.2's own token/cost rationale ("a 500-row sheet
compressed to a 20-line summary") turned out not to justify the accuracy
cost: showing real values lets the AI use exactly the structural cues a
human would (actual header wording, actual preamble labels, actual gaps)
instead of the subset of those cues someone thought to encode as a named
field ahead of time. `docs.md`'s working log records this generalizing
better in practice: `CR`'s internal month-block gaps, MBB/CBSB's hidden-row
anchoring, and multi-level merged headers were all resolved with prompt-only
or snapshot-only changes, not new hand-written detection code per shape.
1.1's OUTPUT constraint (AI still never emits a value, only coordinates) is
untouched and remains the actual hallucination guard — it was always a
constraint on what the AI PRODUCES, not on what it may look at, so relaxing
1.2's INPUT restriction does not reopen the risk 1.1 exists to close.

**Ruled out:**
- **Keep growing the values-free pattern catalog** — the status quo option;
  rejected because old-p1-patterns.md's own pattern count was still climbing
  with no sign of converging, and each new pattern only generalized to sheets
  shaped like the ones already seen.
- **Run both backends side by side long-term** (`pipeline.py`'s
  `_SNAPSHOT_BACKENDS` fork, `tests/output_snapshot/`) — useful during
  validation to diff the two strategies on the same real files, but not kept
  once the snapshot design was verified to produce equal-or-better results
  on every file tried (see docs.md's Status section) — a permanent fork
  would mean maintaining two Part 2 strategies indefinitely for no benefit.

**Log:**
- 2026-07-06 — Adopted as the sole Part 2 path, following the validation
  recorded in `docs.md` (single-call full-sheet snapshot, hidden-row
  exclusion, row-block bridging, the internal-blank-row-gap and
  `last_shown_row` prompt fixes — all verified against real client files).
  `part2_prepass.py`/`part2_schema.py` deleted; `pipeline.py`'s backend fork
  and `tests/output_snapshot/` removed; `tests/output_snapshot/` folded back
  into `tests/output/`. See old-p1-patterns.md for the full pattern-catalog
  history this supersedes.
