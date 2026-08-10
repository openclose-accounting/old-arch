## Case Database

State/data taxonomy for a case. **Six buckets** (case data raw, case data derived,
case state, session memory, audit trail, deliverables) plus the versioned config source
(`input/registry`, `input/tie_catalogue`) that sits outside them.

**Scope discipline:** this doc owns the buckets and the `Data Struct` vocabulary (`Entity`,
`Reference`, `append_note`). `assembler.md` owns **resolution** — how a `Reference` becomes a record.
`orch-memory.md` · `tools.md` · `reAct.md` consume both and never redefine either. `dashboard.md` tracks who *produces* Buckets 1–2, and where reality differs.

> **Legend.** ✅ = decided · 🚩 = open. (All Case decisions are now resolved — see the
> Open-decisions list at the end.)

✅ **Containers: the registry is authoritative, and the examples below show the RECORD.** Every
`jsonc` block in this doc is one record; whether a collection is stored as one file per id, one
append-only `.jsonl`, or a single `.json` is declared **once**, in `agent-task.md § ①.1`, and each
block below is annotated with which. This doc previously showed wrapper arrays
(`{ "questions": [ … ] }`) while the registry stored per-id records — two physical shapes for one
collection, with **different concurrency semantics**: a wrapper array is load-whole-file → mutate in
memory → write back, which is `reAct.md § 10.2`'s read-modify-write race. Per-record files and
per-stream logs mean a write touches one record. The port's `read(since:)` takes a **seq**, which a
wrapper array cannot produce. Closure test: every artifact here has a registry row and vice versa.

### Navigation & placement rules

Quick directory of what lives where, and the **test for placing anything new** — use this in
the next phase (orch + agents) so artifacts don't land in the wrong bucket.


| Bucket                     | Files                                                                                                                                                               | Belongs here when… (placement test)                                                                                         |
| -------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------- |
| **1 — Case data: raw**     | the 4 workbooks (`input/`)                                                                                                                                          | it's an original source file; the system never writes it                                                                    |
| **2 — Case data: derived** | `case_metadata` · `client_metadata` · `file_profiles/` · `case_all_transactions` · `recon_data` · `recon_data_report` · `transaction_group` · `append_note_accrued` | it's a **fact computed from raw**, immutable / append-only, recomputable; never edited in place                             |
| **3 — Case state**         | `recon_plan` · `case_state_working_notes` · `questions`                                                                                                             | it's **evolving reasoning or status** that changes as the analysis proceeds (a projection, or an append-only reasoning log) |
| **4 — Session memory**     | `turns` · `session_metadata` · `chat_compaction` · `recon_agent_submitTo_orch` · `orch_state` · `orch_state_accrued`                                                | it's scoped to **this conversation** and irrelevant outside it                                                              |
| **5 — Audit trail**        | `llm_calls` · `software_improvements`                                                                                                                               | a **raw trace / meta-log not reconstructable** from the other buckets                                                       |
| **6 — Deliverables**       | `defects` · `orch_submitTo_user` · `orch_submitTo_user_assembler_details`                                                                                           | it's a **human-facing output**, a projection regenerated from the buckets (read-only downstream)                            |
| **Outside**                | `input/registry` · `input/tie_catalogue`                                                                                                                            | it's standalone / config, not case-scoped                                                                                   |


**Placing a new artifact — ask in order:**

1. Original source file? → **B1**.
2. Deterministically computed from raw, immutable / append-only? → **B2**.
3. Mutates as the analysis proceeds (status, reasoning, projection of state)? → **B3**.
4. Only meaningful within one conversation? → **B4**.
5. Raw trace you can't rebuild from the above? → **B5**.
6. A human-facing output, regenerated from the others? → **B6**.
7. Config or cross-cutting, not tied to a case? → **Outside**.

**Cross-cutting rules (the tie-breakers):**

- **Data vs State** — immutable & recomputable ⇒ data (B2); mutates with the analysis ⇒ state
(B3). An append-only *measurement* log is data; a *status / phase* projection is state.
- **Source vs projection** — append-only sources are truth (`recon_data`,
`case_state_working_notes`); anything regenerated (`recon_data_report`, deliverables, the
audit trail) is a projection — never hand-edit a projection.
- **Canonical vs append-note** — canonical data never mutates; things *learned about* it append
as `append_note` References, keyed to what they point at.
- **Scope** — case (B1–3, B5–6) vs conversation (B4) vs client / config (Outside). If it
outlives the session, it's not B4.

### Bucket 1 — Case data: RAW (`input/`)

- ✅ The 4 original workbooks (SS, SPA, CIH, CCR `.xlsx`). Sole source of truth; unchanged.

### Bucket 2 — Case data: DERIVED (pipeline outputs, read-only)

- ✅ **case_metadata.json** (Previously case.json) — case-level config. Absorbs the domain
model that used to live in `input/registry` + `input/tie_catalogue`:
  ```jsonc
  {
    "case_id": "chua-a-2026-02",
    "mode": "accounting",                 // accounting | tax
    "registry_version": "acct-1.0",
    "measures": [ { "path": "sales.net", "kind": "monetary", "normal_side": "credit", "description": "…" } ],
    "catalogue_version": "1.0",
    "tolerance_policies": { "exact": {…}, "cash_rounding": {…}, "lag_window": {…}, "lag_and_fee": {…} },
    "tie_types": [ { "tie_type": "settlement", "lhs_measure_prefixes": ["clearing."],
                     "rhs_measures": ["bank.settlements"], "default_align_on": ["period"],
                     "default_tolerance": "lag_and_fee" } ]
  }
  ```
  ✅ kept as is for now: `input/registry` + `input/tie_catalogue` stay as the versioned
  *source*; `case_metadata` snapshots them.
- ✅ **client_metadata.json** — client identity **metadata only**. `hints` / `confirmed_ties`
are dropped here — that knowledge is managed in Buckets 2/3 (hypotheses in
`case_state_working_notes`, confirmed relationships in `recon_data` / `recon_plan`).
  ```jsonc
  { "client_id": "chua-a", "updated_at": "…" }
  ```
  (Cross-case hint inheritance stays deferred — see Future item #1, workspace-aware planning.)
- ✅ **file_profiles/** (Previously profiles/) — canonical, one profile per file, lives here.
🚩 **Files are artifacts and carry a stable `file_id`.** Until now a file was identified by
its mnemonic key (`SS`, `SPA`, `CIH`, `CCR`), which is a *label*, not an identity. That breaks in
one specific and important way: if a client re-sends a corrected workbook, the new file inherits
the same key — and **every historical `recon_data` result silently starts referring to a different
file.** `recon_data.side_a` is `{ file, sheet, columns, rows }`, so without a stable id there is no
way to say which version of the workbook a reconciliation actually ran against. That is an audit
hole, not a naming preference.
  ```jsonc
  // file_profiles/<file_id>.json          container: RECORD, one file per file_id
  {
    "file_id": "file-001",              // stable identity — never reused. MINTED at projection (below)
    "key": "SS",                        // short mnemonic LABEL, unique within a case at a time
    "filename": "chua-a-Sales-Summary-Feb'26.xlsx",
    "content_hash": "9f2c…",            // detects a re-upload of byte-identical content
    "uploaded_at": "…",
    "by_entity": "human",
    "supersedes":    null,              // file_id of the version this replaces
    "superseded_by": null,              // set when a corrected file arrives
    "sheets": ["Sheet1"],
    "money_columns": ["T", "R", "AL"],
    // ✅ The column → measure map. A resolved `column` ref is ALREADY specified to carry
    //    `measure` (see the resolve() example below), so this is where that field comes from —
    //    and it is what assigns `measure` to a transaction. Derived from `input/tie_catalogue`'s
    //    column references (`SS.VISA(AL)`, `MASTER(Z)`, `MYDEBIT(AA)`, `AMEX(R)`, `CASH(T)`) —
    //    the same source `money_columns` is derived from. A column with no catalogue entry keeps
    //    `measure: null`; a human correction is an `append_note` (`type: correction`) on the
    //    `column` ref, not an edit here.
    "columns": [ { "column": "AL", "column_header": "VISA", "measure": "clearing.card.visa" } ]
  }
  ```
  - `key` stays for readability; `file_id` is what anything durable points at.
  - `supersedes` / `superseded_by` make the version chain explicit, so a recon result can be read
  against the exact file it ran on.
  ✅ `**column` / `cell` ref_ids use `file_id`, not the mnemonic: `file-001!Sheet1!AL`.** The mnemonic
  is a *label* — a re-sent corrected workbook inherits key `SS`, so a key-based reference silently
  starts pointing at a different file. That is the same audit hole `file_id` exists to close, one
  level down; half-closing it leaves exactly the failure this section describes.
  ✅ **The ref_id stays a delimited string; the structure lives in what `resolve()` returns.** A
  structured `ref_id` object was considered and rejected: a `Reference` must be **comparable and
  hashable as a unit** — it is deduped, used as a key in `fetched[]`, compared for equality, and
  stored in `produced[]` and `blocks[]`. A string does that natively; an object needs canonical key
  ordering before two equal refs compare equal, and every consumer would branch on string-or-object.
  ```jsonc
  // the reference — opaque, uniform, hashable
  { "ref_type": "column", "ref_id": "file-001!Sheet1!AL" }

  // what resolve() returns — structured, and where structure is actually useful
  { "file_id": "file-001", "key": "SS", "sheet": "Sheet1", "column": "AL",
    "column_header": "VISA", "measure": "clearing.card.visa" }
  ```
  This is the references-not-payloads rule applied to itself: **the pointer is opaque, the structure is
  what you get when you follow it.** Readability is preserved where it matters — the assembler already
  templates human labels from structured fields (`"sum · VISA (SS!Sheet1!AL) · 2026-02"`), so the
  mnemonic survives in display while storage uses the stable id.
  ✅ **Who mints a `file_id` — the projection step, as `system`.** The rule falls out of what
  `content_hash` and `supersedes` are already specified to mean, so nothing new is decided here:
  ```text
  mint(filename, content_hash, key) -> file_id:
    content_hash matches a live profile   -> reuse its file_id          # byte-identical re-upload
    key matches a live (not superseded)    -> new file_id
                                              new.supersedes    = old.file_id
                                              old.superseded_by = new.file_id
    otherwise                              -> new file_id, supersedes = null

  file_id = "file-%03d" % (max(existing) + 1)    # file_profiles IS the counter — list_ids()
  ```
  **Idempotent**, because `content_hash` is the key. Existing profiles are backfilled once in
  manifest order so `file-001…004` are reproducible across a rebuild. Until this exists, no valid
  `column` or `cell` ref_id can be constructed at all — those two rows of the Reference table have
  no producible id, which is why `dashboard.md` `P-01` says *start here*.
- ✅ **Append-note pattern (your call):** canonical data never mutates; a session that
learns something *appends an append-note* (see Data Struct) instead of mutating. Applies to
`file_profiles/` **and** `case_all_transactions.json`. **Dual storage:** (1) inline
`append_note` field on the data item (a list, or `null`); (2) a case-wide
`append_note_accrued.json` pooling every note for the case. **User-supplied context** (info about a
file / date / transaction / payment method) is an append-note too — see the
`appended_to` mapping (by `ref_type`) in Data Struct.
  - ✅ transactions carry a stable `transaction_id` (e.g. `3f66dd6b`) and already have
  `note` + `edit_log` fields — the inline anchor exists. (Open decision #4 resolved.)
  - ✅ `**case_all_transactions.measure` is assigned from the row's SOURCE COLUMN**, via
  `file_profiles.columns[]` above — a measure is a property of the column, not of the row, so this
  is a lookup rather than a per-row decision. Set at projection; recomputable, which is what keeps
  the artifact B2. A column outside the catalogue leaves `measure: null`, and that null set is
  reported (not silent) — see `recon_data_report`. This is the step `transaction_group` is blocked
  behind: a group is transactions grouped *by measure*, so building the group producer without it
  would not help. `number_format` has **no downstream consumer** — populate it at extraction if it
  is free, otherwise leave it null and do not build for it.
- ✅ **recon_data.json** (Previously ties.json) — case data. **One entry per reconciliation,
primary or cross, in the SAME file**, discriminated by `recon_type`. Definition immutable;
`results` is an append-only time series ("time is the independent variable for the result").
Replaces `ties.jsonl` + `work/tie/*.json`; `cycles.jsonl` (round log) stays.
Keys:
  - `id` — `recon-001` (primary) / `recon-x01` (cross)
  - `recon_type` — `primary-recon` (sides point to **sheets**) | `cross-recon` (sides point to
  **other recon_ids**)
  - `about` — human string: what this recon checks
  - `side_a`, `side_b` — the two compared sides; **shape depends on `recon_type`**:
    - primary-recon side → sheet locator: `{ file, sheet, columns[], rows }`
    - cross-recon side → recon ref: `{ recon_ids[], measure, days[] }`
  - `results[]` — append-only measurements; each carries `created_at`, `session_id`,
  `by_entity` (Entity enum), `attempt` (int), `verdict` (enum), `gate` (below), plus type-specific fields:
    - primary-recon result → `matched`, `lhs_sum`, `rhs_sum`, `residuals[]`
    (`cell_refs` / `day_grid` optional, bulky)
    - cross-recon result → `net` (`{day: amount}`), `nets_to_zero`
  - `**exit` / `exit_code` enum** — how the worker left the harness. Defined here because it is a
  **stored field**; `harness._EXIT_NAMES` implements it.

    | code | `exit`                      | Meaning                                                                                                                |
    | ---- | --------------------------- | ---------------------------------------------------------------------------------------------------------------------- |
    | 1    | `accepted`                  | gate passed — the outcome stands                                                                                       |
    | 2    | `forced_invalid_outcome`    | the outcome broke the `Outcome` contract → `INVALID_OUTCOME`; fails up to the orch, no local retry (`reAct.md` `R-45`) |
    | 3    | `parked`                    | needs a human before it can continue → becomes a `questions.json` entry                                                |
    | 4    | `forced_budget_exhausted`   | hit the tool-call cap → `BUDGET_EXHAUSTED`; one re-dispatch with a larger budget, carrying `partial_call_log`          |
    | 5    | `turn_cap_budget_exhausted` | hit the turn cap — same route as 4                                                                                     |
    | —    | `not_gated`                 | produced by deterministic code, never entered the harness. Nothing for a gate to verify                                |

    ✅ **6 · `wall_clock_timeout` is deliberately absent.** The two budget caps already bound a
    worker's work, and a clock adds a second, **non-deterministic** way for a run to end — an outcome
    that depends on how fast the provider replied does not belong in an audit trail. A genuinely hung
    request is an infrastructure concern for the HTTP client, not a verdict.
    🚩 **4 and 5 are badly balanced today** — `_MAX_TOOL_CALLS = 18` fires at turn 6 of 14, so exit 5
    is effectively unreachable. Two fuses, one decorative.
  - ✅ `**gate` — the `suba-recon-gate`'s verdict on *this* measurement, inline.** A gate result
  attaches to the record of the thing it judged, never to a separate artifact. The three gates judge
  three different things and so never share a record: `suba-recon-gate` → this field;
  `agent-recon-gate` → `orch_state.tasks[].gate`; `orch-gate` → `orch_state_accrued.rounds[]`, which
  already works this way (`reAct.md` `R-11`). Written by **code only** — a gate is never an LLM.
  `attempt` exists so a re-dispatch appends a second entry rather than overwriting the first.
  ```jsonc
  // Example 1 — primary-recon (sides are sheets)
  {
    "id": "recon-001",
    "recon_type": "primary-recon",
    "about": "cash <-> cash book",
    "side_a": { "file": "SS",  "sheet": "Sheet1",          "columns": ["T"], "rows": "9-36" },
    "side_b": { "file": "CIH", "sheet": "CASH COLLECTION", "columns": ["E"], "rows": "8-35" },
    "results": [
      { "created_at": "2026-07-21T...", "session_id": "session-8", "by_entity": "subA-recon",
        "attempt": 1,
        "verdict": "MATCHED", "matched": "28/28", "lhs_sum": 8637.45, "rhs_sum": 8637.45,
        "residuals": [], "cell_refs": null, "day_grid": null,
        "gate": { "exit": "accepted", "exit_code": 1,          // enum below
                  "checks": [ { "check": "schema",      "result": "pass" },
                              { "check": "reexecution", "result": "pass" } ] } }
      // on failure — `checks[].result` is pass | fail | skipped | not_applicable:
      //   "verdict": "BUDGET_EXHAUSTED", "partial_call_log": { "turn": 6, "tool_calls": 19 },
      //   "gate": { "exit": "forced_budget_exhausted", "exit_code": 4,
      //             "checks": [ { "check": "schema", "result": "skipped",
      //                           "note": "worker exited before proposing an outcome" } ] }
      // deterministic kinds never reach the harness — `_gate_not_run()` writes:
      //   "gate": { "exit": "not_gated", "exit_code": null, "checks": [], "note": "…" }
      // MIGRATED historical rounds carry an explicit sentinel, never a bare [] — see below:
      //   "gate": { "exit": "accepted", "exit_code": 1,
      //             "checks": [ { "check": "migrated", "result": "not_applicable",
      //                           "note": "historical round — only the exit name was persisted" } ] }
    ]
  }

  // Example 2 — cross-recon (sides are recon_ids)
  {
    "id": "recon-x01",
    "recon_type": "cross-recon",
    "about": "card-credit vs card-debit residuals net to zero (swap-netting), Feb 6/7/16",
    "side_a": { "recon_ids": ["recon-004"], "measure": "residual", "days": ["2026-02-06","2026-02-07","2026-02-16"] },
    "side_b": { "recon_ids": ["recon-005"], "measure": "residual", "days": ["2026-02-06","2026-02-07","2026-02-16"] },
    "results": [
      { "created_at": "...", "session_id": "session-8", "by_entity": "subA-crosstie",
        "verdict": "MATCHED_WITH_EXPLANATIONS",
        "net": { "2026-02-06": 0.0, "2026-02-07": 0.0, "2026-02-16": 0.0 },
        "nets_to_zero": true }
    ]
  }
  ```
  - ✅ `**checks: []` means exactly one thing — `not_gated`.** Migrated historical rounds
  persisted only the exit name, so projecting them as a bare `[]` made two different facts share
  one shape: *the gate ran and its checks were not recorded* vs *nothing ever entered the harness*.
  They are disambiguated **structurally**, by writing the `migrated` sentinel above rather than an
  empty list. `not_applicable` is already in the `checks[].result` enum, so this needs no schema
  change and **synthesises no passing check** — a fabricated `reexecution: pass` on a round that was
  never re-executed is exactly the invented audit record the numbers-only-from-code rule exists to
  prevent. The invariant, asserted in CI:
  > `exit == "not_gated"` ⟺ `checks == []`
  - ✅ `by_entity` uses the Entity enum; a recon's current **status/phase** lives in
  `recon_plan.json` (case state), not here. A `cross-recon` can itself feed a higher
  `cross-recon`. (Open decision #3 resolved.)
- ✅ **recon_data_report.json** — a deterministic (no-LLM) **directory / index** over
`recon_data` + `recon_plan`, so you can see which recon is which (and its two sides) without
opening the full file. Regenerated on change. One row per recon:
  ```jsonc
  // container: SINGLETON — one file per case, regenerated whole
  { "recons": [
    { "id": "recon-001", "recon_type": "primary-recon", "about": "cash <-> cash book",
      "side_a": { "file": "SS",  "sheet": "Sheet1",          "columns": ["T"], "rows": "9-36" },
      "side_b": { "file": "CIH", "sheet": "CASH COLLECTION", "columns": ["E"], "rows": "8-35" },
      "phase": "tied", "latest_verdict": "MATCHED", "updated_at": "…" }
  ],
    // ✅ Measure coverage — makes the unassigned set a NUMBER rather than a silence, so a column
    //    the catalogue does not cover is visible instead of quietly producing null transactions.
    "measure_coverage": { "money_columns": 5, "with_measure": 5, "unassigned": [] }
  }
  ```
- ✅ **transaction_group.json** (Previously calculations.json — Concern 1) — append-only,
**assembler-based**: a group of transactions + the arithmetic applied → a value. Instead of a
cell-range string it `ref`s the actual **transaction_ids** (stable) plus their column headers,
so you can trace exactly which rows produced the number. Not a two-sided recon (e.g. "sum of
VISA sales"). Produced by a **deterministic calc tool** (Concern 2), never the LLM.
  ```jsonc
  // container: RECORD, one file per id
  {
    "id": "tg-001",
    "measure": "clearing.card.visa",              // what it measures — from file_profiles.columns[]
    "ref": {                                      // WHERE it comes from — parent → child transaction ids
      "transaction_ids": ["3f66dd6b", "a12c9d4e", "…"],   // every contributing row
      "headers": [ { "file": "SS", "sheet": "Sheet1", "column": "AL", "column_header": "VISA" } ]
    },
    "arithmetic_done": ["sum"],                   // arithmetic_operations enum — "sum" only for now (diff = signed sum)
    "value": 17703.1,
    "label": "sum · VISA (SS!Sheet1!AL) · 2026-02",   // assembler-templated, no LLM (see below)
    "created_at": "…",
    "by_entity": "system"
  }
  ```
  **`label` without an LLM:** the **assembler composes it from a template** over the structured
  fields — `"{arithmetic_done} · {column_header or measure} · ({file}!{sheet}!{column}) ·
  {period}"`. Deterministic, searchable, always matches the data. Store the composed string for
  search, or render on demand from the parts.

### Bucket 3 — Case state (evolving; projections over the event log)

- ✅ **recon_plan.json** (Previously coverage_plan.json) — case state. The mutable
projection that governs `recon_data`: one entry per recon carrying its `phase` and a
pointer to the recon it drives (its actions cause new results to be appended there).
  ```jsonc
  // recon_plan — CASE STATE, one entry per planned reconciliation.
  // container: RECORD, one file per id
  {
    "id": "plan-01",
    "recon_id": "recon-001",          // the recon_data entry it governs
    "about": "cash <-> cash book",
    "phase": "tied",                  // phase enum (see Data Struct)
    "created_at": "2026-07-21T...",
    "by_entity": "orchestrator",
    "rationale": null,                // why proposed / waived / …
    "exception": null                 // { days, question_id } when tied_with_open_exception
  }
  ```
  phase ∈ `proposed` `confirmed` `tied` `tied_with_open_exception` `waived`
  `missing_document` `open_exception`.
- ✅ **case_state_working_notes — consolidated reasoning log (your proposal, refined).**
Replaces the separate `hypotheses` + `findings` + narrative `notes` with one typed log.
`note_content` is an **append-only object list** — a hypothesis/question is never "done"
just because findings or an answer exist; you keep appending as reasoning continues. Both
types carry `residual_gap` (continuity quality — what is still unexplained).
  ```jsonc
  // case_state_working_notes — CASE STATE reasoning log.
  // container: LOG (.jsonl), append-only
  {
    "id": "wn-001",
    "created_at": "...",
    "by_entity": "agent-recon",
    "session_id": "session-8",                 // MANDATORY, single (not part of pointed_id)
    "pointed_id": [                            // optional LIST — each item is a Reference { ref_type, ref_id }
      { "ref_type": "recon", "ref_id": "recon-004" },
      { "ref_type": "recon", "ref_id": "recon-005" }
    ],
    "note_type": "hypothesis",                 // hypothesis | user_question
    "note_content": [                          // OBJECT LIST — append more as reasoning continues
      {
        // note_type = hypothesis:
        "hypothesis": "card-swap netting explains equal-and-opposite card divergences",
        "findings":  ["Feb 6/7/16 net to zero across card-credit & card-debit"],
        "residual_gap": "Feb 5/11 still unexplained (RM1,736 / RM2,051 sticking out)"
      }
      // note_type = user_question entry instead — ✅ POINTS at questions:
      // { "question_id": "q-02",     // text + answer live in questions, not here
      //   "interpretation": "apply STRUCTURAL_MISPARSE_RESOLVED to recon-007",
      //   "residual_gap": "E22 resolved; sibling E13 still unverified" }
    ]
  }
  ```
  What dissolves (no overlap):
  - `tie_outcome` → recon_data (Bucket 2); tie status → recon_plan (Bucket 3). ✓
  - standalone `findings` → a finding is evidence *inside* a note, an append-note on case
  data, or a recon result. ✓
  - `residual_correlation` → the netting **computation** is a `primary-recon` result
  (`nets_to_zero`); the leftover is the note's `residual_gap`. Not its own item. ✓
  - profiler data-quality findings (E22 bug) → **append-notes** (`correction` / `general_note`)
  on the case-data artifact. ✓
  - freeform narrative → session memory (`orch_working_notes`), not a note type. ✓
  - ✅ **Ownership rule (who writes which log).** `case_state_working_notes` is **case-scoped and
  shared** — every entity writes here, and it holds knowledge *about the data*. `orch_working_notes`
  (orch memory) is **orch-only and run-scoped** — narrative about the run itself. So: agent-recon
  and the profiler document into `case_state_working_notes`; the orchestrator documents into
  `orch_working_notes`. A hypothesis about the numbers is case knowledge; "why I dispatched task-004"
  is run narrative.
  - ✅ **question double-home resolved** by attach-vs-reference: an append-note is *appended
  to* a data item (`appended_to`); a working-note *points at* items (`pointed_id`). A
  volunteered fact about a specific transaction/date → append-note; a question that is part
  of an investigation → `user_question` working-note. Different relationship, different home.
- ✅ **questions.json** — **canonical record of every question raised.** Added because `q-NN` was
in the Reference table and pointed at by `recon_plan.exception.question_id` and the orchestrator's
`gaps.blocked_on`, but **no artifact stored it** — the id was dangling. This is *not* a third home:
it is the canonical one, and the two existing homes become pointers (see "What changes" below).
  ```jsonc
  // questions — CASE STATE, one entry per question ever raised on this case.
  // container: RECORD, one file per id
  {
    "id": "q-02",
    "created_at": "2026-07-26T...",
    "by_entity": "agent-recon",          // Entity enum — WHO raised it
    "session_id": "session-11",          // where it was raised
    "question": "Is SUMMARY!E22 a real check or a copy-paste bug?",
    "kind": "fact",                      // fact | decision  (a decision needs a choice, not a fact)
    "status": "open",                    // open | answered | withdrawn
    "asked_at": null,                    // null while queued but not yet surfaced to the human
    // ✅ What is held up — References to DURABLE records only. A `gap` ref was removed:
    //    questions is case-scoped and outlives sessions, while a gap lives in the
    //    orch's thread-scoped, round-overwritten state. A later query decomposes into
    //    different gaps, so the pointer would dangle and mean nothing. The recon is the
    //    durable thing a question actually blocks.
    "blocks": [ { "ref_type": "recon", "ref_id": "recon-007" } ],
    "answer": null                       // until answered:
    // "answer": { "text": "copy-paste bug — should reference D12/D20",
    //             "answered_at": "...", "by_entity": "human" }
  }
  ```
  - **Why Bucket 3** — it is not computed from raw (so not B2) and it **mutates as the analysis
  proceeds** (`open` -> `answered`), while outliving any one session (so not B4). A question raised
  in `session-11` can block a recon answered in `session-14`.
  - `by_entity` records **who asked**, so questions from the profiler, agent-recon and the
  orchestrator pool in one place rather than one store per entity. The only query that matters —
  *what is outstanding on this case* — is then a single filtered read, not a union across entities.
  - `withdrawn` mirrors a gap's `abandoned`: a re-plan can make a question moot without it ever
  being answered.
  - `kind: decision` covers "treat this as waived?" — `recon_plan.phase` already has `waived` /
  `tied_with_open_exception`, so decisions are real and need a route.
  **What changes elsewhere** (✅ — consequences of adding this artifact):
  - `case_state_working_notes.note_type = user_question` — keeps `interpretation` / `residual_gap`
  (the *investigative* context) but now carries `question_id` instead of duplicating the text.
  - `append_note_accrued` type `question_queued` — carries `question_id` instead of the text; its
  job stays *attachment* (which data item the question is about).
  - `recon_plan.exception.question_id` — unchanged; it was already a pointer, and now it resolves.
  - The attach-vs-reference distinction from Open decision #5 is **preserved**: append-note = attached
  to a data item, working-note = points at an investigation. Only the duplicated *text* goes away.

### Bucket 4 — Session memory (`sessions/session-<n>/`)

- ✅ `**turns.jsonl` — unified inbound log.** Fold `inbox.jsonl` into it: every inbound thing
(user message, assistant message, button/plan event) is a turn with a `type` discriminator.
**Remove `inbox.jsonl`** (it overlapped). Orchestrator triggers on unhandled turns.
  ```jsonc
  // container: LOG (.jsonl), append-only. All three types share the common fields.
  {
    "turn_id": "turn-042",
    "created_at": "…",
    "type": "user",                     // user | assistant | event
    "by_entity": "human",               // human | orchestrator | intent-classifier
    // ✅ CLAIM MARKER — the thing three docs already depend on and no shape listed.
    //    Not a bool: `reAct.md` describes unhandled rows as a work queue ANY worker can pick
    //    up, and two workers both read `false`. Holding the THREAD ID makes claiming a
    //    compare-and-set, and the thread id is already the thread key (`answers_turn`).
    //    Set at CLOSE-OUT, not at start — a crash then costs a resume, not a dropped query.
    "handled_by": null,                 // turn-id of the thread that claimed it, or null
    "handled_at": null,

    // type = "user":
    "text": "…",
    "answers_question": null            // "q-02" when it arrived via the `answer` command,
                                        //   which binds to a named q-id and bypasses the
                                        //   classifier. Without this the binding is lost on disk.

    // type = "assistant"  -> "reply_id": { "ref_type": "reply", "ref_id": "reply-001" }
    //    A REFERENCE, never the prose (references-not-payloads). This turn is what lets the
    //    NEXT query's chat_compaction see the answer, and compaction is a projection over this
    //    log — so it resolves the id rather than copying a figure forward.
    // type = "event"      -> "event": "plan_accept" | "user_answer", "payload": { … }
    //    Event names are the human actions already listed in the Entity table.
  }
  ```
- ✅ `**input.json` — omitted (deleted).** Was a brittle hardcoded `{tender_totals}` snapshot,
never read back. Case data is continuous; the useful bit — the tender-total orientation — is
**recomputed on demand and injected into the orchestrator's initial context**, not persisted.
Raw input *files* stay in Bucket 1 — unrelated.
- ✅ **chat_compaction.json** — the compacted conversation, structured into buckets rather than
prose. A **read-time projection over `turns.jsonl`**, re-derived from the raw log and never from the
previous compaction (recursive summaries cascade: each pass discards a little more, and the loss is
invisible). Lives here because it is scoped to one conversation and is useful to any consumer of it,
not only the orchestrator.
  ```jsonc
  {
    "compaction_id": "comp-003",
    "created_at": "…",
    "covers_turns": ["turn-001", "turn-039"],   // turn-040+ stay verbatim
    "decisions":        [ "user confirmed Feb 5 was a fire-drill day" ],
    "open_questions":   [ { "ref_type": "question", "ref_id": "q-02" } ],
    "user_constraints": [ "report in RM, not USD" ],
    // ✅ Values are RE-RESOLVED at regeneration, not copied forward out of the turn text.
    //    The id is already here; use it. Compaction is a view, so it MAY carry the number
    //    (it saves the orch a fetch when orienting) — but it is re-derived from turns.jsonl,
    //    not from the fact's home, so copying forward means a corrected tg-001 leaves this
    //    asserting the old figure forever. Resolve through the registry (assembler.md § 1).
    "facts":            [ "VISA Feb total = 17703.1 (tg-001)" ],
    "next_step":        "reconcile the card family"
  }
  ```
  Structured buckets, not prose: prose erases the provenance that lets an agent revisit its own
  reasoning, and drops exact ids/numbers whose importance only shows up later.
- ✅ `**session_metadata.json`** (Previously session.json) — slim manifest for the frontend
(conversation listing). State fields (`plan_status`, `pending_questions`, `confirmed`,
`budgets`, `wake_count`) are gone — they're case/orch state now.
  ```jsonc
  {
    "session_id": "session-12",
    "created_at": "...",
    "case_id": "chua-a-2026-02",
    "title": "Feb card-family variance",
    "phase": "active-last-24-hr",  // active-last-24-hr | inactive | deleted (never hard-deleted)
    "user_id": "usr-001"           // WHOSE conversation — see below. null for a harness run
  }
  ```
  ✅ `**user_id` lives here, and nowhere below it.** An organization has several users, so
  every record has to stay attributable — but a session is *one* conversation with *one*
  human, and anything scoped to a session already carries the `session_id` that names them.
  Repeating the user on those rows stores one fact twice, in two places nothing keeps in
  step. So the session holds it, and its dependents resolve through it.

  **The eight artifacts that therefore do NOT carry a user id** (each one carries
  `session_id` instead): `turns` · `recon_agent_submitTo_orch` · `llm_calls` ·
  `software_improvements` (session-scoped, B4/B5) · `questions` ·
  `case_state_working_notes` (session-stamped, B3) · `append_note_accrued` ·
  `recon_data.results[]` (session-stamped, B2).

  Everything **without** a `session_id` keeps its own user id beside `by_entity`, because
  there is no session to resolve through: `case_metadata` · `client_metadata` /
  `organization_metadata` · `file_profiles` · `recon_data` (the definition) · `recon_plan` ·
  `transaction_group` · `defects` · `orch_submitTo_user`, and the p1/p2a2 stage artifacts.

  `**null` is a real value here**, not a gap to backfill: a session the harness opens for a
  background run has nobody at the keyboard.

  ⚠️ The equivalence holds only while a session has one human. A shared or handed-over
  conversation would make every row in it read as the session's owner — that is when the
  per-row field comes back.
- ✅ **orch_state.json** (A1) + **orch_state_accrued.json** (A2) — the orchestrator's own state.
Shapes and ownership are defined in `orch-memory.md` § A and **not restated here**; they are listed in
this bucket because three `ref_type`s resolve into them — `gap` (`orch_plan[]`), `objective`
(`goal.objectives[]`) and `task` (`tasks[]`). A1 is the current snapshot, overwritten each round; A2 is
the append-only per-round log and the source A1 folds from (`M-15`). Scoped to a **query thread**, so a
Reference from case-scoped data into A1 only stays resolvable via A2 or the fold.
- ✅ **recon_agent_submitTo_orch.json** — **agent-recon's output**, and the upward half of the
orch↔agent-recon boundary. Written once at SUBMIT, append-only, immutable. The orch reads it; the
**write itself is what wakes the orch** (`reAct.md` § 2.1 — database-first applies upward too).
  ```jsonc
  // container: RECORD, one file per task_id
  {
    "task_id": "task-001",                 // the Reference — `task` is already a ref_type
    "created_at": "…",
    "by_entity": "agent-recon-001",        // Entity enum + instance
    "session_id": "session-12",

    "gate": {                              // the agent-recon-gate. CODE, never an LLM
      "passed": false,
      "checks": [ { "check": "all_requested_returned", "result": "fail",
                    "errors": [ "recon-007 returned INVALID_OUTCOME" ] } ]
    },

    "produced": [                          // ASSEMBLED BY CODE — never LLM-written
      { "ref_type": "recon",        "ref_id": "recon-004" },
      { "ref_type": "recon",        "ref_id": "recon-005" },
      { "ref_type": "question",     "ref_id": "q-02"      },
      { "ref_type": "working-note", "ref_id": "wn-013"    },
      { "ref_type": "defect",       "ref_id": "def-002"   }
    ]
  }
  ```
  **Mirrors `orch_submitTo_user` (B6), minus the two things the orch does not need:**

  |                   | `orch_submitTo_user` (orch → user)       | `recon_agent_submitTo_orch` (agent-recon → orch)                                          |
  | ----------------- | ---------------------------------------- | ----------------------------------------------------------------------------------------- |
  | prose             | ✅ `reply`, LLM-authored                  | ❌ none — `reAct.md` § 12.1: *"a record plus an id"*; `R-22`: thoughts do not cross layers |
  | references        | ✅ `references[]`                         | ✅ `produced[]` — same rule, code-assembled                                                |
  | expanded payloads | ✅ `orch_submitTo_user_assembler_details` | ❌ none — see below                                                                        |

  - **Why no `_assembler_details`** (`assembler.md` `R-54`): the **user cannot fetch**, so their
  references must be PUSHed with payloads attached. The **orch can** — it is an LLM loop with read
  tools and a budget — so it PULLs whatever it needs from `produced[]`. Same reference list, opposite
  binding mode, decided by what sits on the receiving end.
  - `**produced[]` is derived by observation, not by asking the model.** It is every record the task's
  tools wrote — `recon_data` entries appended, questions opened, notes promoted, defects raised. That
  is what makes *"never LLM-written"* enforceable rather than aspirational, exactly as with
  `orch_submitTo_user.references`.
  - `**gate` lives here, not on `orch_state.tasks[]`.** The `agent-recon-gate` judges a **task**, and
  this is the task's record of completion. Putting it in `orch_state` would have agent-recon writing an
  artifact the orch owns (`orch-memory.md` A1).
  - The orch does not need a summary: the `findings_log` slice already carries headlines for everything
  that landed, and `R-24` makes `produced[]` an **index** it can pull behind.

### Bucket 5 — Audit trail (`sessions/session-<n>/audit/`)

- ✅ `**llm_calls.json`** — raw LLM-call log (every request / response). The one audit artifact
**not reconstructable** from the other buckets — keep it.
  ```jsonc
  // container: LOG (.jsonl), append-only. The MINIMUM contract — the producer already exists
  // (`llm_client` is the only wrapper), so this pins what may be relied on, nothing more.
  {
    "created_at": "…", "by_entity": "intent-classifier", "session_id": "session-12",
    // ✅ CORRELATION KEY. `runs/` holds the assembled context UPSTREAM of the call and this
    //    holds the call; without a shared key the two cannot be lined up, which is the exact
    //    debugging job `runs/` exists for.
    "thread": "turn-042", "round": 3, "phase": "THINK",
    "model": "…", "request": { }, "response": { }, "usage": { }, "latency_ms": 0
  }
  ```
  ✅ **Enforced by a schema test, not the closure test.** No `ref_type` resolves into this file, so
  reference closure (`assembler.md` `R-53`) can never reach it — assert the required keys on every
  row instead. That is also what makes the assertions that already read this file rest on something.
- ✅ `**software_improvements.json`** — append-only meta-log where any entity recommends new
fields / json-shape changes as it works. Append new items; never edit existing ones.
  ```jsonc
  // container: LOG (.jsonl), append-only
  {
    "improvement_id": "imp-001",
    "created_at": "…",
    "by_entity": "agent-recon",        // Entity enum
    "session_id": "session-8",
    "other_involved_id": [             // related References
      { "ref_type": "transaction", "ref_id": "3f66dd6b" },
      { "ref_type": "working-note", "ref_id": "wn-004" }
    ],
    "message": "recon_data results should carry a `unit` field for non-daily grains"
  }
  ```
- ✅ **No separate audit event log** (your call — agreed). Every record in every bucket already
carries `created_at` + `by_entity` and is append-only / immutable — that IS the contemporaneous
audit record, and the codebase already enforces the strict rule (numbers only from code —
`agent_recon.py:170`, `suba_tie_ai.py:9`). A chronological "who did what when" trail is
therefore a **derived view** over those timestamps, generated on demand (like
`recon_data_report`), not a stored source of truth. The old `audit.jsonl` was useless because
it was a *separate* state dump; `audit_findings` likewise → derive it, don't store it.

### Bucket 6 — Deliverables (`client/audit/`)

Human-facing outputs, per-case. `exports/` folder **deleted**; `audit_findings` **merged into
Bucket 5's `audit.json`**. Two files:

- ✅ `**defects.json**` (Previously `bugs.json`) — data-quality defects surfaced (E22-style),
projected from profiler findings + `correction` append-notes.
  ```jsonc
  // container: RECORD, one file per id
  {
    "id": "def-002",
    "created_at": "…",
    "by_entity": "system",                            // who PROJECTED it — provenance is derived_from
    "defect_class": "suspect_cross_period_formula",   // enum, seeded from what profiler_scan emits
    "appears_at": [ { "ref_type": "cell", "ref_id": "file-001!SUMMARY!E22" } ],
    "message": "hardcoded value where a formula is expected",
    "empirical_evidence": [ "E22 = '=D5-D21'" ],      // same field name as append_note — not a new one
    "derived_from": [ { "ref_type": "append-note", "ref_id": "note-004" } ]
  }
  ```
  - ✅ **No `status` field.** This bucket is *"a projection regenerated from the buckets"* and
  `reAct.md` `R-15` makes a defect **output, not state** — it blocks nothing. A projection is
  regenerated, never statused, and never hand-edited.
  - ✅ **One origin, so the projection stays total.** Where the orch flags something with no
  upstream note, CLOSE-OUT writes the **append-note first** and then projects the defect — rather
  than hand-writing a defect record directly, which would give the artifact two origins and leave a
  projection that cannot be regenerated. (The ordering constraint is unchanged: the record must
  exist before `assemble` runs, or the reference it cites will not resolve.)
  - `appears_at` depends on `file_id` being minted (B2) before a `cell` ref can be constructed; it
  can ship on `column` / `file` locators meanwhile.
- ✅ `**orch_submitTo_user.json`** (Previously `case_summary.json`) — the final answer to a query.
Orch drafts (`orch` state `synthesis.draft_reply`) → critic checks → the finalized answer
lands here. **Two-part** (prose + assembled refs):
  ```jsonc
  // container: RECORD, one file per id
  {
    "reply_id": "reply-001",
    "created_at": "…",
    "answers_turn": "turn-042",       // the query it answers (→ turns)
    "reply": "markdown prose — concise, query-adaptive (LLM-authored, already critic-passed)",
    "references": [                    // ASSEMBLED from buckets (not LLM-invented) — anti-hallucination
      { "ref_type": "recon", "ref_id": "recon-004" },
      { "ref_type": "defect", "ref_id": "def-002" }
    ]
  }
  ```
  No `critic_checked` flag — the assembler only runs *after* the critic passes (it's a fixed
  pipeline stage), so the flag is moot. Advice: `reply` is a **prose string** (queries vary too
  much to over-structure), but `references[]` are **assembled deterministically** from what
  changed in the buckets this turn — never written by the LLM. Standard split (Anthropic/xAI-style
  citations: prose + a structured "all sources" list); prevents citation hallucination. Because
  the system is Cursor-like — it edits the workspace (Buckets 1–3) and the user inspects it
  directly — the prose should **summarize + deep-link**, not reproduce bucket data.
- ✅ **orch_submitTo_user_assembler_details.json** — the expanded data behind a reply's `references`,
so the frontend renders evidence widgets and every claim is traceable. One block per assembled
item, tagged by `kind`, covering all query shapes:
  ```jsonc
  {
    "reply_id": "reply-001",
    "assembled": [
      // 1 — Reconciliation (user asked to reconcile / check a tie)
      { "kind": "reconciliation", "ref": { "ref_type": "recon", "ref_id": "recon-004" },
        "data": { "about": "card-credit <-> MBB!L", "recon_type": "primary-recon",
                  "phase": "tied_with_open_exception",
                  "latest": { "verdict": "MATCHED_WITH_EXPLANATIONS", "matched": "25/28",
                              "lhs_sum": 27993.8, "rhs_sum": 29678.2,
                              "residuals": [ { "day": "2026-02-05", "diff": -521.0 } ],
                              "explained": [ { "day": "2026-02-06",
                                               "by": { "ref_type": "working-note", "ref_id": "wn-001" } } ] } },
        "source": "recon_data.json / recon_data_report.json" },

      // 2 — File explanation (user wanted an explanation about a file)
      { "kind": "file_explanation", "ref": { "ref_type": "file", "ref_id": "SS" },
        "data": { "file": "chua-a-Sales-Summary-Feb'26.xlsx", "sheets": ["Sheet1"],
                  "money_columns": ["T", "R", "AL"], "anomaly_notes": [ "…" ],
                  "append_notes": [ { "append_note_id": "note-003", "type": "correction", "message": "…" } ] },
        "source": "file_profiles/ + append_note_accrued.json" },

      // 3 — Transaction (user asked about a specific transaction)
      { "kind": "transaction", "ref": { "ref_type": "transaction", "ref_id": "3f66dd6b" },
        "data": { "value": 30, "source_cell": "C9", "measure": "clearing.cash",
                  "dims": { "period": "2026-02-01", "outlet": "PAV" },
                  "append_notes": [ { "append_note_id": "note-007", "type": "user_input",
                                     "message": "client: fire-drill day, low takings" } ] },
        "source": "case_all_transactions.json + append_note_accrued.json" },

      // 4 — Calculation (user asked for a sum / amount)
      { "kind": "calculation", "ref": { "ref_type": "transaction_group", "ref_id": "tg-001" },
        "data": { "label": "sum · VISA (SS!Sheet1!AL) · 2026-02", "value": 17703.1,
                  "arithmetic_done": ["sum"], "transaction_ids": ["3f66dd6b", "…"] },
        "source": "transaction_group.json" },

      // 5 — Hypothesis / variance explanation
      { "kind": "hypothesis", "ref": { "ref_type": "working-note", "ref_id": "wn-001" },
        "data": { "hypothesis": "card-swap netting explains equal-and-opposite divergences",
                  "findings": [ "Feb 6/7/16 net to zero across card-credit & card-debit" ],
                  "residual_gap": "Feb 5/11 unexplained (RM1,736 / RM2,051)" },
        "source": "case_state_working_notes" },

      // 6 — Question / answer
      { "kind": "user_question", "ref": { "ref_type": "working-note", "ref_id": "wn-014" },
        "data": { "question": "Is SUMMARY!E22 a real check or a copy-paste bug?",
                  "user_answer": "copy-paste bug — should reference D12/D20",
                  "interpretation": "apply STRUCTURAL_MISPARSE_RESOLVED to recon-007" },
        "source": "case_state_working_notes" },

      // 7 — Defect (a reply flagged something worth reporting)
      { "kind": "defect", "ref": { "ref_type": "defect", "ref_id": "def-002" },
        "data": { "defect_class": "suspect_cross_period_formula",
                  "message": "hardcoded value where a formula is expected",
                  "empirical_evidence": [ "E22 = '=D5-D21'" ],
                  "appears_at": [ { "ref_type": "cell", "ref_id": "file-001!SUMMARY!E22" } ] },
        "source": "defects.json + append_note_accrued.json" }
    ]
  }
  ```
  `kind` enum: `reconciliation` · `file_explanation` · `transaction` · `calculation` ·
  `hypothesis` · `user_question` · `defect` (extend as new query shapes appear).
  ✅ **`defect` was missing while this doc's own `orch_submitTo_user` example cited one.** A reply
  may reference a defect, every reference must resolve **and** be expanded into a block, and there
  was no block shape for this one — the same class of failure as the `q-NN` dangling id: one side of
  the pair existed, the other did not. The enum row is today's instance; **the fix is the test**,
  run in CI beside `assembler.md` `R-53`'s closure test:
  > every `ref_type` that can appear in `orch_submitTo_user.references[]` has an assembler `kind`
  Run it and it also settles whether `question` needs a kind of its own — today `user_question`
  points at a **working-note**, not a question.
- (review-status workflow → case state, Bucket 3; deferred.)

### Outside the buckets (standalone)

- `**input/registry/*` + `input/tie_catalogue/*`** — versioned *source* config that
`case_metadata.json` snapshots (Bucket 2). Kept as-is.

### Open decisions (resolve before build)

1. ✅ **RESOLVED — Case data is continuous.** No per-session forking; sessions reference
  canonical case data (`input.json` becomes a pointer, not a copy).
2. ✅ **RESOLVED — recon_data.json (Previously ties.json).** Consolidates `ties.jsonl` +
  `work/tie/*.json`; `cycles.jsonl` stays. Per-result payload resolved: `verdict` (enum) +
   `matched` + sums + `residuals`; grids optional.
3. ✅ **RESOLVED — cross-recon stays in `recon_data.json*`* via `recon_type`
  (`primary-recon` = sheet sides, `cross-recon` = recon_id sides).
4. ✅ **RESOLVED — transactions carry `transaction_id`** (+ `note` / `edit_log` fields).
5. ✅ **RESOLVED — case_state_working_notes** — 2 note types; `note_content` append-only list
  with `residual_gap`; `pointed_id` list; question double-home resolved (attach vs reference);
   names split (`orch_working_notes` / `case_state_working_notes`).
6. ✅ **RESOLVED — deliverables are their own bucket.** `client/audit/`* became Bucket 6
  (Deliverables); the audit trail lives in Bucket 5. No longer an open question.
7. ✅ **RESOLVED — the three principles are adopted** (in practice, throughout):
  (a) **event-sourcing** — append-only sources (`recon_data`, `case_state_working_notes`) are the
   truth; `recon_plan.phase`, `recon_data_report`, and the (derived) audit trail are projections
   (no `findings.jsonl` — it dissolved into `case_state_working_notes`);
   (b) **canonical data + separate append-note layer** — the append-note pattern (Bucket 2);
   (c) **knowledge model** folded into `case_metadata` (registry + catalogue) + `client_metadata`.

---

## Data Struct

Canonical terms shared across this doc — reference these instead of redefining inline.
(Proposed set; confirm / trim.)

### Entity

The actors that produce data, events, or append-notes. The `by_entity` field (everywhere)
draws from this enum. Instances append a number where more than one can exist
(`agent-recon-001`); singletons-per-turn don't need one.


| Entity              | Layer / role                                                                          | Instance id?        |
| ------------------- | ------------------------------------------------------------------------------------- | ------------------- |
| `intent-classifier` | router above the orchestrator — chat vs orchestrator                                  | no                  |
| `chat`              | non-project branch — toolless chat agent                                              | no                  |
| `orchestrator`      | layer 1 — whole-query goal owner; quarantined from raw data                           | no                  |
| `agent-recon`       | layer 2 — one scoped sub-goal; recursive mini-lead                                    | `agent-recon-NNN`   |
| `subA-recon`        | typed leaf tool — numeric diagnostician; sole raw-CellStore path                      | `subA-recon-NNN`    |
| `subA-crosstie`     | typed leaf tool — cross-family escalation (`suba_crosstie.py`)                        | `subA-crosstie-NNN` |
| `critic`            | verify phase — refute-it pass before submit                                           | no                  |
| `human`             | the user — answers, approvals (`user_answer`, `plan_accept`)                          | no                  |
| `system`            | deterministic code — `net_residuals`, `goal_met`, harness (non-LLM emitters)          | no                  |
| `profiler`          | p1/p2 pipeline — `build_profiles` / `profiler_scan`; emits case data + `finding` rows | no                  |


✅ CONFIRMED as specified: `system` and `profiler` are first-class entities, and `critic` is its
own entity. (Previously open: whether `system`/`profiler` were merely a
`source` string), and whether `critic` is its own entity or a mode of the orchestrator.

### Reference

The canonical way any json points at something elsewhere: a `{ ref_type, ref_id }` pair. Used
by working-notes `pointed_id`, `orch_submitTo_user.references`, `software_improvements.other_involved_id`,
append-note `appended_to`, and assembler-details `ref`.

**This table defines what a Reference *is*; `assembler.md` defines how one is *resolved*.** The two
are kept closed over each other: every row here must have a registered resolver, and every id prefix
in use must have a row here (`assembler.md` § 1).


| ref_type               | ref_id format                                |
| ---------------------- | -------------------------------------------- |
| `recon`                | `recon-NNN` / `recon-xNN`                    |
| `recon-plan`           | `plan-NN`                                    |
| `transaction`          | 8-char hash (`3f66dd6b`)                     |
| `transaction-group`    | `tg-NNN`                                     |
| `working-note`         | `wn-NNN`                                     |
| `append-note`          | `note-NNN`                                   |
| `defect`               | `def-NNN`                                    |
| `file`                 | `file-NNN` (key `SS` is a label)             |
| `column`               | `file_id!sheet!col` (`file-001!Sheet1!AL`)   |
| `cell`                 | `file_id!sheet!addr` (`file-001!Sheet1!T14`) |
| `objective`            | `obj-NN`                                     |
| `gap`                  | `gap-NN`                                     |
| `task`                 | `task-NNN`                                   |
| `question`             | `q-NN`                                       |
| `turn`                 | `turn-NNN`                                   |
| `reply`                | `reply-NNN`                                  |
| `software-improvement` | `imp-NNN`                                    |
| `case`                 | case_id (`chua-a-2026-02`)                   |


✅ **Tags — same `{ref_type, ref_id}` shape, but they are typed *values*, not records.** There is
nothing to fetch: the id **is** the value. They are exempt from `assembler.md` `R-53`'s closure test,
which asserts that every *Reference* has a resolver.


| tag type  | value format                        |
| --------- | ----------------------------------- |
| `date`    | ISO date (`2026-02-05`)             |
| `tender`  | tender name (`VISA`)                |
| `measure` | measure path (`clearing.card.visa`) |


Extend as new artifacts appear.

✅ **This table is the authority; ids in code that are not here are migration debt, not missing rows.**
`tie-NNN` and `hyp-`* were briefly added and then removed — both are pre-`database.md` ids with no
place in this architecture:


| Legacy id (code)       | Legacy home                      | Canonical here                                                                     |
| ---------------------- | -------------------------------- | ---------------------------------------------------------------------------------- |
| `tie-NNN` / `xtie-NNN` | `TIE_CATALOG`, `work/tie/*.json` | `recon` — `recon-NNN` / `recon-xNN` (B2 `recon_data`, which *replaces* both)       |
| `hyp-<slug>`           | `hypotheses.jsonl`               | `working-note` — `wn-NNN` (B3 `case_state_working_notes`, `note_type: hypothesis`) |


The direction matters: a code id with no row here means **the code has not migrated**, and the fix is
the migration, never a new row. Adding rows to accommodate legacy ids would cement the old
architecture into the new mechanism — see `assembler.md` § 1.

### Append-note

✅ **One name only: `append_note`.** This was previously called both "Annotation" (the concept)
and `append_note` (the fields) — two names for one thing. The record name wins, so fields read
consistently: `append_note_id`, `append_note_accrued.json`, `append_note.type`, `with_append_note`.

Append-only note attached to immutable case data (see Case, Bucket 2). Never mutate the
thing it points at; append one of these. **Dual storage:** (1) inline — an `append_note`
field on the data item itself (a list of these, or `null`); (2) case-wide — a single
`append_note_accrued.json` pooling every note for the case (which is why `appended_to` is required:
it's the anchor back to what the note is about).

```jsonc
{
  "append_note_id": "note-001",        // stable — referenceable, status-flippable   [essential]
  "created_at": "2026-07-26T...",      // when added                                 [essential]
  "by_entity": "human",                // Entity enum (human when it's user-supplied) [essential]
  "session_id": "session-12",          // which conversation added it                [essential]
  "appended_to": [                     // LIST of References — what the note is attached to   [essential]
    { "ref_type": "transaction", "ref_id": "3f66dd6b" }
  ],
  "type": "user_input",                // question_queued | user_input | correction | general_note  [essential]
  "message": "client says Feb 5 was a fire-drill day; takings ran low",
  "empirical_evidence": [              // what you actually FOUND that justifies the note  [essential]
    "client statement (2026-07-26 chat); corroborated by SS!T13 = 65.80, below the daily mean"
  ],
  "status": "current"                  // current | superseded-or-inaccurate         [essential]
}
```

> `**empirical_evidence` rule (important).** Every entry must be **empirically grounded** —
> a concrete thing observed in the data (a cell value, a sum, a document fact, a dated client
> statement). It must NOT be derived reasoning or inference whose basis isn't itself shown.
> If you can't point at what you saw, it doesn't belong here.

**Where an `appended_to` ref attaches** (by its `ref_type`; inline on that json + the case-wide
`append_note_accrued.json` pool):


| `ref_type`                 | inline home                                                                    |
| -------------------------- | ------------------------------------------------------------------------------ |
| `file` / `column` / `cell` | `file_profiles/<file_id>.json`                                                 |
| `transaction`              | `case_all_transactions.json` (record has `transaction_id` + `note`/`edit_log`) |
| `tender`                   | the tender's column in its `file_profile`                                      |
| `recon`                    | `recon_data.json` entry                                                        |
| `date`                     | *no host* — pool only (`append_note_accrued.json`)                             |
| `case`                     | `case_metadata.json`                                                           |


User-supplied context (about a file / date / transaction / payment method) is exactly an
append-note — mostly attaching to case data derived; `date`/`case` ones live only in the pool.

### Shared enums & naming

Defined once here; referenced everywhere else.

- **naming** — timestamps use `created_at` (never `ts`); entity attribution uses
`by_entity` from the Entity enum (never `updated_by` / `added_by`). Current disk uses
`ts` / `updated_by`; standardize on the new names.
- **id prefixes** — `obj-` objectives · `gap-` gaps · `task-` tasks · `recon-` recons · `file-` files ·
`wn-` case-state working-notes · `note-` append-notes (`append_note_id`) · `tg-` transaction
groups · `imp-` software improvements · `q-` questions · `turn-` turns · `reply-` user replies ·
`transaction_id` = 8-char hash (`3f66dd6b`)
- **verdict** (recon result) — `MATCHED` · `GENUINE_VARIANCE` · `MATCHED_WITH_EXPLANATIONS`
· `LABEL_MISMATCH_RESOLVED` · `STRUCTURAL_MISPARSE_RESOLVED` · `TAXONOMY_GAP` · `PARKED`
· `BUDGET_EXHAUSTED` · `INVALID_OUTCOME`
- **phase** (recon_plan entry) — `proposed` · `confirmed` · `tied` ·
`tied_with_open_exception` · `waived` · `missing_document` · `open_exception`
- **append_note.type** — `question_queued` (queued, not yet asked — ✅ carries `question_id`, not
the text) · `user_input` (a queued question once answered, or volunteered user info) · `correction`
· `general_note`
- **append_note.status** — `current` · `superseded-or-inaccurate`
- **recon_type** (recon_data entry) — `primary-recon` (sides point to sheets) · `cross-recon`
(sides point to other recon_ids)
- **case_state_working_notes.note_type** — `hypothesis` · `user_question`
- ✅ **question.kind** — `fact` · `decision`
- ✅ **question.status** — `open` · `answered` · `withdrawn`
- **session.phase** (session_metadata) — `active-last-24-hr` · `inactive` · `deleted`
(we never hard-delete — mark as `deleted`)
- ✅ **turn.type** (turns) — `user` · `assistant` · `event`
- ✅ **turn.event** (`type: event` only) — `plan_accept` · `user_answer` (the human actions already
named in the Entity table)
- ✅ **defect_class** (defects) — seeded from what `profiler_scan` already emits, e.g.
`suspect_cross_period_formula`. Extend as the profiler gains classes; it is the profiler's
vocabulary, not a second one
- ✅ **checks[].result** (any gate) — `pass` · `fail` · `skipped` · `not_applicable`. A **migrated**
historical round writes `{check: "migrated", result: "not_applicable"}`, never a bare `[]`, so that
`checks == []` means `exit == "not_gated"` and nothing else
- **arithmetic_operations** (transaction_group.arithmetic_done) — `sum` only for now (a `diff`
is just a signed `sum`); extensible later (e.g. tax). Keep to `sum`.
- ✅ `ref_type` / `ref_id` values are enumerated in the **Reference** table above (this resolves
the earlier `pointed_id` id-type TODO).

