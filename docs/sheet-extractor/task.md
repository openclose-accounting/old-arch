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
pip install -r requirements.txt

# no API key — heuristic backend (single-table smoke test)
python run.py inbox/myfile.xlsx --no-ai

# AI backend (export ANTHROPIC_API_KEY first)
python run.py inbox/myfile.xlsx
python run.py inbox/myfile.xlsx --sheet "Income"

python run.py --list            # show the test-log id array
```

---

## Part 1 — Fidelity read  ✅ built

Pure code. `.xlsx` → `CellStore`. The only component that touches the file; copies,
never interprets.

- [x] Dual-pass openpyxl (`data_only=False` formula text, `data_only=True` cached value)
- [x] Per cell: address, value, type, number_format, formula, merged_span
- [x] `read_sheet` / `read_workbook`
- [ ] **`value_formatted` is a stub** — currently returns `str(value)` / ISO date.
      Implement real number-format emulation (currency, %, thousands, accounting
      negatives `(1,234)`). *test-hypo refinement.*
- [ ] Flag numbers-stored-as-text at read time (e.g. `'62,087.00'`) so downstream can
      decide. *test-hypo refinement (Sales subtotals).*

## Part 2 — AI relationship schema  ✅ built (core), 🔜 flex

Values-free shape summary → `RelationshipSchema` (the contract Part 3 consumes).
Coordinates and structure only, never a value.

### 2a — Structural pre-pass ✅
- [x] Column type profiles, header-row candidates, blank rows/cols
- [x] Merged anchors, number-format groups
- [x] Period anchors (date/`mmm-yy` cells) — segmentation hint

### 2b — Schema backends ✅
- [x] `ai_schema` — Claude API, strict-JSON contract, can `refuse`
- [x] `heuristic_schema` — no-key single-table guess for local smoke tests
- [ ] **Validate the AI backend** against the three real files (esp. ind-var-not-in-A,
      multi-layer merged headers). Heuristic is smoke-test only.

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
- [ ] **Empty-cell nuance** — distinguish "blank because zero-activity row" (OK) from
      "expected value missing" (error). Currently always warns. *test-hypo refinement.*
- [ ] **Blank-header collision handling** — when stacked de var headers have a blank
      lower layer, multiple columns assemble to the same name; flag for human naming
      rather than silently colliding. *test-hypo (MBB/SINOPAY merchant statements).*
- [ ] Renderers for the P4 shapes (matrix / blocks / reconciliation)

## Harness — local test-log  ✅ built

- [x] `pipeline.extract_file` — read → per-sheet extract → persist
- [x] Each run → `test-log/<id>.json`; appended to `test-log/index.json` (id array)
- [x] CLI: positional file, `--sheet`, `--no-ai`, `--list`
- [ ] Add fixtures + assertions under `tests/` (mirror test-hypo edge-case checklist:
      multi-table, multi-layer headers, totals reconcile/mismatch, text-totals,
      ind-var-not-in-A, refuse cases)

---

## Suggested order

1. Validate AI backend on the three real files (Part 2b) — confirm the core path.
2. Real `value_formatted` + numbers-as-text flag (Part 1) — cheap, high signal.
3. Formula-driven structure inference (Part 2c / P3) — unlocks the SUMMARY sheet and
   strengthens every formula-bearing tab.
4. Block segmentation + output shapes (P1/P4) — the flexible-format goal.
5. Fixtures in `tests/`.

Out of scope for now (per user): database, API server, frontend, non-`.xlsx` loaders.
