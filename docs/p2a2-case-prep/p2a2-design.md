# Design — p2a2 Case Prep (structure · identity · dimensions · values)

Companion to [`p2a2-spec.md`](./p2a2-spec.md). The spec defines the five
sections (§1 identity → §2 dims → §3 values/formulas → §4 folding → §5 emit)
and the four output artifacts with their field contracts. This document shows
**how p2a2 turns p1's per-file outputs + the case manifest into that artifact
set**, and — critically — **how the seams gel**: what p2a2 consumes from p1,
what it hands to p3/p4, and the places where the spec's assumptions and the
*actual* p1 output on disk currently disagree (there are two — see
[Seam A gaps](#seam-a-gaps--where-the-spec-and-todays-p1-output-disagree)).

```
p1 (per file)                 p2a2 (this doc, per case)              p3 / p4
4_clean.json ×N ──┐
3_result.json ×N ─┼──▶  ① records+ids ② dims ③ values+formulas  ──▶  case_all_transactions.json
case.json ────────┘     ④ fold ⑤ emit                                folded_shape.json
                                                                     formula_edges.json
                                                                     case_shape.json
```

p2a2 is the **deterministic gel** between per-file extraction (p1) and the
judgment layers (p3 categorization, p4 reconciliation). It supersedes p2a:
same no-AI rule, same id-hash function, but case-scoped, value-carrying, and
dimension-aware. After p2a2, no downstream phase touches a p1 raw file again.

**Scope (what this design does NOT cover):** no LLM, no registry, no measures,
no verification policy, no cross-case store — those are p3/p4 (spec
[Non-goals](./p2a2-spec.md#non-goals)). Every step here is byte-reproducible
given the same inputs.

---

## The two seams p2a2 owns

### Seam A — p1 + manifest → p2a2 (input contract)

Three inputs, per spec §0. What each provides, verified against the real
artifacts on disk (`backend/services/p1-sheet-extractor/tests/output/r_<file-stem>/`):

| p2a2 needs | Source | How it's obtained |
| --------- | ------ | ----------------- |
| Label tree + leaf values | `4_clean.json` `data` (tab → …nested labels… → scalar) | Walked directly, depth-first |
| `source_cell`, `value_formatted` per value | `3_result.json` `sheets[].tables[].rows[].values` | Joined by (tab, path) — see ③ |
| `number_format`, formula text per cell | `3_result.json` | **Not there yet — see gap 1 below** |
| File set, per-file `outlet`, `period`, client identity, `mode`/`registry_version`/`country` | `case.json` manifest | Loaded as-is; persisted verbatim as `0_case.json` |

The manifest is the case's definition and enters as a file, not params — unlike
old p2a, where `client_id`/`tax_year`/… were `run()` parameters. p2a2 is the
first case-scoped phase, so the case's identity travels *with* the case.
`mode`, `registry_version`, and `country` are pass-throughs p2a2 never
interprets (they exist so p3's only inputs are p2a2 artifacts + registry).

#### Leaf shapes the walk must handle (from the real chua files)

1. **Scalar leaf** — `"AMEX": 109.26`. One leaf → one record. The normal case.
2. **`None`-valued leaf** — `"GRAB MART": null` (CC-recon's `CBSB - CIH` tab
   has a null column for every date). **Decision: these become records with
   `value: null`**, not skips — the position exists structurally (it folds
   into patterns, p3 categorizes it, p4 can decide a null-valued fact is
   unusable). Skipping would make the fold's `leaf_count` lie about the
   sheet's shape. Counted in `stats` as `null_values`.
3. **Deep nesting** — `MBB MERCHANT STATEMENT.DATE.2026-01-01.AMEX (AX).…`:
   the date segment is *not* always the first path segment. This is exactly
   why §2 records `dim_segment_index` per record rather than assuming
   position 0.
4. **Multi-value groups** — `ALIPAY - WALLET.{Amount #1, Amount #2, Amount #3}`:
   plain nested labels to the walk; each `Amount #N` is its own leaf/record.

#### Seam A gaps — where the spec and today's p1 output disagree

Two findings from inspecting the actual `3_result.json` for
`chua-a-CREDIT-CARD-RECONCILITION-2026-CBSB.xlsx`:

1. **p1 does not yet emit `number_format` or formula text.** The spec's §0
   table says `3_result.json` provides "`source_cell` per value, formula text
   per cell", and §3/§5 carry `number_format` onto every record — but the
   current p1 row records contain only `{value, value_formatted, source_cell}`.
   **Resolution: extend p1 (part 3) to capture both fields per cell** — an
   additive, backwards-compatible change (new keys inside the existing
   `values.value` object). The alternative (p2a2 re-opening the `.xlsx`)
   violates the §0 gel check that p1 artifacts + manifest are the *only*
   inputs, and would duplicate p1's cell-addressing logic. Until the p1
   change lands, ③'s formula parse and `number_format` join run in
   "absent-tolerated" mode: fields null, `formula_edges.json` empty, a loud
   note in `stats`. This is a **build precondition** tracked in
   [`p2a2-task.md`](./p2a2-task.md).
2. **Tab names don't match byte-for-byte across p1 artifacts.** `4_clean.data`
   has tab `"SUMMARY"`; the same sheet in `3_result.sheets[].sheet` is
   `"SUMMARY "` (trailing space, from the workbook itself). The ③ provenance
   join must match tabs on a whitespace-stripped key — and record the
   `4_clean` form as the canonical `source_tab`.

### Seam B — p2a2 → p3/p4 (output contract)

The four artifacts and the invariants downstream relies on (the spec's §5
consumer map, restated as guarantees):

| Artifact | Consumer reads it as | Invariant p2a2 guarantees |
| -------- | ------------------- | ------------------------- |
| `case_all_transactions.json` | p3's skeleton to fill (`measure`/flags); p4's fact table | One record per leaf across the whole case; `transaction_id` unique; every record carries dims + value + provenance + `pattern_id`; p3-owned fields (`measure`, flags, `note`) initialized null, `edit_log: []` |
| `folded_shape.json` | p3's decision units; p4's exception reporting grain | `member_ids` **partition** the case's transaction_ids — every record in exactly one pattern |
| `formula_edges.json` | p4 §2 pass-1 (pre-parsed derivations) | Every ref resolved to a transaction_id or listed in `unresolved_refs`; `op` ∈ {`sum`, `other`} |
| `case_shape.json` | p4 §2's LLM proposer; p3 §2 debugging | Labels only, **zero values**, raw client segments verbatim (pre-dimension-extraction) |

Values live in `case_all_transactions.json` but agents never see them — that
is enforced by p3's packet assembly (harness), not by artifact separation.
p2a2's job is only to make sure code *can* read every value by id.

---

## Pipeline

Five deterministic steps composed by `run()` (spec
[Interface](./p2a2-spec.md#interface)). No step calls a model. Each persists
its output under `cases/<case_id>/p2a2/` before the next runs.

```
case.json + (4_clean, 3_result) × N
   │
   ▼  ① assemble_records   walk every 4_clean tree → one record per leaf,
   │                       mint transaction_id; retain the labels-only tree
   │                       as case_shape (byproduct — resolves spec OQ 5)
   ▼  ② extract_dims       parser chain per path segment → period/grain,
   │                       outlet from manifest, dim_segment_index
   ▼  ③ attach_values      join value + provenance by (tab, path);
   │      + parse_formulas parse formula text → edges over transaction_ids
   ▼  ④ fold               template-substitute the dim segment → patterns
   │
   ▼  ⑤ emit               stamp pattern_id onto records; write the 4 artifacts
```

### ① assemble_records — walk + identity + case_shape byproduct

Depth-first walk of each file's `4_clean.data`: tab = first level, every leaf
below (including `None`-valued) becomes one record. The dot-joined path below
the tab is `source_infile_path`. Missing p1 artifact for a manifest file =
**error, not skip** (p1's fail-loud rule carried forward).

**The walk produces `case_shape.json` for free.** Spec open question 5 asked
where the labels-only tree gets built; the answer is: here. The walk already
visits every label on its way to minting ids — it retains the nested
tree shape (leaf → `null`) per file/tab as it flattens to records. One walk,
two projections. No separate build step, no chance of the two views diverging.

**Identity decision — raw segments, not normalized tokens.** Old p2a
normalized labels (`"Repairs, tools and parts"` → `Repairs_tools_and_parts`)
before hashing. p2a2 **does not normalize**: `source_infile_path` keeps the
client's raw segments verbatim
(`Sun Feb 01 2026 08:00:00 GMT+0800 (Malaysia Time).DEBIT.CASHIER (RM)`).
Three reasons:

1. §2's date parsers need the raw segment — normalization destroys
   `Sun Feb 01 2026 08:00:00 GMT+0800 (Malaysia Time)`.
2. `case_shape.json`'s contract is the client's original mess, verbatim.
3. Two raw labels can normalize to the same token (old p2a had a collision
   guard for exactly this); raw paths make collisions structurally rarer.

The hash *function* is old p2a's verbatim (port `shape_board/ids.py`):
`transaction_id = short_hash(client_id, source_file_name, source_tab,
source_infile_path)` — `case_id` deliberately excluded so ids are stable
across re-runs and cases. **Consequence:** leaf-grain ids will *not* match an
old-p2a `position_map.json` for any label normalization changed. That is
acceptable: prior-case carry-forward is moving to pattern grain anyway (spec
OQ 1), and no production old-p2a position_maps exist. Case-wide id uniqueness
is verified after the walk; a clash is an error.

**Persists:** `1_records.json` (ids + provenance only).

### ② extract_dims — parser chain + family consistency

Per record, per dot-segment, try parsers **in order** (spec §2): ISO →
verbose GMT → `d/m/Y`|`m/d/Y` (resolved by `case.period` bounds) → month
token (`Feb-26` / `Feb'26` / `022026`). First parsing segment wins; its index
is `dim_segment_index`. `grain` from parse precision. `outlet` copied from
the manifest's per-file tag. No date segments at all (mike-a) → all-null dims,
valid.

**Family consistency — a rule this design adds on top of the spec's per-segment
chain, forced by real data.** CC-recon's `SUMMARY` tab has sibling segments
`Dec-25`, `Jan-26`, `Feb-25`, `Feb-26`. Per-segment resolution of `Feb-25`
against the case period (Feb 2026) mis-fires: as *day-25* it lands inside the
period bounds, as *month Feb-2025* it lands outside — the bounds rule alone
would pick day-25, but the siblings prove it's a month column (nothing parses
`Dec-25` as a day). So: after the per-segment pass, segments at the **same
tree position under the same tab** are re-checked as a family — if one parse
mode (month-year) covers all siblings and another (day) doesn't, the family
resolves uniformly to the covering mode. If no mode covers the family, each
ambiguous member gets `dim_flag: "ambiguous_date"` and its per-segment result
stands. Deterministic, code-only, and it keeps a genuinely-ambiguous lone
`1/2/2026` flagged exactly as the spec prescribes.

Note that a resolved `Feb-25` yields `period: 2025-02` — **outside the case
period**. That's correct, not an error: comparative columns are real client
data; p4 decides what out-of-period facts participate in. Counted in `stats`
as `out_of_period`.

**Persists:** `2_records_dims.json` (+ dim coverage stats).

### ③ attach_values + parse_formulas — the one value join

Value join: walk `4_clean` by (tab, path) → `value`. A record path that
resolves no value is an **error** (the records were minted from the same tree
— a miss means the walk and join disagree, i.e. a bug). Provenance join:
`source_cell` / `value_formatted` / `number_format` from `3_result`, matching
tabs on the whitespace-stripped key (Seam A gap 2) and rows by key-path within
each table. A record whose provenance can't be located gets nulls + a
`provenance_gaps` stat — `3_result` reflects p1's table detection and may
legitimately cover less than `4_clean` (e.g. promoted orphan rows).

Formula parse (once p1 emits formula text — gap 1): for every cell with a
formula, extract refs (ranges, nested parens), map each ref → transaction_id
via the `source_cell` provenance map built during the join. SUM/`+`-chains →
`op: "sum"`; anything else → `op: "other"`, carried opaque-but-declared for
p4. Refs resolving to no record (hidden helper cells) stay in
`unresolved_refs` per edge. Numeric verification of edges is a **test
assertion only** — verification *policy* is p4 §2's.

**Persists:** `3_records_values.json` + `3_formula_edges.json`.

### ④ fold — template substitution

Per record: `template` = `source_infile_path` with the segment at
`dim_segment_index` replaced by `{period}` (null index → path verbatim).
Group by `(source_file_name, source_tab, template)`;
`pattern_id = short_hash(group key)` — stable across runs. Singletons are
patterns of 1; mike-a folds entirely to singletons (identity fold) and flows
through unchanged.

`dims_coverage` per pattern (grain, period_min/max, outlet) is computed here —
p3 §2's complementary-coverage repair hints read it directly, which is why the
fold, not p3, owns it.

**Persists:** `4_folded_shape.json`.

### ⑤ emit — stamp + write the contract set

Stamp each record's `pattern_id` (from ④'s member partition), initialize the
p3-owned fields (`measure`/`flag_type`/`flag_description`/`note` null,
`edit_log: []`), stamp `created_at`/`updated_at`, compute case stats
(records, files, period_coverage, dim_flags, null_values, out_of_period,
provenance_gaps). Write the four §5 artifacts. `5_folded_shape.json` and
`5_formula_edges.json` are byte-identical copies of the §3/§4 files under
their canonical contract names — cheap, and it means "the p2a2 → p3 contract
is everything numbered `5_*`" stays literally true.

---

## Phase outputs on disk

Case-scoped root: **`cases/<case_id>/p2a2/`**, where `cases/` sits at the
repo root (sibling of `input/`) — a case spans files and phases, so its
artifacts can't live under any single phase's `tests/output/r_<file-stem>/`.
The intake manifest lives at `cases/<case_id>/case.json`; p2a2 copies it in
as `0_case.json` so a run is auditable against the manifest version it saw.

```
cases/chua-a-2026-02/
  case.json                       ← intake (human-authored manifest)
  p2a2/
    0_case.json                   ← §0 manifest as loaded
    1_records.json                ← ① ids + provenance
    2_records_dims.json           ← ② + dims
    3_records_values.json         ← ③ + values/provenance
    3_formula_edges.json          ← ③ parsed derivations
    4_folded_shape.json           ← ④ patterns
    5_case_all_transactions.json  ← ⑤ FINAL — p3/p4 record store
    5_folded_shape.json           ← ⑤ FINAL — canonical copy of 4_
    5_formula_edges.json          ← ⑤ FINAL — canonical copy of 3_
    5_case_shape.json             ← ⑤ FINAL — labels-only tree (① byproduct)
```

File `N_*` is section §N's output — open files in order until one looks wrong,
same tracing discipline as p1's `1_fidelity.json` … `5_llm_out.json`.

---

## Worked example — chua-a-2026-02, carried into p3

**CIH cash ledger (the folding showcase).** `CASH COLLECTION` tab: 28 verbose
date nodes, each with `DEBIT.CASHIER (RM)` + `CREDIT.BANK IN (P)` +
`CREDIT.PETTY CASH` under it, plus `BAL B/F` / `BAL C/F` singletons.

| Step | What happens to `Sun Feb 01 2026 ….DEBIT.CASHIER (RM)` |
| ---- | ------------------------------------------------------ |
| ① | record minted, `transaction_id: t-4f8a01` (hash of client/file/tab/raw path) |
| ② | verbose parser hits segment 0 → `dims: {period: 2026-02-01, grain: day, outlet: PAV}`, `dim_segment_index: 0` |
| ③ | `value: 280.2`, `value_formatted: "RM280.20"`, `source_cell: D7` |
| ④ | template `{period}.DEBIT.CASHIER (RM)` → pattern `p-c81f`, `leaf_count: 28` |
| ⑤ | record carries `pattern_id: p-c81f`, all p3 fields null |

28 × 3 daily leaves + 2 balance singletons → **5 patterns** describe the whole
tab. p3 makes 5 decisions, not 86.

**CC-recon SUMMARY (the dims + junk showcase).** Real leaf sets per month
column: `Dec-25 → {(C2),(C3),(C4),Total}`, `Jan-26 → {AMEX,DCARD,CCARD,TNG,
Total,Difference}`, `Feb-25 → {AMEX,DCARD,(C19),TNG,Total,Difference}`,
`Feb-26 → {(J16),(J17),(J18),(J19)}`. Family consistency resolves all four
segments as month-year (② above). The fold then yields e.g. pattern
`SUMMARY.{period}.AMEX` with coverage {Jan-26, Feb-25} and singleton
`SUMMARY.{period}.(J16)` with coverage {Feb-26} — the complementary-coverage
shape p3 §2 turns into a repair hint. p2a2 itself attaches **no meaning** to
`(J16)`; it just makes the structure legible.

**mike-a (graceful degradation).** No date segments anywhere → all-null dims →
④ identity-folds to singletons → one pattern per leaf. Same pipe, no special
casing; it is the regression fixture proving p2a2 never *requires* dimensions.

---

## What p2a2 deliberately does not do (scope fence)

- **No meaning** — a measure never appears; `(J16)` stays `(J16)`.
- **No verification** — formula edges are parsed and reported; tolerances and
  gating are p4 §2.
- **No value filtering for agents** — case_all_transactions carries values;
  keeping them out of prompts is p3's harness at packet-assembly time.
- **No model calls** — byte-reproducible given the same inputs.
- **No cross-case store** — one case in, one artifact set out.

---

## Edge cases (test fixtures)

- [ ] `None`-valued leaf → record with `value: null`, counted in stats, folds normally
- [ ] Date segment not at position 0 (MBB `DATE.2026-01-01.…`) → correct `dim_segment_index`
- [ ] Sibling month tokens incl. `Feb-25` (day-25 vs Feb-2025) → family consistency resolves month; lone ambiguous `d/m/Y` still flags `ambiguous_date`
- [ ] Out-of-period resolved date (`Feb-25` → 2025-02) → kept, counted `out_of_period`, no flag
- [ ] Tab name whitespace mismatch (`"SUMMARY"` vs `"SUMMARY "`) → provenance join still matches
- [ ] Label containing a literal dot → path join must not create a phantom segment (escape or reject loudly)
- [ ] Manifest file with no p1 artifacts → error, not skip
- [ ] `outlet: null` file → dims.outlet null, counted in stats
- [ ] Re-run same case → byte-identical ids and pattern_ids (idempotent)
- [ ] Hash collision across the case → error surfaced, not silent merge
- [ ] mike-a → all-singleton fold, all-null dims, empty formula edges
- [ ] Formula ref to a cell with no record → edge kept, ref in `unresolved_refs`
- [ ] p1 artifacts without formula/number_format fields (today's reality) → run completes, fields null, loud stat
