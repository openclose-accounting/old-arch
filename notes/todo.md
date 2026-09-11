# todo — build the value-pipeline reconciliation

Instructions for the implementer. Work top to bottom: each task needs the ones above it.

---

## How to work

**Read these first, in this order.** They are the spec. When this file and a spec disagree, the spec
wins — stop and tell the user about the disagreement.

1. `notes/recon-crux.md` — the matching mechanism: Phase 0 params, Phases 1–3, the operations, the gate
   (§ 4), trust (§ 5), what is stored (§ 6).
2. `notes/add-orch/reAct.md` § 8, § 9 (all of it), § 10, § 13.3 — how agent-recon runs it, and how the
   orch talks to agent-recon.
3. `notes/add-orch/database.md` Bucket 2 (from `case_all_transactions` down) and Bucket 3 (`recon_plan`,
   `questions`) — every record and its keys.
4. `notes/add-orch/table2.md` — the SQL. Bucket 2, Bucket 3, `llm_calls`, the views.

**Rules.**

- Branch: `feat/value-recon` off `main`. One commit per task (T1, T2 …). Commit message: `feat(value-recon): T<n> <what>`.
- Do not edit `recon-crux.md`, `reAct.md`, `database.md` or `table2.md` unless a task says so. If a task
  cannot be done as written, stop and ask; do not change the design to make it fit.
- Do not delete old code until T16. The old path must keep running until the new one works end to end.
- Tool names are hyphenated (`make-match`), exactly as in `reAct.md` § 9.5. Database keys are snake_case.
  Tool arguments use the hyphenated keys from `reAct.md` (`runner-up`, `match-id`); convert to
  snake_case inside the implementation, not in the schema the model sees.
- Every list is closed (`reAct.md` R-107). A value outside its list is **refused**, never coerced.
  A refusal from a tool is returned as the tool result `{"refused": "<reason>"}` — never raised.
- `by_entity` values: `system` for code, the task's agent-recon instance (`agent-recon-001`,
  `agent-recon-002` …) for agent-recon, `human` for a person. Take the instance from `task.entity`
  (`backend/harness/orch/state.py` `Task.entity`). A `human` row carries `by_user_id` wherever the
  table has that column.
- All arithmetic is done in code with `decimal.Decimal`, never float, never by the model.
- Tests: `cd backend && python -m pytest <path> -q`. Postgres tests need Docker, or
  `PGSTORE_TEST_DSN` set (see `backend/store/tests/conftest.py`; `jsonb_matches_schema` is stubbed
  there, so JSON Schema checks do not run locally — T1 adds a test for that).
- Model calls go through `backend/harness/agents/llm_client.py` only (OpenAI; `OPENAI_MODEL`).

---

## Decisions this plan makes

These were not settled in the design docs. They are chosen here so the work can go ahead. The user
may overturn any of them — check with the user before T1 that they stand.

- **D1 · Rows come from p1's cell read and table map, not from p1's results.** A transaction is one data
  row of a table p1 found: header text from the table's header cells, cell values from
  `p1_1_fidelity`, rows from the table's `data_rows` in `p1_2_schema`. (`p1_3_result` rows are keyed
  by label and can hold one value, so they cannot be rows.)
- **D2 · The value pipeline writes through one new module, `backend/store/recon_repo.py`**, with a
  Postgres version (plain SQL, real transactions) and a file version (one JSON document per
  relationship). The generic `store.write()` cannot write two tables in one transaction, and a match
  is always a `recon_data` row plus its members.
- **D3 · Existing organization databases are re-provisioned**, not migrated in place: the old recon
  tables and the one-value-per-cell transactions cannot be carried over, and the dev data can be
  re-extracted. Ask the user before touching any real organization database.
- **D4 · The approval answer carries a verdict.** `questions.answer.verdict` is `approved | amended`
  (`reAct.md` § 10.2 already shows it; R-66). Code approves the plan only on `approved`.
- **D5 · Percent deltas** compare against the larger of the two absolute totals:
  `|lhs − rhs| ≤ delta-range / 100 × max(|lhs|, |rhs|)`.
- **D6 · `get-fidelity-snapshot` columns.** R-96 says it is bounded on rows and columns; rows are 20
  (reAct § 9.5), columns are capped at 30 here.

## Temporary behaviour until the user decides

The design leaves these open (listed in the old todo § 0). Build exactly this, mark each spot in code
with `# TEMPORARY(value-recon): <which item>`, and do not invent more.

- **Name matching** (cleaning, alias table, llm resolution — not designed). Until decided: a name is
  the mapped column's text, trimmed, inner whitespace collapsed, compared case-insensitively. The
  batch shows `resolved: null`. `lookup-name` returns
  `{"resolved": null, "note": "alias table not built yet"}`.
- **No date field.** `start-batches` refuses a relationship whose params have no `date` under
  `match-within-delta`: `{"refused": "Phase 3 needs a date field; relationships without one are not designed yet"}`.
  Phases 1–2 still run.
- **Zero, near-zero and negative amounts.** `space-value-band` is not applied when either amount is
  `≤ 0`. Nothing else changes.
- **Case notes** (the batch's hot context). Until decided: every `append_note_accrued` entry with
  type `general_note` or `correction` whose `appended_to` names one of the relationship's files, or
  the relationship itself.
- **Human-check of Phase 2 matches** (recon-crux § 5). Not built.

---

## T1 · Schema

**Goal:** the database matches `table2.md`.

**Files:** `backend/store/migrations/generate_from_table2.py`,
`backend/store/migrations/organization/001_init.sql`, `notes/add-orch/table2.md`,
`backend/store/tests/test_migrations.py`.

1. **Find hand edits that never reached `table2.md`.** `001_init.sql` has been edited by hand since it
   was last generated (for example `question_kind` has `plan_approval`, and `questions.proposal`
   exists). Before regenerating, recover them:
   1. Add `--source <path>` and `--out <dir>` options to `generate_from_table2.py` (defaults stay as
      they are).
   2. `git show b33b291:notes/add-orch/table2.md > /tmp/table2_before.md` and generate from it into
      `/tmp/gen_before/`.
   3. `diff /tmp/gen_before/001_init.sql backend/store/migrations/organization/001_init.sql`.
   4. Every difference is a hand edit. Port each into the current `table2.md` — **except** anything
      about `recon_data`, `recon_data_results`, `recon_data_report`, `transaction_group`,
      `recon_type`, `case_all_transactions` or `recon_plan.recon_id`, which this redesign replaced.
      Where the current `table2.md` already has a newer version of the same thing
      (`questions_j_proposal`, `question_kind`), keep the current one.
   5. List what you ported in the commit message.
2. **Answer verdict (D4).** In `table2.md`, add to `questions_j_answer` the property
   `"verdict": { "enum": ["approved","amended"] }` (optional). Add the same key to `database.md`'s
   `questions` example answer comment.
3. Regenerate: `python3 backend/store/migrations/generate_from_table2.py`.
4. Add `backend/store/tests/test_schema_shapes.py`: pull every `create domain … jsonb_matches_schema`
   schema out of `001_init.sql` (same regex as `test_migrations.py`), and validate example records
   with the `jsonschema` package (add it to the backend test requirements). At least: the
   `arithmetic_done` and `runner_up` of the `recon_data` example in `database.md`, a `file_relationship.params` with every key, a
   `recon_plan_j_proposal`, a `questions_j_proposal`, a submit gate with `blocked_on`. Each must pass,
   and one broken copy of each must fail.
5. Run `test_migrations.py`, `test_schema_shapes.py`, and `test_pg_store.py` (the latter applies the
   migration to a fresh schema — it proves the SQL runs).
6. **Existing databases (D3).** Do not write an adhoc migration. Write down, in the commit message,
   the command to re-provision a dev organization (`backend/store/provision_organization.py`), and
   ask the user before running it.

**Done when:** the three test files pass, and `001_init.sql` is exactly what the generator writes.

---

## T2 · Store: registry and `recon_repo`

**Goal:** one place that reads and writes relationships, runs and matches, atomically.

**Files:** `backend/store/layout.py`, new `backend/store/recon_repo.py`, new
`backend/store/tests/test_recon_repo.py`.

1. **`layout.py`.**
   1. Remove the specs `recon_data_report`, `recon_data_results`, `transaction_group`, and the alias
      `recon_data_definition` from `DEPRECATED_ALIASES`. Callers of these break — that is expected;
      they are rewired in T12/T13 and deleted in T16. Until then, leave the old modules importable but
      do not run them.
   2. Keep the `case_all_transactions` spec (it is still a singleton exploded into rows).
   3. Add `file_relationship` (bucket 2, record, id `id`, table `file_relationship`, writable by
      `system`) and the view `file_relationship_report` (to `_VIEWS`, read-only). Point `recon_data`
      at the new table (same name, record, id `id`, writable by `system` and `agent-recon`).
   4. `REF_TYPE_OF`: add `"file_relationship": "file-relationship"`, remove `transaction_group`.
   5. The other new tables (`file_relationship_runs`, `file_relationship_run_rows`,
      `file_relationship_run_combinations`, `recon_data_members`, `rejected_pairs`, `ambiguous_flags`)
      are **not** registered: only `recon_repo` touches them.
2. **`recon_repo.py`.** A `ReconRepo` Protocol and two classes: `PgReconRepo(pool)` and
   `JsonReconRepo(root)`. Add `repo_for(store) -> ReconRepo` that returns `PgReconRepo(store._pool)` for
   a `PgStore` and `JsonReconRepo(store.root)` for a `JsonStore`.
   - The JSON version keeps **one document per relationship** at
     `cases/{case_id}/b2-derived/file_relationship/{relationship_id}.json` holding the definition,
     `runs`, `run_rows`, `combinations`, `matches` (each with its `members`), `rejected_pairs`,
     `ambiguous_flags`. Every operation takes the document's lock (reuse `JsonStore._lock_for`), reads,
     changes, and writes with `_atomic_write`.
   - The Postgres version runs each operation below in **one** `conn.transaction()`.
   - Operations (both classes):

   | Method | Does |
   | --- | --- |
   | `create_relationship(case_id, rel)` | insert `file_relationship`; `id` minted as `relationship-NNN` (next after the max on the case) |
   | `get_relationship(case_id, id)` / `list_relationships(case_id)` | read |
   | `open_run(case_id, rel_id, *, session_id, by_entity)` | insert `file_relationship_runs` with `run` = max + 1, `batches` 0, `gate` null; return the run number |
   | `set_batches(case_id, rel_id, run, n)` / `close_run(case_id, rel_id, run, gate)` | update the run |
   | `upsert_run_rows(case_id, rel_id, run, rows)` | insert or update `file_relationship_run_rows` (strike, retired, dup_group, sum_group) |
   | `add_combinations(case_id, rel_id, run, combos)` | insert all combinations for the run |
   | `make_match(case_id, match)` | mint `recon-NNN` (next after the max on the case, 3+ digits), insert the `recon_data` row and one `recon_data_members` row per member with `live = true`; return the id. The unique index refuses a transaction already in a live match — catch that and raise `AlreadyMatched(transaction_ids)` |
   | `undo_match(case_id, match_id)` | `status = 'undone'` and members `live = false` |
   | `accept_match(case_id, match_id, user_id)` | `review = 'accepted'`, `reviewed_by_user_id` |
   | `reject_match(case_id, match_id, user_id)` | read its members, delete the `recon_data` row (members cascade), insert `rejected_pairs` (`by_entity 'human'`) |
   | `flag_ambiguous(case_id, rel_id, ids, note, by_entity)` / `resolve_flag(case_id, rel_id, seq)` | insert / delete |
   | `live_matches(case_id, rel_id)` | live matches with members |
   | `unmatched(case_id, rel_id)` | rows of `file_relationship_unmatched` (side, transaction_id) |
   | `rejected_pairs(case_id, rel_id)` | list |
   | `report(case_id)` | the `file_relationship_report` row |

3. **Tests** (`test_recon_repo.py`, both repos, parametrised like `test_parity.py`):
   make → a second live match on the same transaction raises `AlreadyMatched`; undo → the same
   transaction can be matched again and the undone match still lists its members; reject → the match
   is gone and `rejected_pairs` has the pair; accept sets `reviewed_by_user_id`; `unmatched` is the
   relationship's rows minus live members; ids are `recon-001`, `recon-002` …

**Done when:** both repos pass the same tests.

---

## T3 · Transactions as rows (D1)

**Goal:** `case_all_transactions` holds one record per data row.

**Files:** new `backend/pipeline/rows.py`, `backend/pipeline/db_runner.py`,
`backend/pipeline/measures.py`, new `backend/pipeline/tests/test_rows.py`, client-api
`routers/records.py`, `frontend/components/workspace/transactions-list.tsx`.

1. `rows.py`: `build_rows(case_id, file_id, fidelity: dict, schema: dict) -> list[dict]`.
   - Input: the stored `p1_1_fidelity` and `p1_2_schema` payloads for one workbook (see
     `services/p1-sheet-extractor/sheet_extractor/models.py`: `CellStore`, `RelationshipSchema`,
     `TableSchema`, `Axis`).
   - For each sheet, each table: the **header row** is the row of the table's header cells
     (`ind_var.header_cells` + every `de_vars[].header_cells`); the **columns** are the columns of
     those header cells; the **data rows** are the rows of `data_rows`.
   - Skip hidden rows (`hidden_rows`) and rows where every column is empty.
   - For each data row: `columns = {header_text: value}` where `header_text` is the header cell's
     text; blank header → the column letter; a repeated header → `"<header> (<letter>)"`. Value:
     number for `number` cells and for `is_text_number` text (strip thousands separators);
     `YYYY-MM-DD` for `date` cells; text otherwise; `null` for empty.
   - `transaction_id`: the first 8 hex of `sha256(f"{case_id}|{file_id}|{sheet}|{row}")`. Raise on a
     collision.
   - Record: `transaction_id, file_id, sheet, source_row, columns, note: None, edit_log: []`.
   - **If two tables on one sheet share a data row, stop and report it** (the unique key is
     `(file_id, sheet, source_row)`); do not merge them.
2. `db_runner.py`: after p1 for a file, build its rows and replace that file's rows in
   `case_all_transactions` (the explode writer replaces the whole case — read, drop that file's rows,
   add the new ones, write). Stop p2a2 from writing `case_all_transactions`; p2a2 keeps writing its
   Bucket 7 stages.
3. `measures.py`: stop writing `measure` onto transactions. Measures stay on `file_profiles.columns`.
4. client-api `records.py` + `transactions-list.tsx`: show a row's `file_id`, `sheet`, `source_row`
   and its `columns` as a table.
5. Tests with the fixtures in `tests/fixtures/cases/chua-a-2026-02/p1/`: rows are built, header keys
   follow the rules above, dates are ISO, no duplicate ids.

**Done when:** the tests pass and a re-extracted dev case shows rows in the workspace.

---

## T4 · Params

**Goal:** read and check a relationship's params; turn a row into the values the rules use.

**Files:** new package `backend/value_recon/` (`__init__.py`), `params.py`, `tests/test_params.py`.

1. `validate_params(params, files_by_side) -> list[str]` — errors, empty when fine:
   - every key allowed and every enum value in its list (same lists as `file_relationship_j_params`
     in `table2.md`);
   - every field named in `sum-and-compare.field`, `match-exactly`, `match-within-delta`,
     `match-by-name.field`, `show-only`, `sum-grouped-by.field` has an entry in `columns`;
   - every `columns` entry maps **every** file on **both** sides, and each mapped header exists in
     that file's rows (use the `columns` keys of the file's transactions).
2. `resolve(row, field, params) -> value`: look up the file's mapping; one header → that cell; a list →
   `Decimal` sum, a leading `-` subtracting (`["Credit", "-Debit"]`). Empty cells count as 0 in a list;
   a single empty cell is `None`.
3. `amount(row)`, `date(row)` (ISO string → `date`, anything else → `None`), `name(row)` (TEMPORARY
   rule above), `exact_key(row)` (tuple of `match-exactly` values, trimmed strings).
4. `within(lhs, rhs, delta_type, delta_range)` for amounts (D5) and days.
5. `space_bounds(params, strike) -> (nearest, days_before, days_after)` — strike 1, 2, 3 → index 0, 1, 2.

**Done when:** tests cover each validation error, list columns with a minus, missing cells, D5.

---

## T5 · Phase 0 — propose and approve

**Goal:** agent-recon proposes a relationship, the user approves, code writes it.

**Files:** new `backend/value_recon/phase0.py`, `backend/harness/orch/run.py` (the answer branch
around line 325), `frontend/components/workspace/plan-approval-card.tsx`, `frontend/lib/types.ts`,
client-api `routers/chat.py`.

1. `propose_relationship(store, case_id, *, about, relationship_type, lhs, rhs, params, by_entity)`:
   refuse (return `{"refused": …}`) when a file id is not on the case, a side is empty, or
   `validate_params` returns errors (return them all). Otherwise write a `recon_plan` entry: next
   `plan-NN` id, `phase: proposed`, `file_relationship_id: null`, `about`,
   `proposal: {relationship_type, lhs, rhs, params}`. Return `{"plan_id": …}`.
2. `propose_plan(store, case_id, *, summary, steps, session, by_entity)`: every `steps[].plan_id` must
   exist and be `proposed`, else refuse. Write a `questions` row: `kind: plan_approval`, `proposal:
   {summary, steps: [{plan_id, about, why}]}`, `blocks: [{"ref_type": "recon-plan", "ref_id": …}]`.
   Keep the "one open card at a time" and "same plan = same card" rules of the current
   `propose_recon_plan` (`backend/harness/agents/recon_adapter.py`), comparing by the ordered
   `plan_id` list (R-99).
3. `approve(store, repo, case_id, question_id, user_id)`: for each plan entry in the question's
   proposal, in **one** transaction per entry: `repo.create_relationship` from the proposal,
   `by_entity 'system'` (reAct § 9.6; the approving user is on the answered question); set
   `recon_plan.file_relationship_id`, clear
   `proposal`, `phase: confirmed`. (Postgres: do the plan update inside the repo transaction — add a
   `repo.approve_plan(case_id, plan_entry, rel, user_id)` method for this rather than two calls.)
4. `refuse(...)` is not wired now — a refused plan is an `amended` answer the model reads.
5. `run.py`: in the `answer` branch, write `answer.verdict` from the turn (D4). When the answered
   question is `plan_approval` and the verdict is `approved`, call `approve`.
6. client-api `chat.py`: accept an optional `verdict` next to `answers_question` and store it on the
   turn row. Frontend `plan-approval-card.tsx`: Approve sends `verdict: "approved"`, Amend sends
   `"amended"` with the text. Show, per step, the files on each side and the params (`columns`
   mapping as a small table).

**Done when:** a test proposes, approves via a scripted answer turn, and finds a `file_relationship`
with the proposal's params, the plan `confirmed` and its `proposal` null.

---

## T6 · Phases 1–2 — `run-rules`

**Goal:** the code phases, by `system`.

**Files:** new `backend/value_recon/rules.py`, `tests/test_rules.py`.

`run_rules(store, repo, case_id, rel_id, *, session, failed_this_task: set) -> dict`:

1. Refuse when the plan entry for `rel_id` has no `file_relationship_id`, or `rel_id` is in
   `failed_this_task` (reAct § 9.3 branch 3).
2. `run = repo.open_run(...)`.
3. Rows: `repo.unmatched(...)` joined to the transactions. Only these rows take part.
4. **`sum-grouped-by`** (when set): group each side's rows by the field (a date field with
   `level: month` groups by `YYYY-MM`); each group becomes one row with id `grp-NNN` (per run), its
   amount the `Decimal` sum, its date the month (compare dates at month level for grouped rows). Write
   each member's `sum_group` to run rows.
5. **Phase 1:** on each side, rows with the same `exact_key` and the same amount form a
   with-duplicates-group when there are 2 or more; id `dup-NNN`; write `dup_group` to run rows.
6. **Phase 2:** only rows **not** in a with-duplicates-group.
   1. For every lhs row, list its candidates: rhs rows with the same `exact_key`, amount within
      `sum-and-compare`, and every `match-within-delta` field within its delta. Same for every rhs row.
   2. **Only after all lists are built**, match a pair `(a, b)` when `a`'s list is exactly `[b]` and
      `b`'s list is exactly `[a]`.
   3. Write each match with `repo.make_match`: members (expand `grp-` rows to their transactions),
      `reason` `exact` when the delta is 0 else `rounding`, `arithmetic_done` from code, `evidence: []`,
      `confidence`, `runner_up`, `review` all null, `run`, `by_entity: system`.
7. Write run rows for every row that took part (strike 0).
8. Return `{"run", "matched", "unmatched": {"lhs", "rhs"}, "dup_groups", "sum_groups"}`.

**Tests:** shuffle input order → same matches; two lhs rows with the same single rhs candidate →
neither matched; a row in a with-duplicates-group is never matched by Phase 2; the three domains from
recon-crux Phase 0 (transactions with a 2-day lag, stock movements, stock balances with one row per
sku and location).

---

## T7 · Space and combinations

**Files:** new `backend/value_recon/space.py`, `backend/value_recon/combos.py`, tests.

1. `space(row, strike, other_side_rows, params, live_matches) -> list[dict]` — reAct § 9.5
   `plusminus-range`, recon-crux § 3 "Space-based consideration range":
   - other side only; same `exact_key` (the wall); date within
     `[date − days_before, date + days_after]`;
   - of those, the `nearest` by `|days apart|` (ties by transaction id) **plus** every row with the
     same name inside the day bound;
   - drop rows outside `space-value-band` (when set, and not TEMPORARY-skipped);
   - matched rows are included; each returned row carries its live match id, that match's members
     (id + side) and `by_entity`.
   - A row with no date returns `{"refused": "row has no date"}`.
2. `prepare(rows_by_side, params) -> list[combo]` — recon-crux Phase 3 step 1: for each unmatched row
   `t`, every set of 2 or more rows on the **other** side, taken from `t`'s strike-3 space, whose sum is
   within `sum-and-compare` of `t`'s amount. Keep every set that works.
   - Search as a subset sum over whole cents (amount × 100 as `int`), not by trying every
     combination.
   - Do not add a limit on set size or on the number of sets. If the search does not finish on a real
     case, stop and tell the user.
   - Store with `repo.add_combinations` (`lhs`, `rhs`, `total`).

**Tests:** the space respects the wall, the day bound, nearest-N, same-name rows, matched rows with
their match; `prepare` finds 500 = 485 + 15 and every set when two work.

---

## T8 · Batch tools

**Goal:** the seven tools a batch uses, with every refusal.

**Files:** new `backend/value_recon/batch_tools.py`, `tests/test_batch_tools.py`.

Build `BatchTools(store, repo, case_id, rel, run, batch_rows, combos, params, by_entity,
undone_this_run: set)` that tracks **`shown`** — starts as the batch row ids plus every combination
member id; `plusminus-range` adds every id it returns (including match members).

| Tool | Args (as the model sends them) | Does |
| --- | --- | --- |
| `plusminus-range` | `rows: [id]` | `space()` for each batch row given (refuse ids not in the batch); adds results to `shown` |
| `get-row` | `id` | the transaction with all `columns`; refuse ids not in `shown` |
| `lookup-name` | `name` | TEMPORARY rule |
| `test-sum` | `ids: [id]`, `target: number` | `{sum, delta, within: bool}` using `sum-and-compare`; refuse ids not in `shown` |
| `make-match` | `lhs, rhs, reason, evidence, confidence, runner-up, note` | below |
| `undo-match` | `match-id, reason` | refuse `by_entity: human` and `review: accepted`; else `repo.undo_match`; add the pair to `undone_this_run` |
| `flag-ambiguous` | `ids, note` | `repo.flag_ambiguous` |
| `append-note` | as the existing `append_note` tool | append an `append_note_accrued` entry |

`make-match` — check in this order, and return the first refusal:

1. `reason`, `evidence`, `confidence` in their lists (R-107); `runner-up` has `ids` (1+) and `why`.
2. every id in `lhs`, `rhs`, `runner-up.ids` is in `shown`.
3. no id is in a live match → `{"refused": "… is in live match recon-NNN; undo it first"}`.
4. every date in the match is within the current ± range of the batch row(s) in it, at their strike.
5. totals: expand `grp-` ids, sum each side in `Decimal`; the difference is within `sum-and-compare`.
   `reason: exact` requires a difference of 0.
6. `evidence`: for each field named, the chosen rows and the runner-up must differ on it
   (`amount` → amount, `date` → date, `name` → name, `show-only` → any `show-only` field). Refuse when
   they are the same.
7. the pair is not in `repo.rejected_pairs` and not in `undone_this_run`.

Then `repo.make_match(...)` with `review: pending`, `by_entity` the instance, `run`, and
`arithmetic_done` computed here. Return `{"id", "arithmetic-done": {...}}`.

**Tests:** one test per refusal, one success, and a success followed by the same match again (refusal 3).

---

## T9 · The batch loop — `start-batches`

**Goal:** Phase 3, one fresh model context per batch.

**Files:** new `backend/value_recon/batches.py`, `backend/harness/agents/llm_client.py`,
new `backend/value_recon/prompts.py`, tests with a fake `complete_fn`.

1. `llm_client.complete_with_tools`: add optional `temperature: float | None = None` (passed to the
   request when set) and `tags: dict | None = None` (merged into the audit row). Add
   `"agent_recon_batch": "agent-recon"` to `_ENTITY_OF`.
2. `start_batches(store, repo, case_id, rel_id, *, by_entity, complete_fn=None) -> dict`:
   1. Refuse unless the latest run has `batches == 0`, and the TEMPORARY no-date rule.
   2. `combos = prepare(...)`.
   3. Queue: unmatched rows per side, sorted by date then transaction id. Each row's strike starts at 0.
   4. Loop:
      - Build the batch: carried rows first, then the next rows from the queue, up to `batch-size`
        per side. Each row in the batch moves to its next strike (0 → 1 on its first batch).
      - `set_batches(run, n)`.
      - Run one batch (step 3 below).
      - Close: each batch row still unmatched and at strike 3 → `retired`; the others carry. Rows freed
        by `undo-match` go back to the front of the queue with their strike unchanged.
      - `upsert_run_rows`.
      - Stop when both sides have no unmatched, non-retired rows left.
   5. Run the end-of-run gate (T10), `close_run(gate)`, return the counts in reAct § 9.4.
3. One batch:
   - `messages = [{"role": "system", "content": BATCH_PROMPT}, {"role": "user", "content": json(hot)}]`,
     tools = the seven batch tool schemas (hyphenated names, `reAct.md` § 9.5).
   - Hot context (reAct § 9.4 table): rows with `id`, side, the declared fields only (via
     `params.resolve`), `name` raw and `resolved`, strike, `dup_group`; params; each row's space
     bounds; the combinations touching batch rows; case notes (TEMPORARY rule); case period.
   - Call `complete_fn(messages, tools, case_id=…, actor="agent_recon_batch", temperature=0,
     tags={"relationship_id", "run", "batch"})`. Execute tool calls with `BatchTools`, append results,
     repeat. The batch ends when the model returns no tool call, or after **40** tool calls (return
     `{"error": "tool-call budget for this batch is spent — stop"}` as the result of the 41st and end).
   - Keep the `R-21` rule from `agent_recon.py`: a turn with tool calls and no text gets each call
     answered with the nudge, then re-asked.
4. `prompts.py` `BATCH_PROMPT`: plain English — the job is this batch only; what each tool does; the
   `make-match` refusals; name the field that separates the choice from the runner-up; a
   with-duplicates-group shares one amount, so amount does not separate its rows; leave a row
   unmatched rather than guess.

**Tests (fake model):** a scripted model matching one pair → the match exists with `review: pending`;
a model that never matches → every row retired after 3 batches and the run ends; a batch hitting 40
calls ends; undo frees rows that get re-offered; `llm_calls` rows carry the tags.

---

## T10 · Gate — recon-job-gate

**Files:** new `backend/value_recon/gate.py`, tests.

`end_of_run_gate(store, repo, case_id, rel_id, run) -> dict` — re-read everything from the database,
not from the loop's memory (recon-crux § 4, reAct § 13.3). Checks, each a `{"check", "result", "note",
"errors"}` entry:

1. `schema` — every live match has the required fields and values in their lists.
2. `re-sum` — for every live match, re-sum members from `case_all_transactions` via `params.resolve`;
   equals its `arithmetic_done`.
3. `reason-signature` — `exact` → delta 0; others → within `sum-and-compare`.
4. `evidence` — for every agent-recon match, the named fields differ from the runner-up (re-read the
   rows).
5. `one-live-match` — no transaction in two live matches of this relationship.
6. `totals` — `Σ lhs − Σ rhs == Σ delta over live matches + Σ unmatched lhs − Σ unmatched rhs`, over
   the relationship's rows.
7. `params` — `run-rules` computes `sha256` of the params (JSON, keys sorted) when it opens the run
   and passes it to this gate; the gate hashes the params stored on the relationship now and compares.
   Put both hashes in the check's `note`.

`exit: accepted` when all pass; otherwise `forced_invalid_outcome` with `exit_code: 2`.
`gate_function: "value_recon.gate.end_of_run_gate"`.

**Tests:** a clean run passes with rows unmatched; tampering one member's amount fails `re-sum`;
inserting a second live match (bypassing the index in the JSON repo) fails `one-live-match`.

---

## T11 · Verdict

**Files:** new `backend/value_recon/verdict.py`, tests.

`verdict(repo, case_id, rel_id) -> str`, in this order:

1. latest run `gate.exit == forced_invalid_outcome` → `INVALID_OUTCOME`
2. any live match `review == pending` → `PARKED`
3. any unmatched row (retired, flagged or not) → `GENUINE_VARIANCE`
4. any live match with `delta != 0` or more than 2 members → `MATCHED_WITH_EXPLANATIONS`
5. else `MATCHED`

`phase_for(verdict)`: `MATCHED`, `MATCHED_WITH_EXPLANATIONS` → `tied`; `GENUINE_VARIANCE` →
`open_exception`; `PARKED`, `INVALID_OUTCOME` → no change (the plan stays `confirmed`). Write the plan
phase only when nothing is `pending`.

---

## T12 · Agent-recon task loop

**Goal:** the task loop of reAct § 9.1–§ 9.7 on the new tools.

**Files:** new `backend/harness/agents/value_agent.py` (the loop, adapted from `agent_recon.py`),
new `backend/harness/agents/value_adapter.py` (OBSERVE, tool wiring, gate, submit — adapted from
`recon_adapter.run_task`), tests in `backend/harness/agents/tests/test_value_agent.py`.

1. **Task tools** (reAct § 9.5 "Task loop"), each `{name: callable}`:
   - reads: `get-relationship`, `query-relationships` (the report view + `verdict()`), `get-recon-plan`,
     `query-matches` (filters `status`, `review`, `reason`, `by_entity`), `query-unmatched`,
     `get-file-profile`, `get-fidelity-snapshot` (bounded: 20 rows, header row always included,
     `from-row` to page, columns capped at 30; formula cells report that they are formulas, not the
     text — R-96), `get-working-notes`, `get-append-note-accrued`;
   - writes: `propose-relationship`, `propose-plan` (T5), `amend-plan` (keep current behaviour),
     `run-rules` (T6), `start-batches` (T9), `ensure-file-profiled` (keep), `append-note`.
2. **Loop** (`value_agent.run`): same shape as `agent_recon.run` — one model call per turn, tool
   results as observations, R-21 nudge, idle nudge, `_MAX_TOOL_CALLS` and read sub-budget (R-44). After
   **every** write tool, append a fresh OBSERVE as a user message (R-94). No `DISPATCH_TOOLS` gate:
   `run-rules` refuses by itself when nothing is approved.
3. **OBSERVE** (`value_adapter.observe`) — exactly the shape in reAct § 9.2: `task_id`, `gap_id`,
   `orch_guidance`, `case_period` (from `case_metadata`; null when unset), `requested`,
   `relationships` (each with files + names + sheets, params, phase, `latest_run {run, exit, batches}`,
   `verdict()`, matched, unmatched per side, `pending_review`, `rejected_since_latest_run`,
   `ambiguous`), `plan` (every entry), `files` (every file with its sheets, row counts and header row
   keys from its transactions), `approval` (the latest `plan_approval` or `match_review` question for
   this task: state, id, answer text), `append_notes` (all, `[]` when none).
4. **Gate** (reAct § 9.7) after the loop stops:
   - completeness: every requested relationship's latest run has a gate and no unmatched,
     non-retired rows;
   - scope: every live match of those relationships passes the T10 checks, and — when the case
     period is set — every member's date is inside it;
   - exits: `blocked` when a `plan_approval` question is open for this task **or** any requested
     relationship has pending matches — for the latter, write a `match_review` question first
     (T14 shape) unless one is open for that relationship; `failed` when a requested relationship's
     latest run exit is `forced_invalid_outcome`; else `returned`.
   - `gate.passed` true for returned and blocked; `blocked_on: {ref_type: question, ref_id}`.
   - After the gate, write plan phases from `verdict()` (T11).
5. **Submit:** same as `run_task` today — promote notes, then write `recon_agent_submitTo_orch` with
   `produced: [{ref_type: "file-relationship", ref_id}]`, `by_entity` the instance.
6. **System prompt:** rewrite for this loop — the five THINK branches of reAct § 9.3, in order, and
   that the model stops by calling no tool.

**Tests (fake model):** empty `relationship_ids` → proposes and ends blocked on a `plan_approval`
question; an approved relationship → `run-rules` then `start-batches`, ends blocked on
`match_review`; after all matches are accepted, a new task returns with verdict `MATCHED`.

---

## T13 · Orch

**Files:** `backend/harness/orch/tools_action.py`, `state.py`, `observe.py`, `run.py`,
`tools_read.py`, `findings.py`, `closeout.py`, `backend/harness/agents/assembler.py`, their tests.

1. `assign_task`: argument `relationship_ids` (replaces `recon_ids`), stored as
   `[{ref_type: "file-relationship", ref_id}]`. `Task.recon_ids` → `Task.relationship_ids`;
   `observe.py` line ~128 follows.
2. `run.py` `_dispatch` (around line 490): call `value_adapter.run_task` instead of
   `recon_adapter.run_task`.
3. `ask_user`: `kind` accepts `plan_approval` and `match_review` too (they are minted by agent-recon;
   the orch may re-ask).
4. `tools_read.py`: remove `query_recons`, `get_recon`, `get_transaction_group`,
   `query_transaction_groups`, `query_label_patterns`; add `query_relationships`,
   `get_relationship`, `query_matches`; `query_transactions` filters by `file_id` and `sheet`;
   `case_overview` keys follow the new view.
5. `findings.py`: source `file_relationship.runs`, cursor `last_seen["file_relationship.runs"]`
   (`{relationship_id: last run}`), headline `{run, exit, batches}`.
6. Resolvers: `file-relationship` → the relationship + report row + verdict; `recon` → the match with
   members. `closeout.py` / `assembler.py`: the `reconciliation` kind resolves a `file-relationship`.

**Done when:** `backend/harness/orch/tests` pass, updated for the new names.

---

## T14 · User review

**Files:** `backend/harness/orch/run.py` (answer branch), client-api (new route or `chat.py`),
`frontend/components/workspace/` (new `match-review-card.tsx`, `recon-card.tsx`,
`workspace-pane.tsx`), `frontend/lib/types.ts`.

1. `match_review` question (written in T12): `question` "N matches on <about> need your review",
   `proposal: null`, `blocks: [{ref_type: "file-relationship", ref_id}]`.
2. Card: list the relationship's live `review: pending` matches — members with their declared
   columns, `arithmetic_done`, reason, evidence, confidence, runner-up; Accept / Reject per match.
3. Each click writes a `turns` event row `{type: "event", event: "recon_accept" | "recon_reject",
   payload: {match_id}, by_user_id}`. On that event, code calls `repo.accept_match` or
   `repo.reject_match`. When no match on the relationship is pending, code answers the question
   (`answer: {text: "reviewed", answered_at, by_entity: "human", by_user_id}`) and writes the plan
   phase from `verdict()`.
4. Ambiguous flags: show them on the relationship card; Resolve → `repo.resolve_flag`.
5. `recon-card.tsx`: the report row — files, matched, unmatched per side, pending review, verdict.

**Done when:** a test accepts one match and rejects one, and finds the first accepted with
`reviewed_by_user_id`, the second gone and in `rejected_pairs`, and the question answered.

---

## T15 · Replay test

**Files:** new `backend/value_recon/replay.py`, tests.

`replay(store, case_id, rel_id, run, sample: int, seed: int)`: pick `sample` batches of the run from
`llm_calls` (by tags), rebuild each batch's hot context with the rows shuffled, run it with a
**recording** `BatchTools` (writes are recorded, not applied), and compare the recorded matches with
the matches that batch actually made. Report `{batches, flipped, flip_rate}`. Monitoring only — it
never blocks or changes a run.

---

## T16 · Remove the old path

Only after T12–T14 work end to end on one re-extracted dev case.

Delete, with their tests: `backend/harness/agents/recon_runtime.py`, `suba_tie.py`, `suba_tie_ai.py`,
`suba_crosstie.py`, `agent_recon.py`, `recon_adapter.py`; `backend/pipeline/recon_compiler.py`,
`recon_specs.py`; `backend/contracts/recon_spec.py`; `backend/store/recon_report.py`. Check with
`grep -rn` that nothing imports `verifier.verify_tie` or `cellstore` before deleting
`backend/services/p3-reconciliation/verifier.py` and `cellstore.py`. Remove `DEPRECATED_ALIASES`
entries nothing uses. Run the whole backend test suite.

---

## T17 · Docs

Update the names in `notes/add-orch/orch-memory.md`, `tools.md`, `assembler.md`, `dashboard.md`
(`recon_data.results`, `transaction_group`, `recon_data_report`, `recon_ids`, `query_recons`,
`get_recon`) to the new ones. Names only — ask before changing anything that is a decision.
