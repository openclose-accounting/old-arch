# Task — p2a Shape & Board Processor (deterministic, no AI)

Implementation tracker for the p2a backend. Scope is deliberately tiny and
**fully deterministic**: read p1's `4_clean.json`, assign a stable
`transaction_id` to every leaf, and emit three agent-ready artifacts. No LLM, no
API server, no UI.

Design references: [`p2a-spec.md`](./p2a-spec.md), [`p2a-design.md`](./p2a-design.md).
Downstream consumer: [`p2b`](../p2b-transaction-categorization/p2b-design.md).

> **Fixed — backend folder was misnamed.** `backend/p2a-regulation/` (empty,
> regulation is p2c) has been renamed to `backend/p2a-shape-board/`.

## Layout

```
backend/p2a-shape-board/
  run.py                       # CLI entry: 4_clean.json + context → 3 artifacts
  shape_board/
    models.py                  # Shape, PositionRecord, Board (shared contract)
    extract_shape.py           # ① walk + normalize
    position_map.py            # ② init skeleton
    board.py                   # ③ init workspace
    normalize.py               # label → path-safe token
    ids.py                     # transaction_id hashing
    pipeline.py                # run() compose + persist
  tests/
```

## How to run locally (target)

```bash
cd backend/p2a-shape-board
python run.py <4_clean.json> --client mike-a --year 2024 --entity individual --state ID
```

---

## ① extract_shape — walk + normalize  ✅ built

Walk the `4_clean.json` `data` tree, collect leaf paths, build the label-only tree.

- [x] Depth-first walk of `data` → ordered leaf-path list + grouping tree
- [x] **Label normalization** (`normalize.py`) — whitespace/punctuation → `_`,
      collapse repeats; deterministic + total. Note: implemented literally per this
      rule, so `"Repairs, tools and parts"` → `Repairs_tools_and_parts` (keeps
      "and", unlike the `Repairs_tools_parts` example above — that example appears
      to be a doc typo, since `"Internet and TV"` → `Internet_and_TV` keeps "and"
      too; flag if the dropped-word behavior was actually intentional).
- [x] Handle **bare-number leaf** — one leaf → one path below the tab
- [x] Handle **promoted single-row titleless leaf** (orphan `TOTAL` lifted to sheet
      level by p1) — path has no table segment
- [x] Handle **multi-de-var (dict) leaf** — one path per de-var, path extended by
      de-var name *(deferred shape — real tax sheets are single-value)*
- [x] Emit `shape.json` — `tree` (labels only, grouping preserved) + context header
- [x] **Invariant: zero values reach `shape.json`** (values read only to enumerate)

## ② init_position_map — identity + null skeleton  ✅ built

One record per leaf, all assignment fields null.

- [x] `transaction_id = short_hash(client_id, source_file_name, source_tab, source_infile_path)`
      computed on the **normalized** path (`ids.py`)
- [x] **Deterministic / idempotent** — same transaction → same id across re-runs
- [x] One `PositionRecord` per leaf: `source_tab` (first tree level),
      `source_infile_path` (normalized dot-path below tab), all of
      `board_position`/`flag`/`confidence`/`note` = null, `edit_log: []`,
      `created_at`/`updated_at` stamped
- [x] **Id collision guard** — two source labels normalizing to the same token →
      surface loudly, don't silently merge

## ③ init_board — empty workspace, ids only  ✅ built

- [x] Create **only** the three inception columns: `unassigned`, `flagged`, `skip`
- [x] All `transaction_id`s into `unassigned`; **ids only, never paths/labels**
- [x] `status: "pending"`; do **not** create tax-form columns (that's p2b)

## ④ Pipeline — compose + persist  ✅ built

- [x] `run(p1_clean, client_id, tax_year, entity_type, state)`
      → `(shape, position_map, board)`
- [x] Context fields (`client_id`/`tax_year`/`entity_type`/`state`) come from
      **params**, never derived from p1
- [x] Copy `source_file_name` from the `4_clean.json` `file` envelope field
- [x] Write phase outputs: `1_shape.json`, `2_position_map.json`, `3_board.json`
      under `output/<client_id>/<tax_year>/p2a/` (`output/` sits at `backend/`
      level, sibling to `p2a-shape-board/`, since p2b writes the same
      `output/<client_id>/<tax_year>/p2b/` tree — a shared cross-phase root, not
      nested inside either phase's own project folder)

Note: `prior_position_map` / `prefill_from_prior` (spec §Prior-year Pre-fill) is
**not** built — this task's own interface and layout omit it, so it's deferred
along with p2b.

## Tests  ✅ built

Fixtures + assertions (mirror p1's `tests/` style), all passing:

- [x] Bare-number leaf → one record, path below tab
- [x] Promoted orphan `TOTAL` → path has no table segment
- [x] Two labels normalizing to same token → collision surfaced
- [x] Re-run same input → identical `transaction_id`s (idempotent)
- [x] Multi-de-var (dict) leaf → one record per de-var (deferred shape)
- [x] Empty tab / empty sheet → no phantom records
- [x] `state: null` entity → carried through as null
- [x] **No value ever appears in `shape.json`** (assert across all fixtures)

---

## Suggested order

1. `normalize.py` + `ids.py` — the two primitives everything else depends on
2. ① `extract_shape` (+ the leaf-shape variants) — produces `shape.json`
3. ② `init_position_map` — the null skeleton keyed by id
4. ③ `init_board` — trivial once ids exist
5. ④ `pipeline.run()` + phase-output persistence

## Scope fence (do NOT build here)

- No AI / LLM — p2a is byte-reproducible given the same inputs
- No categorization — every `board_position` is null on exit (that's p2b)
- No tax-form columns — inception columns only
- No values in the output — amounts stay in p1's `4_clean.json` / `3_result.json`
