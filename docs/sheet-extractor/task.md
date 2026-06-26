# Task — Sheet Extractor (local, no DB / no frontend)

Implementation tracker for `backend/sheet-extractor/`. Scope is deliberately tiny:
**drop an `.xlsx` into a directory, point the tool at it, get structured JSON.** No
database, no API server, no UI. Results are written to `test-log/` with a run id and
indexed in `test-log/index.json` (the "diff id array").

Design references: [`design-sheet-extraction.md`](./design-sheet-extraction.md),
[`spec-sheet-extraction.md`](./spec-sheet-extraction.md), and the real-file findings
in [`test-hypo.md`](./test-hypo.md).

## Layout

```
backend/sheet-extractor/
  run.py                       # CLI entry
  requirements.txt
  inbox/                       # drop .xlsx files here
  test-log/                    # <id>.json results + index.json
  sheet_extractor/
    models.py                  # the shared contract (all 3 parts)
    part1_fidelity.py          # Part 1
    part2_prepass.py           # Part 2a — structural summary (no values)
    part2_schema.py            # Part 2b — AI / heuristic relationship schema
    part3_execute.py           # Part 3 — interpreter -> records + verifier
    pipeline.py                # compose + persist to test-log/
  tests/
```

## How to run locally

```bash
cd backend/sheet-extractor
make install                 # deps
cp .env.example .env         # paste API key into .env
# edit run-config.txt: file = myfile.xlsx | backend = openai | sheet =
make run                     # extract the configured file
make list                    # show the test-log id array
make test                    # run the suite
```

`run-config.txt` holds the file/backend/sheet so `make run` is one command. CLI flags
still work and override the config (`python run.py sales.xlsx --backend heuristic`).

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

Values-free shape summary → `RelationshipSchema` (the contract Part 3 consumes).
Coordinates and structure only, never a value.

### 2a — Structural pre-pass ✅
- [x] Column type profiles, header-row candidates, blank rows/cols
- [x] Merged anchors, number-format groups
- [x] Period anchors (date/`mmm-yy` cells) — segmentation hint

### 2b — Schema backends ✅
- [x] `ai_schema` — Claude API (Anthropic SDK), strict-JSON contract, can `refuse`
- [x] `openai_schema` — any OpenAI-compatible endpoint (e.g. ilmu.ai), stdlib urllib,
      env-driven (`OPENAI_BASE_URL`/`OPENAI_API_KEY`/`OPENAI_MODEL`). `--backend openai`
- [x] `heuristic_schema` — no-key single-table guess for local smoke tests
- [ ] **Validate an AI backend** against the three real files (esp. ind-var-not-in-A,
      multi-layer merged headers). Blocked on an active API key — the ilmu trial key
      went inactive (401) mid-test; integration verified working, key expired.

### 2c — Flex the model (from test-hypo P1–P4) 🔜
- [ ] **P1 Block segmentation** — split one sheet into N regions (period anchors,
      blank gutters, format-group changes) before relationship prediction. Turns the
      blanket multi-table "refuse" into per-region handling. *(SUMMARY sheet.)*
- [ ] **P2 Richer cell roles** — `period_anchor` / `label` (optional) / `value` /
      `subtotal` / `derived`; make labels optional (positional value lists).
- [ ] **P3 Formula-driven structure** — parse captured formula text into structural
      edges (`total_of` from `=SUM(...)`, `derived_from` from `=A−B`, `sourced_from`
      from cross-sheet refs) *before* the AI runs. Code wins where a formula defines
      structure. *(Highest-value addition — SUMMARY sheet.)*
- [ ] **P4 Output shapes** — `records` / `matrix` / `blocks` / `reconciliation`
      renderers; Part 2 classifies the shape, Part 3 has a renderer per shape.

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

## Part 4 — Clean projection  🔜 build now

Pure code. Reads the Part 3 artifact and flattens to `{ title : { ind_var : value } }`.
Decoupled from P3 so the audit trail is preserved and the shape is re-runnable with no
model call (see ADR 12.1, design §Part 4).

- [ ] `part4_clean.py` — project Part 3 records → clean map
- [ ] Single de var → bare number; multiple de vars → nested dict by de var name
- [ ] Raw numbers by default; `--formatted` flag uses `value_formatted`
- [ ] Title fallback (ind var label / `table_N`); duplicate key suffixing
- [ ] Write `tests/output/r_<name>/4_clean.json`; re-runnable from `3_result.json`
- [ ] Tests: single/multi de var, raw vs formatted, title fallback

## Harness — local runner  ✅ built

- [x] `pipeline.extract_file` — read → per-sheet extract → persist
- [x] Each run → `test-log/<id>.json`; appended to `test-log/index.json` (id array)
- [x] CLI: positional file, `--sheet`, `--no-ai`, `--list`
- [x] Fixtures + assertions under `tests/test_pipeline.py` (11 tests: verbatim copy +
      provenance, currency/%/date/accounting-negative formatting, text-number flag,
      totals reconcile + float tolerance, total mismatch flagged, text-total parsed,
      blank-row nuance, fail-loud on missing coordinate, collision, refusal). Run with
      `python tests/test_pipeline.py` or `pytest`. *All passing.*

---

## Suggested order

1. ~~Real `value_formatted` + numbers-as-text flag (Part 1).~~ ✅ done
2. ~~Fixtures in `tests/`.~~ ✅ done (11 passing)
3. ~~Empty-cell nuance + blank-header collisions (Part 3).~~ ✅ done
4. **Validate the AI backend on the three real files (Part 2b)** — needs
   `ANTHROPIC_API_KEY`; this is the next thing to run. Confirms the core path
   handles ind-var-not-in-A (Income labels in col B) and merged multi-layer headers
   (MBB/SINOPAY) — the cases the heuristic can't.
5. Formula-driven structure inference (Part 2c / P3) — unlocks the SUMMARY sheet and
   strengthens every formula-bearing tab. Highest-value remaining feature.
6. Block segmentation + output shapes (P1/P4) — the flexible-format goal.

Out of scope for now (per user): database, API server, frontend, non-`.xlsx` loaders.

## Setup note — Part 2 AI backend needs a key

The AI backend calls the Claude API, so it needs credentials:

```bash
export ANTHROPIC_API_KEY=sk-ant-...
export ANTHROPIC_MODEL=claude-sonnet-4-6   # optional; this is the default
python run.py inbox/myfile.xlsx            # AI backend
```

Without a key, only `--no-ai` (heuristic, single-table guess) works — fine for smoke
tests but it can't handle ind-var-not-in-column-A or multi-layer headers.
