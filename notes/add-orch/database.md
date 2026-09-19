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


| Bucket                     | Files                                                                                                                                                                                                                                                                                   | Belongs here when… (placement test)                                                                                         |
| -------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------- |
| **1 — Case data: raw**     | the 4 workbooks (`input/`)                                                                                                                                                                                                                                                              | it's an original source file; the system never writes it                                                                    |
| **2 — Case data: derived** | `case_metadata` · `client_metadata` · `file_profiles/` · `case_all_transactions` · `file_relationship` · `file_relationship_report` · `file_relationship_run_rows` · `file_relationship_run_combinations` · `recon_data` · `rejected_pairs` · `append_note_accrued` | it's a **fact computed from raw**, immutable / append-only, recomputable; never edited in place                             |
| **3 — Case state**         | `recon_plan` · `case_state_working_notes` · `questions`                                                                                                                                                                                                                                 | it's **evolving reasoning or status** that changes as the analysis proceeds (a projection, or an append-only reasoning log) |
| **4 — Session memory**     | `turns` · `session_metadata` · `session_stop_requests` · `chat_compaction` · `recon_agent_submitTo_orch` · `orch_state` · `orch_state_accrued`                                                                                                                                                                    | it's scoped to **this conversation** and irrelevant outside it                                                              |
| **5 — Audit trail**        | `llm_calls` · `orch_trace` · `software_improvements`                                                                                                                                                                                                                                    | a **raw trace / meta-log not reconstructable** from the other buckets                                                       |
| **6 — Deliverables**       | `defects` · `orch_submitTo_user` · `orch_submitTo_user_assembler_details`                                                                                                                                                                                                               | it's a **human-facing output**, a projection regenerated from the buckets (read-only downstream)                            |
| **Outside**                | `input/registry` · `input/tie_catalogue`                                                                                                                                                                                                                                                | it's standalone / config, not case-scoped                                                                                   |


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
- **Source vs projection** — append-only sources are truth (`file_relationship.runs`,
`case_state_working_notes`); anything regenerated (`file_relationship_report`, deliverables, the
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
`case_state_working_notes`, confirmed relationships in `file_relationship` / `recon_plan`).
  ```jsonc
  { "client_id": "chua-a", "updated_at": "…" }
  ```
  (Cross-case hint inheritance stays deferred — see Future item #1, workspace-aware planning.)
- ✅ **file_profiles/** (Previously profiles/) — canonical, one profile per file, lives here.
🚩 **Files are artifacts and carry a stable `file_id`.** Until now a file was identified by
its mnemonic key (`SS`, `SPA`, `CIH`, `CCR`), which is a *label*, not an identity. That breaks in
one specific and important way: if a client re-sends a corrected workbook, the new file inherits
the same key — and **every historical `file_relationship` result silently starts referring to a different
file.** Without a stable id there is no way to say which version of the workbook a reconciliation
actually ran against, which is why `file_relationship.lhs` / `rhs` hold `file_id`, never the key. That is an audit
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
  - ✅ **A transaction is one source row** — one data row of one sheet, with every column in it.
  Matching needs the whole row: the amount, the date and the name sit in different columns of the
  same row. Keys: `transaction_id`, `file_id`, `sheet`, `source_row` (the row number in the sheet),
  `columns` (`{ "<header>": value }`, every cell of the row as read — number, date or text),
  `note`, `edit_log`, `created_at`, `updated_at`. A blank header is keyed by its column letter; a
  repeated header by `"<header> (<column letter>)"`. Which column is the amount, the date or the name
  is not stored here — the relationship's params map it (`recon-crux.md` Phase 0, `columns`).
  Indexed on `(case_id, file_id)` for the unmatched query.
- ✅ **file_relationship.json** — case data. **One entry per relationship: which files are reconciled
against which.** The definition is immutable once written; `runs` is an append-only log, one
entry per run. Its phase lives in `recon_plan` (Bucket 3). **Written at approval**, by code, from the
`recon_plan` proposal — nothing exists here before the user approves. Replaces the definition half of the old
`recon_data`. Cross-recon is dropped — a relationship's sides are always files.
Keys:
  - `id` — `relationship-001`
  - `relationship_type` — `value`: which pipeline reconciles it (`recon-crux.md`). The order pipeline is
  archived (`archive/batcherMatcherOrder.md`)
  - The human description (`about`) lives on `recon_plan`, which exists before and after approval.
  - `lhs`, `rhs` — lists of `{ file_id, sheets[] }`. A list, so one side can be many files (a bank
  statement against many receipts). Always `file_id`, never the mnemonic key.
  - `params` — the Phase 0 block from `recon-crux.md`, as approved, including `columns` (which column
  is each field, per file) and `batch-size`.
  - `created_at`, `by_entity`, `by_user_id`
  - `runs[]` — append-only, one per run: `run` (int), `created_at`, `session_id`, `by_entity`,
  `batches` (0 until Phase 3 starts), `gate` (below, null while the run is going),
  `partial_call_log` (only when a budget cap was hit). It records what happened to
  the run — a run that hits a budget cap can write zero matches, and this is the only record of it.
  - The period in play is the case's period. A relationship has no scope of its own.
  - ✅ `**verdict` is computed, not stored.** From the latest run's `gate.exit` and the relationship's
  live `recon_data` entries (`reAct.md` § 9.7). Stored, it would be a second copy of the matches, and
  stale the moment a user accepts a pending review.
  - `**exit` / `exit_code` enum** — how the worker left the harness. Defined here because it is a
  **stored field**; `harness._EXIT_NAMES` implements it.

    | code | `exit`                      | Meaning                                                                                                                |
    | ---- | --------------------------- | ---------------------------------------------------------------------------------------------------------------------- |
    | 1    | `accepted`                  | gate passed — the outcome stands                                                                                       |
    | 2    | `forced_invalid_outcome`    | the outcome broke the `Outcome` contract → `INVALID_OUTCOME`; fails up to the orch, no local retry (`reAct.md` `R-45`) |
    | 3    | `parked`                    | needs a human before it can continue → becomes a `questions.json` entry                                                |
    | 4    | `forced_budget_exhausted`   | hit the tool-call cap; fails up to the orch (`reAct.md` `R-45`), carrying `partial_call_log`                           |
    | 5    | `turn_cap_budget_exhausted` | hit the turn cap — same route as 4                                                                                     |
    | —    | `not_gated`                 | produced by deterministic code, never entered the harness. Nothing for a gate to verify                                |

    ✅ **6 · `wall_clock_timeout` is deliberately absent.** The two budget caps already bound a
    worker's work, and a clock adds a second, **non-deterministic** way for a run to end — an outcome
    that depends on how fast the provider replied does not belong in an audit trail. A genuinely hung
    request is an infrastructure concern for the HTTP client, not a verdict.
    🚩 **4 and 5 are badly balanced today** — `_MAX_TOOL_CALLS = 18` fires at turn 6 of 14, so exit 5
    is effectively unreachable. Two fuses, one decorative.
  - ✅ `**gate` — the `recon-job-gate`'s verdict on *this* run, inline.** A gate result
  attaches to the record of the thing it judged, never to a separate artifact. The three gates judge
  three different things and so never share a record: `recon-job-gate` → this field;
  `agent-recon-gate` → `orch_state.tasks[].gate`; `orch-gate` → `orch_state_accrued.rounds[]`, which
  already works this way (`reAct.md` `R-11`). Written by **code only** — a gate is never an LLM.
  `run` exists so a new run appends a second entry rather than overwriting the first.
  ```jsonc
  // container: RECORD, one file per id
  {
    "id": "relationship-001",
    "relationship_type": "value",
    "lhs": [ { "file_id": "file-003", "sheets": ["Statement"] } ],
    "rhs": [ { "file_id": "file-005", "sheets": ["Sheet1"] },
             { "file_id": "file-006", "sheets": ["Sheet1"] } ],
    "params": { … },                            // recon-crux.md Phase 0 block
    "created_at": "…", "by_entity": "agent-recon-001", "by_user_id": null,
    "runs": [
      { "run": 1, "created_at": "…", "session_id": "session-8", "by_entity": "agent-recon-001",
        "batches": 11,
        "gate": { "exit": "accepted", "exit_code": 1,
                  "checks": [ { "check": "schema",      "result": "pass" },
                              { "check": "reexecution", "result": "pass" } ] } }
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
  - ✅ **Matched and unmatched are not stored here.** Matched = the live `recon_data` entries pointing at
  this relationship. Unmatched = the transactions in its files, minus those. One query, so there is one
  place to update and nothing to drift:
    ```
    transactions where file_id in the relationship's files   → index on (case_id, file_id)
    minus transactions in its live recon_data entries       → unique (file_relationship_id, transaction_id) among live members
    ```
  Cost grows with the relationship's rows, not the case's. It needs `case_all_transactions` to carry
  `file_id` (it does — a transaction is one source row, above), and in the JSON store `recon_data` to be
  one file per relationship, not one per match. In SQL it is the view `file_relationship_unmatched`.
- ✅ **file_relationship_report.json** — a deterministic (no-LLM) **directory** over `file_relationship`

- `recon_plan` + `recon_data`, so you can see every relationship and where it stands without opening
each one. Regenerated on change. One row per relationship:
  ```jsonc
  // container: SINGLETON — one file per case, regenerated whole
  { "relationships": [
    { "id": "relationship-001", "relationship_type": "value", "about": "bank statement <-> invoices",
      "lhs": ["file-003"], "rhs": ["file-005", "file-006"],
      "phase": "confirmed", "runs": 1, "latest_verdict": "PARKED",
      "matched": 412, "unmatched": { "lhs": 7, "rhs": 3 }, "pending_review": 12, "updated_at": "…" }
  ],
    // ✅ Measure coverage — makes the unassigned set a NUMBER rather than a silence, so a column
    //    the catalogue does not cover is visible instead of quietly producing null transactions.
    "measure_coverage": { "money_columns": 5, "with_measure": 5, "unassigned": [] }
  }
  ```

- ✅ **recon_data.json** — case data. **One entry per match: which transactions on the left correspond
to which on the right, inside one `file_relationship`.** Holds the Output of `recon-crux.md`. It belongs
to the case, not to an agent or a session. The one exception in Bucket 2: it is edited in place —
undo, review and reject change it — so the "never edited in place" rule does not apply to it.
Keys:
  - `id` — `recon-001`, as before
  - `file_relationship_id` — the relationship it belongs to
  - `status` — `live` | `undone`
  - `members` — `[ { transaction_id, side } ]`, side `lhs` | `rhs`. One or more on each side. Rows
  grouped by `sum-grouped-by` enter a match together, every transaction listed.
  - `reason` — `exact` | `rounding` | `merge-split` | `fee` | `identical`
  - `arithmetic_done` — `{ lhs_total, rhs_total, delta, note }`, `delta = lhs_total − rhs_total`,
  signed. Written by code, never the LLM.
  - `evidence` — fields that separated it from the runner-up: `amount` | `date` | `name` | `show-only`
  - `confidence` — `high` | `medium` | `low`
  - `runner_up` — `{ ids, why }`, the closest candidate rejected
  - `review` — `pending` | `accepted`. agent-recon matches only
  - `run` — the `file_relationship` run that created it (`runs[].run`)
  - `created_at`, `by_entity` (`system` | `agent-recon-NNN` | `human`), `by_user_id` (set only when
  `by_entity` is `human`), `reviewed_by_user_id` (set only when a user accepted an agent-recon match)
  ```jsonc
  // container: one file per relationship, one entry per match
  {
    "id": "recon-001",
    "file_relationship_id": "relationship-001",
    "status": "live",
    "members": [ { "transaction_id": "3f66dd6b", "side": "lhs" },
                 { "transaction_id": "a12c9d4e", "side": "rhs" },
                 { "transaction_id": "b7710f02", "side": "rhs" } ],
    "reason": "fee",
    "arithmetic_done": { "lhs_total": 500.00, "rhs_total": 500.00, "delta": 0.00,
                         "note": "485.00 receipt + 15.00 fee row" },
    "evidence": ["name", "date"],
    "confidence": "medium",
    "runner_up": { "ids": ["9e21d4a0"], "why": "same amount, 9 days later, different payer" },
    "review": "pending",
    "run": 1,
    "created_at": "…", "by_entity": "agent-recon-001", "by_user_id": null, "reviewed_by_user_id": null
  }
  ```
  - ✅ **A transaction is in at most one `live` entry per relationship.** In SQL this is a members table
  with a unique index on `(file_relationship_id, transaction_id)` over live members only, so the
  database enforces it, not only the gate, and undone matches keep their members as history.
  - ✅ **A row with no partner has no entry.** It is left alone.
  - ✅ **Undo** sets `status: undone`; its rows are unmatched again.
  - ✅ **Accept** sets `review: accepted` and `reviewed_by_user_id`.
  - ✅ **Reject** is one transaction: the entry is deleted and the pair is added to `rejected_pairs`. No
  cleanup job, and nothing else is stored.
- ✅ **rejected_pairs.jsonl** — case data, append-only. One entry per match a user rejected:
`{ file_relationship_id, lhs: [transaction_ids], rhs: [transaction_ids], created_at, by_entity: "human", by_user_id }`. `make-match` refuses any pair on it, so agent-recon does not propose it again.
- ✅ **file_relationship_run_rows** — case data, one entry per transaction per run, written by code
as the run goes: `{ file_relationship_id, run, transaction_id, strike, retired, dup_group, sum_group }`. `strike` is the offer the row is on (0 before its first batch); `retired` is set after
an unmatched strike-3 offer; `dup_group` is its with-duplicates-group id from Phase 1, `sum_group` its
grouped-row id (`grp-NNN`) from `sum-grouped-by`, each `null` when it has none. Replayed runs read the
batch state from here.
- ✅ **file_relationship_run_combinations** — case data, append-only, one entry per pre-prepared a+b=c
combination: `{ file_relationship_id, run, combination_id, lhs: [transaction_ids], rhs: [transaction_ids], total }`. Written once, before the first batch.

### Bucket 3 — Case state (evolving; projections over the event log)

- ✅ **recon_plan.json** (Previously coverage_plan.json) — case state. The mutable
projection that governs `file_relationship`: one entry per relationship carrying its `phase` and a
pointer to the relationship it drives (its actions cause new runs to be appended there). **It also
holds the proposal until the user approves it** — the relationship is written at approval, not before.
  ```jsonc
  // recon_plan — CASE STATE, one entry per planned reconciliation.
  // container: RECORD, one file per id
  {
    "id": "plan-01",
    "file_relationship_id": "relationship-001",   // null until approved; null for missing_document
    "proposal": null,                 // { relationship_type, lhs, rhs, params } while proposed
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
  - ✅ **Approval is one transaction.** Code writes the `file_relationship` from `proposal` (with any
  amendment the user made), sets `file_relationship_id`, clears `proposal`, and moves the phase to
  `confirmed`. The definition is in one place at any moment: the plan while proposed, the relationship
  after.
  - ✅ **A refused proposal** moves to `waived` and keeps its `proposal`, as the record of what was
  turned down. No relationship is ever written for it.
  - ✅ **Changing params after approval** means a new proposal and a new relationship. A written
  relationship never changes.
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
    "note_type": "hypothesis",                 // hypothesis | user_question | flag | question_request
    "note_content": [                          // OBJECT LIST — append more as reasoning continues
      {
        // note_type = hypothesis:
        "hypothesis": "card-swap netting explains equal-and-opposite card divergences",
        "findings":  ["Feb 6/7/16 net to zero across card-credit & card-debit"],
        "residual_gap": "Feb 5/11 still unexplained (RM1,736 / RM2,051 sticking out)"
      }
      // note_type = user_question entry instead — ✅ POINTS at questions:
      // { "question_id": "q-02",     // text + answer live in questions, not here
      //   "interpretation": "SUMMARY!E22 is a copy-paste bug; relationship-007 uses D12/D20",
      //   "residual_gap": "E22 resolved; sibling E13 still unverified" }
    ]
  }
  ```
  What dissolves (no overlap):
  - `tie_outcome` → `file_relationship.runs[]` (Bucket 2); tie status → recon_plan (Bucket 3). ✓
  - standalone `findings` → a finding is evidence *inside* a note, an append-note on case
  data, or a recon result. ✓
  - `residual_correlation` → netting across families was cross-recon, which is dropped; the
  leftover is the note's `residual_gap`. Not its own item. ✓
  - profiler data-quality findings (E22 bug) → **append-notes** (`correction` / `general_note`)
  on the case-data artifact. ✓
  - freeform narrative → session memory (`orch_working_notes`), not a note type. ✓
  - ✅ **Ownership rule (who writes which log).** `case_state_working_notes` is **case-scoped and
  shared** — every entity writes here, and it holds knowledge *about the data*. `orch_working_notes`
  (orch memory) is **orch-only and run-scoped** — narrative about the run itself. So: agent-recon
  and the profiler document into `case_state_working_notes`; the orchestrator documents into
  `orch_working_notes`. A hypothesis about the numbers is case knowledge; "why I dispatched task-004"
  is run narrative.
  - ✅ **`note_type: flag`** — agent-recon hands a group of indistinguishable transactions to a
  human instead of guessing (replaces the retired `ambiguous_flags` table). `note_content: [{
  transaction_ids, note, resolution }]` — `resolution: null` while open; resolving it sets
  `resolution` in place, the one exception to this bucket's append-only convention (mirrors
  `recon_data` being the one Bucket 2 exception, for the same reason: losing the record on
  resolve would erase real audit history). `pointed_id` carries the `file-relationship` it was
  raised against.
  - ⏳ **`note_type: question_request`** — agent-recon raises a question it cannot answer itself, for
  the orch to word and ask (`reAct.md` § 10.5 `R-126`). `note_content: [{ question, why_blocking,
  residual_gap }]`, `pointed_id` carrying the `file-relationship` or `recon-plan` entry it blocks plus
  the `task` that raised it. **Not the same as `user_question`, and the difference is direction:** a
  `user_question` note carries `question_id` and holds agent-recon's interpretation of a question
  *already asked*; a `question_request` **precedes** any question and therefore cannot carry a
  `question_id` — there is nothing to point at yet. Needs `question_request` added to the
  `working_note_type` enum and a fourth variant on `case_state_working_notes_j_content`.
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
    // EXACTLY ONE question — never two in one row (`reAct.md` R-136). `ask_user` refuses
    // a value carrying more than one `?`, because a compound question folds two things
    // into one `answer` and reports itself answered having addressed one of them.
    "question": "Is SUMMARY!E22 a real check or a copy-paste bug?",
    "kind": "fact",                      // fact | decision | plan_approval | match_review
    "proposal": null,                    // { summary, steps[] } on plan_approval only
    "status": "open",                    // open | answered | withdrawn
    "asked_at": null,                    // 🚩 R-132 — SAYS "null while queued but not yet surfaced to
    //                                    the human"; nothing ever sets it. See the note below
    // ✅ What is held up — References to DURABLE records only. A `gap` ref was removed:
    //    questions is case-scoped and outlives sessions, while a gap lives in the
    //    orch's thread-scoped, round-overwritten state. A later query decomposes into
    //    different gaps, so the pointer would dangle and mean nothing. The file relationship
    //    is the durable thing a question actually blocks.
    "blocks": [ { "ref_type": "file-relationship", "ref_id": "relationship-007" } ],
    // ⏳ R-128/R-135 — which RAISE this question was assembled from; null when the orch
    //    asked on its own account. It is what gives an assembled SET its identity, and
    //    therefore what the lightning round counts and the hand-back barrier waits on.
    //    An earlier draft rejected this column; the set is why it is back.
    "raised_by": [ { "ref_type": "working-note", "ref_id": "wn-014" } ],
    "answer": null                       // until answered:
    // "answer": { "text": "copy-paste bug — should reference D12/D20",
    //             "answered_at": "...", "by_entity": "human",
    //             "verdict": "approved" }              // approved | amended — R-66
  }
  ```
  - **Why Bucket 3** — it is not computed from raw (so not B2) and it **mutates as the analysis
  proceeds** (`open` -> `answered`), while outliving any one session (so not B4). A question raised
  in `session-11` can block a recon answered in `session-14`.
  - `by_entity` records **who asked**, so questions from the profiler, agent-recon and the
  orchestrator pool in one place rather than one store per entity. The only query that matters —
  *what is outstanding on this case* — is then a single filtered read, not a union across entities.
  - 🚩 `**asked_at` is written `null` by every producer** (recorded 2026-09-17, `reAct.md` `R-132`).
  `tools_action.ask_user`, `value_recon.phase0`'s plan-approval mint and
  `recon_adapter._write_match_review` all write `None`; the only writer that fills it is the
  `intent-classifier`'s disambiguation branch in `orch/run.py`. So in practice the column means
  *"minted by the intent-classifier"*, not *"surfaced to the human"*. Anything ordering questions must
  use `created_at`, which is `not null` and already the sort key in `ReadModel.list_questions`. Fix by
  setting `asked_at` when the question is first **presented** (which is what would make the comment
  true — `QuestionsQueue` is the natural place) or by dropping the column; leaving it half-written is
  the one option that keeps costing.
  - ⏳ **`raised_by` and the assembled set** (`reAct.md` § 10.5). Several rows minted by one
  `ask_user` call share one `raised_by`, and that shared value **is** the set — there is no separate
  set id, because the raise is the only honest name for the group. Two consumers: `QuestionsQueue`
  counts the set to show its depth, and the orch redispatches the raising task only once every
  question sharing that `raised_by` is `answered` or `withdrawn` (`R-135`).
  - `withdrawn` mirrors a gap's `abandoned`: a re-plan can make a question moot without it ever
  being answered — and it is also what releases an assembled set the human never finished, so an
  unfinished lightning round cannot wedge the thread.
  - `kind: decision` covers "treat this as waived?" — `recon_plan.phase` already has `waived` /
  `tied_with_open_exception`, so decisions are real and need a route.
  - `kind: plan_approval` carries the plan in `proposal` and `blocks` the `recon-plan` entries it
  covers, since no relationship exists before approval. `kind: match_review` `blocks` the
  `file-relationship`; each accept or reject arrives as a turn event, and code answers the question
  when no match on the relationship is `pending` (`reAct.md` `R-119`).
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
    // type = "event"      -> "event": "plan_accept" | "user_answer" | "recon_accept" | "recon_reject",
    //                        "payload": { … }  (recon_accept / recon_reject name the match)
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
    //    not from the fact's home, so copying forward means a corrected recon-012 leaves this
    //    asserting the old figure forever. Resolve through the registry (assembler.md § 1).
    "facts":            [ "VISA Feb total = 17703.1 (recon-012)" ],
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
- 🚩 2026-09-18 `**session_stop_requests`** — the Stop button. One row means a stop is
  pending for that `(case_id, session_id)`; no row means it isn't — presence, not a flag,
  so a click can't race the clear that consumes it into re-creating itself. Written by
  `POST /cases/{id}/sessions/{id}/stop`, read by `llm_client.check_stop` (raises
  `StopRequested`) at the top of every loop in the live turn-processing path that can spend
  another LLM call — `orch.run.drive`'s round loop, `orch.loop.run_round`'s THINK loop,
  `agent_recon.run`'s task loop, and both of `value_recon.batches`' loops — and cleared by
  `orch.run.drive` the moment it catches the stop, before drafting the reply. See
  `database-sql.md` for the DDL and the full unwind story.
  ✅ `**user_id` lives here, and nowhere below it.** An organization has several users, so
  every record has to stay attributable — but a session is *one* conversation with *one*
  human, and anything scoped to a session already carries the `session_id` that names them.
  Repeating the user on those rows stores one fact twice, in two places nothing keeps in
  step. So the session holds it, and its dependents resolve through it.
  **The eight artifacts that therefore do NOT carry a user id** (each one carries
  `session_id` instead): `turns` · `recon_agent_submitTo_orch` · `llm_calls` ·
  `software_improvements` (session-scoped, B4/B5) · `questions` ·
  `case_state_working_notes` (session-stamped, B3) · `append_note_accrued` ·
  `file_relationship.runs[]` (session-stamped, B2).
  Everything **without** a `session_id` keeps its own user id beside `by_entity`, because
  there is no session to resolve through: `case_metadata` · `client_metadata` /
  `organization_metadata` · `file_profiles` · `file_relationship` (the definition) · `recon_plan` ·
  `recon_data` · `rejected_pairs` · `defects` · `orch_submitTo_user`, and the
  p1/p2a2 stage artifacts.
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
                    "errors": [ "relationship-007 returned INVALID_OUTCOME" ] } ]
    },

    "produced": [                          // ASSEMBLED BY CODE — never LLM-written
      { "ref_type": "file-relationship", "ref_id": "relationship-004" },
      { "ref_type": "file-relationship", "ref_id": "relationship-005" },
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
  tools wrote — `file_relationship` runs appended, questions opened, notes promoted, defects raised. That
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
    // Phase 3 batches only — which batch of which run, so a batch can be replayed as a dry run.
    "relationship_id": null, "run": null, "batch": null,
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
    "message": "file_relationship runs should carry a `unit` field for non-daily grains"
  }
  ```
- ✅ **No separate audit event log** (your call — agreed). Every record in every bucket already
carries `created_at` + `by_entity` and is append-only / immutable — that IS the contemporaneous
audit record, and the codebase already enforces the strict rule (numbers only from code —
`agent_recon.py:170`, `suba_tie_ai.py:9`). A chronological "who did what when" trail is
therefore a **derived view** over those timestamps, generated on demand (like
`file_relationship_report`), not a stored source of truth. The old `audit.jsonl` was useless because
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
      { "ref_type": "file-relationship", "ref_id": "relationship-004" },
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
      { "kind": "reconciliation", "ref": { "ref_type": "file-relationship", "ref_id": "relationship-004" },
        "data": { "about": "card-credit <-> MBB!L", "relationship_type": "value",
                  "phase": "tied_with_open_exception",
                  "latest": { "verdict": "GENUINE_VARIANCE", "matched": 25,
                              "unmatched": { "lhs": 3, "rhs": 1 }, "pending_review": 0 } },
        "source": "file_relationship.json / file_relationship_report.json" },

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
      { "kind": "calculation", "ref": { "ref_type": "recon", "ref_id": "recon-012" },
        "data": { "label": "sum · VISA (SS!Sheet1!AL) · 2026-02",
                  "arithmetic_done": { "lhs_total": 17703.1, "rhs_total": 17703.1, "delta": 0.0 },
                  "members": ["3f66dd6b", "…"] },
        "source": "recon_data.json" },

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
                  "interpretation": "SUMMARY!E22 is a copy-paste bug; relationship-007 uses D12/D20" },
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
  > Run it and it also settles whether `question` needs a kind of its own — today `user_question`
  > points at a **working-note**, not a question.
- (review-status workflow → case state, Bucket 3; deferred.)

### Outside the buckets (standalone)

- `**input/registry/*` + `input/tie_catalogue/*`** — versioned *source* config that
`case_metadata.json` snapshots (Bucket 2). Kept as-is.

### Open decisions (resolve before build)

1. ✅ **RESOLVED — Case data is continuous.** No per-session forking; sessions reference
  canonical case data (`input.json` becomes a pointer, not a copy).
2. ✅ **RESOLVED — file_relationship + recon_data.** `file_relationship` holds the definition and the
  per-run log (`gate`, exit); `recon_data` holds the matches (`recon-crux.md` Output).
  `cycles.jsonl` stays. `transaction_group` is dropped — a group of transactions is a `recon_data` entry.
3. ✅ **RESOLVED — cross-recon is dropped.** A `file_relationship`'s sides are always files.
4. ✅ **RESOLVED — transactions carry `transaction_id`** (+ `note` / `edit_log` fields).
5. ✅ **RESOLVED — case_state_working_notes** — 2 note types; `note_content` append-only list
  with `residual_gap`; `pointed_id` list; question double-home resolved (attach vs reference);
   names split (`orch_working_notes` / `case_state_working_notes`).
6. ✅ **RESOLVED — deliverables are their own bucket.** `client/audit/`* became Bucket 6
  (Deliverables); the audit trail lives in Bucket 5. No longer an open question.
7. ✅ **RESOLVED — the three principles are adopted** (in practice, throughout):
  (a) **event-sourcing** — append-only sources (`file_relationship.runs`, `case_state_working_notes`)
   are the truth; `recon_plan.phase`, `file_relationship_report`, and the (derived) audit trail are projections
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
| `file-relationship`    | `relationship-NNN`                           |
| `recon`                | `recon-NNN` (one match)                      |
| `recon-plan`           | `plan-NN`                                    |
| `transaction`          | 8-char hash (`3f66dd6b`)                     |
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


| Legacy id (code)       | Legacy home                      | Canonical here                                                                           |
| ---------------------- | -------------------------------- | ---------------------------------------------------------------------------------------- |
| `tie-NNN` / `xtie-NNN` | `TIE_CATALOG`, `work/tie/*.json` | `file-relationship` — `relationship-NNN` (B2 `file_relationship`, which *replaces* both) |
| `hyp-<slug>`           | `hypotheses.jsonl`               | `working-note` — `wn-NNN` (B3 `case_state_working_notes`, `note_type: hypothesis`)       |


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
| `file-relationship`        | `file_relationship.json` entry                                                 |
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
- **id prefixes** — `obj-` objectives · `gap-` gaps · `task-` tasks · `relationship-` file relationships ·
`recon-` matches · `plan-` recon plans · `grp-` grouped rows and `dup-` with-duplicates-groups (per run) · `file-` files · `wn-` case-state working-notes · `note-` append-notes
(`append_note_id`) · `imp-` software improvements · `q-` questions · `turn-` turns · `reply-` user replies ·
`transaction_id` = 8-char hash (`3f66dd6b`)
- **verdict** (computed per file_relationship, never stored) — `MATCHED` · `MATCHED_WITH_EXPLANATIONS`
· `GENUINE_VARIANCE` · `PARKED` · `INVALID_OUTCOME`
- **phase** (recon_plan entry) — `proposed` · `confirmed` · `tied` ·
`tied_with_open_exception` · `waived` · `missing_document` · `open_exception`
- **append_note.type** — `question_queued` (queued, not yet asked — ✅ carries `question_id`, not
the text) · `user_input` (a queued question once answered, or volunteered user info) · `correction`
· `general_note`
- **append_note.status** — `current` · `superseded-or-inaccurate`
- **relationship_type** (file_relationship) — `value`: which pipeline reconciles it
- **recon_data.status** — `live` · `undone`
- **recon_data.reason** — `exact` · `rounding` · `merge-split` · `fee` · `identical`
- **recon_data.review** — `pending` · `accepted` (agent-recon matches only)
- **recon_data.evidence** — `amount` · `date` · `name` · `show-only`
- **recon_data.confidence** — `high` · `medium` · `low`
- **case_state_working_notes.note_type** — `hypothesis` · `user_question` · `flag` · ⏳ `question_request` (`reAct.md` `R-126`)
- ✅ **question.kind** — `fact` · `decision` · `plan_approval` · `match_review`
- ✅ **question.status** — `open` · `answered` · `withdrawn`
- **session.phase** (session_metadata) — `active-last-24-hr` · `inactive` · `deleted`
(we never hard-delete — mark as `deleted`)
- ✅ **turn.type** (turns) — `user` · `assistant` · `event`
- ✅ **turn.event** (`type: event` only) — `plan_accept` · `user_answer` · `recon_accept` ·
`recon_reject` (the human actions already named in the Entity table)
- ✅ **defect_class** (defects) — seeded from what `profiler_scan` already emits, e.g.
`suspect_cross_period_formula`. Extend as the profiler gains classes; it is the profiler's
vocabulary, not a second one
- ✅ **checks[].result** (any gate) — `pass` · `fail` · `skipped` · `not_applicable` · `blocked`
(`blocked` only on the agent-recon-gate, when a plan or a review is with the user). A **migrated**
historical round writes `{check: "migrated", result: "not_applicable"}`, never a bare `[]`, so that
`checks == []` means `exit == "not_gated"` and nothing else
- ✅ `ref_type` / `ref_id` values are enumerated in the **Reference** table above (this resolves
the earlier `pointed_id` id-type TODO).

