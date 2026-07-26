## Case Database

State/data taxonomy for a case. **Six buckets** (case data raw, case data derived,
case state, session memory, audit trail, deliverables) plus the versioned config source
(`input/registry`, `input/tie_catalogue`) that sits outside them.

> **Legend.** ✅ = decided · 🚩 = open. (All Case decisions are now resolved — see the
> Open-decisions list at the end.)

### Navigation & placement rules

Quick directory of what lives where, and the **test for placing anything new** — use this in
the next phase (orch + agents) so artifacts don't land in the wrong bucket.


| Bucket                     | Files                                                                                                                                                       | Belongs here when… (placement test)                                                                                         |
| -------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------- |
| **1 — Case data: raw**     | the 4 workbooks (`input/`)                                                                                                                                  | it's an original source file; the system never writes it                                                                    |
| **2 — Case data: derived** | `case_metadata` · `client_metadata` · `file_profiles/` · `case_all_transactions` · `recon_data` · `recon_data_report` · `transaction_group` · `append_note_accrued` | it's a **fact computed from raw**, immutable / append-only, recomputable; never edited in place                             |
| **3 — Case state**         | `recon_plan` · `case_state_working_notes`                                                                                                                   | it's **evolving reasoning or status** that changes as the analysis proceeds (a projection, or an append-only reasoning log) |
| **4 — Session memory**     | `turns` · `session_metadata`                                                                                                                                | it's scoped to **this conversation** and irrelevant outside it                                                              |
| **5 — Audit trail**        | `llm_calls` · `software_improvements`                                                                                                                       | a **raw trace / meta-log not reconstructable** from the other buckets                                                       |
| **6 — Deliverables**       | `defects` · `user_reply` · `user_reply_assembler_details`                                                                                                   | it's a **human-facing output**, a projection regenerated from the buckets (read-only downstream)                            |
| **Outside**                | `input/registry` · `input/tie_catalogue`                                                                                                                    | it's standalone / config, not case-scoped                                                                                   |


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
- **Canonical vs annotation** — canonical data never mutates; things *learned about* it append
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
- ✅ **file_profiles/** (Previously profiles/) — canonical, one profile per file, lives here
- ✅ **Append-note pattern (your call):** canonical data never mutates; a session that
learns something *appends an Annotation* (see Data Struct) instead of mutating. Applies to
`file_profiles/` **and** `case_all_transactions.json`. **Dual storage:** (1) inline
`append_note` field on the data item (a list, or `null`); (2) a case-wide
`append_note_accrued.json` pooling every note for the case. **User-supplied context** (info about a
file / date / transaction / payment method) is an Annotation too — see the
`appended_to` mapping (by `ref_type`) in Data Struct.
  - ✅ transactions carry a stable `transaction_id` (e.g. `3f66dd6b`) and already have
  `note` + `edit_log` fields — the inline anchor exists. (Open decision #4 resolved.)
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
  `by_entity` (Entity enum), `verdict` (enum), plus type-specific fields:
    - primary-recon result → `matched`, `lhs_sum`, `rhs_sum`, `residuals[]`
    (`cell_refs` / `day_grid` optional, bulky)
    - cross-recon result → `net` (`{day: amount}`), `nets_to_zero`
  ```jsonc
  // Example 1 — primary-recon (sides are sheets)
  {
    "id": "recon-001",
    "recon_type": "primary-recon",
    "about": "cash <-> cash book",
    "side_a": { "file": "SS",  "sheet": "Sheet1",          "columns": ["T"], "rows": "9-36" },
    "side_b": { "file": "CIH", "sheet": "CASH COLLECTION", "columns": ["E"], "rows": "8-35" },
    "results": [
      { "created_at": "2026-07-21T...", "session_id": "session-8", "by_entity": "subA-tie",
        "verdict": "MATCHED", "matched": "28/28", "lhs_sum": 8637.45, "rhs_sum": 8637.45,
        "residuals": [], "cell_refs": null, "day_grid": null }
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
  - ✅ `by_entity` uses the Entity enum; a recon's current **status/phase** lives in
  `recon_plan.json` (case state), not here. A `cross-recon` can itself feed a higher
  `cross-recon`. (Open decision #3 resolved.)
- ✅ **recon_data_report.json** — a deterministic (no-LLM) **directory / index** over
`recon_data` + `recon_plan`, so you can see which recon is which (and its two sides) without
opening the full file. Regenerated on change. One row per recon:
  ```jsonc
  { "recons": [
    { "id": "recon-001", "recon_type": "primary-recon", "about": "cash <-> cash book",
      "side_a": { "file": "SS",  "sheet": "Sheet1",          "columns": ["T"], "rows": "9-36" },
      "side_b": { "file": "CIH", "sheet": "CASH COLLECTION", "columns": ["E"], "rows": "8-35" },
      "phase": "tied", "latest_verdict": "MATCHED", "updated_at": "…" }
  ] }
  ```
- ✅ **transaction_group.json** (Previously calculations.json — Concern 1) — append-only,
**assembler-based**: a group of transactions + the arithmetic applied → a value. Instead of a
cell-range string it `ref`s the actual **transaction_ids** (stable) plus their column headers,
so you can trace exactly which rows produced the number. Not a two-sided recon (e.g. "sum of
VISA sales"). Produced by a **deterministic calc tool** (Concern 2), never the LLM.
  ```jsonc
  { "transaction_groups": [
    {
      "id": "tg-001",
      "measure": "clearing.card.visa",              // what it measures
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
  ] }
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
  // recon_plan.json — CASE STATE, one entry per planned reconciliation.
  { "entries": [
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
  ] }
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
  { "case_state_working_notes": [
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
        // note_type = user_question entry instead:
        // { "question": "Is SUMMARY!E22 a real check or a copy-paste bug?",
        //   "user_answer": "copy-paste bug — should reference D12/D20",
        //   "interpretation": "apply STRUCTURAL_MISPARSE_RESOLVED to recon-007",
        //   "residual_gap": "E22 resolved; sibling E13 still unverified" }
      ]
    }
  ] }
  ```
  What dissolves (no overlap):
  - `tie_outcome` → recon_data (Bucket 2); tie status → recon_plan (Bucket 3). ✓
  - standalone `findings` → a finding is evidence *inside* a note, an annotation on case
  data, or a recon result. ✓
  - `residual_correlation` → the netting **computation** is a `primary-recon` result
  (`nets_to_zero`); the leftover is the note's `residual_gap`. Not its own item. ✓
  - profiler data-quality findings (E22 bug) → **annotations** (`correction` / `general_note`)
  on the case-data artifact. ✓
  - freeform narrative → session memory (`orch_working_notes`), not a note type. ✓
  - ✅ **question double-home resolved** by attach-vs-reference: an Annotation is *appended
  to* a data item (`appended_to`); a working-note *points at* items (`pointed_id`). A
  volunteered fact about a specific transaction/date → annotation; a question that is part
  of an investigation → `user_question` working-note. Different relationship, different home.

### Bucket 4 — Session memory (`sessions/session-<n>/`)

- ✅ `**turns.jsonl` — unified inbound log.** Fold `inbox.jsonl` into it: every inbound thing
(user message, assistant message, button/plan event) is a turn with a `type` discriminator.
**Remove `inbox.jsonl*`* (it overlapped). Orchestrator triggers on unhandled turns.
- ✅ `**input.json` — omitted (deleted).** Was a brittle hardcoded `{tender_totals}` snapshot,
never read back. Case data is continuous; the useful bit — the tender-total orientation — is
**recomputed on demand and injected into the orchestrator's initial context**, not persisted.
Raw input *files* stay in Bucket 1 — unrelated.
- ✅ `**session_metadata.json`** (Previously session.json) — slim manifest for the frontend
(conversation listing). State fields (`plan_status`, `pending_questions`, `confirmed`,
`budgets`, `wake_count`) are gone — they're case/orch state now.
  ```jsonc
  {
    "session_id": "session-12",
    "created_at": "...",
    "case_id": "chua-a-2026-02",
    "title": "Feb card-family variance",
    "phase": "active-last-24-hr"   // active-last-24-hr | inactive | deleted (never hard-deleted)
  }
  ```

### Bucket 5 — Audit trail (`sessions/session-<n>/audit/`)

- ✅ `**llm_calls.json**` — raw LLM-call log (every request / response). The one audit artifact
**not reconstructable** from the other buckets — keep it.
- ✅ `**software_improvements.json`** — append-only meta-log where any entity recommends new
fields / json-shape changes as it works. Append new items; never edit existing ones.
  ```jsonc
  { "improvements": [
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
  ] }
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
projected from profiler findings + `correction` annotations.
- ✅ `**user_reply.json**` (Previously `case_summary.json`) — the final answer to a query.
Orch drafts (`orch` state `synthesis.draft_reply`) → critic checks → the finalized answer
lands here. **Two-part** (prose + assembled refs):
  ```jsonc
  { "replies": [
    {
      "reply_id": "reply-001",
      "created_at": "…",
      "answers_turn": "turn-042",       // the query it answers (→ turns.json)
      "reply": "markdown prose — concise, query-adaptive (LLM-authored, already critic-passed)",
      "references": [                    // ASSEMBLED from buckets (not LLM-invented) — anti-hallucination
        { "ref_type": "recon", "ref_id": "recon-004" },
        { "ref_type": "defect", "ref_id": "def-002" }
      ]
    }
  ] }
  ```
  No `critic_checked` flag — the assembler only runs *after* the critic passes (it's a fixed
  pipeline stage), so the flag is moot. Advice: `reply` is a **prose string** (queries vary too
  much to over-structure), but `references[]` are **assembled deterministically** from what
  changed in the buckets this turn — never written by the LLM. Standard split (Anthropic/xAI-style
  citations: prose + a structured "all sources" list); prevents citation hallucination. Because
  the system is Cursor-like — it edits the workspace (Buckets 1–3) and the user inspects it
  directly — the prose should **summarize + deep-link**, not reproduce bucket data.
- ✅ **user_reply_assembler_details.json** — the expanded data behind a reply's `references`,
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
                              "explained": [ { "day": "2026-02-06", "by": "hyp-card-swap-netting" } ] } },
        "source": "recon_data.json / recon_data_report.json" },

      // 2 — File explanation (user wanted an explanation about a file)
      { "kind": "file_explanation", "ref": { "ref_type": "file", "ref_id": "SS" },
        "data": { "file": "chua-a-Sales-Summary-Feb'26.xlsx", "sheets": ["Sheet1"],
                  "money_columns": ["T", "R", "AL"], "anomaly_notes": [ "…" ],
                  "annotations": [ { "append_note_id": "note-003", "type": "correction", "message": "…" } ] },
        "source": "file_profiles/ + append_note_accrued.json" },

      // 3 — Transaction (user asked about a specific transaction)
      { "kind": "transaction", "ref": { "ref_type": "transaction", "ref_id": "3f66dd6b" },
        "data": { "value": 30, "source_cell": "C9", "measure": "clearing.cash",
                  "dims": { "period": "2026-02-01", "outlet": "PAV" },
                  "annotations": [ { "append_note_id": "note-007", "type": "user_input",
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
        "source": "case_state_working_notes" }
    ]
  }
  ```
  `kind` enum: `reconciliation` · `file_explanation` · `transaction` · `calculation` ·
  `hypothesis` · `user_question` (extend as new query shapes appear).
- (review-status workflow → case state, Bucket 3; deferred.)

### Outside the buckets (standalone)

- `**input/registry/*` + `input/tie_catalogue/***` — versioned *source* config that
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
   (b) **canonical data + separate annotation layer** — the append-note pattern (Bucket 2);
   (c) **knowledge model** folded into `case_metadata` (registry + catalogue) + `client_metadata`.

---

## Data Struct

Canonical terms shared across this doc — reference these instead of redefining inline.
(Proposed set; confirm / trim.)

### Entity

The actors that produce data, events, or annotations. The `by_entity` field (everywhere)
draws from this enum. Instances append a number where more than one can exist
(`agent-recon-001`); singletons-per-turn don't need one.


| Entity              | Layer / role                                                                          | Instance id?        |
| ------------------- | ------------------------------------------------------------------------------------- | ------------------- |
| `intent-classifier` | router above the orchestrator — chat vs orchestrator                                  | no                  |
| `chat`              | non-project branch — toolless chat agent                                              | no                  |
| `orchestrator`      | layer 1 — whole-query goal owner; quarantined from raw data                           | no                  |
| `agent-recon`       | layer 2 — one scoped sub-goal; recursive mini-lead                                    | `agent-recon-NNN`   |
| `subA-tie`          | typed leaf tool — numeric diagnostician; sole raw-CellStore path                      | `subA-tie-NNN`      |
| `subA-crosstie`     | typed leaf tool — cross-family escalation (`suba_crosstie.py`)                        | `subA-crosstie-NNN` |
| `critic`            | verify phase — refute-it pass before submit                                           | no                  |
| `human`             | the user — answers, approvals (`user_answer`, `plan_accept`)                          | no                  |
| `system`            | deterministic code — `net_residuals`, `goal_met`, harness (non-LLM emitters)          | no                  |
| `profiler`          | p1/p2 pipeline — `build_profiles` / `profiler_scan`; emits case data + `finding` rows | no                  |


🚩 OPEN: confirm whether `system` and `profiler` count as first-class entities (vs. just a
`source` string), and whether `critic` is its own entity or a mode of the orchestrator.

### Reference

The canonical way any json points at something elsewhere: a `{ ref_type, ref_id }` pair. Used
by working-notes `pointed_id`, `user_reply.references`, `software_improvements.other_involved_id`,
annotation `appended_to`, and assembler-details `ref`.


| ref_type               | ref_id format                       |
| ---------------------- | ----------------------------------- |
| `recon`                | `recon-NNN` / `recon-xNN`           |
| `recon-plan`           | `plan-NN`                           |
| `transaction`          | 8-char hash (`3f66dd6b`)            |
| `transaction-group`    | `tg-NNN`                            |
| `working-note`         | `wn-NNN`                            |
| `append-note`          | `note-NNN`                          |
| `defect`               | `def-NNN`                           |
| `file`                 | file key (`SS` `SPA` `CIH` `CCR`)   |
| `column`               | `file!sheet!col` (`SS!Sheet1!AL`)   |
| `cell`                 | `file!sheet!addr` (`SS!Sheet1!T14`) |
| `tender`               | tender name (`VISA`)                |
| `measure`              | measure path (`clearing.card.visa`) |
| `objective`            | `obj-NN`                            |
| `gap`                  | `gap-NN`                            |
| `task`                 | `task-NNN`                          |
| `question`             | `q-NN`                              |
| `turn`                 | `turn-NNN`                          |
| `reply`                | `reply-NNN`                         |
| `software-improvement` | `imp-NNN`                           |
| `date`                 | ISO date (`2026-02-05`)             |
| `case`                 | case_id (`chua-a-2026-02`)          |


Extend as new artifacts appear.

### Annotation (the append-note)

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
| `file` / `column` / `cell` | `file_profiles/<file>.json`                                                    |
| `transaction`              | `case_all_transactions.json` (record has `transaction_id` + `note`/`edit_log`) |
| `tender`                   | the tender's column in its `file_profile`                                      |
| `recon`                    | `recon_data.json` entry                                                        |
| `date`                     | *no host* — pool only (`append_note_accrued.json`)                                     |
| `case`                     | `case_metadata.json`                                                           |


User-supplied context (about a file / date / transaction / payment method) is exactly an
Annotation — mostly attaching to case data derived; `date`/`case` ones live only in the pool.

### Shared enums & naming

Defined once here; referenced everywhere else.

- **naming** — timestamps use `created_at` (never `ts`); entity attribution uses
`by_entity` from the Entity enum (never `updated_by` / `added_by`). Current disk uses
`ts` / `updated_by`; standardize on the new names.
- **id prefixes** — `obj-` objectives · `gap-` gaps · `task-` tasks · `recon-` recons ·
`wn-` case-state working-notes · `note-` append-notes (`append_note_id`) · `tg-` transaction
groups · `imp-` software improvements · `q-` questions · `turn-` turns · `reply-` user replies ·
`transaction_id` = 8-char hash (`3f66dd6b`)
- **verdict** (recon result) — `MATCHED` · `GENUINE_VARIANCE` · `MATCHED_WITH_EXPLANATIONS`
· `LABEL_MISMATCH_RESOLVED` · `STRUCTURAL_MISPARSE_RESOLVED` · `TAXONOMY_GAP` · `PARKED`
· `BUDGET_EXHAUSTED` · `INVALID_OUTCOME`
- **phase** (recon_plan entry) — `proposed` · `confirmed` · `tied` ·
`tied_with_open_exception` · `waived` · `missing_document` · `open_exception`
- **annotation.type** — `question_queued` (queued, not yet asked) · `user_input` (a queued
question once answered, or volunteered user info) · `correction` · `general_note`
- **annotation.status** — `current` · `superseded-or-inaccurate`
- **recon_type** (recon_data entry) — `primary-recon` (sides point to sheets) · `cross-recon`
(sides point to other recon_ids)
- **case_state_working_notes.note_type** — `hypothesis` · `user_question`
- **session.phase** (session_metadata) — `active-last-24-hr` · `inactive` · `deleted`
(we never hard-delete — mark as `deleted`)
- **arithmetic_operations** (transaction_group.arithmetic_done) — `sum` only for now (a `diff`
is just a signed `sum`); extensible later (e.g. tax). Keep to `sum`.
- ✅ `ref_type` / `ref_id` values are enumerated in the **Reference** table above (this resolves
the earlier `pointed_id` id-type TODO).
