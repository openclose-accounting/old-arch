# Spec — Verbatim Spreadsheet → Key-Value Extractor

## 1. Goal

Extract data from accounting spreadsheets into code-accessible key-value pairs.
The extraction must be **verbatim** and **deterministic**: values are only ever
*copied* from source cells, never generated, normalized, or interpreted by AI.
The output feeds a downstream system that stores key-value pairs (TBD).

## 2. Core principle — the trust boundary

> **AI decides *where to look*. Code decides *what the value is*.**

- AI may **classify** layout and **emit cell selectors** (addresses, column/row
  ranges, a template choice + params).
- AI may **never** emit a value. Every output value is copied byte-for-byte from
  the cell its selector points at.
- This makes hallucination structurally impossible: a selector either points at a
  real cell (value copied) or it doesn't (loud error). The AI can't invent a number.

Hybrid restated: **AI classifies the extraction type and moves cell selectors;
a deterministic program does the actual copy.**

## 3. Pipeline

```
input file ─► loader ─► normalized grid ─► AI classifier ─► spec (template + params)
                          (verbatim)              │
                                                  ▼
                          deterministic extractor (copies cells) ─► KV output
```

### 3.1 Loader → normalized grid
- Start with **`.xlsx`** only (most standard, highest fidelity). Other formats
  (PDF of a sheet, doc with a table, CSV) are added later as **additional loaders**
  that target the *same* grid — nothing downstream changes.
- **Do NOT use CSV as the canonical intermediate.** CSV loses sheet structure,
  cell types, number formats, merged cells, and leading zeros — reintroducing the
  exact fidelity loss we want to avoid.
- The grid is "CSV but lossless": rows × cols where every cell keeps its address,
  raw value, type, and number-format string.

**Fidelity requirements for the xlsx loader:**
- Dual-pass read:
  - `data_only=False` → formula text (e.g. `=SUM(B2:B9)`)
  - `data_only=True`  → last cached computed value
- Per cell capture: `address` (e.g. `B7`), `row`, `col`, `value`, `data_type`,
  `number_format` string (e.g. `$#,##0.00`, `0.00%`, date formats).
- **Merged cells:** expand `ws.merged_cells.ranges`; value lives at the anchor,
  record the span. (Accounting headers merge constantly; naive reads return blanks.)
- Keep number-format string so we can reproduce what a *human* would have seen/typed
  (`$1,234.50`) without AI guessing — rendered form = value + format.

### 3.2 AI classifier → spec (selectors only)
- Input: the normalized grid (verbatim dump).
- Output: a small, human-readable JSON `{ template, params }`. No values.
- Spec is auditable, diffable, and versioned per client/template.

### 3.3 Deterministic extractor → KV
- Pure code. Consumes `{template, params}`, copies cells, emits KV pairs.
- Each output pair carries its `source_cell` for audit.

## 4. Template registry

Closed set of small, unit-tested, named extractors. AI is constrained to this menu
— it picks a template and fills params; it cannot improvise extraction behavior.

```
Template = {
  id,
  classify(grid)            -> does this layout match? (signature)
  params                    -> the few anchors AI must fill
  extract(grid, params)     -> [ {key, value, source_cell}, ... ]   # pure code
}
```

### Starter templates
1. **`horizontal_kv`** — key left, value right.
   params: `key_col`, `value_col`, `row_start`, `row_end`.
2. **`vertical_kv`** — key on top, value below.
   params: `key_row`, `value_row`, `col_start`, `col_end`.
3. **`labeled_table`** — header row of keys, many value rows; one record per row.
   params: `header_row`, `col_start`, `col_end`, `data_row_start/end`.
4. **`section_kv`** — grouped blocks (e.g. Assets … / Liabilities …); keys
   namespaced by section header.
   params: section anchors / "detect headers in col A".
5. **`accounting_multicol`** — row label + several numeric columns (e.g.
   Detail | Subtotal | Total, or prior | adjustment | current).
   - Captures **each column verbatim as its own value**. Does **not** compute
     anything — no AI math, no code math.
   - params: `label_col`, `value_cols[]`, `col_names[]`, `flow: ltr|rtl`,
     `row_start/end`.
   - `flow` is **metadata only** (records which column is the source figure and
     direction). The extractor never relies on it to produce a value; every number
     is copied from its own cell. Direction is AI-classified and human-verifiable
     in the spec.
   - Output per row:
     ```json
     { "key": "Office Rent",
       "detail":   {"value": 1200, "source_cell": "B7"},
       "subtotal": {"value": 1200, "source_cell": "C7"},
       "total":    {"value": 1200, "source_cell": "D7"} }
     ```

Adding a new layout = adding a new template with its own tests, deliberately —
not improvising per file. The accuracy-critical copy path never grows.

## 5. Guardrails (make bad guesses detectable, not silent)

- **Fail loud:** extractor errors if a selector points at an empty/off-sheet cell —
  a bad AI guess surfaces as an error, never as fabricated data.
- **Provenance:** every output value carries `source_cell`.
- **Round-trip check (optional):** re-read raw workbook and assert each extracted
  value equals the cell byte-for-byte — proves copy, not transform.
- **Low-confidence policy (DECISION NEEDED):** when AI is unsure which template
  fits, or a sheet mixes layouts:
  - (a) refuse + flag for human review  ← recommended for accounting
  - (b) fall back to raw verbatim grid dump so nothing is lost

## 6. Classification mode (DECISION NEEDED)

- **per-template** — classify once for a recurring sheet shape, save the spec,
  reuse for every file of that template. Fully deterministic & free thereafter.
  Recommended for accounting (clients reuse templates).
- **per-file** — AI runs every file. More flexible, more cost/variance.

## 7. Scope

- **In (now):** xlsx loader, normalized grid, verbatim grid dump, template registry
  (templates 1, 2, 5 first), deterministic extractor, JSON output, guardrails.
- **Later:** PDF / doc-table / CSV loaders into the same grid; wiring JSON output
  into the real KV store; per-client spec library.
- **Input policy:** clients may send any form (PDF of a sheet, doc with a table,
  etc.). We can instruct clients on a preferred format. Standardize on the Excel
  sheet first as the canonical format.

## 8. Stack (proposed)

- **Python** + **openpyxl** (best Excel fidelity: formulas, number formats,
  merged-cell ranges). Output: JSON intermediate.

## 9. Open decisions

- [ ] Output KV store target (Redis / SQLite / DynamoDB / …) — deferred.
- [ ] Low-confidence policy: refuse-and-flag (a) vs raw-dump fallback (b).
- [ ] Classification mode: per-template vs per-file.
- [ ] Key naming/namespacing convention (section prefixes? sheet prefixes?).
- [ ] How specs are stored/versioned per client.
