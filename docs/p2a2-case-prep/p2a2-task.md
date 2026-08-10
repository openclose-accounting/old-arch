# Task — p2a2 Case Prep (deterministic, no AI)

Implementation tracker for the p2a2 backend. Scope is **fully deterministic**:
read the case manifest + every file's p1 pair, mint identity, extract dims,
join values/formulas once, fold repeating structure, and emit the four
artifacts p3/p4 consume. No LLM, no registry, no UI.

Design references: [`p2a2-spec.md`](./p2a2-spec.md), [`p2a2-design.md`](./p2a2-design.md).
Downstream consumer: [`p3`](../archive/p3-categorization/p3-spec.md).
Supersedes: [`p2a`](../archive/p2a-shape-board/p2a-task.md) (kept in place — its
`ids.py` hash function is ported here verbatim).

## Layout

```
backend/services/p2a2-case-prep/
  run.py                       # CLI entry: case.json → 4 artifacts
  case_prep/
    models.py                  # Case, Record, Pattern, FormulaEdge (shared contract)
    ids.py                     # transaction_id + pattern_id hashing (ported from shape_board/ids.py)
    records.py                 # ① walk + assemble + case_shape byproduct
    dims.py                    # ② parser chain + family consistency
    values.py                  # ③ value + provenance join
    formulas.py                # ③ formula ref parse → edges
    fold.py                    # ④ template substitution + grouping
    emit.py                    # ⑤ stamp pattern_id, init p3 fields, stats, write
    pipeline.py                # run() compose + persist stage files
  tests/
```

Persistence root: **`cases/<case_id>/p2a2/`** with `cases/` at the repo root,
sibling of `input/` (case-scoped, cross-phase — see design
[Phase outputs on disk](./p2a2-design.md#phase-outputs-on-disk)). Intake
manifest lives at `cases/<case_id>/case.json`.

## How to run locally (target)

```bash
cd backend/services/p2a2-case-prep
python run.py ../../cases/chua-a-2026-02/case.json
# reads each manifest file's p1 pair from p1's tests/output/r_<file-stem>/
# (override with --p1-root), writes cases/chua-a-2026-02/p2a2/*
```

---

## ⓪ Preconditions (upstream + fixtures)

- [ ] **p1 emits `number_format` + formula text per cell** — additive change to
      `sheet_extractor/part3_execute.py` row records (design Seam A gap 1).
      Until it lands, ③ runs absent-tolerated: fields null, empty
      `formula_edges.json`, loud stat. Do not block ①/②/④ on this.
      **Still open** — p2a2 built and tested in absent-tolerant mode;
      nothing here needs to change once p1 lands the field.
- [x] **p1 runs for all case files** — ran p1 (openai backend) for the two
      missing chua files and mike-a.xlsx; all four case files + mike-a now
      have committed `tests/output/r_*` artifacts.
- [x] **Fixture manifests** — `cases/chua-a-2026-02/case.json` and
      `cases/mike-a-2024/case.json` authored per spec §0's field contract.

## ① assemble_records — walk + identity + case_shape

- [x] Load manifest; per file load `4_clean` + `3_result`; **missing artifact
      = error, not skip**
- [x] Depth-first walk of `4_clean.data`: tab = first level, every leaf below
      → one record; **`None`-valued leaves included** (design decision —
      record with `value: null` later, never dropped)
- [x] `source_infile_path` = dot-joined **raw** segments below the tab — no
      normalization (design: [Identity decision](./p2a2-design.md#-assemble_records--walk--identity--case_shape-byproduct));
      guard against labels containing a literal `.` — real fixture data has
      these (`"Trans. Count"`, `"Gross Amount Excl."`); each segment's literal
      `.` is escaped to `‧` (U+2024) before joining, and `path_segments` (the
      unescaped list) is what every other stage indexes with, so nothing ever
      re-splits the joined string
- [x] `transaction_id = short_hash(client_id, source_file_name, source_tab,
      source_infile_path)` — port the hash from `shape_board/ids.py` verbatim;
      `case_id` excluded
- [x] Case-wide uniqueness check — collision = loud error
- [x] **case_shape byproduct**: retain the labels-only nested tree (leaf →
      null) per file/tab during the same walk (resolves spec OQ 5)
- [x] Persist `1_records.json`

## ② extract_dims — parser chain + family consistency

- [x] Parser chain per segment, in order: ISO date → verbose GMT form →
      `d/m/Y`|`m/d/Y` (resolve via `case.period` bounds; both-inside →
      `dim_flag: "ambiguous_date"`) → month token (`Feb-26` / `Feb'26` /
      `022026`)
- [x] First parsing segment wins → `dims.period`, `grain` (day|month),
      `dim_segment_index`
- [x] **Family consistency pass** — sibling segments at the same tree position
      under one tab re-resolved uniformly when one parse mode covers all
      (fixture: CC-recon `Dec-25/Jan-26/Feb-25/Feb-26` must all resolve
      month-year; `Feb-25` → `2025-02`, not day-25) — verified against the
      real CC-recon fixture
- [x] Out-of-period resolved dates kept, counted `out_of_period`, not flagged
- [x] Zero date segments (mike-a) → period/grain/index all null, valid
- [x] `outlet` from manifest per-file tag (null allowed)
- [x] Dim coverage stats; persist `2_records_dims.json`

## ③ attach_values + parse_formulas — the one value join

- [x] Value join by (tab, path) into `4_clean` — miss = **error** (records
      came from the same tree; a miss is a bug)
- [x] Provenance join from `3_result`: `source_cell`, `value_formatted`,
      `number_format` — tab matched on whitespace-stripped key
      (`"SUMMARY "` fixture); unlocatable provenance → nulls +
      `provenance_gaps` stat, not error. Also handles a second real-data
      wrinkle found in the CBSB-CIH tab: the same date is an ISO-with-time
      string in `3_result` (`2026-01-01T00:00:00`) but a bare ISO date in
      `4_clean` — the provenance map registers both forms
- [x] Formula parse: refs (incl. ranges, nested parens) → transaction_ids via
      the source_cell map; SUM/`+`-chains → `op: "sum"`, else `op: "other"`;
      unresolvable refs kept per edge in `unresolved_refs` — implemented and
      unit-tested against a synthetic formula, but **unexercised on real
      data** since precondition 1 (p1 formula text) hasn't landed: real runs
      today always produce `edges: []`
- [x] Absent-tolerated mode while precondition 1 is open (null fields, empty
      edges, loud stat)
- [ ] Edge numeric verification as a **test assertion only** — no runtime gate
      — **blocked on precondition 1**: no real formula edges exist yet to
      verify numerically
- [x] Persist `3_records_values.json` + `3_formula_edges.json`

## ④ fold — template substitution

- [x] `template` = path with segment at `dim_segment_index` → `{period}`
      (null index → path verbatim, i.e. identity fold)
- [x] Group by `(source_file_name, source_tab, template)`;
      `pattern_id = short_hash(group key)` — stable across runs
- [x] Per-pattern `dims_coverage` (grain, period_min/max, outlet),
      `leaf_count`, `member_ids`, 2 `samples`
- [x] Invariant: `member_ids` **partition** the case's transaction_ids
- [x] Persist `4_folded_shape.json` — **actual chua-a-2026-02 count is 320
      patterns (206 singletons), not the ~26 estimated**: real p1 extraction
      produced more distinct per-tab paths than the idealized worked example
      assumed (e.g. CIH's CASH COLLECTION tab folds to 8 real patterns + 2
      `(uncaptured cells)` singletons, not 5). mike-a is all-singleton as
      expected

## ⑤ emit — stamp + write the contract set

- [x] Stamp `pattern_id` onto every record; init p3-owned fields null
      (`measure`, `flag_type`, `flag_description`, `note`), `edit_log: []`,
      `created_at`/`updated_at`
- [x] Case stats: records, files, period_coverage, dim_flags, null_values,
      out_of_period, provenance_gaps
- [x] Write `5_case_all_transactions.json`, `5_folded_shape.json`,
      `5_formula_edges.json` (canonical copies of 4_/3_), `5_case_shape.json`
- [x] Persist `0_case.json` (manifest as loaded) at run start

## Pipeline + CLI

- [x] `run(case, p1_outputs) → CasePrep` composing ①→⑤, each stage persisted
      before the next runs
- [x] `run.py` CLI: manifest path in, `--p1-root` override
- [x] Root `run.py` / `run-config.txt`: add `p2a2` stage (case-manifest
      keyed, unlike the per-file p1 stage) — `--case <case_id or path>`.
      Also made p1/p2a/p2b's pipeline imports lazy (per-stage) so the root
      CLI no longer hard-crashes when `archive/backend/p2b-transaction-categorization/`
      is absent (pre-existing, unrelated to p2a2 — flagged separately)

## Tests

Fixtures: the two case manifests above + committed p1 outputs. Mirror p1/p2a
`tests/` style; no network anywhere.

- [x] Golden files for all four §5 artifacts, both fixtures — persisted at
      `cases/<case_id>/p2a2/5_*.json`; golden tests in
      `backend/services/p2a2-case-prep/tests/test_pipeline.py` assert against them
- [x] Every design edge case (design
      [Edge cases](./p2a2-design.md#edge-cases-test-fixtures)) — one test each
      (18 tests total, all passing)
- [x] Idempotency: re-run → byte-identical ids + pattern_ids
- [x] Partition invariant: every transaction_id in exactly one pattern
- [ ] Formula edges verified numerically (test-only assertion) — blocked on
      precondition 1, same as above
- [~] chua expectations: **high period coverage confirmed (>90%) and
      `SUMMARY.{period}.(J16)` is a Feb-26 singleton, confirmed** — but
      actual record count is **4,961, not ~2k**, and CIH doesn't fold to
      exactly 5 patterns (see ④ note above). These estimates were written
      before real p1 extraction ran; real (imperfect) extraction is noisier
      than the idealized worked example — expected, not a bug
- [x] mike-a expectations: all-null dims, all-singleton fold, empty edges

---

## Suggested order

1. [x] Precondition fixtures (manifests + missing p1 runs) — everything tests
   against these
2. [x] `ids.py` port + `models.py`
3. [x] ① `records.py` (+ case_shape byproduct) — identity is the spine
4. [x] ② `dims.py` — parser chain, then family consistency
5. [x] ④ `fold.py` — needs only ①+② output; unblocks p3 work early
6. [x] ③ `values.py` + `formulas.py` — provenance join last (waits on the p1
   field change for full fidelity, runs absent-tolerated meanwhile)
7. [x] ⑤ `emit.py` + `pipeline.py` + golden tests
8. [ ] p1 `number_format`/formula change → re-run fixtures → un-gate ③'s full mode
   — **still open**, p1-owned
9. [ ] (Not blocking) pattern-grain carry-forward — spec OQ 1, deferred — not
   attempted, per its own "not blocking" label

## Scope fence (do NOT build here)

- No AI / LLM — byte-reproducible given the same inputs
- No measures, no registry — `(J16)` stays `(J16)`; meaning is p3
- No verification policy — edges parsed + reported; tolerances are p4 §2
- No board.json — retired with old p2a
- No agent-facing value filtering — that's p3's harness at packet time
- No cross-case store — one case in, one artifact set out
