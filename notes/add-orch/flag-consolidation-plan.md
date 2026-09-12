# Fold `ambiguous_flags` into `case_state_working_notes`, add a working-notes write tool, and a checkout/promote-notes step

**Status: plan approved by the user. Documentation changes (Phase 1) have NOT been made yet. No code has been touched.** This doc is written to be self-contained — a fresh agent picking this up has no memory of the conversation that produced it, so every design call is justified here rather than assumed.

**Execution order is a hard requirement the user set explicitly: do Phase 1 (documentation) first, stop, and get the user's sign-off on the actual doc diffs before starting Phase 2 (code).** Do not skip straight to code because the design looks obvious — that was explicitly rejected once already in the conversation that produced this plan.

---

## Context

`backend/store/migrations/organization/001_init.sql` is **mechanically generated** from `notes/add-orch/database-sql.md` by `backend/store/migrations/generate_from_table2.py` — that script's own header, copied onto every generated file, says: *"GENERATED from notes/table2.md ... do not edit by hand. Edit table2.md and regenerate; it is the source of truth."* (The referenced filename `table2.md` is stale — see **Housekeeping** below.) `database-sql.md` is itself a translation layer written against `notes/add-orch/database.md` (the original, conceptual, bucket-based design doc), and it carries its own numbered "Divergences found while writing this schema" log for every place the two disagree.

Auditing the schema against `database.md` surfaced `ambiguous_flags`: a small standalone table (case_id, file_relationship_id, seq, transaction_ids, note, created_at, by_entity, by_user_id) that exists only so agent-recon can hand a group of indistinguishable transactions to a human (`flag-ambiguous(ids, note)`, `notes/recon-crux.md` line 168), and so the human can resolve it — today `store/recon_repo.py`'s `resolve_flag` is a literal `DELETE`, so a resolved flag leaves no trace.

Two things made this worth reworking rather than leaving alone:

1. **It has no cross-table references.** Nothing else in the schema points at an `ambiguous_flags` row by id — no gate, no verdict computation (`backend/value_recon/verdict.py` and `gate.py` were grepped; zero hits). Compare this to `questions`, which *does* need a durable, referenced identity (`recon_plan.exception.question_id`, `orch_state.orch_plan[].blocked_on`, the agent-recon-gate's `blocked_on`, `turns.answers_question` all resolve a `q-NN` by id and check its status). `ambiguous_flags` never earned that kind of table.
2. **Deleting on resolve throws away audit history**, which is a bad instinct for a tax-audit tool specifically — "agent-recon couldn't tell, a human picked X" is exactly the kind of thing worth keeping.

`case_state_working_notes` (Bucket 3, `database.md`) is already the right shape for this: it's a case-scoped reasoning log agent-recon is *documented* to write to (`database.md`: *"agent-recon and the profiler document into case_state_working_notes"*) but **currently never does** — confirmed by exhaustive grep: `harness/agents/value_adapter.py` (the live value-recon agent) only *reads* `case_state_working_notes` (`get_working_notes` tool), and the only production *writer* anywhere in the codebase is `harness/agents/recon_adapter.py`'s `promote_notes` — which belongs to the legacy order-pipeline adapter, not the current value pipeline. So folding flags in *and* giving agent-recon a real write tool are naturally one piece of work.

Finally: `reAct.md` §9.3's task-loop diagram already names a step that doesn't exist in the current code — phase 5, "**SUBMIT — promote notes**", positioned after GATE and before writing `recon_agent_submitTo_orch`. This is a real, previously-shipped idea (`recon_adapter.py`'s `promote_notes`, invoked at its own SUBMIT step) that was *deliberately dropped* when `value_adapter.py` was written, on the reasoning documented in that file's own module docstring (lines 10-16): the old design buffered reasoning in memory across a whole task and filtered it only at the end; the new design writes `append_note_accrued` immediately (via the `append-note` tool) the moment something is confirmed, so "there is nothing left in memory to filter." That reasoning is sound for facts that are *already* confirmed — but once agent-recon can also write *hypotheses* to `case_state_working_notes` (this plan's new `add-working-note` tool), there's real work for a checkout step to do again: deciding, once a task is finishing, whether any hypothesis it worked on has become fully resolved and deserves to graduate into a durable append-note.

## Decisions already made (do not re-litigate these without asking)

1. **`questions` and `case_state_working_notes` stay separate tables.** `questions` is a cross-cutting workflow primitive with a durable id and status other tables key off; `case_state_working_notes` is a reasoning log. They're already linked (`case_state_working_notes.note_type: user_question` carries a `question_id` pointer rather than duplicating text) — that's the right relationship, not redundancy to remove.
2. **`case_state_working_notes.note_type` gains a `flag` variant; `ambiguous_flags` is retired.**
3. **Resolution is recorded, not deleted.** A flag's `note_content` is `[{transaction_ids, note, resolution}]`; `resolution` starts `null` and is set in place when a human resolves it — an explicit, narrow exception to this bucket's append-only convention, precedented by `database-sql.md`'s own note that `recon_data` is "the one Bucket 2 table edited in place" for a similarly narrow reason.
4. **Checkout is code, not a second model call.** `reAct.md` R-95 pins THINK as the only model call in the task loop, and this codebase's dominant convention is "numbers only from code" (no LLM judgment for anything gate-shaped). Checkout's rule: promote a `hypothesis`-type working note into `append_note_accrued` only when its latest `note_content` entry has `residual_gap: null` — the agent's own signal that nothing about it is still open. **If a future maintainer wants checkout to use an LLM judgment call instead, that is a deliberate departure from R-95 and should be raised with the user explicitly, not assumed.**
5. **External interfaces stay put; only storage moves.** `store/recon_repo.py`'s `flag_ambiguous` / `resolve_flag` / `ambiguous_flags` method names, and every one of their call sites (`value_recon/batch_tools.py`, `harness/agents/value_adapter.py`'s OBSERVE count, `services/client-api/clientapi/routers/chat.py`'s route), stay as they are. Only the two implementations (`PgReconRepo`, `JsonReconRepo`) change what table they touch. The one real signature change: the flag identifier moves from a `seq: int` to a working-note `id: str` (`wn-NNN`) — this is the one change that reaches the HTTP route and the frontend.

## Housekeeping (unrelated to this feature, found along the way — do this regardless)

`notes/add-orch/table2.md` was renamed to `notes/add-orch/database-sql.md` and `notes/add-orch/table.md` was deleted (both already committed/staged in git — check `git log --follow -- notes/add-orch/database-sql.md` if you need the history). `backend/store/migrations/generate_from_table2.py` line ~27 still has:
```python
SOURCE = REPO_ROOT / "notes" / "add-orch" / "table2.md"
```
This is now broken — running the script raises `FileNotFoundError`. Fix the constant to point at `database-sql.md`. This is a one-line path fix, not a design change, and does not need to wait for Phase 2 approval — but don't do it silently; mention it when you do.

---

## Phase 1 — Documentation (do this first; stop for review before Phase 2)

### `notes/add-orch/database.md`

- In the big Bucket table near the top (the one listing every artifact per bucket), remove `ambiguous_flags` from Bucket 2's file list.
- Delete the `✅ **ambiguous_flags.json**` bullet under the "Bucket 2 — Case data: DERIVED" heading entirely (it currently describes: *"case data. Rows agent-recon could not decide between, for the user: `{ file_relationship_id, transaction_ids, note, created_at, by_entity, by_user_id }`. Removed when the user resolves them."* — this whole bullet goes).
- Under "Bucket 3 — Case state", inside the `case_state_working_notes` entry, add a new bullet documenting the `flag` variant, e.g.:
  > - ✅ **`note_type: flag`** — agent-recon hands a group of indistinguishable transactions to a human instead of guessing (replaces the retired `ambiguous_flags` table). `note_content: [{ transaction_ids, note, resolution }]` — `resolution: null` while open; resolving it sets `resolution` in place, the one exception to this bucket's append-only convention (mirrors `recon_data` being the one Bucket 2 exception, for the same reason: losing this record on resolve would erase real audit history). `pointed_id` carries the `file-relationship` it was raised against.
- In "Shared enums & naming", the line listing `case_state_working_notes.note_type` values (`hypothesis` · `user_question`) — add `flag`.
- No changes needed to the Reference table or Entity table — a flag is addressed via the existing `working-note` ref_type, not a new one.

### `notes/add-orch/database-sql.md` (this file's own generated SQL is `001_init.sql` — see Context above)

- `working_note_type` enum: `create type working_note_type as enum ('hypothesis','user_question');` → add `'flag'`.
- `case_state_working_notes_j_content` domain (the `oneOf` jsonb-schema check): add a third branch —
  ```json
  { "type": "object", "additionalProperties": false,
    "required": ["transaction_ids","note"],
    "properties": {
      "transaction_ids": { "type": "array", "minItems": 1, "items": { "type": "string" } },
      "note":            { "type": "string" },
      "resolution":      { "type": ["string","null"] }
    } }
  ```
- Delete the entire `create table ambiguous_flags (...)` block and its `ambiguous_flags_by_entity_actor` constraint.
- Add a new numbered row to the file's existing "Divergences found while writing this schema" table, matching that table's own voice, e.g.:
  > `ambiguous_flags` retired — folded into `case_state_working_notes` (`note_type: flag`). It carried no cross-table references and never needed the durable, externally-referenced identity `questions` has (nothing pointed at a flag by id, unlike `q-NN`). Resolution is now recorded in place (`resolution` set, row kept) rather than the row being `DELETE`d, so a resolved flag stops being invisible to the audit trail.
- This file's own `# table2.sql` first line is stale now that the file is named `database-sql.md` — retitle it (e.g. `# database-sql.sql`) while you're in there.

### `notes/add-orch/reAct.md`

- §9.3's task-loop diagram is **already correct** — it already shows "5 · SUBMIT — promote notes, write recon_agent_submitTo_orch". Leave the diagram alone; it's the code that needs to catch up to it (Phase 2).
- §9.5, "Task loop — write" table: add a row —

  | Write | Effect |
  | --- | --- |
  | `add-working-note` | Records case knowledge into `case_state_working_notes` — a hypothesis with its findings and residual gap, or investigative interpretation on a queued question |

- §9.5, "Batch — write" table: the existing `flag-ambiguous` row's Effect column reads *"Writes an `ambiguous_flags` entry for the user"* — change to *"Writes a `case_state_working_notes` entry (`note_type: flag`) for the user"*.
- §9.6, "WRITE — what each write changes" table:
  - `flag-ambiguous` row's Changes column: *"an `ambiguous_flags` entry"* → *"a `case_state_working_notes` entry (`note_type: flag`)"*.
  - Add a row: `add-working-note` | a `case_state_working_notes` entry (`note_type: hypothesis` or `user_question`) | the agent-recon instance.
  - Add a row: SUBMIT (checkout) | promotes a fully-resolved (`residual_gap: null`) hypothesis note into `append_note_accrued` | `system`.
- Add a new numbered rule. Confirm the next free number before writing it in (`grep -oE "R-[0-9]+" notes/add-orch/reAct.md | sort -t- -k2 -n -u | tail -1` — was `R-119` when this plan was written, so the new one is very likely **R-120**, but re-check, since Phase 1 work elsewhere in the doc might have landed a rule number since):
  > ✅ **`R-120` · Checkout promotes on `residual_gap: null`, and nothing else.** SUBMIT's promote-notes step (§9.7) looks only at `hypothesis` notes the task itself wrote (tagged via `pointed_id: {ref_type:"task", ref_id: task_id}`) whose latest entry has `residual_gap: null` — the agent's own signal that nothing about it is still open. This is code, not a second model call — `R-95` stays the only one in the task loop.
  Add `R-120` to the rule-number appendix table too (search for where `R-119`/`R-118` etc. are listed in a summary table near the end of the file).

---

## Phase 2 — Code (only start this after Phase 1's doc diffs are reviewed and approved)

### Schema

1. Fix `backend/store/migrations/generate_from_table2.py`'s `SOURCE` path (see Housekeeping) if not already done.
2. After Phase 1's edits to `database-sql.md` land, regenerate: `cd backend && python3 store/migrations/generate_from_table2.py`. Diff the result against the currently-committed `store/migrations/organization/001_init.sql` / `000_extensions.sql` and confirm only the documented hunks changed (the `working_note_type` enum, the `case_state_working_notes_j_content` domain, and the removal of `ambiguous_flags` + its constraint) — nothing else should move. If anything else diffs, stop and investigate before proceeding; it means something drifted between the doc and the generator that this plan didn't anticipate.
3. Write a new adhoc migration for the one live, non-deleted tenant database (`organization-my-organization` — check `backend/store/migrations/adhoc/apply.py`'s docstring and existing files under `backend/store/migrations/adhoc/` for the exact pattern to follow):
   - `alter type working_note_type add value 'flag';`
   - Recreate the `case_state_working_notes_j_content` domain with the new `oneOf` branch. Postgres domains cannot be `ALTER`ed in place for a `CHECK` change — you'll need to either drop and recreate the domain (only possible if no column currently uses it, which is false here — `case_state_working_notes.note_content` uses it) or add the constraint via a different mechanism. Investigate at implementation time: options include (a) drop the column's dependency temporarily, (b) use `ALTER DOMAIN ... ADD CONSTRAINT` with a new, separately-named check that supersedes the old one and then drop the old one, or (c) whatever `pg_jsonschema`/Postgres actually permits — this needs hands-on verification against a real Postgres, not assumption from this doc.
   - `drop table ambiguous_flags;`
   - Apply it via `python3 backend/store/migrations/adhoc/apply.py --organization organization-my-organization --file backend/store/migrations/adhoc/<date>_fold_ambiguous_flags.sql` (the exact CLI invocation pattern is already used earlier in this project's history — check recent git log on that directory for the exact form).
   - `organization-org2` is soft-deleted (`organizations.status = 'deleted'`) and its database is intentionally left alone by convention established earlier in this project — do not touch it.

### Backend

- **`backend/store/recon_repo.py`** — update the `ReconRepo` `Protocol` and both `PgReconRepo`/`JsonReconRepo` implementations:
  - `flag_ambiguous(case_id, rel_id, ids: list[str], note: str, by_entity: str) -> str` (return type changes from `int` to `str`): instead of `insert into ambiguous_flags`, append a `case_state_working_notes` row: `note_type="flag"`, `pointed_id=[{"ref_type":"file-relationship","ref_id":rel_id}]`, `note_content=[{"transaction_ids": ids, "note": note, "resolution": None}]`, `by_entity=by_entity`. It needs a `session_id` — `case_state_working_notes.session_id` is `not null` — check how `batch_tools.py`'s `flag_ambiguous` tool method (which calls this) has access to a session today; if it doesn't currently thread one through, that needs adding (the batch/task loop already has a `session` in scope elsewhere in `value_adapter.py`'s `task_tools`/`batch_tools` construction — reuse that, don't invent a new plumbing path).
  - `resolve_flag(case_id, rel_id, id: str, resolution: str | None = None) -> None` (was `seq: int`, was a hard `DELETE`): update the matching `case_state_working_notes` row in place — Pg: something like `update case_state_working_notes set note_content = jsonb_set(note_content, '{0,resolution}', to_jsonb(%s::text)) where case_id=%s and id=%s and note_type='flag'`; JSON store: read-modify-write. Raise `NotFound` (same as today) if no matching row exists.
  - `ambiguous_flags(case_id, rel_id) -> list[dict]`: query `case_state_working_notes where case_id=%s and note_type='flag' and pointed_id @> %s::jsonb` (reuse the exact `@>` jsonb-containment pattern `store/read_model.py`'s `list_notes` already uses for `appended_to @> %s` — same idea, same operator, don't invent a different query shape), passing `[{"ref_type":"file-relationship","ref_id":rel_id}]` as the containment probe. Shape each row back to `{id, transaction_ids, note, resolution, resolved, created_at, by_entity}` where `resolved = note_content[0]["resolution"] is not None`.
  - New `add_working_note(case_id, *, note_type: str, pointed_id: list[dict], content: dict, by_entity: str, session: str) -> str`: mint the next `wn-NNN` id (same increment-scan pattern `recon_adapter.py`'s `promote_notes` already uses — count existing ids, +1, zero-pad to 3), then `store.append("case_state_working_notes", {...}, case_id=case_id, by_entity=by_entity, id=wid, session=session)`. Reuse `recon_adapter.py`'s `_note_type`/`_pointed_id`/`_note_content` helper functions (around lines 315-373 of that file) for shape normalization rather than re-deriving them — port the logic, don't just import from the legacy module if that pulls in unwanted dependencies; use judgment on whether a clean import is safe or whether copying the ~50 lines is cleaner.
  - New `get_working_notes(case_id: str, *, task_id: str | None = None) -> list[dict]`: without `task_id`, every working note on the case; with it, filtered via `pointed_id @> '[{"ref_type":"task","ref_id":"<task_id>"}]'`.

- **`backend/harness/agents/value_adapter.py`**:
  - New task tool `add-working-note`: JSON-schema args mirroring `append-note`'s style — `note-type` (enum `hypothesis`/`user_question` — **not** `flag`; flags should go through the existing `flag-ambiguous` batch tool, not this generic one), `pointed-to` (ref list), and content fields matching whichever variant (`hypothesis`/`findings`/`residual-gap` or `question-id`/`interpretation`/`residual-gap`). Dispatches to `repo.add_working_note(...)`, and must inject `{"ref_type":"task","ref_id":task_id}` into the `pointed_id` list it sends (this is what lets `checkout()` find "this task's own notes" later — don't skip it).
  - `get_working_notes` tool (already exists, currently a raw `store.read`/`store.list_ids` loop): repoint it onto `repo.get_working_notes(case_id)`.
  - New function `checkout(store, repo, case_id: str, *, task_id: str, session: str, by_entity: str) -> list[str]`: call `repo.get_working_notes(case_id, task_id=task_id)`, filter to entries where `note_type == "hypothesis"` and the latest `note_content` entry's `residual_gap is None`, and for each one write an append-note via the existing `_append_note` helper (already in this file) — `appended_to` built from the note's own `pointed_id` with the task-ref removed, `type="general_note"`, `message`/`empirical_evidence` derived from the hypothesis text and its `findings` list. Return the list of newly-minted `append_note_id`s.

- **`backend/harness/agents/value_agent.py`**: in `run_task` (the function that already does `gate_result = value_adapter.agent_recon_gate(...)` then `value_adapter.advance_plan_phases(...)` then builds `Submission`), insert a call to `value_adapter.checkout(store, repo, case_id, task_id=task_id, session=session, by_entity=entity)` between the gate call and the `Submission` construction — this is the exact "5 · SUBMIT — promote notes" slot from `reAct.md` §9.3. Consider folding the returned append-note ids into `Submission.produced` (as `{"ref_type":"append-note","ref_id":...}` entries) so the orchestrator's PULL-based read of `produced[]` can see what checkout did without a special case — check whether `recon_agent_submitTo_orch_j_gate`/the `Submission` shape's schema already tolerates `append-note` refs in `produced[]` (it should, since `produced[]` uses the general `j_reference_list` domain, which already lists `append-note` as a valid `ref_type`).

- **`backend/services/client-api/clientapi/routers/chat.py`**: `resolve_ambiguous_flag` route (currently `POST /cases/{case_id}/relationships/{relationship_id}/flags/{seq}/resolve`, `seq: int`) — rename the path param to `flag_id: str`, same route path, pass through to `repo_for(t.store).resolve_flag(case_id, relationship_id, flag_id)`.

- **Explicitly untouched — verify, don't just assume**: `backend/value_recon/batch_tools.py`'s `flag_ambiguous` tool method, `backend/value_recon/batches.py`'s `flag-ambiguous` tool schema/dispatch/counting logic, `backend/value_recon/replay.py`'s recording stub, `backend/store/read_model.py`'s `get_relationship` (`"ambiguous_flags": repo.ambiguous_flags(...)`) — all of these call the `recon_repo` methods by name and either forward or count the result, never compare it against an `int` type, so they should survive the `flag_ambiguous`/`resolve_flag` signature changes with zero code changes. Confirm this by reading each site again once the `recon_repo.py` changes are made, don't just trust this plan's assertion blindly.

### Frontend (all four files were located precisely by an earlier research pass; re-verify line numbers before editing, they may have shifted)

- `frontend/lib/types.ts`: `AmbiguousFlag` interface — `seq: number` → `id: string`; add `resolution: string | null` and `resolved: boolean`.
- `frontend/lib/api/chat.ts`: `resolveAmbiguousFlag(caseId: string, relationshipId: string, seq: number)` → `(caseId: string, relationshipId: string, id: string)`, same URL template with the renamed path segment.
- `frontend/app/case/[id]/actions.ts`: `resolveFlagAction`'s `seq: number` parameter → `id: string`; body unchanged otherwise.
- `frontend/components/workspace/match-review-card.tsx`: the `FlagRow` component — `key={f.seq}` → `key={f.id}`; the resolve button passes `flag.id` instead of `flag.seq`; filter the rendered "Flagged ambiguous" list to only unresolved flags (`relationship.ambiguous_flags.filter(f => !f.resolved)`) so a resolved flag disappears from the default view exactly as it does today, without needing to actually delete anything server-side.

### Tests

- `backend/store/tests/test_recon_repo.py::test_flag_and_resolve_ambiguous` — rewrite against the new `case_state_working_notes`-backed behavior: flag, confirm it appears via `ambiguous_flags()` with `resolved: False`, resolve it, confirm `resolved: True` and the row still exists (don't just delete-and-check-absence like the old test did).
- `backend/value_recon/tests/test_batch_tools.py::test_flag_ambiguous_succeeds` — the assertion `"seq" in out` needs to change to whatever key the tool method's return dict actually uses post-change (likely `"id" in out`) — check `batch_tools.py`'s `flag_ambiguous` method's return shape once `recon_repo.flag_ambiguous`'s return type changes.
- New test for `add_working_note`/`get_working_notes` round-tripping through both `PgReconRepo` and `JsonReconRepo` (follow the existing test file's pattern for testing both backends).
- New test for `checkout()`'s promotion filter: a task whose working notes include one hypothesis with `residual_gap: null` and one with a non-null gap — confirm only the resolved one gets promoted to `append_note_accrued`, and confirm the append-note's content is traceable back to the hypothesis. Place this in `backend/harness/agents/tests/test_value_agent.py` if that file already has infrastructure for driving `run_task`, otherwise a new `test_value_adapter.py`.

## Verification checklist (run these, in order, once Phase 2 code changes are made)

1. `cd backend && python3 store/migrations/generate_from_table2.py && git diff store/migrations/organization/` — confirm the diff is exactly the Phase-1-documented schema changes, nothing else.
2. Run the updated `backend/store/tests/test_recon_repo.py` and `backend/value_recon/tests/test_batch_tools.py`. These need Docker for the Postgres-backed repo tests (`backend/store/tests/conftest.py` spins up a `postgres:16` container) — if Docker isn't available in your environment, this is a known, pre-existing sandbox limitation from earlier work on this project, not something to work around by skipping verification silently; say so explicitly. Set `OPENAI_API_KEY=sk-test-invalid-000000` before running anything that could otherwise make a real, billed OpenAI call.
3. Apply the adhoc migration to `organization-my-organization` (the only live, non-deleted tenant database) via `apply.py`, then hand-verify with a direct SQL `select` that `ambiguous_flags` no longer exists as a table and that a manually-inserted `case_state_working_notes` row with `note_type='flag'` round-trips correctly through `recon_repo.ambiguous_flags()`.
4. `cd frontend && npx tsc --noEmit` — must be clean.
5. Live browser verification (this project has an MCP browser-preview tool set up for this — use it rather than asking the user to check manually): open the Case Data / match-review view for a relationship that has a flagged pair (or trigger a batch run that flags one, if none currently exist), confirm the flag renders with its note text, click resolve, confirm it disappears from the default list, then query the underlying data directly (the project already has a pattern for authenticated `curl` calls against the local `client-api` using `X-Internal-Token`/`X-Clerk-Organization-Id` headers pulled from `.env` and the known Clerk org id — check recent shell history / this project's conventions for the exact headers) to confirm the `case_state_working_notes` row still exists with `resolution` set, rather than having been deleted.
