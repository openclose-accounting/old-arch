# Tables — the app schema

The **schema**, consolidated. One row per field, one table per artifact, in bucket order.

**Scope discipline:** this doc restates *nothing new*. Every field below already exists in
`database.md` (buckets + Data Struct), `orch-memory.md` (A1/A2 + derived surfaces) or
`agent-task.md § ①.1` (the artifact registry — bucket, kind, path, id, writers). Where those three
disagree, the disagreement is flagged, not resolved here. `dashboard.md` says which of these
actually has a producer today.

- **Fields** — `database.md`, `orch-memory.md`
- **Placement / path / writers** — `agent-task.md § ①.1`
- **Producer reality** — `dashboard.md`
- **Resolution of a `Reference`** — `assembler.md`

> **Legend.** ✅ = specified · 🚩 = specified as an artifact but **no field-level shape exists yet in
> any doc** — not invented here. `Req` = required.

---

## 0 · Conventions

Applied to every table below; not repeated per artifact.

| Convention | Rule |
| ---------- | ---- |
| timestamps | `created_at` — never `ts`. (Current disk uses `ts`; standardize on the new name.) |
| attribution | `by_entity` — Entity enum (§ 8). Never `updated_by` / `added_by` |
| pointers | `Reference` = `{ ref_type, ref_id }` (§ 9). Never a copied payload |
| id prefixes | `obj-` `gap-` `task-` `recon-` `file-` `wn-` `note-` `tg-` `imp-` `q-` `turn-` `reply-` `def-` `plan-` `comp-`; `transaction_id` = 8-char hash |
| `kind` | `singleton` (one per case/session) · `record` (one file per id) · `log` (append-only, seq-addressed) |
| append-only | a `log` is never edited or deleted; corrections append |
| projections | anything regenerated (`recon_data_report`, B6, the audit view) is never hand-edited |

**Type shorthand:** `str` `int` `float` `bool` `ts` (ISO-8601 string) `Ref` (`{ref_type, ref_id}`)
`enum(…)` `[]` (list) `{}` (nested object).

---

## 1 · Artifact registry

The master table — `agent-task.md § ①.1`. `path` is relative to `<root>/cases/{case_id}/`;
`writable_by` is enforced on every `write()`/`append()` (a value outside the set raises
`BucketViolation`).

| Artifact | Bkt | Kind | Path | `id_field` | `writable_by` |
| -------- | --- | ---- | ---- | ---------- | ------------- |
| `case_manifest` | 1 | singleton | `b1-raw/case_manifest.json` | — | *(none)* |
| `case_metadata` | 2 | singleton | `b2-derived/case_metadata.json` | — | `system` |
| `client_metadata` | 2 | singleton | `b2-derived/client_metadata.json` | — | `system` |
| `case_all_transactions` | 2 | singleton | `b2-derived/case_all_transactions.json` | `transaction_id` | `system` |
| `recon_data_report` | 2 | singleton | `b2-derived/recon_data_report.json` | — | `system` |
| `file_profiles` | 2 | record | `b2-derived/file_profiles/{id}.json` | `file_id` | `system` `profiler` |
| `recon_data_definition` | 2 | record | `b2-derived/recon_data/{id}/definition.json` | `id` | `system` |
| `recon_data_results` | 2 | log | `b2-derived/recon_data/{id}/results.jsonl` | — | `subA-recon` `subA-crosstie` `system` |
| `transaction_group` | 2 | record | `b2-derived/transaction_group/{id}.json` | `id` | `system` |
| `append_note_accrued` | 2 | log | `b2-derived/append_note_accrued.jsonl` | `append_note_id` | `profiler` `human` `orchestrator` `agent-recon` `system` |
| `recon_plan` | 3 | record | `b3-state/recon_plan/{id}.json` | `id` | `orchestrator` `agent-recon` |
| `questions` | 3 | record | `b3-state/questions/{id}.json` | `id` | `orchestrator` `agent-recon` `profiler` `human` |
| `case_state_working_notes` | 3 | log | `b3-state/case_state_working_notes/{id}.jsonl` | `id` | `agent-recon` `profiler` `orchestrator` |
| `turns` | 4 | log | `b4-session/{session}/turns.jsonl` | — | `human` `orchestrator` `intent-classifier` |
| `session_metadata` | 4 | singleton | `b4-session/{session}/session_metadata.json` | — | `system` |
| `chat_compaction` | 4 | singleton | `b4-session/{session}/chat_compaction.json` | — | `system` |
| `recon_agent_submitTo_orch` | 4 | record | `b4-session/{session}/recon_agent_submitTo_orch/{id}.json` | `task_id` | `agent-recon` |
| `orch_state` | 4 | singleton | `b4-session/{session}/orch/threads/{thread}/orch_state.json` | — | `orchestrator` `system` |
| `orch_state_accrued` | 4 | log | `b4-session/{session}/orch/threads/{thread}/orch_state_accrued.jsonl` | — | `system` |
| `llm_calls` | 5 | log | `b5-audit/{session}/llm_calls.jsonl` | — | *(any)* |
| `software_improvements` | 5 | log | `b5-audit/{session}/software_improvements.jsonl` | `id` | *(any)* |
| `software_defects` | 6 | record | `b6-deliverables/software_defects/{id}.json` | `id` | `orchestrator` `system` |
| `orch_submitTo_user` | 6 | record | `b6-deliverables/orch_submitTo_user/{id}.json` | `id` | `orchestrator` |
| `orch_submitTo_user_assembler_details` | 6 | record | `b6-deliverables/orch_submitTo_user_assembler_details/{id}.json` | `id` | `system` |

**Not in this table, deliberately** — `orch_findings_log` and `orch_gate` (§ 7) are **views**, not
artifacts: nothing persists them, nothing writes to them.

✅ **Containers — the registry is authoritative** (§ 14.5). `database.md` previously showed several
artifacts as a single `.json` with a wrapper array (`{ "questions": [ … ] }`) while the registry
stored them as one-file-per-`{id}` records or `.jsonl` logs — two physical shapes for one collection,
with different concurrency semantics. Those examples are now unwrapped and annotated `container: …`,
and a closure test asserts each artifact has a registry row and vice versa. The tables below give
**the record**, which is identical under either container.

---

## 2 · Bucket 1 — Case data: RAW (`input/`)

The 4 original workbooks (SS, SPA, CIH, CCR `.xlsx`). Sole source of truth; the system never writes
here.

### `case_manifest`

The intake manifest, copied verbatim from `case.json`. Read-only — `writable_by` is empty.

| Field | Type | Req | Notes |
| ----- | ---- | --- | ----- |
| `period` | `{start, end}` | ✅ | routed onward to `case_metadata` (`dashboard.md` `P-03`) |
| `entity_type` | `str` | ✅ | e.g. `sdn_bhd` |
| `country` | `str` | ✅ | e.g. `Malaysia` |
| *per-file* `outlet` | `str` | ✅ | routed onward to `file_profiles`, per file (`P-03`) |

See `dashboard.md § P-03` for the full field→home routing table.

---

## 3 · Bucket 2 — Case data: DERIVED

Immutable / append-only, recomputable, read-only downstream. **Canonical data never mutates** —
things learned about it append as `append_note` (§ 10).

### `case_metadata`

Case-level config. Snapshots `input/registry` + `input/tie_catalogue` so a run reads against the
rules in force when it ran.

| Field | Type | Req | Notes |
| ----- | ---- | --- | ----- |
| `case_id` | `str` | ✅ | `chua-a-2026-02` |
| `mode` | `enum(accounting, tax)` | ✅ | |
| `period` | `{start, end}` | ✅ | from `case_manifest` (`P-03`). Every recon is period-scoped |
| `registry_version` | `str` | ✅ | `acct-1.0` |
| `measures[]` | `[]{}` | ✅ | `{ path, kind, normal_side, description }` — `path` e.g. `sales.net`, `kind` e.g. `monetary`, `normal_side` `debit`\|`credit` |
| `catalogue_version` | `str` | ✅ | `1.0` |
| `tolerance_policies` | `{}` | ✅ | keyed policy objects: `exact`, `cash_rounding`, `lag_window`, `lag_and_fee` |
| `tie_types[]` | `[]{}` | ✅ | `{ tie_type, lhs_measure_prefixes[], rhs_measures[], default_align_on[], default_tolerance }` |
| `append_note` | `[]` \| `null` | | inline append-notes on `ref_type: case` |

### `client_metadata`

Client identity **metadata only**. `hints` / `confirmed_ties` are deliberately absent — that
knowledge lives in `case_state_working_notes` (B3) and `recon_data` / `recon_plan`.

| Field | Type | Req | Notes |
| ----- | ---- | --- | ----- |
| `client_id` | `str` | ✅ | `chua-a` |
| `updated_at` | `ts` | ✅ | |

### `file_profiles/<file_id>.json`

One profile per file. **A file is an artifact with a stable identity** — `key` is a *label* a
re-sent corrected workbook inherits; `file_id` is what anything durable points at.

| Field | Type | Req | Notes |
| ----- | ---- | --- | ----- |
| `file_id` | `str` | ✅ | `file-001` — stable, **never reused**. Minted at projection, idempotent on `content_hash` (§ 14.1) |
| `key` | `str` | ✅ | short mnemonic LABEL (`SS`), unique within a case *at a time* |
| `filename` | `str` | ✅ | `chua-a-Sales-Summary-Feb'26.xlsx` |
| `content_hash` | `str` | ✅ | detects a byte-identical re-upload. On disk today this is `sha256` — the name is what the projection maps |
| `uploaded_at` | `ts` | ✅ | |
| `by_entity` | `Entity` | ✅ | `human` on intake |
| `supersedes` | `str` \| `null` | ✅ | `file_id` this version replaces |
| `superseded_by` | `str` \| `null` | ✅ | set when a corrected file arrives |
| `sheets[]` | `[]str` | ✅ | |
| `money_columns[]` | `[]str` | ✅ | `["T", "R", "AL"]` |
| `columns[]` | `[]{column, column_header, measure}` | ✅ | the **column → measure map**. Derived from `input/tie_catalogue`'s column references — the same source `money_columns` comes from. This is what supplies the `measure` a resolved `column` ref was already specified to return, and what assigns `measure` to a transaction (§ 14.2) |
| `outlet` | `str` | ✅ | per-file, from `case_manifest` (`P-03`) |
| *per sheet* `header_row` | `int` | ✅ | profiler-supplied |
| *per sheet* `data_row_start` / `data_row_end` | `int` | ✅ | profiler-supplied |
| *per sheet* `date_axis` | `str` | ✅ | profiler-supplied |
| *per sheet* `anomaly_notes[]` | `[]` | ✅ | the source that projects into `append_note_accrued` |
| `append_note` | `[]` \| `null` | | inline notes for `ref_type` `file` / `column` / `cell` / `tender` |

✅ **`column` / `cell` ref_ids use `file_id`, not the mnemonic** — `file-001!Sheet1!AL`. The ref_id
stays a **delimited string** (comparable and hashable as a unit); the structure lives in what
`resolve()` returns:

| | Shape |
| --- | ----- |
| the reference (opaque, hashable) | `{ "ref_type": "column", "ref_id": "file-001!Sheet1!AL" }` |
| what `resolve()` returns | `{ file_id, key, sheet, column, column_header, measure }` |

### `case_all_transactions`

One row per transaction, keyed by `transaction_id`. The inline anchor for transaction append-notes.

| Field | Type | Req | Notes |
| ----- | ---- | --- | ----- |
| `transaction_id` | `str` | ✅ | 8-char hash (`3f66dd6b`) — stable |
| `value` | `float` | ✅ | |
| `source_cell` | `str` | ✅ | `C9` |
| `measure` | `str` \| `null` | ✅ | measure path (`clearing.cash`). Assigned at projection from the row's **source column** via `file_profiles.columns[]` — a measure is a property of the column, not the row (§ 14.2). Null on all 4993 rows until that step exists; `transaction_group` is blocked behind it |
| `number_format` | `str` \| `null` | ✅ | null on all rows today. **No downstream consumer** — populate at extraction if free, otherwise leave it and do not build for it |
| `dims` | `{period, outlet}` | ✅ | |
| `note` | | ✅ | present on disk today |
| `edit_log` | | ✅ | present on disk today |
| `append_note` | `[]` \| `null` | | inline notes for `ref_type: transaction` |

### `recon_data` — `_definition` + `_results`

**One entry per reconciliation, primary or cross, in the same artifact**, discriminated by
`recon_type`. Split into two stored artifacts because the definition is immutable and the results
are an append-only time series — *"time is the independent variable for the result"*.

**`recon_data_definition`** — immutable, `system` only.

| Field | Type | Req | Notes |
| ----- | ---- | --- | ----- |
| `id` | `str` | ✅ | `recon-NNN` (primary) / `recon-xNN` (cross) |
| `recon_type` | `enum(primary-recon, cross-recon)` | ✅ | governs the shape of both sides |
| `about` | `str` | ✅ | human string: what this recon checks |
| `side_a` / `side_b` | `{}` | ✅ | shape depends on `recon_type` — below |
| `append_note` | `[]` \| `null` | | inline notes for `ref_type: recon` |

| `recon_type` | side shape |
| ------------ | ---------- |
| `primary-recon` | sheet locator — `{ file, sheet, columns[], rows }` |
| `cross-recon` | recon ref — `{ recon_ids[], measure, days[] }` (a cross-recon can feed a higher cross-recon) |

**`recon_data_results`** — append-only log. A re-dispatch **appends** a second entry (via `attempt`)
rather than overwriting the first.

| Field | Type | Req | Notes |
| ----- | ---- | --- | ----- |
| `created_at` | `ts` | ✅ | |
| `session_id` | `str` | ✅ | |
| `by_entity` | `Entity` | ✅ | `subA-recon` / `subA-crosstie` / `system` |
| `attempt` | `int` | ✅ | |
| `verdict` | `enum` | ✅ | verdict enum, § 11 |
| `gate` | `{}` | ✅ | the `suba-recon-gate`'s verdict on *this* measurement, inline. **Code-written, never an LLM** |
| `gate.exit` | `enum` | ✅ | exit enum, § 11 |
| `gate.exit_code` | `int` \| `null` | ✅ | `null` for `not_gated` |
| `gate.checks[]` | `[]{check, result, note?, errors?}` | ✅ | `result` ∈ `pass` `fail` `skipped` `not_applicable`. **`[]` ⟺ `exit == not_gated`** — a migrated round writes a `{check: "migrated", result: "not_applicable"}` sentinel, never a bare `[]` (§ 14.7) |
| *primary* `matched` | `str` | | `"28/28"` |
| *primary* `lhs_sum` / `rhs_sum` | `float` | | |
| *primary* `residuals[]` | `[]{day, diff}` | | |
| *primary* `cell_refs` / `day_grid` | | | optional, bulky — kept behind `get_recon`, never in a headline |
| *cross* `net` | `{day: amount}` | | |
| *cross* `nets_to_zero` | `bool` | | |
| *on failure* `partial_call_log` | `{turn, tool_calls}` | | carried into the re-dispatch |

🚩 **`gate.checks` is empty on every migrated historical round** — only the exit name was persisted.
Project them as `checks: []` with the note preserved; do **not** synthesise a passing check.

**Where each gate's result lives** — a gate result attaches to the record of the thing it judged, so
the three never share a record:

| Gate | Judges | Home |
| ---- | ------ | ---- |
| `suba-recon-gate` | one measurement | `recon_data_results[].gate` |
| `agent-recon-gate` | a task | `recon_agent_submitTo_orch[].gate` |
| `orch-gate` | a round | `orch_state_accrued.rounds[]` (`verdict` + `manifest`) |

### `recon_data_report`

Deterministic (no-LLM) **directory / index** over `recon_data` + `recon_plan` — see which recon is
which, and its two sides, without opening the full file. Regenerated on change; never hand-edited.

| Field | Type | Req | Notes |
| ----- | ---- | --- | ----- |
| `id` | `str` | ✅ | |
| `recon_type` | `enum` | ✅ | |
| `about` | `str` | ✅ | |
| `side_a` / `side_b` | `{}` | ✅ | copied from the definition |
| `phase` | `enum` | ✅ | from `recon_plan` (§ 11) |
| `latest_verdict` | `enum` | ✅ | from the latest result |
| `updated_at` | `ts` | ✅ | |

### `transaction_group`

Append-only, assembler-based: a group of transactions + the arithmetic applied → a value. Not a
two-sided recon (e.g. "sum of VISA sales"). Produced by a **deterministic calc tool, never the LLM**.

| Field | Type | Req | Notes |
| ----- | ---- | --- | ----- |
| `id` | `str` | ✅ | `tg-NNN` |
| `measure` | `str` | ✅ | what it measures — `clearing.card.visa` |
| `ref.transaction_ids[]` | `[]str` | ✅ | **every contributing row** — stable ids, not a cell range, so the number is traceable |
| `ref.headers[]` | `[]{file, sheet, column, column_header}` | ✅ | |
| `arithmetic_done[]` | `[]enum` | ✅ | `sum` only for now (a `diff` is a signed `sum`) |
| `value` | `float` | ✅ | |
| `label` | `str` | ✅ | assembler-templated, **no LLM**: `"{arithmetic_done} · {column_header or measure} · ({file}!{sheet}!{column}) · {period}"` |
| `created_at` | `ts` | ✅ | |
| `by_entity` | `Entity` | ✅ | `system` |

🚩 **No producer** — blocked on `measure` (`dashboard.md`), one level deeper than "not built yet".

### `append_note_accrued`

The case-wide pool of every `append_note`. **Dual storage:** inline on the data item *and* here —
which is why `appended_to` is required. See § 10 for the record and the attach map.

---

## 4 · Bucket 3 — Case state

Evolving reasoning or status; projections over the append-only sources.

### `recon_plan`

The mutable projection that governs `recon_data`: one entry per planned reconciliation, carrying its
`phase` and a pointer to the recon its actions cause results to be appended to.

| Field | Type | Req | Notes |
| ----- | ---- | --- | ----- |
| `id` | `str` | ✅ | `plan-NN` |
| `recon_id` | `str` | ✅ | the `recon_data` entry it governs |
| `about` | `str` | ✅ | |
| `phase` | `enum` | ✅ | phase enum, § 11 |
| `created_at` | `ts` | ✅ | |
| `by_entity` | `Entity` | ✅ | |
| `rationale` | `str` \| `null` | ✅ | why proposed / waived / … |
| `exception` | `{days, question_id}` \| `null` | ✅ | set when `tied_with_open_exception`. `question_id` resolves into `questions` |

### `case_state_working_notes`

One consolidated, typed reasoning log — replaces separate `hypotheses` + `findings` + narrative
`notes`. **Case-scoped and shared**: agent-recon and the profiler write here. (The orchestrator's
run narrative goes to `orch_state.orch_working_notes` instead — a hypothesis about the numbers is
case knowledge; *"why I dispatched task-004"* is run narrative.)

| Field | Type | Req | Notes |
| ----- | ---- | --- | ----- |
| `id` | `str` | ✅ | `wn-NNN` |
| `created_at` | `ts` | ✅ | |
| `by_entity` | `Entity` | ✅ | |
| `session_id` | `str` | ✅ | **mandatory, single** — not part of `pointed_id` |
| `pointed_id[]` | `[]Ref` | | optional list — what the note *points at* |
| `note_type` | `enum(hypothesis, user_question)` | ✅ | |
| `note_content[]` | `[]{}` | ✅ | **object list, append-only** — a hypothesis is never "done" just because findings exist; keep appending as reasoning continues |

`note_content[]` entry, by `note_type`:

| `note_type` | Fields |
| ----------- | ------ |
| `hypothesis` | `hypothesis` (str) · `findings[]` · `residual_gap` (str) |
| `user_question` | `question_id` (→ `questions`; **text is not duplicated here**) · `interpretation` · `residual_gap` |

Both carry `residual_gap` — continuity quality, what is still unexplained.

**What dissolved into this (no overlap):** tie outcome → `recon_data`; tie status → `recon_plan`;
standalone `findings` → evidence *inside* a note, an append-note, or a recon result; residual
correlation → the netting is a recon result (`nets_to_zero`), the leftover is `residual_gap`;
profiler data-quality findings → append-notes; freeform narrative → `orch_working_notes`.

### `questions`

Canonical record of every question raised. Added because `q-NN` was referenced from
`recon_plan.exception.question_id` and the orch's `blocked_on` but **no artifact stored it**.

| Field | Type | Req | Notes |
| ----- | ---- | --- | ----- |
| `id` | `str` | ✅ | `q-NN` |
| `created_at` | `ts` | ✅ | |
| `by_entity` | `Entity` | ✅ | **who raised it** — profiler, agent-recon and orch pool in one place, so "what is outstanding" is one filtered read |
| `session_id` | `str` | ✅ | where it was raised |
| `question` | `str` | ✅ | |
| `kind` | `enum(fact, decision)` | ✅ | a decision needs a choice, not a fact |
| `status` | `enum(open, answered, withdrawn)` | ✅ | `withdrawn` mirrors a gap's `abandoned` — a re-plan can make a question moot |
| `asked_at` | `ts` \| `null` | ✅ | null while queued but not yet surfaced to the human |
| `blocks[]` | `[]Ref` | ✅ | **References to DURABLE records only.** A `gap` ref was deliberately removed — a gap is thread-scoped and round-overwritten, so the pointer would dangle |
| `answer` | `{text, answered_at, by_entity}` \| `null` | ✅ | |

**Why B3, not B4** — not computed from raw, mutates as the analysis proceeds (`open` → `answered`),
and outlives any one session: a question raised in `session-11` can block a recon answered in
`session-14`.

---

## 5 · Bucket 4 — Session memory

Scoped to one conversation.

### `turns`

Unified inbound log — every inbound thing is a turn with a `type` discriminator (`inbox.jsonl` was
folded in and removed). The orchestrator triggers on **unhandled** turns.

| Field | Type | Req | Notes |
| ----- | ---- | --- | ----- |
| `turn_id` | `str` | ✅ | `turn-NNN` |
| `created_at` | `ts` | ✅ | |
| `type` | `enum(user, assistant, event)` | ✅ | discriminator |
| `by_entity` | `Entity` | ✅ | `human` · `orchestrator` · `intent-classifier` |
| `handled_by` | `str` \| `null` | ✅ | **the claim marker.** Holds the claiming *thread id*, not a bool — unhandled rows are a work queue any worker can pick up, and two workers both read `false`. An id makes claiming a compare-and-set. Set at close-out (§ 14.3) |
| `handled_at` | `ts` \| `null` | ✅ | |
| *user* `text` | `str` | ✅ | the query text |
| *user* `answers_question` | `str` \| `null` | ✅ | `q-02` when it arrived via the `answer` command, which binds to a named q-id and bypasses the classifier — without this the binding is lost on disk |
| *assistant* `reply_id` | `Ref` | ✅ | a **Reference** into B6, never the prose |
| *event* `event` | `enum(plan_accept, user_answer)` | ✅ | the human actions already named in the Entity table |
| *event* `payload` | `{}` | ✅ | |

The user query is written here **before** the orch is started, and the trigger carries `turn-042`,
never the query text. An **assistant-type turn** is appended after a reply — that is what lets the
next query's `chat_compaction` see the answer.

### `session_metadata`

Slim manifest for the frontend conversation listing. State fields (`plan_status`,
`pending_questions`, `confirmed`, `budgets`, `wake_count`) are gone — they are case/orch state now.

| Field | Type | Req | Notes |
| ----- | ---- | --- | ----- |
| `session_id` | `str` | ✅ | `session-12` |
| `created_at` | `ts` | ✅ | |
| `case_id` | `str` | ✅ | |
| `title` | `str` | ✅ | |
| `phase` | `enum` | ✅ | `active-last-24-hr` · `inactive` · `deleted` — **never hard-deleted** |

### `chat_compaction`

The compacted conversation, **structured into buckets rather than prose**. A read-time projection
over `turns.jsonl`, re-derived from the raw log and **never from the previous compaction** —
recursive summaries cascade, and the loss is invisible.

| Field | Type | Req | Notes |
| ----- | ---- | --- | ----- |
| `compaction_id` | `str` | ✅ | `comp-NNN` |
| `created_at` | `ts` | ✅ | |
| `covers_turns` | `[first, last]` | ✅ | later turns stay verbatim |
| `decisions[]` | `[]str` | ✅ | |
| `open_questions[]` | `[]Ref` | ✅ | `{ref_type: "question"}` |
| `user_constraints[]` | `[]str` | ✅ | |
| `facts[]` | `[]str` | ✅ | carries the id (`"VISA Feb total = 17703.1 (tg-001)"`). **Re-resolved at regeneration, never copied forward** — otherwise a corrected `tg-001` leaves this asserting the old figure forever |
| `next_step` | `str` | ✅ | |

Structured buckets, not prose: prose erases the provenance that lets an agent revisit its own
reasoning, and drops exact ids and numbers whose importance only shows up later.

### `recon_agent_submitTo_orch`

agent-recon's output and the upward half of the orch↔agent-recon boundary. Written once at SUBMIT,
append-only, immutable. **The write itself is what wakes the orch** (database-first, upward too).

| Field | Type | Req | Notes |
| ----- | ---- | --- | ----- |
| `task_id` | `str` | ✅ | the key — `task` is already a `ref_type` |
| `created_at` | `ts` | ✅ | |
| `by_entity` | `Entity` | ✅ | `agent-recon-NNN` |
| `session_id` | `str` | ✅ | |
| `gate` | `{passed, checks[]}` | ✅ | the `agent-recon-gate`. **Code, never an LLM.** Lives here, not on `orch_state.tasks[]` — this is the task's record of completion, and `orch_state` is orch-owned |
| `produced[]` | `[]Ref` | ✅ | **assembled by code, never LLM-written** — derived by *observation*: every record the task's tools wrote |

**No prose, no `_assembler_details`** — mirrors `orch_submitTo_user` minus two things:

| | `orch_submitTo_user` (orch → user) | `recon_agent_submitTo_orch` (agent-recon → orch) |
| --- | --- | --- |
| prose | ✅ `reply`, LLM-authored | ❌ none — a record plus an id; thoughts do not cross layers |
| references | ✅ `references[]` | ✅ `produced[]` — same rule, code-assembled |
| expanded payloads | ✅ `orch_submitTo_user_assembler_details` | ❌ none — the orch **can** fetch, so it PULLs from `produced[]`; the user cannot, so theirs are PUSHed with payloads |

### `orch_state` (A1)

Current working state, **rewritten each round — current snapshot only, no history**. Never injected
into the model's context: the model mutates it through typed COMMIT calls and sees only a *rendered
plan*; code reads the structure. Scoped to a **query thread**, not a session and not a case.

> **The orch owns no facts.** Every number, verdict, cell, transaction and profile belongs to the
> database. Anything fact-shaped here is a `Reference`.

| Field | Type | Req | Notes |
| ----- | ---- | --- | ----- |
| `case_id` | `str` | ✅ | |
| `session_id` | `str` | ✅ | |
| `answers_turn` | `str` | ✅ | the **originating** turn — this thread's stable identity, and what `orch_submitTo_user` cites. Query text is **not** copied |
| `resumed_by[]` | `[]Ref` | ✅ | turns that later fed the same thread — a blocked run resumes when the human answers |
| `created_at` / `updated_at` | `ts` | ✅ | |
| `goal.user_intent` | `str` | ✅ | free text — what the user is trying to accomplish |
| `goal.objectives[]` | `[]{id, text, status}` | ✅ | `obj-NN`; `status` ∈ `open` `met` `blocked` — **computed, never model-set** |
| `orch_plan[]` | `[]{}` | ✅ | the orch's high-level plan — below. Distinct from `recon_plan` (B3), which is agent-recon's detailed per-recon todo |
| `tasks[]` | `[]{}` | ✅ | below |
| `orch_working_notes[]` | `[]{}` | ✅ | append-only, **orch-only and run-scoped** — below |
| `convergence` | `{rounds_without_new_records, last_seen{recon_result_at, working_note_id}}` | ✅ | code-owned. `last_seen` is the `orch_findings_log` cursor |
| `budget` | `{rounds_used, max_rounds, dispatches_used}` | ✅ | code-owned, never model-set |
| `fetched[]` | `[]{}` | ✅ | the retrieval ledger — below |
| `synthesis` | `{draft_reply, claims[]}` | | populated **only in phase 5**. `claims[]` = `{text, evidence[]Ref}` |

**Not stored:** the round verdict (derived from gap statuses), chat history, the user query text, the
`orch_findings_log` slice — all per-round *input*.

**`orch_plan[]`** — entries keep the `gap-` prefix; a plan is a list of gaps to close.

| Field | Type | Req | Notes |
| ----- | ---- | --- | ----- |
| `id` | `str` | ✅ | `gap-NN` |
| `objective_id` | `str` | ✅ | which objective it serves |
| `description` | `str` | ✅ | |
| `depends_on[]` | `[]str` | ✅ | gap ids that must resolve first (series vs parallel) |
| `resolution_plan` | `str` | ✅ | |
| `status` | `enum` | ✅ | `queued` `assigned` `resolved` `blocked_on_user` `abandoned` |
| `resolved_by[]` | `[]Ref` | ✅ | **evidence.** A list — one gap can be closed by several things. The orch-gate checks every resolved gap has a non-empty `resolved_by` **and** that every Reference in it resolves |
| `blocked_on` | `Ref` \| `null` | ✅ | `{ref_type: "question"}` when blocked |

**`tasks[]`**

| Field | Type | Req | Notes |
| ----- | ---- | --- | ----- |
| `id` | `str` | ✅ | `task-NNN` |
| `gap_id` | `str` | ✅ | what it addresses |
| `round` | `int` | ✅ | one orch loop turn — within = parallel, across = series |
| `entity` | `Entity` | ✅ | `agent-recon-NNN` |
| `recon_ids[]` | `[]Ref` | ✅ | which recons this task is about; a list because one task can cover a family. **References only** — never a copy of `side_a`/`side_b`/`recon_type`/`about`, so a re-dispatch reads whatever is current |
| `dispatch` | `str` | ✅ | NEW reasoning by the orch, not a copy — stays prose |
| `status` | `enum(queued, dispatched, returned, failed)` | ✅ | |

**No `result_ref`** — `recon_agent_submitTo_orch` is keyed *by* `task_id`, so the result is found
from the task's own id, and `status` says whether it has landed.

**`orch_working_notes[]`**

| Field | Type | Req | Notes |
| ----- | ---- | --- | ----- |
| `round` | `int` | ✅ | |
| `created_at` | `ts` | ✅ | |
| `by_entity` | `Entity` | ✅ | `orchestrator` |
| `type` | `enum(observation, decision, replan)` | ✅ | |
| `pointed_id[]` | `[]Ref` | ✅ | |
| `content` | `str` | ✅ | narrative about the **run**, not the numbers |

**`fetched[]`** — every read-tool call appends; injected each round. Written by `resolve()` itself,
so it costs one line and cannot be forgotten at a call site. **No pre-fetch** — nothing is fetched
until the orch asks.

| Field | Type | Req | Notes |
| ----- | ---- | --- | ----- |
| `ref_type` / `ref_id` | `str` | ✅ | what was read |
| `for_gap` | `str` | ✅ | why |
| `resolved_at` | `ts` | ✅ | |
| `value_hash` | `str` | ✅ | |
| `value` | `{}` | | **MUTABLE records only** — B3 state (`recon_plan`, `case_state_working_notes`, `questions`). B2 is immutable/recomputable, so the hash is enough |

Two rules keep this from becoming a second copy of the database: **store values only for what can
change**, and **dedup for budget, never for value** — `fetched[]` stops re-fetching *within* a
round; it must never become "already read last round, reuse it".

### `orch_state_accrued` (A2)

Append-only, one record per round, of every run. **Written by code at the end of each round; never
hand-edited.** This is the orch's sidechain — internal rounds accrue here and never enter the chat
history the orch sees.

| Field | Type | Req | Notes |
| ----- | ---- | --- | ----- |
| `round` | `int` | ✅ | |
| `created_at` | `ts` | ✅ | |
| `session_id` | `str` | ✅ | |
| `answers_turn` | `str` | ✅ | |
| `verdict` | `enum` | ✅ | the **orch-gate's** result for this round (§ 7) |
| `manifest` | `{}` | ✅ | `require_user_action[]` · `remaining_require_user_action[]` · `flags[]` — **ids / References only** |
| `gaps_snapshot[]` | `[]{id, status}` | ✅ | status only, not full gaps |
| `tasks_dispatched[]` | `[]str` | ✅ | |
| `notes_added` | `int` | ✅ | |
| `state_hash` | `str` | ✅ | **stall detection** — an identical hash two rounds running means the loop produced records but nothing changed. Content: gap ids + statuses + dispatched task ids. Deliberately **excludes timestamps and counters** — include those and it never matches, so it never fires |

**A1 = fold(A2).** A2 is the truth, A1 the fast path; a drifted A1 is rebuilt. Two things ride on
the fold beyond recovery: it retires the stored round verdict (a replay beats a stored copy), and it
makes a `gap` Reference resolvable after its thread ends — `questions.json` is case-scoped and points
at gaps, but A1 is thread-scoped and overwritten each round.

Faithful replay needs faithful resolution — hence `fetched[]` recording what each read *returned*.
Replaying `turn-042` weeks later resolves against *current* records, so a figure corrected since
makes the replay compute a different answer **silently**, because the replay looks successful.

---

## 6 · Buckets 5 & 6

### `llm_calls` (B5)

Raw LLM-call log, every request and response. **The one audit artifact not reconstructable** from
the other buckets. Every LLM call goes through the single `llm_client` wrapper, which writes the row.

The **minimum contract** — the producer already exists, so this pins what may be relied on rather
than specifying the writer (§ 14.6):

| Field | Type | Req | Notes |
| ----- | ---- | --- | ----- |
| `created_at` | `ts` | ✅ | |
| `by_entity` | `Entity` | ✅ | |
| `session_id` | `str` | ✅ | |
| `thread` / `round` / `phase` | `str` / `int` / `str` | ✅ | **the correlation key.** `runs/` holds the assembled context *upstream* of the call and this holds the call — without a shared key they cannot be lined up, which is the debugging job `runs/` exists for |
| `model` | `str` | ✅ | |
| `request` / `response` | `{}` | ✅ | |
| `usage` / `latency_ms` | `{}` / `int` | | |

Enforced by a **schema test**, not the closure test: no `ref_type` resolves into this file, so
reference closure can never reach it.

### `software_improvements` (B5)

Append-only meta-log where any entity recommends new fields / json-shape changes as it works. Append
new items; never edit existing ones.

| Field | Type | Req | Notes |
| ----- | ---- | --- | ----- |
| `improvement_id` | `str` | ✅ | `imp-NNN` |
| `created_at` | `ts` | ✅ | |
| `by_entity` | `Entity` | ✅ | |
| `session_id` | `str` | ✅ | |
| `other_involved_id[]` | `[]Ref` | ✅ | related References |
| `message` | `str` | ✅ | |

✅ **No separate audit event log.** Every record in every bucket already carries `created_at` +
`by_entity` and is append-only — that *is* the contemporaneous audit record. A chronological
"who did what when" trail is a **derived view** over those timestamps, generated on demand, not a
stored source of truth.

### `software_defects` (B6)

Data-quality defects surfaced (E22-style), projected from profiler findings + `correction`
append-notes.

| Field | Type | Req | Notes |
| ----- | ---- | --- | ----- |
| `id` | `str` | ✅ | `def-NNN` |
| `created_at` | `ts` | ✅ | |
| `by_entity` | `Entity` | ✅ | who **projected** it (`system`); provenance is `derived_from` |
| `defect_class` | `enum` | ✅ | seeded from what `profiler_scan` already emits — `suspect_cross_period_formula` |
| `appears_at[]` | `[]Ref` | ✅ | `cell` / `column` / `file`. Needs `file_id` minted (§ 14.1) before a `cell` ref exists; ships on `column`/`file` meanwhile |
| `message` | `str` | ✅ | |
| `empirical_evidence[]` | `[]str` | ✅ | `"E22 = '=D5-D21'"`. Same field name as `append_note` — not a new one |
| `derived_from[]` | `[]Ref` | ✅ | the append-note(s) it projects from — what makes it regenerable |

**No `status`.** B6 is *"a projection regenerated from the buckets"* and `reAct.md R-15` makes a
defect **output, not state** — it blocks nothing. Projections are regenerated, never statused.

**One origin.** Where close-out flags something with no upstream note, it writes the **append-note
first** and projects the defect from it, rather than hand-writing a defect record — otherwise the
artifact has two origins and the projection can no longer be regenerated. The ordering constraint is
unchanged: the record must exist before `assemble` runs (§ 14.4).

### `orch_submitTo_user` (B6)

The final answer to a query. Orch drafts (`orch_state.synthesis.draft_reply`) → critic checks → the
finalized answer lands here. **Two-part: prose + assembled refs.**

| Field | Type | Req | Notes |
| ----- | ---- | --- | ----- |
| `reply_id` | `str` | ✅ | `reply-NNN` |
| `created_at` | `ts` | ✅ | |
| `answers_turn` | `str` | ✅ | the query it answers (→ `turns`) |
| `reply` | `str` | ✅ | markdown prose — concise, query-adaptive, LLM-authored, already critic-passed. A prose string because queries vary too much to over-structure |
| `references[]` | `[]Ref` | ✅ | **assembled deterministically** from what changed in the buckets this turn — never LLM-invented. This is the anti-hallucination split |

No `critic_checked` flag — the assembler only runs *after* the critic passes (a fixed pipeline
stage), so the flag is moot. Because the system is Cursor-like — it edits the workspace and the user
inspects it directly — the prose should **summarize and deep-link**, not reproduce bucket data.

### `orch_submitTo_user_assembler_details` (B6)

The expanded data behind a reply's `references`, so the frontend renders evidence widgets and every
claim is traceable. One block per assembled item.

| Field | Type | Req | Notes |
| ----- | ---- | --- | ----- |
| `reply_id` | `str` | ✅ | |
| `assembled[].kind` | `enum` | ✅ | below |
| `assembled[].ref` | `Ref` | ✅ | |
| `assembled[].data` | `{}` | ✅ | shape depends on `kind` |
| `assembled[].source` | `str` | ✅ | which artifact(s) it was assembled from |

| `kind` | `ref_type` | `data` carries | `source` |
| ------ | ---------- | -------------- | -------- |
| `reconciliation` | `recon` | `about`, `recon_type`, `phase`, `latest{verdict, matched, lhs_sum, rhs_sum, residuals[], explained[]}` | `recon_data` / `recon_data_report` |
| `file_explanation` | `file` | `file`, `sheets[]`, `money_columns[]`, `anomaly_notes[]`, `append_notes[]` | `file_profiles/` + `append_note_accrued` |
| `transaction` | `transaction` | `value`, `source_cell`, `measure`, `dims{}`, `append_notes[]` | `case_all_transactions` + `append_note_accrued` |
| `calculation` | `transaction_group` | `label`, `value`, `arithmetic_done[]`, `transaction_ids[]` | `transaction_group` |
| `hypothesis` | `working-note` | `hypothesis`, `findings[]`, `residual_gap` | `case_state_working_notes` |
| `user_question` | `working-note` | `question`, `user_answer`, `interpretation` | `case_state_working_notes` |
| `defect` | `defect` | `defect_class`, `message`, `empirical_evidence[]`, `appears_at[]` | `software_defects` + `append_note_accrued` |

Extend `kind` as new query shapes appear — and **the test is the fix, not the row** (§ 14.4): every
`ref_type` that can appear in `orch_submitTo_user.references[]` must have a `kind` here. `defect` was
missing while `database.md`'s own `references[]` example cited `def-002`.

---

## 7 · Views — schema, but nothing stores them

Neither is an artifact: nothing persists them, nothing writes to them, and neither appears in the
registry (§ 1).

### `orch_findings_log` — a view

Code merges three append-only database sources into one stream ordered by `created_at`:
`recon_data.results` + `case_state_working_notes` + `append_note_accrued`. Nothing here is new data —
every entry is a **pointer plus a headline**. Recomputed at OBSERVE every round, so it cannot drift
from its sources. **Nobody maintains it** — there is nothing to write to.

| Field | Type | Req | Notes |
| ----- | ---- | --- | ----- |
| `thread` | `str` | ✅ | `turn-042` |
| `cursor` | `int` | ✅ | highest `seq` the orch has already been shown. **Lives in `orch_state.convergence.last_seen`** |
| `entries[].seq` | `int` | ✅ | monotonic within the thread. **Explicit, not positional** — transcript position is lost the moment `chat_compaction` drops a round |
| `entries[].created_at` | `ts` | ✅ | |
| `entries[].by_entity` | `Entity` | ✅ | |
| `entries[].source` | `enum` | ✅ | `recon_data.results` · `case_state_working_notes` · `append_note_accrued` |
| `entries[].ref` | `Ref` | ✅ | |
| `entries[].headline` | `{}` | ✅ | **headline only** — bulky fields (`day_grid`, `cell_refs`) stay behind `get_recon` |
| `entries[].restates` | `int` \| `null` | ✅ | earlier `seq` about the **same ref**. **Factual only, never evaluative** |

Only the slice **after the cursor** is injected each round; the slice has no name of its own.
`entries.length == 0` for a round *is* the convergence signal. The whole log still matters, because
a `restates` pointer can name a `seq` from before the cursor — resolving it needs a read tool
(`get_orch_findings_log()`), not an injection.

**Immutable and append-only — no supersession flag.** Nothing is marked *superseded*, *stale* or
*wrong*. A later reading is not automatically the correct one: if round 4 contradicts round 2, that
contradiction **is information** — possibly a genuine change, possibly an error in the newer run. A
`superseded: true` flag would quietly discard it and would require code to make a correctness
judgement it has no basis for.

### `orch_gate` — a struct

Computed at gate time from gap statuses, then **persisted onto the round record in
`orch_state_accrued.rounds[]`** — the `verdict` and `manifest` fields there *are* this struct. Same
rule as the other two gates: a gate result lives on the record of the thing it judged. The manifest
is the **source**; the verdict is a projection of it.

| Field | Type | Req | Notes |
| ----- | ---- | --- | ----- |
| `verdict` | `enum` | ✅ | `goal_met` · `goal_met_with_exceptions` · `converged` · `budget_hit`. Distinct from a **recon** verdict |
| `computed_at` | `ts` | ✅ | |
| `manifest.require_user_action[]` | `[]{gap_id, question_id}` | ✅ | |
| `manifest.remaining_require_user_action[]` | `[]{gap_id}` | ✅ | |
| `manifest.flags[]` | `[]Ref` | ✅ | e.g. `{ref_type: "defect"}` |
| `satisfied[]` | `[]{objective_id, gaps_resolved}` | ✅ | `"2/2"` |

✅ **The manifest is a `Reference` set, not a render** — ids only. The question text lives in
`questions`, the gap description in `orch_plan[]`. The gate's job is to say *which* things are
outstanding, not to restate them; CLOSE-OUT's prose is where text belongs.

---

## 8 · Entity

The actors that produce data, events or append-notes. `by_entity` (everywhere) draws from this enum.
Instances append a number where more than one can exist; singletons-per-turn do not.

| Entity | Layer / role | Instance id? |
| ------ | ------------ | ------------ |
| `intent-classifier` | router above the orchestrator — chat vs orchestrator | no |
| `chat` | non-project branch — toolless chat agent | no |
| `orchestrator` | layer 1 — whole-query goal owner; quarantined from raw data | no |
| `agent-recon` | layer 2 — one scoped sub-goal; recursive mini-lead | `agent-recon-NNN` |
| `subA-recon` | typed leaf tool — numeric diagnostician; sole raw-CellStore path | `subA-recon-NNN` |
| `subA-crosstie` | typed leaf tool — cross-family escalation | `subA-crosstie-NNN` |
| `critic` | verify phase — refute-it pass before submit | no |
| `human` | the user — answers, approvals | no |
| `system` | deterministic code — non-LLM emitters, the harness | no |
| `profiler` | p1/p2 pipeline — emits case data + finding rows | no |

---

## 9 · Reference

The canonical way any json points at something elsewhere: a `{ ref_type, ref_id }` pair. Used by
`pointed_id`, `orch_submitTo_user.references`, `software_improvements.other_involved_id`,
`append_note.appended_to`, `produced[]`, `resolved_by[]`, `blocks[]`, and assembler-details `ref`.

**This table defines what a Reference *is*; `assembler.md` defines how one is *resolved*.** The two
are closed over each other: every row here must have a registered resolver, and every id prefix in
use must have a row here.

| `ref_type` | `ref_id` format | Resolves into |
| ---------- | --------------- | ------------- |
| `recon` | `recon-NNN` / `recon-xNN` | B2 `recon_data` |
| `recon-plan` | `plan-NN` | B3 `recon_plan` |
| `transaction` | 8-char hash (`3f66dd6b`) | B2 `case_all_transactions` |
| `transaction-group` | `tg-NNN` | B2 `transaction_group` |
| `working-note` | `wn-NNN` | B3 `case_state_working_notes` |
| `append-note` | `note-NNN` | B2 `append_note_accrued` |
| `defect` | `def-NNN` | B6 `software_defects` |
| `file` | `file-NNN` (key `SS` is a label) | B2 `file_profiles/` |
| `column` | `file_id!sheet!col` (`file-001!Sheet1!AL`) | B2 `file_profiles/` |
| `cell` | `file_id!sheet!addr` (`file-001!Sheet1!T14`) | B2 `file_profiles/` |
| `objective` | `obj-NN` | B4 `orch_state.goal.objectives[]` |
| `gap` | `gap-NN` | B4 `orch_state.orch_plan[]` (post-thread: via the A2 fold) |
| `task` | `task-NNN` | B4 `orch_state.tasks[]` |
| `question` | `q-NN` | B3 `questions` |
| `turn` | `turn-NNN` | B4 `turns` |
| `reply` | `reply-NNN` | B6 `orch_submitTo_user` |
| `software-improvement` | `imp-NNN` | B5 `software_improvements` |
| `case` | case_id (`chua-a-2026-02`) | B2 `case_metadata` |

### Tags — same shape, but typed *values*, not records

There is nothing to fetch: **the id is the value.** Exempt from the closure test that asserts every
Reference has a resolver.

| Tag type | Value format |
| -------- | ------------ |
| `date` | ISO date (`2026-02-05`) |
| `tender` | tender name (`VISA`) |
| `measure` | measure path (`clearing.card.visa`) |

### Legacy ids — migration debt, not missing rows

**This table is the authority.** A code id with no row here means the code has not migrated, and the
fix is the migration, never a new row — adding rows to accommodate legacy ids would cement the old
architecture into the new mechanism.

| Legacy id (code) | Legacy home | Canonical here |
| ---------------- | ----------- | -------------- |
| `tie-NNN` / `xtie-NNN` | `TIE_CATALOG`, `work/tie/*.json` | `recon` — `recon-NNN` / `recon-xNN` |
| `hyp-<slug>` | `hypotheses.jsonl` | `working-note` — `wn-NNN` (`note_type: hypothesis`) |

---

## 10 · Append-note

**One name only: `append_note`.** Append-only note attached to immutable case data. Never mutate the
thing it points at; append one of these. **Dual storage:** (1) inline — an `append_note` field on the
data item (a list, or `null`); (2) case-wide — `append_note_accrued`, pooling every note for the
case, which is why `appended_to` is required: it is the anchor back to what the note is about.

| Field | Type | Req | Notes |
| ----- | ---- | --- | ----- |
| `append_note_id` | `str` | ✅ | `note-NNN` — stable, referenceable, status-flippable |
| `created_at` | `ts` | ✅ | |
| `by_entity` | `Entity` | ✅ | `human` when user-supplied |
| `session_id` | `str` | ✅ | which conversation added it |
| `appended_to[]` | `[]Ref` | ✅ | what the note is attached to |
| `type` | `enum` | ✅ | `question_queued` · `user_input` · `correction` · `general_note` |
| `message` | `str` | ✅ | |
| `empirical_evidence[]` | `[]str` | ✅ | what was actually **found** that justifies the note |
| `status` | `enum(current, superseded-or-inaccurate)` | ✅ | |

> **`empirical_evidence` rule.** Every entry must be **empirically grounded** — a concrete thing
> observed in the data (a cell value, a sum, a document fact, a dated client statement). It must NOT
> be derived reasoning or inference whose basis is not itself shown. If you cannot point at what you
> saw, it does not belong here.

**Where an `appended_to` ref attaches** — inline on that json, *plus* the case-wide pool:

| `ref_type` | Inline home |
| ---------- | ----------- |
| `file` / `column` / `cell` | `file_profiles/<file_id>.json` |
| `transaction` | `case_all_transactions` |
| `tender` | the tender's column in its `file_profile` |
| `recon` | `recon_data` entry |
| `date` | *no host* — pool only |
| `case` | `case_metadata` |

**Attach vs reference** — an append-note is *appended to* a data item (`appended_to`); a working-note
*points at* items (`pointed_id`). A volunteered fact about a specific transaction or date is an
append-note; a question that is part of an investigation is a `user_question` working-note. Different
relationship, different home.

`question_queued` carries `question_id`, not the text — its job stays *attachment* (which data item
the question is about).

---

## 11 · Enums

Defined once; referenced by every table above.

| Enum | Values |
| ---- | ------ |
| **verdict** (recon result) | `MATCHED` · `GENUINE_VARIANCE` · `MATCHED_WITH_EXPLANATIONS` · `LABEL_MISMATCH_RESOLVED` · `STRUCTURAL_MISPARSE_RESOLVED` · `TAXONOMY_GAP` · `PARKED` · `BUDGET_EXHAUSTED` · `INVALID_OUTCOME` |
| **phase** (`recon_plan`) | `proposed` · `confirmed` · `tied` · `tied_with_open_exception` · `waived` · `missing_document` · `open_exception` |
| **recon_type** | `primary-recon` (sides point to sheets) · `cross-recon` (sides point to other recon_ids) |
| **note_type** (`case_state_working_notes`) | `hypothesis` · `user_question` |
| **question.kind** | `fact` · `decision` |
| **question.status** | `open` · `answered` · `withdrawn` |
| **append_note.type** | `question_queued` · `user_input` · `correction` · `general_note` |
| **append_note.status** | `current` · `superseded-or-inaccurate` |
| **session.phase** | `active-last-24-hr` · `inactive` · `deleted` (never hard-delete) |
| **arithmetic_operations** | `sum` only for now (a `diff` is a signed `sum`); extensible later |
| **gap.status** (`orch_plan[]`) | `queued` · `assigned` · `resolved` · `blocked_on_user` · `abandoned` |
| **task.status** | `queued` · `dispatched` · `returned` · `failed` |
| **objective.status** | `open` · `met` · `blocked` — computed, never model-set |
| **orch_working_notes.type** | `observation` · `decision` · `replan` |
| **orch-gate verdict** | `goal_met` · `goal_met_with_exceptions` · `converged` · `budget_hit` |
| **gate check result** | `pass` · `fail` · `skipped` · `not_applicable` |
| **assembler kind** | `reconciliation` · `file_explanation` · `transaction` · `calculation` · `hypothesis` · `user_question` · `defect` |
| **artifact kind** (registry) | `singleton` · `record` · `log` |
| **turn.type** | `user` · `assistant` · `event` |
| **turn.event** (`type: event`) | `plan_accept` · `user_answer` |
| **defect_class** | seeded from `profiler_scan`'s vocabulary — e.g. `suspect_cross_period_formula`. Extend with the profiler, never as a second vocabulary |

### exit / exit_code — how a worker left the harness

A **stored field** on `recon_data_results[].gate`.

| Code | `exit` | Meaning |
| ---- | ------ | ------- |
| 1 | `accepted` | gate passed — the outcome stands |
| 2 | `forced_invalid_outcome` | the outcome broke the `Outcome` contract → `INVALID_OUTCOME`; fails up to the orch, no local retry |
| 3 | `parked` | needs a human before it can continue → becomes a `questions` entry |
| 4 | `forced_budget_exhausted` | hit the tool-call cap → `BUDGET_EXHAUSTED`; one re-dispatch with a larger budget, carrying `partial_call_log` |
| 5 | `turn_cap_budget_exhausted` | hit the turn cap — same route as 4 |
| — | `not_gated` | produced by deterministic code, never entered the harness. Nothing for a gate to verify |

✅ **`wall_clock_timeout` is deliberately absent.** The two budget caps already bound a worker's
work, and a clock adds a second, **non-deterministic** way for a run to end — an outcome that depends
on how fast the provider replied does not belong in an audit trail.

🚩 **4 and 5 are badly balanced today** — `_MAX_TOOL_CALLS = 18` fires at turn 6 of 14, so exit 5 is
effectively unreachable. Two fuses, one decorative.

---

## 12 · Outside the buckets

| Artifact | Notes |
| -------- | ----- |
| `input/registry/*` | versioned *source* config — the measure vocabulary. `case_metadata` snapshots it |
| `input/tie_catalogue/*` | versioned *source* config — tie types and tolerances. `case_metadata` snapshots it |

Both stay as-is: they are standalone config, not case-scoped.

---

## 13 · Open at the schema level

Only things this doc could not fill from the existing set. Nothing here is invented. Each is
**a schema slot that exists with nothing valid to put in it** — a different failure from "not built
yet", which is `dashboard.md`'s subject.

✅ **All seven now have a decided fix — § 14, and the field edits are already folded into the tables
above and into `database.md`.** This section is kept as the *diagnosis*: § 14 is much easier to
review against a statement of what was actually wrong.

| # | Item | Class | Fix |
| - | ---- | ----- | --- |
| 1 | `software_defects` has no field-level shape — **and no assembler `kind`** | field gap + closure gap | § 14.4 |
| 2 | `llm_calls` has no field-level shape | field gap (mildest — the writer exists) | § 14.6 |
| 3 | `turns` is shaped for the `user` type only, and **`handled` is unlisted** | field gap on a load-bearing field | § 14.3 |
| 4 | `case_all_transactions.measure` is null on all 4993 rows | value gap — blocks `transaction_group` | § 14.2 |
| 5 | nothing mints a `file_id` | value gap — blocks `column` / `cell` refs | § 14.1 |
| 6 | container discrepancy — wrapper arrays vs records/logs | two shapes, different concurrency semantics | § 14.5 |
| 7 | `gate.checks: []` is ambiguous between two populations | shape collision | § 14.7 |

### 1 · `software_defects` — two holes, the second sharper

**What exists.** Registry row (B6, record, `b6-deliverables/software_defects/{id}.json`, `id_field: id`,
`writable_by` `orchestrator` `system`) · Reference row (`defect` → `def-NNN`) · a read tool
(`get_software_defects`) · a count in `case_overview()` (`defects: {total: 1}`) · a producer step at close-out
(`write_missing_defects(draft, store)`, which must run **before** `assemble`) · and the raw material,
already on disk: `profiler_scan` recorded `E22 = '=D5-D21'` with `defect_class:
suspect_cross_period_formula`, plus five siblings (`E13`, `A17`, `B19`, `T38`, `L40 = '=#REF!'`).

**Hole A — the record's own fields.** `database.md` B6 spends one sentence on it: *"data-quality
defects surfaced (E22-style), projected from profiler findings + `correction` append-notes."* That
names the **inputs**, never the output. Usage implies `id`, `created_at`, `by_entity`, a locator
(`cell` / `column` ref), the class, and a message — but none of it is written down. Left open
underneath: what a `defect` carries that a `correction` append-note does not, given the append-note
already has `message`, `empirical_evidence` and `status`.

**Hole B — `defect` has no `kind` in `orch_submitTo_user_assembler_details`.** The `kind` enum is
`reconciliation` · `file_explanation` · `transaction` · `calculation` · `hypothesis` ·
`user_question`. But `database.md`'s **own example** of `orch_submitTo_user.references[]` contains
`{ "ref_type": "defect", "ref_id": "def-002" }`. So a reply may cite a defect, every reference must
resolve and be expanded into a block, and there is no block shape for this one. This is a closure
failure in the same class the `q-NN` dangling id was — one side of the pair exists, the other does
not.

**Why it blocks v1, not "later":** the acceptance target requires `SUMMARY!E22` to surface in the
manifest's `flags` **and** as a `software_defects` record, and `write_missing_defects` has to construct that
record from the manifest at close-out. Code cannot write a record whose fields nobody specified.

### 2 · `llm_calls` — a shape nothing pins, that tests already read

The spec is one sentence: *"raw LLM-call log (every request / response). The one audit artifact not
reconstructable from the other buckets."* Unlike the others, the **producer works** — `llm_client` is
the only wrapper, verified live, and rows land today. So the shape is de-facto "whatever
`llm_client` emits."

Two things make that less benign than it sounds:

- **Tests already assert on it.** `by_entity: "intent-classifier"` is expected to appear in these rows
  (it is cited as the reason that Entity value exists), and `test_zero_open_questions_makes_no_llm_call`
  asserts the file **gained no row**. Assertions against an undocumented shape.
- **Nothing catches drift.** No `ref_type` resolves into `llm_calls`, so it sits outside the closure
  test — the one mechanism that would notice. Every other bucket record is required to carry
  `created_at` + `by_entity`; whether that requirement reaches here is unstated.

### 3 · `turns` — one of three types shaped, and `handled` is missing

Specified: `turn_id`, `created_at`, `type: "user"`, `by_entity: "human"`, text. `database.md` names
**three** inbound types on the discriminator — user message, assistant message, button/plan event —
and shapes one.

- **The assistant turn is load-bearing.** It must be appended after a reply, because that is what lets
  the *next* query's `chat_compaction` see the answer — and `chat_compaction` is a projection **over
  `turns.jsonl`**, so its `decisions[]` / `facts[]` extraction has no stable field to read from. It
  presumably points at the B6 record (`reply_id`) rather than duplicating prose, per the
  references-not-payloads rule, but that is inference, not spec.
- **Button / plan events** are named and never shaped.
- **`handled` is the sharp one.** Three docs lean on it: `database.md` (*"Orchestrator triggers on
  unhandled turns"*), `reAct.md` (*"unhandled rows in `turns.jsonl` are a work queue any worker can
  pick up"*, and *"handled at close-out rather than at start, so a crash costs a resume, not a dropped
  query"*), and `agent-task.md` (*"the turn's `handled` marker is what makes [a resume] not duplicate
  work"*). **No schema lists the field.** Also unstated: whether it is a bool, a timestamp, or the
  thread id that claimed it — and only the last supports the multi-worker queue `reAct.md` describes.

### 4 · `measure` — the field exists, the assignment does not

`case_all_transactions.measure` is `null` on all 4993 rows, and `number_format` with it.
`dashboard.md` puts this *"one level deeper than 'no producer'"*: `input/registry` defines the measure
vocabulary, but **nothing assigns a measure to a transaction**.

Knock-ons:

- **`transaction_group` is fully blocked.** `measure` is the artifact's premise — a group is "sum of
  VISA sales", i.e. transactions grouped *by measure*. Building the group producer alone would not
  help. `formula_edges` staying empty costs it a second time.
- **A working duplicate was already traded away for it.** `orch-memory.md` deleted the
  `orientation_totals` surface in favour of `transaction_group`, on the reasoning that the latter is
  *"strictly better — it carries `transaction_ids` so every total is traceable."* Correct, and it
  leaves orientation resting on a blocked artifact.
- `number_format` is the milder half — a display/parse concern with no downstream reference found.

### 5 · `file_id` — the artifact exists; the *identity* has no producer

**`file` is an artifact.** The raw workbook is B1; the record `ref_type: file` resolves into is
`file_profiles` (B2, one record per file, `id_field: file_id`), and `profiler_scan` produces it today.
The gap is one level in: **the profiler writes profiles keyed by *filename*** —
`p3/case-memory/profiles/<filename>.json` — and **nothing mints the `file-001` string** the canonical
record is keyed by. Schema slot ✅, storage location ✅, the value that fills it 🚩.

That distinction is why `dashboard.md` says *"start here"*:

- `file_id` exists precisely because `key` is a **label**. A re-sent corrected workbook inherits key
  `SS`, and every historical `recon_data.side_a` silently starts describing a different file — the
  audit hole the field was introduced to close.
- **`column` and `cell` ref_ids are built from it** — `file-001!Sheet1!AL`. With no minted `file_id`,
  no valid `column` or `cell` reference can be produced at all, so two rows of the canonical Reference
  table have no constructible id. *"The reference format the design settled on has no producer."*
- `content_hash` is **not** part of this gap — it already exists as `sha256` on the profiler's record,
  and all four match a fresh hash of `input/*.xlsx`. Only the name needs mapping.

### 6 · Container discrepancy — the same collection, two physical shapes

`database.md` shows single files holding a wrapper array; the registry stores the same collections as
one-file-per-id records or `.jsonl` logs.

| Collection | `database.md` shows | Registry stores |
| ---------- | ------------------- | --------------- |
| `questions` | `{ "questions": [ … ] }` | record — `b3-state/questions/{id}.json` |
| `case_state_working_notes` | `{ "case_state_working_notes": [ … ] }` | log — `.jsonl` |
| `transaction_group` | `{ "transaction_groups": [ … ] }` | record per `{id}` |
| `recon_data_report` | `{ "recons": [ … ] }` | singleton *(agrees)* |
| `recon_agent_submitTo_orch` | `{ "submissions": [ … ] }` | record per `task_id` |
| `software_improvements` | `{ "improvements": [ … ] }` | log — `.jsonl` |
| `orch_submitTo_user` | `{ "replies": [ … ] }` | record per `{id}` |
| `orch_state_accrued` | `{ "rounds": [ … ] }` | log — `.jsonl` |

**Not cosmetic — the two shapes have different concurrency semantics.** `agent-task.md`'s granularity
rule calls the split *"`R-51` bought for free"*: a wrapper array **is** load-whole-file → mutate in
memory → write back, with no lock — the same bug `reAct.md § 10.2` lists five times. Per-record files
and per-stream logs mean a write touches one record, so the read-modify-write mostly stops existing;
what remains needing a single-writer commit path is the true singletons, `orch_state` above all.

It also shows up in the port: `read(..., since: int)` takes a **seq**, not a byte offset, and
`append()` returns the allocated seq. A wrapper array has no seq to return.

**Which wins:** the registry — it is the build contract, and `Store`'s signatures are built around
`kind`. `database.md`'s arrays are the *logical* shape, and the **record is identical under either
container**, which is why every table above is unaffected. The live risk is only that someone
implementing straight from `database.md` builds the racy shape. Precedent for the registry reading:
`recon_data`'s definition/results split is `database.md`'s **own** sentence (*"Definition immutable;
`results` is an append-only time series"*) made physical — the registry applying that logic
consistently, not contradicting it.

### 7 · `gate.checks: []` means two different things

Migrated historical rounds persisted **only the exit name** — `2.5_gate` carried an explicit note that
the checks were not available. The instruction is to project them as `checks: []` with that note
preserved and **never synthesise a passing check**: a fabricated `{check: "reexecution", result:
"pass"}` on a round that was never re-executed is exactly the invented audit record the
numbers-only-from-code rule exists to prevent.

The consequence is a **shape collision** — two populations now produce an identical empty list:

| Row | `exit` | `checks` | Means |
| --- | ------ | -------- | ----- |
| migrated historical round | `accepted` | `[]` | gate ran; its checks were never persisted |
| deterministic result | `not_gated` | `[]` | never entered the harness; nothing for a gate to verify |
| new harness | any | populated | complete |

So `checks` alone cannot be read — **`exit` is the disambiguator**, and any consumer that treats
`checks: []` as "passed with nothing to check" silently merges the two. The `note` field carries the
distinction in prose today; nothing carries it structurally.

---

## 14 · Fix plan

Every fix derives from a rule the docs already state; the citation is given each time so it can be
checked rather than trusted. **Field-level edits are already applied** — to the tables above and to
`database.md`. What remains here is the *reasoning*, the build steps, and the tests.

### Order

`14.1 → 14.2 → 14.4` is a real dependency chain. `14.3` must land before any resume or
multi-worker work. `14.5 · 14.6 · 14.7` are doc/CI-only and unblock nothing — cheapest first.

```
14.1 file_id ──┬─▶ column / cell refs ──▶ 14.4 defect `appears_at`
               └─▶ 14.2 measure ──▶ transaction_group unblocked
14.3 turns   ──▶ resume + worker pool
14.5 · 14.6 · 14.7   independent, doc/CI only
```

### 14.1 · Mint `file_id`

**The artifact was never missing.** `file_profiles` exists, is keyed by `file_id`, and
`profiler_scan` produces it today. The gap is one level in: the profiler writes profiles keyed by
**filename** (`p3/case-memory/profiles/<filename>.json`), and nothing mints the `file-001` string
the canonical record is keyed by. Schema slot ✅, storage ✅, producer ✅, **the identity value** 🚩.

```text
mint(filename, content_hash, key) -> file_id:
  content_hash matches a live profile   -> reuse its file_id          # byte-identical re-upload
  key matches a live (not superseded)    -> new file_id
                                            new.supersedes    = old.file_id
                                            old.superseded_by = new.file_id
  otherwise                              -> new file_id, supersedes = null

file_id = "file-%03d" % (max(existing) + 1)    # file_profiles IS the counter — list_ids()
```

Nothing is decided here that `content_hash` and `supersedes` were not already specified to mean.

- **Home** — the projection step, as `system` (already in `file_profiles.writable_by`). `P-02` names
  the missing projection step as the real gap.
- **Idempotent** on `content_hash` — and all four hashes already match a fresh hash of `input/*.xlsx`.
- **Backfill** the existing four in manifest order, so `file-001…004` survive a rebuild. Acceptance
  compares against ids, so a nondeterministic mint moves the target.
- **Then, for the first time,** `column` and `cell` have constructible ids and can enter the closure
  test. Until then two rows of the Reference table have no producible id — which is the whole of
  `dashboard.md P-01`'s *"start here"*.
- **Test** — `test_file_id_mint_is_idempotent`.

### 14.2 · Assign `measure` to the column, not the row

The decisive line is `database.md`'s own `resolve()` example for a `column` ref, which returns
`{ file_id, key, sheet, column, column_header, measure }`. **A resolved column is already specified
to carry `measure`** — the loop was opened and never closed. So this is closing it, not a new
decision.

- **Home** — `file_profiles.columns[]`, `{column, column_header, measure}`.
- **Source** — `input/tie_catalogue`'s column references (`SS.VISA(AL)`, `MASTER(Z)`, `MYDEBIT(AA)`,
  `AMEX(R)`, `CASH(T)`): the same parse `money_columns` is already derived from, so it is one extra
  field off work already being done.
- **Then** `case_all_transactions.measure` is a **lookup** from the row's source column, set at
  projection. Recomputable, which is what keeps the artifact B2.
- **Coverage, not silence** — emit `recon_data_report.measure_coverage` so uncatalogued columns are a
  number rather than a quiet null. Same habit as the report itself.
- **Corrections need no new field** — a human fixing a column's measure is an `append_note`
  (`type: correction`) on the `column` ref, which is the specified route for anything learned about
  canonical data, and `file_profiles` is already the inline home for column notes.
- **`number_format`** — no downstream consumer exists. Populate at extraction if free; otherwise stop
  counting it as a gap.
- **Test** — `test_measure_assigned_for_catalogued_columns`.

This is the single unblock for `transaction_group`, which matters twice: it is also the artifact
`orch-memory.md` deleted `orientation_totals` in favour of, on the sound reasoning that it carries
`transaction_ids` so every total is traceable. Orientation currently rests on a blocked artifact.

### 14.3 · Shape all three `turn` types, and make `handled` claimable

Shape is in § 5 and `database.md` B4. Two points carry the reasoning:

- **The assistant turn carries `reply_id`, not prose.** References-not-payloads, and it matters
  concretely: `chat_compaction` is a projection *over* `turns.jsonl`, so resolving the id is what
  stops a figure being copied forward that a later correction would invalidate.
- **`handled_by` holds the claiming thread id, not a bool.** Three requirements ride on this field —
  the trigger predicate, resume-not-duplicate, and `reAct.md`'s work queue *"any worker can pick
  up"*. A bool satisfies the first two; two workers both read `false`. An id makes the claim a
  compare-and-set, and the thread id is already the thread key (`answers_turn`). v1 is single-worker
  so a bool would function — the id costs nothing and the queue argument is already in the design.
  Set at **close-out**, not at start: a crash then costs a resume, not a dropped query.

`answers_question` on a user turn is not decorative — the `answer` command binds to a named `q-id`
and bypasses the classifier, and without the field that binding is lost the moment it hits disk.

### 14.4 · `software_defects` — one origin, then a closure test

**Hole A, the record.** Shape in § 6. Two decisions worth stating:

- **No `status`.** B6 is *"a projection regenerated from the buckets"*; `reAct.md R-15` makes a
  defect *"output, not state"* that blocks nothing. Projections are regenerated, never statused.
- **One origin, so the projection stays total.** Today `write_missing_defects` writes a defect
  directly from the manifest at close-out, giving the artifact both a projection origin and a
  hand-write. Have close-out write the **append-note first**, then project. *(Alternative: keep
  dual-origin and add a `status`. Cheaper now, but you own a projection you cannot regenerate.)*
  The ordering constraint is unchanged — the record must exist before `assemble` runs, or the
  reference it cites will not resolve.

**Hole B, the missing `kind`** — and this is the sharper one. A reply may cite a defect
(`database.md`'s **own** example does), every reference must resolve *and* expand into a block, and
no block shape existed. One side of the pair present, the other missing: the `q-NN` dangling-id
failure again.

The enum row is today's instance. **The fix is the test**, run beside `R-53`'s closure test:

> every `ref_type` that can appear in `orch_submitTo_user.references[]` has an assembler `kind`

Resolution proves a reference **can be followed**; this proves the followed record **can be
rendered**. Expect it to also settle whether `question` needs its own kind — today `user_question`
points at a *working-note*, not a question.

**Test** — `test_every_referenceable_type_has_an_assembler_kind`.

### 14.5 · Containers — one authority, one test

Wrapper arrays are gone from `database.md`'s examples; each block is annotated `container: …` and
the registry stays authoritative, because `Store`'s signatures are built around `kind` and
`read(since:)` takes a **seq** a wrapper array cannot produce.

Not a formatting preference: `agent-task.md`'s granularity rule calls the split *"`R-51` bought for
free"* — a wrapper array **is** load-whole-file → mutate-in-memory → write-back, the race
`reAct.md § 10.2` lists five times. Per-record files and per-stream logs mean a write touches one
record.

Rejected alternative: change the registry to match the arrays — that reinstates the race.

**Test** — `test_artifact_registry_closed_over_database_md`, both directions.

### 14.6 · `llm_calls` — pin a minimum, test the schema

Don't over-specify a producer that works. Require what every other bucket record requires, plus a
correlation key — `thread` / `round` / `phase` — because `runs/` holds the assembled context
*upstream* of the call while this holds the call, and without a shared key they cannot be lined up.
That is precisely the debugging job `runs/` exists for.

Enforce with a **schema test**, not the reference closure test: no `ref_type` resolves into this
file, so closure can never reach it — while assertions already read it
(`by_entity: "intent-classifier"`, `test_zero_open_questions_makes_no_llm_call`).

**Test** — `test_llm_calls_row_schema`.

### 14.7 · Make `checks: []` mean one thing

Write an explicit sentinel on migrated rounds instead of a bare empty list:

```jsonc
"gate": { "exit": "accepted", "exit_code": 1,
          "checks": [ { "check": "migrated", "result": "not_applicable",
                        "note": "historical round — only the exit name was persisted" } ] }
```

`not_applicable` is **already** in the result enum, so this needs no schema change and synthesises
no passing check — a fabricated `reexecution: pass` on a round never re-executed is exactly the
invented audit record the numbers-only-from-code rule exists to prevent. The don't-synthesise rule
was right; `checks: []` was the wrong way to honour it, because it made two different facts share
one shape.

Invariant, asserted in CI:

> `exit == "not_gated"` ⟺ `checks == []`

**Test** — `test_empty_checks_means_not_gated`.

### Where each fix landed

| Fix | `table.md` | `database.md` | `agent-task.md` |
| --- | ---------- | ------------- | --------------- |
| 14.1 `file_id` | § 3 `file_profiles` | mint rule + `columns[]` | ② projection + `test_file_id_mint_is_idempotent` |
| 14.2 `measure` | § 3 `file_profiles`, `case_all_transactions` | column map + assignment rule | ② projection + `test_measure_assigned_for_catalogued_columns` |
| 14.3 `turns` | § 5 | full three-type record | ⑩.1 / ⑩.2 |
| 14.4 `software_defects` | § 6 record + `kind` row | record, no-status, one-origin, `kind: defect` | ⑨.3 + `test_every_referenceable_type_has_an_assembler_kind` |
| 14.5 containers | § 1 note | examples unwrapped, `container:` annotations | ①.1 + `test_artifact_registry_closed_over_database_md` |
| 14.6 `llm_calls` | § 6 | minimum contract | ①.1 + `test_llm_calls_row_schema` |
| 14.7 `checks` | § 3, § 11 | sentinel + invariant | ② + `test_empty_checks_means_not_gated` |
