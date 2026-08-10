# Task — Sheet Extractor (local, no DB / no frontend)

Implementation tracker for `backend/services/p1-sheet-extractor/`. Scope is deliberately
tiny: **drop an `.xlsx` into the repo-root `input/`, point the tool at it, get
structured JSON.** No database, no API server, no UI. Results are written to
`tests/output/r_<file-stem>/`, one folder per input file (mirrors p2a's own
`tests/output/r_<client_id>/` convention — see the archived
[p2b-design.md](../archive/p2b-transaction-categorization/p2b-design.md)'s
Implementation status section; p2b itself has since been archived and
replaced by [p3](../archive/p3-categorization/p3-task.md)).

> **Directory rename note.** This tracker originally described
> `backend/sheet-extractor/` and a `test-log/`-based run index — neither exists
> anymore. The module is `backend/services/p1-sheet-extractor/`, output goes to
> `tests/output/r_<name>/`, and the CLI is invoked directly with `python` when
> run in isolation. The `make`-based config-driven workflow (`make install`/
> `make run`/`make list`/`make test`) now lives at the repo root, covering
> p1 -> p2a2 -> p3 (the live case-based pipeline; p2a -> p2b was the original
> file-keyed pair — p2a remains as an independent legacy stage, p2b has been
> archived and replaced by p3) — see `/Users/shannon.chu/Code/tax/run-config.txt`.

Design references: [`p1-design.md`](./p1-design.md), [`p1-spec.md`](./p1-spec.md),
and the real-file findings + generalization audit in [`old-p1-patterns.md`](./old-p1-patterns.md).

## Layout

```
input/                         # drop .xlsx files here (mike-a.xlsx, chua-a.xlsx, chua-b.xlsx) — shared across p1/p2a/p2a2/p3
backend/services/p1-sheet-extractor/
  run.py                       # CLI entry (isolated p1 runs — explicit args, no config file)
  requirements.txt
  tests/
    output/                    # r_<file-stem>/{1_fidelity,2_schema,3_result,4_clean}.json
    test_pipeline.py           # fixture-driven unit tests, no API key needed
  sheet_extractor/
    env.py                     # loads the repo-root .env (shared with p3)
    models.py                  # the shared contract (all 4 parts)
    addr.py                    # shared cell-address parsing (Part 2 + Part 3)
    part1_fidelity.py          # Part 1 — fidelity read
    part2_snapshot.py          # Part 2 — full-sheet snapshot -> ai/openai relationship schema
    part3_execute.py           # Part 3 — interpreter -> records + verifier
    part4_clean.py             # Part 4 — clean projection
    pipeline.py                # compose + persist to tests/output/
```

## How to run locally

The full pipeline (p1 -> p2a2 -> p3), driven by a config file, now runs from the
repo root — see `/Users/shannon.chu/Code/tax/run-config.txt` and `make run`. To run
p1 in isolation instead:

```bash
cd backend/services/p1-sheet-extractor
pip install -r requirements.txt
# API keys live in the repo-root .env (shared with p3) — see /Users/shannon.chu/Code/tax/.env.example
python run.py mike-a.xlsx --backend openai        # bare filename resolves against tests/fixtures/input/
python run.py mike-a.xlsx --backend ai            # Claude API instead
python run.py mike-a.xlsx --sheet "Income"        # one sheet only (repeatable flag)
python run.py --list                              # show existing tests/output/r_* result folders
python tests/test_pipeline.py                     # run the test suite (or: python -m pytest)
```

---

## Part 1 — Fidelity read  ✅ built

Pure code. `.xlsx` → `CellStore`. The only component that touches the file; copies,
never interprets.

- [x] Dual-pass openpyxl (`data_only=False` formula text, `data_only=True` cached value)
- [x] Per cell: address, value, type, number_format, formula, merged_span
- [x] `read_sheet` / `read_workbook`
- [x] **`value_formatted`** — number-format emulation: currency ($/RM/€/£), percent,
      thousands grouping, accounting negatives `(1,234)`, `mmm-yy` dates. Conservative
      fallback to `str(value)` on unknown formats. *(tested)*
- [x] Flag numbers-stored-as-text at read time via `Cell.is_text_number`
      (e.g. `'62,087.00'`). *(tested; confirmed on Sales subtotals)*

## Part 2 — AI relationship schema  ✅ built (core), 🔜 flex

A full-sheet snapshot — every populated cell's real value, plus merges and
formulas — → `RelationshipSchema` (the contract Part 3 consumes), in one LLM
call per sheet (`part2_snapshot.py`: `build_snapshot` + `snapshot_schema`). The
AI's *output* is still coordinates and structure only, never a value; see
`p1-design.md` §2.1/§2.2 for the input/output shapes and
[`p1-adr.md`](./p1-adr.md) Topic 31 for why this replaced an earlier,
values-free structural-summary design (`part2_prepass.py`/`part2_schema.py`,
deleted 2026-07-06).

### 2a — Full-sheet snapshot + schema backends ✅
- [x] `build_snapshot` — every populated cell's value, merges (capped), formulas
      (deduped by shape); hidden rows/cols excluded before the model sees them
- [x] Size safety valve — a char-cap fallback to a reading-order sample, with the
      exact truncation cutoff (`last_shown_row`) stated so the model doesn't
      mistake it for the table's real end
- [x] `ai` backend — Claude API (Anthropic SDK), strict-JSON contract, can `refuse`
- [x] `openai` backend — any OpenAI-compatible endpoint, stdlib urllib, env-driven
      (`OPENAI_BASE_URL`/`OPENAI_API_KEY`/`OPENAI_MODEL`, read from the repo-root
      `.env`). `--backend openai`
- [x] **Validated against real files, repeatedly** — the original values-free
      design was validated 2026-07-04 against mike-a.xlsx/chua-a.xlsx/chua-b.xlsx
      (9 bugs found and fixed, `old-p1-patterns.md`); this design was then
      developed and validated in its own right against
      `chua-a-CREDIT-CARD-RECONCILITION-2026-CBSB.xlsx` (all 5 sheets) and
      `chua-a-CASH-IN-HAND-REPORT-(PAV)-022026.xlsx` — full working log in
      `docs.md`. The Anthropic (`ai`) backend still remains less exercised
      against real files than `openai` — every real run so far has used
      `--backend openai`.
- [x] No heuristic/no-key backend — dropped when the values-free design (whose
      heuristic guessed from a structural summary) was retired; a no-LLM
      heuristic for the new real-values input didn't exist and wasn't rebuilt.
      Every p1 run now calls an LLM.

### 2b — Open ideas (mostly superseded or still open)
- [x] ~~**Block segmentation** — split one sheet into N regions before
      relationship prediction, to turn the blanket multi-table "refuse" into
      per-region handling (SUMMARY sheet).~~ **Solved differently** — Part 3's
      period-block detection (`_period_block_tables`) now builds SUMMARY's
      stacked date-headed mini-tables directly from the cell store, and the
      full-value snapshot lets the AI see the real gaps/headers instead of a
      lossy region summary. SUMMARY now extracts cleanly (4 tables, 20 rows) with
      no region-splitting step in Part 2 at all.
- [ ] **Richer cell roles** — `period_anchor` / `label` (optional) / `value` /
      `subtotal` / `derived`; make labels optional (positional value lists).
      Still open; not attempted.
- [x] ~~**Formula-driven structure** — parse formula text into structural edges
      *before* the AI runs.~~ **Solved differently, in Part 3 not Part 2** — the
      AI still never sees formulas (trust boundary unchanged); Part 3 now uses
      real formulas post-hoc for two things: naming total/difference rows in
      period-blocks (`=SUM(...)` → "Total") and extending a merge-span header
      when the next column's formula derives from two columns already inside it
      (`_extend_span_by_formula`). Cross-sheet `sourced_from` edges remain
      unaddressed.
- [ ] **Output shapes** — `records` / `matrix` / `blocks` / `reconciliation`
      renderers; Part 2 classifies the shape, Part 3 has a renderer per shape.
      Still open; not attempted.

## Part 3 — Execution  ✅ built

Deterministic interpreter of the schema against the cell store. Copies verbatim,
fails loud, verifies.

- [x] Title read by coordinate; de var names assembled from `header_cells` stacks
- [x] Value cells derived (`key row` + `de var column`); verbatim copy + provenance
- [x] Fail loud on missing cells (`ExtractionError`)
- [x] Arithmetic verifier on Total/Subtotal rows, float tolerance (0.01),
      numbers-as-text parsed for the check
- [x] **Empty-cell nuance** — a row where every de var is blank is treated as a
      zero-activity/separator row (no warning); a missing cell is flagged only when
      other cells in the row are filled. *(tested)*
- [x] **Blank-header collision handling** — duplicate assembled de var names are
      auto-suffixed `#1/#2…` AND flagged loudly (`NAME COLLISION`) for human naming.
      *(tested)*
- [x] **Headerless value-column inference** — when a de var has no header, infer its
      column by scanning data rows for numeric columns (skips blank gutters: labels in
      B, blank C, values in D). *(tested)*
- [x] **Robust schema parsing** — null `header_cells`/`de_vars`/`data_rows` from the
      model coerced to empty lists (no crash). *(tested)*

## Part 4 — Clean projection  ✅ built

Pure code. Projects Part 3 records into a nested `{ sheet: { title: { key: value } } }`
map. See ADR 12.1, 13.1, 13.2.

- [x] `part4_clean.py` — project Part 3 records → nested clean map by sheet → title → key
- [x] Single de var → bare value; multiple de vars → nested dict by de var name
- [x] Raw numbers by default; `formatted=True` flag uses `value_formatted`
- [x] Title fallback (ind var label / `table_N`); duplicate key suffixing
- [x] Write `tests/output/r_<name>/4_clean.json`; re-runnable from `3_result.json`
      via `reproject_file(path)` — no model call needed to iterate the clean shape
- [x] Single-row titleless tables promoted to sheet level (ADR 13.2): orphan TOTAL
      rows appear as `"TOTAL X": value` directly under the sheet, not under `"table_N"`
- [x] Whitespace keys replaced with source-cell address fallback `"(A14)"` when the
      blank-key scan in Part 3 doesn't fire (edge case)

## Recent improvements (2026-06-26 iteration)

- [x] **Part 1: =SUM formula evaluation** — formula cells with null cached value now
      computed from the cell store; TOTAL rows no longer show `null`. (ADR 14.1)
- [x] **Part 2a: dimension_labels** — text cells adjacent to year numbers in sparse
      rows flagged so the AI skips them as title candidates ("YEAR " → not a title)
- [x] **Part 2b: AI prompt hardened** —
      - `header_cells: []` guidance for de_vars with no column header
      - `dimension_labels` excluded from title candidates
      - TOTAL rows kept in same table or separated when column differs (ADR 16 guidance)
      - Period_anchors allowed as valid data_row addresses (ADR 17.1)
      - Meaningful label cell preferred over blank/whitespace cell for separate total tables
- [x] **Part 3: blank-key fallback** — when key cell is whitespace, scans row for
      better label (e.g. A14=" " → uses B14="TOTAL RENTAL PROPERTY EXPENSES"). (ADR 16.1)
- [x] **Part 4: sheet-level nesting** — `{ sheet → title → key: value }` (ADR 13.1)
- [x] **Part 4: single-row promotion** — orphan total rows promoted to sheet level (ADR 13.2)

## Recent improvements (2026-07-04 iteration)

Real end-to-end runs against all three client files (`--backend openai`), with
every sheet's output reviewed by hand for correctness — arithmetic cross-checked
against each sheet's own formulas, checked for duplicate/mismatched fields and
silently-dropped rows. Found and fixed 9 real bugs; full detail, worked examples,
and the exact before/after in `old-p1-patterns.md`:

- [x] **P-12** — `dimension_labels` no longer misclassifies a genuine repeating
      label:value table (AMEX/DCARD/CCARD/TNG rows) as one-off metadata; was
      collapsing the whole group into a single row keyed by date, losing 3 of 4
      line items
- [x] **P-13** — "missing value" warnings gated by column fill rate (≥ 0.5) across
      the whole table, not by whether any other cell in the row is populated;
      cut CBSB-CIH from 1109 warnings and MBB from 2920 to a handful, without
      losing genuine-anomaly detection
- [x] **P-14** — a de_var header anchoring a same-row multi-column merge (no
      sub-header row) expands positionally into one de_var per column instead of
      collapsing to one or refusing the whole table; fixed SINOPAY from a full
      refusal to a clean extraction
- [x] **P-15** — schema parser tolerates the model flattening
      `{"text_from_cell": "A32"}` to the bare string `"A32"` (seen on real runs)
- [x] **P-17** — two de_vars resolving to the identical source column (the AI
      over-declared de_vars beyond the table's real column count) are collapsed
      to one instead of presented as duplicate fields with the same value twice
- [x] **P-18** — a header/title cell that also carries a real de_var value (a
      genuine data row the AI mistook for a structural label) is now flagged —
      previously silently dropped with zero warning; found on mike-a's real
      `Expenses` sheet by manually cross-checking against the sheet's own TOTAL
      formula
- [x] **P-19** — a table's rows now consistently render as bare scalar OR nested
      dict (decided once, from the table's de_var count), never a mix of both
      depending on each row's own sparsity
- [x] **Generalization audit** — removed a literal example row number
      ("row-7") that had leaked into the AI-facing prompt itself; removed
      `dimension_labels`' file-tuned cell-count ceiling in favor of block
      repetition detection; broadened currency-format detection past
      `$`/`RM`/`€`/`£`; extended total-row detection with a language-independent
      structural fallback so a non-English total label doesn't silently skip
      verification entirely. Full audit, including one fix that was attempted and
      reverted after it regressed real fixtures, in `old-p1-patterns.md`.

## Known limitations (to address in future iterations)

- ~~**SUMMARY/MBB sheets in chua-a**: API timeout (HTTP 524) on large complex
  sheets.~~ **Resolved 2026-07-04** — the 524s traced to a dead/expired API key
  (the endpoint itself, `ilmu.ai`), not sheet size; with a working key all 5
  chua-a sheets extract in 5-80 seconds each. The `openai` backend sets no
  `max_tokens`, so it hasn't hit a real size ceiling. The Anthropic (`ai`)
  backend's hardcoded `max_tokens=4096` remains a latent, unobserved risk for a
  very large table's schema output — logged in `old-p1-patterns.md`'s generalization
  audit, not yet fixed.
- ~~**SINOPAY refused (period-key tables)**~~ **Resolved** — P-14's merge-span
  expansion (this iteration) fixed the real cause; SINOPAY now extracts cleanly.
- ~~**CBSB - CIH 1109 warnings**~~ **Resolved** — P-13's fill-rate gating (this
  iteration) fixed the root cause rather than aggregating the noise.
- **JavaScript date strings in chua-b**: Dates stored as text "Sun Feb 01 2026
  08:00:00 GMT+0800 (Malaysia Time)" — verbatim correct but ugly keys. Still open
  — see `old-p1-patterns.md` P-07 Sub-type B. (Not re-tested against the current
  full-sheet-snapshot design.)
- ~~**Non-deterministic AI schema quality on ambiguous sheets**: chua-a's
  `SUMMARY` sheet produced a different, imperfect schema on different
  runs.~~ **Resolved by the full-sheet-snapshot redesign** — `docs.md` records
  SUMMARY now resolving to 4 tables/20 rows via Part 3's deterministic
  period-block detection (not an AI region-split), and the `last_shown_row`
  fix made `CR`'s previously-coin-flip extent deterministic too (7/7 identical
  runs). Non-determinism on a genuinely novel/ambiguous layout not yet seen on
  a real file remains possible in principle — this item tracks a specific,
  now-fixed case, not a closed class of risk.

## Harness — local runner  ✅ built

- [x] `pipeline.extract_file` — read → per-sheet extract → persist
- [x] Each run → `tests/output/r_<file-stem>/` (four numbered phase files)
- [x] CLI: positional file (resolves against repo-root `input/` if bare), `--sheet`
      (repeatable), `--backend ai|openai`, `--formatted`, `--list`
- [x] Fixtures + assertions under `tests/test_pipeline.py` (32 tests: verbatim copy +
      provenance, currency/%/date/accounting-negative formatting, text-number flag,
      totals reconcile + float tolerance, total mismatch flagged, text-total parsed,
      blank-row nuance, fail-loud on missing coordinate, collision, refusal-response
      parsing, period-block detection, side-by-side/gutter column handling, plus
      Part 4 projection tests). Run with `python tests/test_pipeline.py` or `pytest`.
      *All passing.* (These build Part 3 fixtures directly from hand-written
      `RelationshipSchema` objects — no LLM call needed for any of them.)

---

## Suggested order

1. ~~Real `value_formatted` + numbers-as-text flag (Part 1).~~ ✅ done
2. ~~Fixtures in `tests/`.~~ ✅ done (32 passing)
3. ~~Empty-cell nuance + blank-header collisions (Part 3).~~ ✅ done
4. ~~Validate the AI backend on the three real files (Part 2b).~~ ✅ done
   2026-07-04 — see "Recent improvements" above. `--backend openai` validated
   end to end on all three files; `--backend ai` (Anthropic) still less
   exercised against real files specifically.
5. ~~Formula-driven structure inference — unlocks the SUMMARY sheet, and closes
   the total-row detection gap for a non-English-labeled total.~~ **Solved
   differently** — SUMMARY is now handled by Part 3's period-block detection
   (2b above), and total-row detection already has a language-independent
   structural fallback (`_sums_other_rows` in `part3_execute.py`: a row is a
   total if its own values equal the sum of every other row's, regardless of
   its label's language) — both shipped without needing formula-derived
   structure to reach the AI.
6. ~~Block segmentation + output shapes — the flexible-format goal.~~ Block
   segmentation is solved (5 above); output-shape renderers (`records` /
   `matrix` / `blocks` / `reconciliation`) remain open (2b above) — no real
   file seen so far has needed one Part 4 doesn't already produce.

Out of scope for now (per user): database, API server, frontend, non-`.xlsx` loaders.

## Setup note — API keys live in the repo-root `.env`

Both p1 backends read credentials from `/Users/shannon.chu/Code/tax/.env` (shared
with `p3-categorization`, not a per-module file):

```bash
# .env (repo root) — see .env.example for the full template
ANTHROPIC_API_KEY=sk-ant-...        # used by --backend ai
ANTHROPIC_MODEL=claude-sonnet-4-6   # optional; this is the default
OPENAI_API_KEY=sk-...               # used by --backend openai
OPENAI_BASE_URL=https://api.openai.com/v1
OPENAI_MODEL=gpt-4.1
```

```bash
python run.py mike-a.xlsx --backend openai   # real runs this session used this backend
python run.py mike-a.xlsx --backend ai       # Anthropic
```

Every run needs one of these two keys — p1 always calls an LLM (a full-sheet
snapshot call per sheet, `part2_snapshot.py`); there is no no-key heuristic path.
