# Part 2 — single-call full-sheet snapshot design

Working note, not a spec. Plain, not ADR-style. This describes how Part 2 works:
what `part2_snapshot.py` currently implements — see its own module docstring for the
authoritative version once this drifts. It is also a working log of how this design
got here — an earlier, values-free structural-summary pipeline (`part2_prepass.py` +
`part2_schema.py`, referred to below by its old code-name "p1a") has since been
retired; see `docs/p1-sheet-extractor/p1-adr.md` for the ADR entry documenting that
shift.

**History:** this went single-call -> two-step -> three-step -> back to single-call.
The two/three-step versions (orientation classification, then a separate
table-locate step) were built along the way but explicitly walked back — the actual
ask was always "send the whole sheet, one system prompt, one output format," not a
multi-call pipeline. What follows is the current, single-call version.

## Why it looks like this

Checked `5_llm_in.json` from an early single-step version that sent the WHOLE sheet's
merges/formulas untruncated (`chua-a-CREDIT-CARD-RECONCILITION-2026-CBSB.xlsx`, 5 sheets):

| sheet | prompt size |
|---|---|
| system prompt | 5,482 chars |
| SUMMARY | 5,527 chars |
| CBSB - CIH | 21,498 chars |
| SINOPAY MERCHANT STATEMENT | 64,948 chars |
| MBB MERCHANT STATEMENT | errored — HTTP 429 after 7 retries (~3 min) |
| CR | errored — HTTP 429 after 7 retries (~5 min) |

On a sheet with thousands of formula cells (SINOPAY has 3,205 populated cells) an
untruncated merges/formulas dump is most of the bloat, and the oversized request is the
likely trigger for the 429s on the two sheets right after it. This is why the current
version deduped formulas and capped merges, and why cell VALUES get a size safety valve
too (see below) — not because "send the whole sheet" was wrong, but because "send it
with zero size limit" broke on a real file.

## Design — one LLM call per sheet

### Input (`build_snapshot`)

Every populated cell's value (`address=value`), plus:
- `merges` — every merge range, capped at `P1_SNAPSHOT_MERGE_CAP` (default 40).
- `formulas` — every formula cell, DEDUPED by shape (a formula copied down a column
  collapses to at most `_FORMULA_SAMPLE_CAP` = 3 examples per column), kept as REAL
  unsanitized text (this design already shows real values elsewhere, so sanitizing
  formulas alone would be inconsistent).

**Size safety valve (not a design choice, a guardrail):** if the value dump would
exceed `P1_SNAPSHOT_CHAR_CAP` characters (default 20,000), it falls back to a capped,
reading-order sample from the top-left instead of sending everything — this is what
stops a repeat of the 65KB/429 incident above. Verified on a synthetic 2,000-row
fixture: 14,000 populated cells correctly capped down to 529 (~20KB). On every real
file tested so far (single sheet, a few hundred cells) this never engages — the whole
sheet goes through untouched.

### System prompt

One prompt, asked to do everything in one pass: find every table in the sheet (a
contiguous data block, separated from others by a blank gap or section-title row — can
be more than one), and sort each one into its structure. Never emit a numeric value,
even though real ones were shown.

### Output format

`ind_var`/`data_rows`/`confidence`/`warnings` per table are the same fields Part 3
already executes, but two fields changed shape from the flat `RelationshipSchema`
contract, specifically to make the output legible (the prompt now embeds a full
worked example — see `_SYSTEM` in `part2_snapshot.py` — instead of describing the
shape in prose alone):

- **`de_vars` is a dict NESTED by header group name**, mirroring the sheet's own
  header hierarchy, instead of a flat list of `{header_cells, label}`. A merged group
  header (e.g. "DEBIT" merged over D5:F5) whose sub-columns are EACH individually
  labeled one row below (D6="GENERAL", E6="CASHIER (RM)", F6="Total(RM)") becomes:
  ```
  "de_vars": {
    "DEBIT": {
      "GENERAL": {"header_cells": ["D5", "D6"]},
      "CASHIER (RM)": {"header_cells": ["D5", "E6"]},
      "Total(RM)": {"header_cells": ["D5", "F6"]}
    },
    "BAL C/F": {"header_cells": ["L6"]}   -- a series with no group sits at top level
  }
  ```
  `_flatten_de_vars()` (in `part2_snapshot.py`) recurses through this nesting and turns
  it back into the flat `list[Axis]` `RelationshipSchema`/Part 3 expect — a leaf's own
  key becomes the Axis label, and nesting depth is unbounded (header1 > header2 >
  header3 > ...), not hardcoded to 2 levels. `Axis.header_cells` itself was always
  capable of holding a multi-level path (`models.py`: "top layer first, leaf last...
  multiple for a stacked header") and `part3_execute.py`'s `_assemble_name` already
  joins a multi-cell header stack into one composite name — none of that needed to
  change; only the LLM-facing JSON shape and its parser did.
- **`table_name` is the sheet's own preamble key:value pairs** (e.g.
  `{"REPORT": "CASH IN HAND", "MONTH": "FEBRAUARY'26"}`, taken verbatim — including
  real typos, never corrected) when the sheet has that kind of report-header text,
  instead of an invented short string. Falls back to a descriptive string (e.g.
  "Table 1") when there's no such metadata. Still informational only — Part 3 doesn't
  read it, but it's real and visible in `5_llm_out.json`.

**Verified real output** on `chua-a-CASH-IN-HAND-REPORT-(PAV)-022026.xlsx` matched the
worked example almost exactly: `table_name` pulled `{"REPORT": "CASH IN HAND",
"MONTH": "FEBRAUARY'26"}` verbatim (typo included), and DEBIT/CREDIT correctly nested
their real sub-column labels. Result: 2 benign warnings (row-completion + one
uncaptured-cells coverage note), down from 5 in the previous flat-list version and
16-19 in the earlier multi-call versions — the best result of every version tried so
far.

## What's captured

`snapshot_schema()`'s `capture` dict: `{"llm_in": {"system", "user"}, "llm_out":
"<raw json>"}` — the shape `pipeline.py`'s phase-5 persistence
(`5_llm_in.json`/`5_llm_out.json`) expects, so no per-backend persistence branch is
needed.

## Hidden rows/columns (Part 1 + Part 3, general — not specific to this design)

Investigating the `CR` sheet's "(uncaptured cells)" bloat led to a real discovery:
**rows 2-683 of that 745-row sheet are ALL hidden** in the source `.xlsx` (Excel
row-hide, not a filter) — only row 1 (header) and rows 684-745 (a visible tail
section) are meant to be seen. openpyxl still returns a hidden cell's value like any
other, so nothing in the pipeline knew this until now.

Added generally (this affected the older prepass/schema backend just as much as this
design — hidden data leaking into a client's final output is a correctness bug
regardless of which Part 2 strategy produced the schema):

- `CellStore.hidden_rows`/`hidden_cols` (`models.py`) — populated in
  `part1_fidelity.read_sheet()` via `ws.row_dimensions[r].hidden` /
  `ws.column_dimensions[c].hidden`. Informational metadata, same pattern as `merges`.
  Lands in `1_fidelity.json` per sheet.
- `part3_execute.py`'s `_visible_store()` — filters a `CellStore` down to only
  non-hidden cells/merges ONCE, at the very top of `execute()`, before any
  table-building logic runs. A no-op when a sheet has no hidden rows/cols. This is the
  single point where hidden data actually gets excluded from `3_result.json`/
  `4_clean.json` — Part 2 (both the older prepass/schema backend and this design's
  prompt) is completely untouched; the LLM still sees/sorts the whole sheet including
  hidden rows.
- `pipeline.py` logs `"excluding N hidden row(s), M hidden col(s) before execution"`
  when any exist, so the omission is auditable, not silent.

**Verified** by re-executing `CR`'s already-captured schema (no new LLM call) against
the fixed Part 3: the declared table — whose whole range (A2-A162) sat inside the
hidden 2-683 block — now correctly produces 0 rows instead of leaking hidden data, and
the coverage/orphan safety net's "(uncaptured cells)" bucket now starts at row 684
(genuinely visible data the schema never assigned to a table) instead of row 165
(which used to bury 682 rows of irrelevant hidden noise in there).

## Row-block bridging across a hidden gap (Part 3, general — not specific to this design)

Filtering hidden cells out of the store (above) introduced a NEW failure mode:
`_row_blocks()` groups populated row numbers into contiguous "blocks," splitting on
any gap, specifically so mechanical row-completion never bleeds from one table into
an unrelated one across a real blank-row separator. Before hidden-row filtering
existed, that heuristic was safe — nothing was ever removed from the store, so a gap
only ever meant a genuine blank row. After filtering, a big hidden block (e.g. `CR`'s
682 hidden rows) leaves a gap in the middle of what is still ONE continuing table —
indistinguishable, to that heuristic, from a real table boundary. Header row 1 and the
visible tail (684-745) ended up in separate, disconnected blocks, so the declared
table's row-completion had nothing to anchor the tail to, and it fell into the orphan
sweep instead (with generic `col_A`/`col_B` names, since no header was ever attached).

Fixed by teaching `_row_blocks()` to bridge a gap ONLY when every row in it is
confirmed hidden (via Part 1's `hidden_rows`) — a real blank-row gap (no hidden row
explains it) still splits blocks exactly as before. This is a narrow, single-purpose
fix: it doesn't change what counts as "populated," only which gaps are cosmetic.
`_span_rows`/`_block_index` (both already existing, unchanged) then naturally include
the bridged block's full range once `_row_blocks` reports it as one block — no other
function needed to change.

**Verified**: re-executing `CR`'s schema again (still the same OLD, pre-fix schema —
no new LLM call) went from 0 declared-table rows to 32, correctly using the real
header labels (`TRXN AMT (MBB)`, `DIFF`, etc.) instead of generic names, ending at a
row keyed `"JAN'26"`. 29 rows remained uncaptured past that point — but for a
DIFFERENT reason (see next section), not a hidden-row issue: a genuine blank row (716,
confirmed NOT hidden) separates that section from the next, and bridging every blank
row unconditionally would defeat the very purpose of block-splitting.

## Prompt fix: a table can contain an internal (non-hidden) blank-row gap

The remaining `CR` gap traced to the ORIGINAL system prompt's "WHAT IS A TABLE?" rule,
which said a blank gap ALWAYS ends a table. `CR` uses a blank row as a **month
separator** inside what is conceptually one continuing log (January's daily rows +
monthly subtotal, blank row, February's daily rows + subtotal, and so on) — the same
columns mean the same thing on both sides, so per-month blocks should be reported as
ONE table with `data_rows` spanning the true full extent, not stopped at the first gap
or split into several table entries.

Fixed with a prompt-only change (no contract/executor change): softened the rule to
only end a table when the other side of a gap is STRUCTURALLY different, and added a
second worked example to `_SYSTEM` showing a 2-month, blank-row-separated log with the
correct `data_rows: ["A2", "A8"]` (spanning across the gap) versus the wrong
`["A2", "A4"]` (stopping at the first gap).

**Verified live** against the real `CR` sheet (fresh LLM call, all 5 sheets in the
workbook ran with zero HTTP 429s this time): the model reported
`"data_rows": ["A2", "A745"]` — the sheet's TRUE full extent — with its own warning
explicitly reasoning "the table structure does not change after these [monthly
subtotal] rows, so the entire block is treated as one table." Result: **61 rows, 0
uncaptured cells** for `CR` in both `3_result.json` and `4_clean.json` — up from 32
recovered + 29 stranded before this prompt change, and from 0 before any of today's
fixes.

## Prompt fix: surface the exact truncation cutoff as `last_shown_row`

Even after the internal-blank-row-gap fix above made `["A2", "A745"]` (the true
extent) achievable, it was NON-DETERMINISTIC on `CR`. Same input, same prompt, back to
back: one call reported `data_rows: ["A2", "A745"]` (correct — extrapolated from `dims`,
61 rows, 0 uncaptured), the next reported `["A2", "A162"]` (wrong — just where its
size-capped view happened to stop, dumping dozens of real visible rows into the
generic-named "(uncaptured cells)" bucket). The input was confirmed byte-identical both
times; the difference was purely the model's inconsistent instruction-following.

Diagnosed cause: `build_snapshot` told the model the sheet's full extent (`dims`) and
that more existed past the cut, but never stated the EXACT row where the value dump got
cut off — the model had to infer that itself by scanning `cells` for the highest row
present, which it did unreliably, and then often anchored the table's end to that
inferred cutoff.

Fixed by making the cutoff a stated fact instead of an inference:
- `build_snapshot` now tracks the last row it actually emitted and returns it as its own
  `last_shown_row` field (equal to `dims`' last row when nothing is truncated; `None`
  for an empty sheet). The `_note` on a truncated dump now names it explicitly ("The
  values shown STOP at row N ... but the sheet truly extends to row M ... rows N+1-M
  still exist").
- `_SYSTEM`'s DATA_ROWS rule now references `last_shown_row` directly: when `truncated`
  is true, do NOT end a table at `last_shown_row` just because that's the last visible
  value; if the table is still running there (no structural break in what WAS shown),
  extend its last data_row to `dims`' true last row.

**Verified** against the real `CR` sheet (`last_shown_row: 162` sent, `truncated: true`):
7 consecutive fresh `snapshot-openai` runs ALL reported `["A2", "A745"]` → 1 table, 61
rows, 0 uncaptured, no generic-named bucket — where the same setup was previously a
coin-flip. Not a proof of perfect determinism, but a decisive shift from the observed
~50/50. 35/35 existing tests still pass.

## Part 3 fix: drop a table whose START row is stranded (hidden/blank)

Investigating why `MBB MERCHANT STATEMENT` extracted badly showed the model was NOT at
fault. With the `last_shown_row` fix it correctly declared ONE table, `ind_var A1 (DATE)`,
`data_rows ["A3", "A742"]`, 12 de_vars. Part 3 then tore that into 3 tables (a `Mar-26`
period-block, an EMPTY 12-de_var table, and a 61-row `(uncaptured cells)` bucket) with 43
warnings, most of them `COLUMN COLLISION` noise from the mis-anchored fragment.

Root cause: MBB's real layout is header at row 1, a GENUINE blank at row 2, rows 3-642
HIDDEN, then the visible tail 643-742 (one genuine blank at 674). The AI can't tell row 3
is hidden (openpyxl returns hidden values), so it anchored the table's START on `A3` —
deep inside the hidden section. After `_visible_store` filters hidden cells, `A3` sits in
no row-block, so `_span_rows`'s `_block_index(3)` returned None and the table's span
collapsed. Unlike `CR`, whose top hidden gap is ALL hidden and therefore BRIDGED into one
block spanning 1-745 (so `_block_index(2)` still resolves), MBB's genuine blank at row 2
blocks that bridge, leaving the header isolated and the start stranded.

Fix (Part 3, shared — same rationale as the hidden-row work: mis-anchored data reaching a
client's output is a general correctness bug):
- `_resolve_block_index(row, blocks, forward=…)` — the block containing `row`, or, if it
  sits in no block, the nearest one found by stepping up to `_ANCHOR_SNAP_MAX` (=10) ROW
  NUMBERS toward the data (forward/down for a first row, backward/up for a last). Counts
  raw row numbers, NOT surviving rows — so it rescues a small hidden/blank misalignment
  but deliberately will NOT reach across a large hidden section (MBB's next visible row is
  ~640 rows below A3). `_span_rows` uses it for both endpoints.
- `_anchorable(t, blocks)` gates ONLY on the FIRST declared row: a stranded start means
  the whole table is mis-placed, so `execute()` drops it before running. A stranded LAST
  row is milder (a hallucinated/mis-typed end on an otherwise-anchored table) and stays
  handled row-by-row — the existing `test_missing_data_row_skipped_not_fatal` (declared
  end `A99` on a 2-row sheet) must still skip just that row and extract the rest, which it
  does.

**Verified** on the real workbook (`snapshot-openai`, all 5 sheets): `SUMMARY` still 4
tables / 20 rows and `CR` still 1 table / 61 rows (both untouched — CR's start resolves
via its bridged block). `MBB` went 3 tables / 43 warnings → 2 tables / 2 warnings, SAME 99
rows (the empty de_var table and its collision noise are gone; data preserved across a
`Mar-26` period-block + the coverage bucket). `CBSB - CIH` hit the identical pattern
(declared start `A3`, hidden) and likewise dropped its stranded table. 35/35 tests pass.

**Known consequence:** MBB and CBSB-CIH now resolve to `(uncaptured cells)` buckets rather
than fully-structured tables. That's the accepted result of "give up + delete" — the real
data is preserved by the coverage net, but without real headers. The deeper cause (the AI
anchoring a table's start on a hidden row it can't see is hidden) would need a
snapshot-side fix — marking hidden rows in `build_snapshot` so the model anchors on the
visible start — which is NOT done here.

## Snapshot fix: hide hidden rows/cols from the model, not just from output

The Part 3 drop above was a symptom-cleaner: MBB/CBSB kept getting dropped because the AI
anchored their table START on hidden row `A3`. It anchored there because the snapshot
STILL SHOWED hidden cells' values (openpyxl returns them) — the model had no way to know
A3 was hidden. Two consequences: (1) it anchored on a row that Part 3 then filters out,
and (2) worse, on MBB the 640 hidden rows ate the char cap, so the real VISIBLE data
(643-742) was truncated away entirely (`last_shown_row` was 164) — the model couldn't
have anchored on the visible start even if told to, because it never saw it.

Fix: `build_snapshot` now filters the store to VISIBLE cells first (new `_visible_store`
here, mirroring Part 3's — hidden cells are already excluded from output, so showing them
to the model is pure downside). The removed rows/cols are still reported as compact ranges
in new `hidden_rows`/`hidden_cols` fields, and `_note` + a `_SYSTEM` rule explain that a
jump in row numbers where hidden rows were is NOT a table boundary (the header above still
names the visible rows below). This is EXCLUDE, not just mark, deliberately: the model
demonstrably can't be trusted to follow a "don't anchor on hidden" instruction, and only
removing the hidden bulk frees the char budget so the visible tail actually appears.

Effect (verified, `snapshot-openai`, all 5 sheets): MBB/CBSB/CR all went `truncated=True`
→ `False` (the visible data now fits whole). The AI now anchors MBB and CBSB on the real
visible start `A643`, so neither is dropped by `_anchorable` any more:
- **CBSB - CIH**: `(uncaptured cells)` bucket → a clean 62-row table with REAL headers
  (`GRAB MART, MBB, AMEX, TNG, ONLINE, VOUCHER`), no generic `col_` names.
- **MBB**: real 12-de_var structure instead of a generic bucket.
- **CR** (61 rows) and **SUMMARY** (4 tables) unchanged.

## Part 3 fix: period-block rows are off-limits to a declared table's row-completion

Anchoring MBB correctly exposed a latent collision. MBB's bottom section is a
monthly-summary period-block (`_period_block_tables`, keyed under a date at A705, 38
rows). The now-correctly-anchored daily table spans A643-A742 — INTO that section — and
its mechanical row-completion re-claimed rows 705-741, which are blank in its own columns:
136 rows (double-counted, > MBB's ~100 visible) and ~300 spurious "missing value"
warnings. Fixed by seeding each declared table's `others_claim` with the period-block's
`covered_rows` in `execute()`, so completion skips period-block-owned rows (explicitly
DECLARED rows are unaffected — only completion is gated; a no-op when no period-block
exists). MBB: 136 rows/353 warnings → 99 rows/58 warnings, overlap 0. The residual 58 are
mostly the pre-existing COLUMN COLLISION model issue (AMEX Commission de_vars hallucinated
onto the Sales columns), not this path. 35/35 tests pass throughout.

## Open questions / known gaps

- **Multi-table sheets untested.** Every file tried so far (including `CR`'s
  month-block continuation, which is one table, not several) has resolved to exactly
  one table per sheet. The prompt is written to report more than one, but that path
  hasn't actually been exercised with a REAL multi-table result.
- **`table_name` never reaches Part 3** — it's real in the raw LLM output
  (`5_llm_out.json`) but `_parse_response` (in `part2_snapshot.py`) only pulls the
  fields `RelationshipSchema`/`TableSchema` already define, so it's silently dropped
  when building the executable schema. Fine since nothing downstream reads it; would
  need a contract change (a new field on `TableSchema`) if it becomes load-bearing.

## Status

Implemented in `part2_snapshot.py` (`build_snapshot` + `snapshot_schema`, one call).
Verified end-to-end against `chua-a-CASH-IN-HAND-REPORT-(PAV)-022026.xlsx` and a
synthetic 2,000-row fixture (size safety valve). Hidden-row/column exclusion and
row-block bridging implemented in Part 1/Part 3, and the internal-blank-row-gap prompt
fix, all verified against the real `chua-a-CREDIT-CARD-RECONCILITION-2026-CBSB.xlsx`
workbook (5 sheets, zero 429s, `CR` fully captured with 0 uncaptured cells). The
`last_shown_row` fix (explicit truncation cutoff in the snapshot + prompt) then made
`CR`'s previously-non-deterministic result reliable: 7/7 fresh runs all `["A2", "A745"]`,
61 rows, 0 uncaptured. 35/35 existing tests still pass.

**Reorganization (this design is now the only Part 2 path):** once proven out above,
the older values-free prepass/schema backend was retired — `part2_prepass.py` and
`part2_schema.py` are deleted, `pipeline.py` no longer forks between two Part 2
strategies, and `tests/output_snapshot/` was folded back into `tests/output/`. See
`docs/p1-sheet-extractor/p1-adr.md` for the ADR entry recording this shift.
