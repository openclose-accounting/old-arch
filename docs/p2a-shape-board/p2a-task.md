# Task — p2a Shape & Board Processor (deterministic, no AI)

Implementation tracker for the p2a backend. Scope is deliberately tiny and
**fully deterministic**: read p1's `4_clean.json`, assign a stable
`transaction_id` to every leaf, and emit three agent-ready artifacts. No LLM, no
API server, no UI.

Design references: [`p2a-spec.md`](./p2a-spec.md), [`p2a-design.md`](./p2a-design.md).
Downstream consumer: [`p2b`](../p2b-transaction-categorization/p2b-design.md).

> **Fix first — backend folder is misnamed.** The docs call this stage
> `p2a-shape-board`, but `backend/p2a-regulation/` exists (regulation is p2c). Rename
> to `backend/p2a-shape-board/` before scaffolding so the layout below is real.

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

## ① extract_shape — walk + normalize  ⬜ not built

Walk the `4_clean.json` `data` tree, collect leaf paths, build the label-only tree.

- [ ] Depth-first walk of `data` → ordered leaf-path list + grouping tree
- [ ] **Label normalization** (`normalize.py`) — whitespace/punctuation → `_`,
      collapse repeats; deterministic + total (`"Repairs, tools and parts"` →
      `Repairs_tools_parts`)
- [ ] Handle **bare-number leaf** — one leaf → one path below the tab
- [ ] Handle **promoted single-row titleless leaf** (orphan `TOTAL` lifted to sheet
      level by p1) — path has no table segment
- [ ] Handle **multi-de-var (dict) leaf** — one path per de-var, path extended by
      de-var name *(deferred shape — real tax sheets are single-value)*
- [ ] Emit `shape.json` — `tree` (labels only, grouping preserved) + context header
- [ ] **Invariant: zero values reach `shape.json`** (values read only to enumerate)

## ② init_position_map — identity + null skeleton  ⬜ not built

One record per leaf, all assignment fields null.

- [ ] `transaction_id = short_hash(client_id, source_file_name, source_tab, source_infile_path)`
      computed on the **normalized** path (`ids.py`)
- [ ] **Deterministic / idempotent** — same transaction → same id across re-runs
- [ ] One `PositionRecord` per leaf: `source_tab` (first tree level),
      `source_infile_path` (normalized dot-path below tab), all of
      `board_position`/`flag`/`confidence`/`note` = null, `edit_log: []`,
      `created_at`/`updated_at` stamped
- [ ] **Id collision guard** — two source labels normalizing to the same token →
      surface loudly, don't silently merge

## ③ init_board — empty workspace, ids only  ⬜ not built

- [ ] Create **only** the three inception columns: `unassigned`, `flagged`, `skip`
- [ ] All `transaction_id`s into `unassigned`; **ids only, never paths/labels**
- [ ] `status: "pending"`; do **not** create tax-form columns (that's p2b)

## ④ Pipeline — compose + persist  ⬜ not built

- [ ] `run(p1_clean, client_id, tax_year, entity_type, state)`
      → `(shape, position_map, board)`
- [ ] Context fields (`client_id`/`tax_year`/`entity_type`/`state`) come from
      **params**, never derived from p1
- [ ] Copy `source_file_name` from the `4_clean.json` `file` envelope field
- [ ] Write phase outputs: `1_shape.json`, `2_position_map.json`, `3_board.json`
      under `output/<client_id>/<tax_year>/p2a/`

## Tests  ⬜ not built

Fixtures + assertions (mirror p1's `tests/` style):

- [ ] Bare-number leaf → one record, path below tab
- [ ] Promoted orphan `TOTAL` → path has no table segment
- [ ] Two labels normalizing to same token → collision surfaced
- [ ] Re-run same input → identical `transaction_id`s (idempotent)
- [ ] Multi-de-var (dict) leaf → one record per de-var (deferred shape)
- [ ] Empty tab / empty sheet → no phantom records
- [ ] `state: null` entity → carried through as null
- [ ] **No value ever appears in `shape.json`** (assert across all fixtures)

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
