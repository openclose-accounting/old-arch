-- GENERATED from notes/add-orch/database-sql.md by backend/store/migrations/generate_from_table2.py — do not edit by hand.
-- Edit database-sql.md and regenerate; it is the source of truth.

create type entity_kind as enum (
  'intent-classifier','chat','orchestrator','agent-recon','subA-recon',
  'subA-crosstie','critic','human','system','profiler');

create type case_mode as enum ('accounting','tax');

-- Computed per relationship by code (`reAct.md` § 9.7), never stored in a column. The
-- type exists so code and the report share one closed list.
create type recon_verdict as enum (
  'MATCHED','MATCHED_WITH_EXPLANATIONS','GENUINE_VARIANCE','PARKED','INVALID_OUTCOME');

-- The value pipeline (`recon-crux.md`). The order pipeline is archived, so `value` is the
-- only relationship type.
create type relationship_type as enum ('value');
create type recon_status      as enum ('live','undone');
create type recon_side        as enum ('lhs','rhs');
create type recon_reason      as enum ('exact','rounding','merge-split','fee','identical');
create type recon_review      as enum ('pending','accepted');
create type recon_evidence    as enum ('amount','date','name','show-only');
create type recon_confidence  as enum ('high','medium','low');

create type recon_phase as enum (
  'proposed','confirmed','tied','tied_with_open_exception',
  'waived','missing_document','open_exception');

create type gate_exit as enum (
  'accepted','forced_invalid_outcome','parked',
  'forced_budget_exhausted','turn_cap_budget_exhausted','not_gated');

-- `blocked` only on the agent-recon-gate, when a plan or a match review is with the user.
create type check_result as enum ('pass','fail','skipped','not_applicable','blocked');

-- `question_request` is agent-recon raising a question it cannot answer, for the ORCH to author and
-- ask (`reAct.md` § 10.5 `R-126`). Opposite direction to `user_question`, which carries a
-- `question_id` and holds an interpretation of a question ALREADY asked — a `question_request`
-- precedes any question and therefore cannot carry one.
create type working_note_type as enum ('hypothesis','user_question','flag','question_request');

create type question_kind as enum ('fact','decision','plan_approval','match_review');

create type question_status as enum ('open','answered','withdrawn');

create type append_note_type as enum (
  'question_queued','user_input','correction','general_note');

create type append_note_status as enum ('current','superseded-or-inaccurate');

create type session_phase as enum ('active-last-24-hr','inactive','deleted');

create type ref_type as enum (
  'recon','recon-plan','file-relationship','transaction','working-note',
  'append-note','defect','file','column','cell','objective','gap','task',
  'question','turn','reply','software-improvement','case');

create type tag_type as enum ('date','tender','measure');

create type turn_type as enum ('user','assistant','event');

-- `recon_accept` / `recon_reject` are the user's decision on one agent-recon match, from
-- the review card (`reAct.md` R-119); the payload names the match. `plan_accept` is not
-- reusable for it: that one accepts a plan BEFORE the work, this one a match after.
create type turn_event as enum (
  'plan_accept','user_answer','recon_accept','recon_reject');

-- Where a staged row stands. `proposed` is the only state the recon agent can write;
-- the other two are set by promotion, which is code triggered by the accept/reject turn.
create type staging_status as enum ('proposed','accepted','rejected');

-- `orch_trace` (Bucket 5). One label per harness phase — the SAME vocabulary
-- `activity.py::describe()` already buckets tool calls into (retrieve/plan/dispatch/
-- ask/reply collapse to `read`/`action` here, since the phase that matters for an
-- audit is which side of the THINK/COMMIT boundary a call fell on, not which of the
-- 8 action tools it was — `event` already carries the tool name for that). `gate`,
-- `critic`, `dispatch` and `emit` have no tool-call shape at all (gate and critic are
-- pure code/a bare LLM call, dispatch is agent-recon's own return, emit is the write
-- closeout makes) so they need their own labels rather than being forced into
-- `read`/`action`.
create type trace_phase as enum
  ('observe','think','read','action','gate','dispatch','critic','emit');

create type objective_status as enum ('open','met','blocked');

create type gap_status as enum (
  'queued','assigned','resolved','blocked_on_user','abandoned');

create type task_status as enum ('queued','dispatched','returned','failed');

create type orch_note_type as enum ('observation','decision','replan');

-- `continue` back-ported from a hand-edit made straight to 001_init.sql; it was never
-- in this file, so regenerating would have dropped it.
create type orch_verdict as enum (
  'goal_met','goal_met_with_exceptions','converged','budget_hit','continue');

create type assembled_kind as enum (
  'reconciliation','file_explanation','transaction','calculation',
  'hypothesis','user_question','defect');

-- NOTE: `defect_class` is deliberately NOT an enum. `database.md` calls it one, but also
-- says it is the profiler's vocabulary, extended as the profiler gains classes. An enum
-- puts an `alter type` migration in the path of every new class the profiler learns —
-- the database gating a vocabulary it does not own. It is `text` on `software_defects` instead.

-- WHY A DOMAIN AND NOT `entity_kind` DIRECTLY: the agent actors are numbered instances
-- (`agent-recon-001`, `subA-crosstie-014`), and an enum cannot express a numbered family
-- — it would need one label per instance, minted by migration. So `entity_kind` names the
-- KINDS (it is the vocabulary this regex spells out) and `entity_ref` is what columns
-- actually use.
--
-- `human` is the one label that does not identify its actor. Which human is a foreign key
-- into `users`, and a domain CHECK cannot reach another table — so a table stamping
-- `by_entity` carries a `by_user_id user_ref references users(user_id)` beside it, tied
-- together by a `check ((by_entity = 'human') = (by_user_id is not null))`. `human` with
-- no user id, or a user id under any other entity, is rejected.
--
-- The exception is a table that carries a `session_id`: the session already names the
-- human (`session_metadata.user_id`), so those eight tables have neither the column nor
-- the constraint and resolve through the session instead. Everything else keeps the pair
-- — in an organization with several users, "who made this change" has to stay answerable.
--
-- The concatenation MUST stay parenthesised: `~` and `||` share a precedence level in
-- Postgres, so `value ~ 'a' || 'b'` parses as `(value ~ 'a') || 'b'` — a text result, and
-- `create domain` then fails with "argument of CHECK must be type boolean".
create domain entity_ref as text
  check (value ~ ('^(intent-classifier|chat|orchestrator|critic|human|system|profiler'
                || '|agent-recon(-[0-9]{3})?'
                || '|subA-recon(-[0-9]{3})?'
                || '|subA-crosstie(-[0-9]{3})?)$'));

create domain measure_path        as text check (value ~ '^[a-z][a-z0-9_]*(\.[a-z0-9_]+)*$');
create domain file_ref            as text check (value ~ '^file-[0-9]{3}$');
create domain column_ref          as text check (value ~ '^file-[0-9]{3}![^!]+![A-Z]{1,3}$');
create domain cell_ref            as text check (value ~ '^file-[0-9]{3}![^!]+![A-Z]{1,3}[0-9]+$');
-- One id per MATCH now, so no digit cap: a 6k-row case passes recon-999 quickly.
create domain recon_ref           as text check (value ~ '^recon-[0-9]{3,}$');
create domain relationship_ref    as text check (value ~ '^relationship-[0-9]{3}$');
-- Per run: a with-duplicates-group (Phase 1) and a grouped row (`sum-grouped-by`).
create domain dup_group_ref       as text check (value ~ '^dup-[0-9]{3,}$');
create domain sum_group_ref       as text check (value ~ '^grp-[0-9]{3,}$');
create domain recon_plan_ref      as text check (value ~ '^plan-[0-9]{2}$');
create domain transaction_ref     as text check (value ~ '^[0-9a-f]{8}$');
create domain working_note_ref    as text check (value ~ '^wn-[0-9]{3}$');
create domain append_note_ref     as text check (value ~ '^note-[0-9]{3}$');
create domain defect_ref          as text check (value ~ '^def-[0-9]{3}$');
create domain question_ref        as text check (value ~ '^q-[0-9]{2}$');
create domain objective_ref       as text check (value ~ '^obj-[0-9]{2}$');
create domain gap_ref             as text check (value ~ '^gap-[0-9]{2}$');
create domain task_ref            as text check (value ~ '^task-[0-9]{3}$');
create domain turn_ref            as text check (value ~ '^turn-[0-9]{3}$');
create domain reply_ref           as text check (value ~ '^reply-[0-9]{3}$');
create domain improvement_ref     as text check (value ~ '^imp-[0-9]{3}$');
create domain compaction_ref      as text check (value ~ '^comp-[0-9]{3}$');
create domain session_ref         as text check (value ~ '^session-[0-9]+$');
-- `usr-`, not `user-`: Clerk's own ids are `user_2ab…`, and the prefixes must not read as
-- interchangeable. This is the id WE mint; `users.clerk_user_id` is the one Clerk minted.
create domain user_ref            as text check (value ~ '^usr-[0-9]{3}$');

-- Bucket 7 — one domain per p1 stage artifact, so a column's type says which table it
-- points at. Declared here rather than beside those tables because `file_profiles` (B2)
-- carries the pointers and is defined first; a domain must exist before a column uses it.
create domain p1_1_fidelity_ref       as text check (value ~ '^fid-[0-9]{3}$');
create domain p1_2_schema_ref         as text check (value ~ '^sch-[0-9]{3}$');
create domain p1_3_result_ref         as text check (value ~ '^res-[0-9]{3}$');
create domain p1_4_clean_ref          as text check (value ~ '^cln-[0-9]{3}$');

-- Bucket 7 — one domain per p2a2 stage artifact, named for its table exactly as the p1
-- ones are. `case_metadata` (B2) carries these pointers, so they are declared here for
-- the same reason: the column that uses a domain cannot precede it.
create domain p2a2_0_case_ref            as text check (value ~ '^pc0-[0-9]{3}$');
create domain p2a2_1_records_ref         as text check (value ~ '^pc1-[0-9]{3}$');
create domain p2a2_2_records_dims_ref    as text check (value ~ '^pc2-[0-9]{3}$');
create domain p2a2_3_records_values_ref  as text check (value ~ '^pc3v-[0-9]{3}$');
create domain p2a2_3_formula_edges_ref   as text check (value ~ '^pc3e-[0-9]{3}$');
create domain p2a2_4_folded_shape_ref    as text check (value ~ '^pc4-[0-9]{3}$');
create domain p2a2_5_folded_shape_ref    as text check (value ~ '^pc5f-[0-9]{3}$');
create domain p2a2_5_formula_edges_ref   as text check (value ~ '^pc5e-[0-9]{3}$');
create domain p2a2_5_case_shape_ref      as text check (value ~ '^pc5s-[0-9]{3}$');

-- The Reference (`database.md § Data Struct`) as a reusable shape. Every plain
-- `{ref_type, ref_id}` list uses this rather than restating the enum nine times;
-- the ref_type list here is the one place it lives.
-- NOTE: `tag_type` values (date/tender/measure) are NOT included — tags are typed
-- values, not records, and are exempt from the closure test.
create domain j_reference_list as jsonb check (jsonb_matches_schema($json${
  "type": "array",
  "items": {
    "type": "object",
    "additionalProperties": false,
    "required": ["ref_type","ref_id"],
    "properties": {
      "ref_type": { "enum": ["recon","recon-plan","file-relationship","transaction",
                             "working-note","append-note","defect","file","column","cell",
                             "objective","gap","task","question","turn","reply",
                             "software-improvement","case"] },
      "ref_id":   { "type": "string" }
    }
  }
}$json$, value));


-- `normal_side: null` is REQUIRED, not slack: `stats.trans_count` / `stats.guest_count`
-- are `kind: count`, and a count has no debit/credit side. `database.md` says measures
-- were checked against the real file and match; they do not. See divergence #11.
create domain case_metadata_j_measures as jsonb check (jsonb_matches_schema($json${
  "type": "array",
  "items": {
    "type": "object",
    "additionalProperties": false,
    "required": ["path","kind","normal_side","description"],
    "properties": {
      "path":        { "type": "string" },
      "kind":        { "type": "string" },
      "normal_side": { "enum": ["debit","credit",null] },
      "description": { "type": ["string","null"] }
    }
  }
}$json$, value));


create domain case_metadata_j_tolerance_policies as jsonb check (jsonb_matches_schema($json${
  "type": "object",
  "additionalProperties": { "type": "object" }
}$json$, value));


-- Back-ported from a hand-edit made straight to 001_init.sql; it was never in this file,
-- so regenerating would have narrowed it back and rejected the real catalogue. A tie type
-- names its right-hand side as EITHER explicit measures OR prefixes, hence `anyOf`; the
-- four extra optional keys are on the real file and `additionalProperties: false` rejects
-- it without them.
create domain case_metadata_j_tie_types as jsonb check (jsonb_matches_schema($json${
  "type": "array",
  "items": {
    "type": "object",
    "additionalProperties": false,
    "required": ["tie_type","lhs_measure_prefixes","default_align_on","default_tolerance"],
    "anyOf": [
      { "required": ["rhs_measures"] },
      { "required": ["rhs_measure_prefixes"] }
    ],
    "properties": {
      "tie_type":              { "type": "string" },
      "description":           { "type": "string" },
      "lhs_measure_prefixes":  { "type": "array", "items": { "type": "string" } },
      "lhs_agg":               { "type": "string" },
      "rhs_measures":          { "type": "array", "items": { "type": "string" } },
      "rhs_measure_prefixes":  { "type": "array", "items": { "type": "string" } },
      "rhs_period_shift_days": { "type": "integer" },
      "default_align_on":      { "type": "array", "items": { "type": "string" } },
      "default_tolerance":     { "type": "string" }
    }
  }
}$json$, value));


create domain file_profiles_j_columns as jsonb check (jsonb_matches_schema($json${
  "type": "array",
  "items": {
    "type": "object",
    "additionalProperties": false,
    "required": ["column","column_header","measure"],
    "properties": {
      "column":        { "type": "string" },
      "column_header": { "type": ["string","null"] },
      "measure":       { "type": ["string","null"] }
    }
  }
}$json$, value));


create domain case_all_transactions_j_edit_log as jsonb check (jsonb_matches_schema($json${
  "type": "array"
}$json$, value));


-- One source row's cells, keyed by header (`database.md` B2, "A transaction is one source
-- row"). A blank header is keyed by its column letter, a repeated one by
-- "<header> (<column letter>)". Values as read: a number, a date as an ISO string, or text.
create domain case_all_transactions_j_columns as jsonb check (jsonb_matches_schema($json${
  "type": "object",
  "additionalProperties": { "type": ["string","number","boolean","null"] }
}$json$, value));


-- The spreadsheet cell address (e.g. "B9") each `columns` entry came from, keyed by the
-- same header names. Kept separate from `columns` rather than folded into it because
-- `columns` is the data a reconciliation reads and this is provenance a UI hover reads —
-- one row's real content shouldn't grow addresses mixed into its values. This is what
-- `transactions-list.tsx`'s Auto-Navigate sends `file-demo-grid.tsx` to find the matching
-- cell; a row with none (built before this column existed) is `{}`, so the cross-highlight
-- silently does nothing for it rather than erroring.
create domain case_all_transactions_j_cell_addrs as jsonb check (jsonb_matches_schema($json${
  "type": "object",
  "additionalProperties": { "type": "string" }
}$json$, value));


-- ---- the value pipeline (`recon-crux.md`) -----------------------------------

-- One side of a relationship: one or more files, each with the sheets that take part.
create domain file_relationship_j_side as jsonb check (jsonb_matches_schema($json${
  "type": "array",
  "minItems": 1,
  "items": {
    "type": "object",
    "additionalProperties": false,
    "required": ["file_id","sheets"],
    "properties": {
      "file_id": { "type": "string", "pattern": "^file-[0-9]{3}$" },
      "sheets":  { "type": "array", "minItems": 1, "items": { "type": "string" } }
    }
  }
}$json$, value));


-- The Phase 0 block, as approved. Keys are recon-crux's own (hyphenated). Every list is
-- closed (`reAct.md` R-107); a value outside it is refused, never coerced. `columns` maps
-- each field to a column in each file — one header, or a list code adds, where a leading
-- minus subtracts ("-Debit"). That every file on both sides is mapped is checked by
-- `propose-relationship`, which can see the files; a domain cannot.
create domain file_relationship_j_params as jsonb check (jsonb_matches_schema($json${
  "type": "object",
  "additionalProperties": false,
  "required": ["columns","sum-and-compare","match-exactly","space-nearest",
               "max-days-before","max-days-after","batch-size"],
  "properties": {
    "columns": { "type": "object",
                 "additionalProperties": {
                   "type": "object",
                   "minProperties": 1,
                   "additionalProperties": {
                     "oneOf": [ { "type": "string" },
                                { "type": "array", "minItems": 1, "items": { "type": "string" } } ] } } },
    "sum-and-compare": { "type": "object",
                         "additionalProperties": false,
                         "required": ["field","delta-type","delta-range"],
                         "properties": {
                           "field":       { "type": "string" },
                           "delta-type":  { "enum": ["absolute","percent"] },
                           "delta-range": { "type": "number", "minimum": 0 } } },
    "match-exactly":   { "type": "array", "items": { "type": "string" } },
    "match-within-delta": { "type": "object",
                            "additionalProperties": {
                              "type": "object",
                              "additionalProperties": false,
                              "required": ["delta-type","delta-range"],
                              "properties": {
                                "delta-type":  { "enum": ["days","absolute","percent"] },
                                "delta-range": { "type": "number", "minimum": 0 } } } },
    "match-by-name":   { "type": ["object","null"],
                         "additionalProperties": false,
                         "required": ["field"],
                         "properties": { "field":       { "type": "string" },
                                         "alias-table": { "type": ["string","null"] } } },
    "show-only":       { "type": "array", "items": { "type": "string" } },
    "space-nearest":   { "type": "array", "minItems": 3, "maxItems": 3,
                         "items": { "type": "integer", "minimum": 1 } },
    "max-days-before": { "type": "array", "minItems": 3, "maxItems": 3,
                         "items": { "type": "integer", "minimum": 0 } },
    "max-days-after":  { "type": "array", "minItems": 3, "maxItems": 3,
                         "items": { "type": "integer", "minimum": 0 } },
    "space-value-band": { "type": ["array","null"], "minItems": 2, "maxItems": 2,
                          "items": { "type": "number", "exclusiveMinimum": 0 } },
    "sum-grouped-by":  { "type": ["object","null"],
                         "additionalProperties": false,
                         "required": ["field"],
                         "properties": { "field": { "type": "string" },
                                         "level": { "enum": ["month"] } } },
    "batch-size":      { "type": "integer", "minimum": 1 }
  }
}$json$, value));


-- The recon-job-gate's verdict on ONE RUN. Written by CODE only — a gate is never an LLM.
-- The shape `recon_runtime._gate_detail` builds, carried over from the old results log:
-- `gate_function` at the top and `description` / `verdict_checked` / `required_fields` on
-- a check are the gate's audit trail — which function gated it, and what it checked.
create domain file_relationship_runs_j_gate as jsonb check (jsonb_matches_schema($json${
  "type": "object",
  "additionalProperties": false,
  "required": ["exit","checks"],
  "properties": {
    "gate_function": { "type": "string" },
    "exit":      { "enum": ["accepted","forced_invalid_outcome","parked",
                            "forced_budget_exhausted","turn_cap_budget_exhausted",
                            "not_gated"] },
    "exit_code": { "type": ["integer","null"], "minimum": 1, "maximum": 5 },
    "note":      { "type": "string" },
    "checks":    { "type": "array", "items": {
                     "type": "object",
                     "additionalProperties": false,
                     "required": ["check","result"],
                     "properties": {
                       "check":           { "type": "string" },
                       "result":          { "enum": ["pass","fail","skipped","not_applicable"] },
                       "description":     { "type": "string" },
                       "verdict_checked": { "type": "string" },
                       "required_fields": { "type": "array", "items": { "type": "string" } },
                       "note":            { "type": "string" },
                       "errors":          { "type": "array", "items": { "type": "string" } } } } }
  }
}$json$, value));


create domain file_relationship_runs_j_partial_call_log as jsonb check (jsonb_matches_schema($json${
  "type": "object",
  "additionalProperties": false,
  "required": ["turn","tool_calls"],
  "properties": { "turn":       { "type": "integer" },
                  "tool_calls": { "type": "integer" } }
}$json$, value));


-- Written by code, never the LLM. delta = lhs_total - rhs_total, signed.
create domain recon_data_j_arithmetic_done as jsonb check (jsonb_matches_schema($json${
  "type": "object",
  "additionalProperties": false,
  "required": ["lhs_total","rhs_total","delta"],
  "properties": { "lhs_total": { "type": "number" },
                  "rhs_total": { "type": "number" },
                  "delta":     { "type": "number" },
                  "note":      { "type": "string" } }
}$json$, value));


-- The closest candidate agent-recon rejected, and why it lost.
create domain recon_data_j_runner_up as jsonb check (jsonb_matches_schema($json${
  "type": "object",
  "additionalProperties": false,
  "required": ["ids","why"],
  "properties": { "ids": { "type": "array", "minItems": 1,
                           "items": { "type": "string", "pattern": "^[0-9a-f]{8}$" } },
                  "why": { "type": "string" } }
}$json$, value));


create domain append_note_accrued_j_appended_to as jsonb check (jsonb_matches_schema($json${
  "type": "array",
  "minItems": 1,
  "items": {
    "type": "object",
    "additionalProperties": false,
    "required": ["ref_type","ref_id"],
    "properties": { "ref_type": { "enum": ["recon","recon-plan","transaction",
                                           "file-relationship","working-note","append-note",
                                           "defect","file","column","cell","objective","gap",
                                           "task","question","turn","reply",
                                           "software-improvement","case","tender","date"] },
                    "ref_id":   { "type": "string" } }
  }
}$json$, value));


-- ---- Bucket 3 ----------------------------------------------------------------

create domain recon_plan_j_exception as jsonb check (jsonb_matches_schema($json${
  "type": "object",
  "additionalProperties": false,
  "required": ["days","question_id"],
  "properties": {
    "days":        { "type": "array", "items": { "type": "string", "format": "date" } },
    "question_id": { "type": "string", "pattern": "^q-[0-9]{2}$" }
  }
}$json$, value));


-- Append-only object list: a hypothesis/question/flag is never "done", so entries keep
-- accruing. The three note_types have different entry shapes, discriminated by which
-- keys are present — `oneOf` rather than a nullable superset. The third variant, `flag`,
-- is agent-recon handing a group of indistinguishable transactions to a human instead of
-- guessing (replaces the retired `ambiguous_flags` table — see the divergence log).
-- `resolution: null` while open; resolving it sets `resolution` in place, the one
-- exception to this domain's append-only convention (mirrors `recon_data` being the one
-- Bucket 2 exception, for the same audit-history reason).
create domain case_state_working_notes_j_content as jsonb check (jsonb_matches_schema($json${
  "type": "array",
  "minItems": 1,
  "items": {
    "oneOf": [
      { "type": "object",
        "additionalProperties": false,
        "required": ["hypothesis","findings","residual_gap"],
        "properties": {
          "hypothesis":   { "type": "string" },
          "findings":     { "type": "array", "items": { "type": "string" } },
          "residual_gap": { "type": ["string","null"] } } },
      { "type": "object",
        "additionalProperties": false,
        "required": ["question_id","interpretation","residual_gap"],
        "properties": {
          "question_id":    { "type": "string", "pattern": "^q-[0-9]{2}$" },
          "interpretation": { "type": "string" },
          "residual_gap":   { "type": ["string","null"] } } },
      { "type": "object",
        "additionalProperties": false,
        "required": ["transaction_ids","note"],
        "properties": {
          "transaction_ids": { "type": "array", "minItems": 1, "items": { "type": "string" } },
          "note":            { "type": "string" },
          "resolution":      { "type": ["string","null"] } } },
      { "type": "object",
        "additionalProperties": false,
        "required": ["question","why_blocking","residual_gap"],
        "properties": {
          "question":     { "type": "string" },
          "why_blocking": { "type": "string" },
          "residual_gap": { "type": ["string","null"] } } }
    ]
  }
}$json$, value));


-- An unanswered question carries NULL here, not `{}`. The column is nullable and
-- `questions_answer_status` ties it to the status enum —
-- `(status = 'answered') = (answer is not null)` — so an empty object would satisfy
-- "is not null" while containing no answer, which is precisely the drift that
-- constraint exists to prevent. `ask_user` writes None; the domain stays strict, and
-- only ever describes a REAL answer.
--
-- `turn_id` is admitted because the answer came in on a turn and that is the only
-- record of which one; `additionalProperties: false` was silently rejecting the
-- provenance the answering path already tried to store.
-- The plan put to the user on a `plan_approval` question (`reAct.md` § 10.2). Plan
-- identity is the ordered `plan_id` sequence (R-99).
create domain questions_j_proposal as jsonb check (jsonb_matches_schema($json${
  "type": "object",
  "additionalProperties": false,
  "required": ["summary","steps"],
  "properties": {
    "summary": { "type": "string" },
    "steps":   { "type": "array", "minItems": 1, "items": {
                   "type": "object",
                   "additionalProperties": false,
                   "required": ["plan_id","why"],
                   "properties": {
                     "plan_id": { "type": "string", "pattern": "^plan-[0-9]{2}$" },
                     "about":   { "type": "string" },
                     "why":     { "type": "string" } } } }
  }
}$json$, value));


-- A relationship as proposed, before approval. `params` is validated in full when code
-- writes the relationship from it (`file_relationship_j_params`); here only its presence.
create domain recon_plan_j_proposal as jsonb check (jsonb_matches_schema($json${
  "type": "object",
  "additionalProperties": false,
  "required": ["relationship_type","lhs","rhs","params"],
  "properties": {
    "relationship_type": { "enum": ["value"] },
    "lhs":    { "type": "array", "minItems": 1 },
    "rhs":    { "type": "array", "minItems": 1 },
    "params": { "type": "object" }
  }
}$json$, value));


-- `verdict` (D4, `notes/todo.md`) — the answer records its own verdict (`reAct.md` R-66),
-- so approval can never be inferred from the mere presence of an answer.
create domain questions_j_answer as jsonb check (jsonb_matches_schema($json${
  "type": "object",
  "additionalProperties": false,
  "required": ["text","answered_at","by_entity"],
  "properties": {
    "text":        { "type": "string" },
    "answered_at": { "type": "string", "format": "date-time" },
    "by_entity":   { "type": "string" },
    "by_user_id":  { "type": ["string","null"], "pattern": "^usr-[0-9]{3}$" },
    "turn_id":     { "type": "string", "pattern": "^turn-[0-9]{3}$" },
    "verdict":     { "enum": ["approved","amended"] }
  }
}$json$, value));


-- ---- Bucket 4 ----------------------------------------------------------------

-- The agent-recon-gate. Shallower than the suba gate (no exit enum): this one only
-- reports pass/fail over checks, because a task either came back whole or did not.
create domain recon_agent_submitTo_orch_j_gate as jsonb check (jsonb_matches_schema($json${
  "type": "object",
  "additionalProperties": false,
  "required": ["passed","checks"],
  "properties": {
    "passed": { "type": "boolean" },
    "blocked_on": { "type": "object",
                    "additionalProperties": false,
                    "required": ["ref_type","ref_id"],
                    "properties": { "ref_type": { "type": "string" },
                                    "ref_id":   { "type": "string" } } },
    "checks": { "type": "array", "items": {
                  "type": "object",
                  "additionalProperties": false,
                  "required": ["check","result"],
                  "properties": {
                    "check":  { "type": "string" },
                    "result": { "enum": ["pass","fail","skipped","not_applicable","blocked"] },
                    "note":   { "type": "string" },
                    "errors": { "type": "array", "items": { "type": "string" } } } } }
  }
}$json$, value));


create domain orch_state_j_goal as jsonb check (jsonb_matches_schema($json${
  "type": "object",
  "additionalProperties": false,
  "required": ["user_intent","objectives"],
  "properties": {
    "user_intent": { "type": "string" },
    "objectives":  { "type": "array", "items": {
                       "type": "object",
                       "additionalProperties": false,
                       "required": ["id","text","status"],
                       "properties": {
                         "id":     { "type": "string", "pattern": "^obj-[0-9]{2}$" },
                         "text":   { "type": "string" },
                         "status": { "enum": ["open","met","blocked"] } } } }
  }
}$json$, value));


create domain orch_state_j_orch_plan as jsonb check (jsonb_matches_schema($json${
  "type": "array",
  "items": {
    "type": "object",
    "additionalProperties": false,
    "required": ["id","objective_id","description","depends_on","resolution_plan",
                 "status","resolved_by","blocked_on"],
    "properties": {
      "id":              { "type": "string", "pattern": "^gap-[0-9]{2}$" },
      "objective_id":    { "type": "string", "pattern": "^obj-[0-9]{2}$" },
      "description":     { "type": "string" },
      "depends_on":      { "type": "array", "items": { "type": "string", "pattern": "^gap-[0-9]{2}$" } },
      "resolution_plan": { "type": ["string","null"] },
      "status":          { "enum": ["queued","assigned","resolved","blocked_on_user","abandoned"] },
      "resolved_by":     { "type": "array", "items": {
                             "type": "object",
                             "additionalProperties": false,
                             "required": ["ref_type","ref_id"],
                             "properties": { "ref_type": { "type": "string" },
                                             "ref_id":   { "type": "string" } } } },
      "blocked_on":      { "type": ["object","null"],
                           "additionalProperties": false,
                           "required": ["ref_type","ref_id"],
                           "properties": { "ref_type": { "type": "string" },
                                           "ref_id":   { "type": "string" } } }
    }
  }
}$json$, value));


-- `gate_errors` — why the agent-recon-gate failed this task (`reAct.md` R-45). It is a
-- field on the `Task` dataclass and `OrchState.as_dict` uses `asdict()`, so it is ALWAYS
-- serialised; a domain without it here rejects every write of a real `Task`, the same
-- class of bug the earlier back-port of this field fixed once already.
create domain orch_state_j_tasks as jsonb check (jsonb_matches_schema($json${
  "type": "array",
  "items": {
    "type": "object",
    "additionalProperties": false,
    "required": ["id","gap_id","round","entity","relationship_ids","dispatch","status","gate_errors"],
    "properties": {
      "id":        { "type": "string", "pattern": "^task-[0-9]{3}$" },
      "gap_id":    { "type": "string", "pattern": "^gap-[0-9]{2}$" },
      "round":     { "type": "integer", "minimum": 1 },
      "entity":    { "type": "string" },
      "relationship_ids": { "type": "array", "items": {
                       "type": "object",
                       "additionalProperties": false,
                       "required": ["ref_type","ref_id"],
                       "properties": { "ref_type": { "const": "file-relationship" },
                                       "ref_id":   { "type": "string",
                                                     "pattern": "^relationship-[0-9]{3}$" } } } },
      "dispatch":    { "type": "string" },
      "status":      { "enum": ["queued","dispatched","returned","failed"] },
      "gate_errors": { "type": "array", "items": { "type": "string" } }
    }
  }
}$json$, value));


create domain orch_state_j_working_notes as jsonb check (jsonb_matches_schema($json${
  "type": "array",
  "items": {
    "type": "object",
    "additionalProperties": false,
    "required": ["round","created_at","by_entity","type","pointed_id","content"],
    "properties": {
      "round":      { "type": "integer", "minimum": 1 },
      "created_at": { "type": "string", "format": "date-time" },
      "by_entity":  { "type": "string" },
      "by_user_id": { "type": ["string","null"], "pattern": "^usr-[0-9]{3}$" },
      "type":       { "enum": ["observation","decision","replan"] },
      "pointed_id": { "type": "array", "items": {
                        "type": "object",
                        "additionalProperties": false,
                        "required": ["ref_type","ref_id"],
                        "properties": { "ref_type": { "type": "string" },
                                        "ref_id":   { "type": "string" } } } },
      "content":    { "type": "string" }
    }
  }
}$json$, value));


-- `last_seen` is the PER-SOURCE CURSOR `findings.entries_since` reads, not a pair of
-- timestamps. The domain originally guessed `recon_result_at` / `working_note_id`;
-- `findings.cursor_position` has always produced one entry per source — two of them maps
-- of `ref_id -> source_seq`, one a bare sequence number — because "what have I already
-- seen" is answered per record and not per clock (a timestamp cursor drops anything
-- written inside the same tick).
create domain orch_state_j_convergence as jsonb check (jsonb_matches_schema($json${
  "type": "object",
  "additionalProperties": false,
  "required": ["rounds_without_new_records","last_seen"],
  "properties": {
    "rounds_without_new_records": { "type": "integer", "minimum": 0 },
    "last_seen": { "type": "object",
                   "additionalProperties": false,
                   "properties": {
                     "file_relationship.runs":   { "type": "object",
                                                   "additionalProperties": { "type": "integer" } },
                     "case_state_working_notes": { "type": "object",
                                                   "additionalProperties": { "type": "integer" } },
                     "append_note_accrued":      { "type": "integer", "minimum": 0 },
                     "questions_answered":       { "type": "array",
                                                   "items": { "type": "string" } } } }
  }
}$json$, value));


create domain orch_state_j_budget as jsonb check (jsonb_matches_schema($json${
  "type": "object",
  "additionalProperties": false,
  "required": ["rounds_used","max_rounds","dispatches_used"],
  "properties": {
    "rounds_used":     { "type": "integer", "minimum": 0 },
    "max_rounds":      { "type": "integer", "minimum": 1 },
    "dispatches_used": { "type": "integer", "minimum": 0 }
  }
}$json$, value));


-- `M-23` — the retrieval ledger. `value_hash` is required (faithful replay needs to
-- know what a read returned); `value` is present for MUTABLE (B3) records only, so it
-- is optional here and the rule is enforced by resolve(), not by the schema.
-- The retrieval LEDGER (`tools_read._note_fetch`) — which references this thread has
-- already read, for dedup. `ref_type`, `ref_id`, and the latest `outcome` are the
-- live fields. The outcome lets the model distinguish a successful read from an
-- empty or refused read without repeating the same call forever. The richer fields
-- stay described so a future caching writer validates against the same vocabulary.
create domain orch_state_j_fetched as jsonb check (jsonb_matches_schema($json${
  "type": "array",
  "items": {
    "type": "object",
    "additionalProperties": false,
    "required": ["ref_type","ref_id"],
    "properties": {
      "ref_type":    { "type": "string" },
      "ref_id":      { "type": "string" },
      "outcome":     { "type": "string" },
      "for_gap":     { "type": ["string","null"], "pattern": "^gap-[0-9]{2}$" },
      "resolved_at": { "type": "string", "format": "date-time" },
      "value_hash":  { "type": "string" },
      "value":       { "type": ["object","array","string","number","boolean","null"] }
    }
  }
}$json$, value));


-- EMPTY OR COMPLETE, never half. `{}` is a real and common state — a thread that has
-- not drafted a reply yet, which is every thread on its first `S.save` — and a flat
-- `required` rejected it, so the orchestrator could not persist state until it had
-- already finished. `anyOf` keeps the requirement without making "not yet" illegal:
-- once there is a synthesis it must carry both a draft and its claims, because a reply
-- with unevidenced claims is the failure this domain exists to prevent.
create domain orch_state_j_synthesis as jsonb check (jsonb_matches_schema($json${
  "type": "object",
  "additionalProperties": false,
  "anyOf": [
    { "maxProperties": 0 },
    { "required": ["draft_reply","claims"] }
  ],
  "properties": {
    "draft_reply": { "type": "string" },
    "claims":      { "type": "array", "items": {
                       "type": "object",
                       "additionalProperties": false,
                       "required": ["text","evidence"],
                       "properties": {
                         "text":     { "type": "string" },
                         "evidence": { "type": "array", "items": {
                                         "type": "object",
                                         "additionalProperties": false,
                                         "required": ["ref_type","ref_id"],
                                         "properties": { "ref_type": { "type": "string" },
                                                         "ref_id":   { "type": "string" } } } } } } }
  }
}$json$, value));


-- The live activity feed — ONE document per thread, the full feed so far, in
-- order. Not an accrued log like `orch_state_accrued`: there is nothing to
-- fold, `activity.py`'s `ActivityFeed` keeps the running list in memory and
-- overwrites this whole array on every entry, same as `orch_state` itself
-- being rewritten each round, just far more often (every tool call). `tool`
-- is null for a `think` entry (reasoning with no call attached); `category`
-- is the tool CLASS, matching `loop.py`'s own THINK/COMMIT test.
create domain orch_activity_j_feed as jsonb check (jsonb_matches_schema($json${
  "type": "array",
  "items": {
    "type": "object",
    "additionalProperties": false,
    "required": ["round","category","tool","description"],
    "properties": {
      "round":       { "type": "integer", "minimum": 1 },
      "category":    { "enum": ["retrieve","plan","dispatch","ask","reply","think"] },
      "tool":        { "type": ["string","null"] },
      "description": { "type": "string" }
    }
  }
}$json$, value));


-- The orch-gate's manifest (`M-10`), as `gate.py` actually builds it.
--
-- This domain was written from the spec's prose and named its keys `gap_id` /
-- `question_id`; the gate has always emitted `gap` / `question`, and carries a `why`
-- on each remaining entry and a `text` on each flag. With `additionalProperties:
-- false` on every branch the two could not both be right, and the code is the one
-- that runs: `Manifest.as_dict()` is this shape, and `gate.render()` reads `why` and
-- `question` back out to explain a verdict. A domain that rejects it does not enforce
-- a contract, it just stops the orchestrator writing its own state — which is exactly
-- what it did, on the first round of every conversation.
--
-- Still ids-plus-reason, not a copy of the plan: the gap description lives in
-- `orch_state.orch_plan[]` and the question text in `questions`. `why` and `text` are
-- the gate's rendered explanation, which exists nowhere else.
create domain orch_state_accrued_j_manifest as jsonb check (jsonb_matches_schema($json${
  "type": "object",
  "additionalProperties": false,
  "required": ["require_user_action","remaining_require_user_action","flags"],
  "properties": {
    "evidence":            { "type": "array", "items": {
                               "type": "object",
                               "additionalProperties": false,
                               "required": ["ref_type","ref_id"],
                               "properties": { "ref_type": { "type": "string" },
                                               "ref_id":   { "type": ["string","null"] } } } },
    "require_user_action": { "type": "array", "items": {
                               "type": "object",
                               "additionalProperties": false,
                               "required": ["gap"],
                               "properties": {
                                 "gap":         { "type": "string", "pattern": "^gap-[0-9]{2}$" },
                                 "description": { "type": ["string","null"] },
                                 "question":    { "type": ["string","null"] } } } },
    "remaining_require_user_action": { "type": "array", "items": {
                               "type": "object",
                               "additionalProperties": false,
                               "required": ["gap","why"],
                               "properties": {
                                 "gap": { "type": "string", "pattern": "^gap-[0-9]{2}$" },
                                 "why": { "type": "string" } } } },
    "flags":               { "type": "array", "items": {
                               "type": "object",
                               "additionalProperties": false,
                               "required": ["ref_type","ref_id"],
                               "properties": { "ref_type": { "type": "string" },
                                               "ref_id":   { "type": ["string","null"] },
                                               "text":     { "type": ["string","null"] } } } }
  }
}$json$, value));


create domain orch_state_accrued_j_gaps_snapshot as jsonb check (jsonb_matches_schema($json${
  "type": "array",
  "items": {
    "type": "object",
    "additionalProperties": false,
    "required": ["id","status"],
    "properties": {
      "id":     { "type": "string", "pattern": "^gap-[0-9]{2}$" },
      "status": { "enum": ["queued","assigned","resolved","blocked_on_user","abandoned"] }
    }
  }
}$json$, value));


-- ---- Bucket 6 ----------------------------------------------------------------

-- One block per assembled reference, tagged by `kind`. `data` is deliberately
-- unconstrained per-kind: it is an EXPANSION of records already validated at their
-- home table, so re-asserting their shapes here would be a second schema to drift.
-- What is enforced is the envelope — every block carries a kind, a ref, and a source.
create domain assembler_details_j_assembled as jsonb check (jsonb_matches_schema($json${
  "type": "array",
  "items": {
    "type": "object",
    "additionalProperties": false,
    "required": ["kind","ref","data","source"],
    "properties": {
      "kind":   { "enum": ["reconciliation","file_explanation","transaction","calculation",
                           "hypothesis","user_question","defect","open_question",
                           "append_note","working_note","workflow"] },
      "ref":    { "type": "object",
                  "additionalProperties": false,
                  "required": ["ref_type","ref_id"],
                  "properties": { "ref_type": { "type": "string" },
                                  "ref_id":   { "type": "string" } } },
      "data":   { "type": "object" },
      "source": { "type": "string" }
    }
  }
}$json$, value));

-- A PROJECTION OF CLERK, NOT AN AUTH TABLE. Clerk owns identity; nothing here is ever
-- consulted to authenticate, and no credential, password hash, session or role lands in
-- it. `routing.md` T-04 is explicit that login cannot read a per-organization table —
-- at the login screen the organization is not yet known, so an email lookup here would
-- mean probing every organization's database. Rows arrive from Clerk (webhook or
-- sign-in sync) and are read for attribution and display only.
create table users (
  -- Ours, not Clerk's. T-04's whole point is that auth stays swappable by repointing one
  -- column — that only holds if our rows keep their identity when the column is repointed.
  user_id        user_ref    primary key,
  -- The column T-04 would repoint. Deliberately un-regexed: `user_2ab…` is Clerk's format
  -- to change, and a domain here would make an auth swap a migration.
  clerk_user_id  text        not null unique,
  -- All three are Clerk's values, copied. Clerk is the source; these go stale between syncs.
  --
  -- NULLABLE, and not as slack — Clerk types all three as nullable and a `not null` here
  -- rejects real users on the first webhook. `UserJSON.first_name` / `.last_name` are
  -- `string | null` (Clerk requires no name at sign-up, and OAuth providers may return
  -- none), `primary_email_address_id` is `string | null`, and the membership webhook
  -- carries no email at all — only `public_user_data.identifier`, whatever the user
  -- signed up with. `clerk_user_id` is therefore the ONLY identity column that can be
  -- required. `unique` still holds on a nullable column: Postgres permits many NULLs.
  email          text        unique,
  first_name     text,
  last_name      text,
  created_at     timestamptz not null,
  -- Null = provisioned but never seen (invited, or synced ahead of first sign-in).
  -- Written on sign-in and on each turn the user opens; NOT a per-request heartbeat.
  last_active_at timestamptz,
  constraint users_last_active_after_created check (last_active_at >= created_at)
);

-- Organization identity is NOT modelled here. `routing.md`'s control plane already holds
-- the one fact about an organization that exists independent of any case — its name — and
-- T-02/T-04 mean this database never needs to ask "which organization am I" at read time:
-- one project per organization, so every row in it belongs to the same one by construction.
-- What used to live in a table here (`organization_metadata`: `entity_type`/`country`/
-- `client_notes`) was never actually about the organization — see the note above
-- `case_metadata`. There is nothing left that belongs at this level.


create table case_metadata (
  case_id            text                               primary key,
  mode               case_mode                          not null,
  -- The label a human gave this case ("Chua A — February 2026"), free text they own and
  -- can change. Deliberately NOT the identity: `case_id` is minted (`case-NNN`) and is what
  -- every Reference, turn and finding points at, so renaming a client must not be able to
  -- rewrite identifiers history depends on. That split is why `POST /cases` accepts a
  -- `name` and refuses a `case_id`; before this column there was nowhere to put it.
  name               text                               not null,
  -- The client this case is about — one row per client, which is the whole reason these
  -- three moved off `organization_metadata` (see the note above `organization_metadata`'s
  -- old spot). NULLABLE for the same reason `period_start`/`period_end` are: a case
  -- opened from workbooks may not have these settled at creation, and forcing them up
  -- front would be requiring a guess where the app can accept "not yet known" instead.
  -- `client_notes` stays `not null` — an empty array is a real, common answer ("nothing
  -- to flag"), not a missing one, so there is no "unset" state worth a null for it.
  entity_type        text,
  country            text,
  client_notes       text[]                             not null default '{}',
  registry_version   text                               not null,
  measures           case_metadata_j_measures           not null,
  catalogue_version  text                               not null,
  tolerance_policies case_metadata_j_tolerance_policies not null,
  tie_types          case_metadata_j_tie_types          not null,
  -- On the real file (and on the manifest), absent from database.md's example. No other
  -- artifact carries the case period, and deriving it by parsing `case_id` is fragile.
  --
  -- NULLABLE, and no longer collected at case creation. A case is opened from workbooks,
  -- and the period is a fact about them the opener may not have settled yet — often need
  -- not settle at all: `case_prep.dims` consults these bounds ONLY to break date
  -- ambiguities it cannot break on its own (`1/2/2026` as d/m/Y vs m/d/Y, `Feb-25` as
  -- day-25 vs Feb-2025), and without them it takes the documented default and flags the
  -- record rather than failing. Requiring bounds up front bought a guess, not a fact.
  --
  -- Both or neither (`case_metadata_period_pair` below): half a range bounds nothing, and
  -- every reader wants `start` and `end` together.
  period_start       date,
  period_end         date,
  created_at         timestamptz                        not null,
  by_entity          entity_ref                         not null,
  by_user_id         user_ref                           references users(user_id),
  -- B7 pointers — which p2a2 run produced this case's prepared artifacts. Named for the
  -- table each references, exactly as `file_profiles` names its p1 pointers.
  --
  -- They sit on `case_metadata` and not on `file_profiles` because p2a2 output is
  -- CASE-level: one `1_records.json` holds 4993 records drawn from all four workbooks at
  -- once, so no single `file_id` describes it. `file_profiles` is the index of one
  -- workbook; `case_metadata` is the index of the case, which is the right scope here.
  --
  -- FOREIGN KEYS are added by an `alter` in Bucket 7, and here they could not be
  -- inline for two reasons: the referenced tables are defined later in this file, and
  -- the reference is CIRCULAR — every p2a2 table points back at `case_metadata.case_id`.
  -- That cycle is legal and fixes the write order: insert `case_metadata` with these
  -- null, insert the p2a2 rows, then update the pointers. Nullable is what makes that
  -- first insert possible at all.
  p2a2_0_case_id           p2a2_0_case_ref,
  p2a2_1_records_id        p2a2_1_records_ref,
  p2a2_2_records_dims_id   p2a2_2_records_dims_ref,
  p2a2_3_records_values_id p2a2_3_records_values_ref,
  p2a2_3_formula_edges_id  p2a2_3_formula_edges_ref,
  p2a2_4_folded_shape_id   p2a2_4_folded_shape_ref,
  p2a2_5_folded_shape_id   p2a2_5_folded_shape_ref,
  p2a2_5_formula_edges_id  p2a2_5_formula_edges_ref,
  p2a2_5_case_shape_id     p2a2_5_case_shape_ref,
  -- Null on either side makes this evaluate to NULL, which a check accepts — so an
  -- unset period passes and a set one is still ordered. That is exactly the intent.
  constraint case_metadata_period check (period_end >= period_start),
  constraint case_metadata_period_pair check ((period_start is null) = (period_end is null)),
  constraint case_metadata_by_entity_actor
    check ((by_entity = 'human') = (by_user_id is not null))
  -- NOT carried over: the manifest's `user_notes` (no consumer anywhere — the same call
  -- database.md makes for `number_format`), and the real file's `files[]`, which restates
  -- `file_profiles`. The file list is a query, not a stored column.
);




create table file_profiles (
  case_id       text                    not null references case_metadata(case_id) on delete cascade,
  file_id       file_ref                not null,
  key           text                    not null,
  filename      text                    not null,
  content_hash  text                    not null,
  -- `agent-task.md` P-03 routes the manifest's per-file `outlet` here; it is what
  -- `case_all_transactions.dims.outlet` is populated from. Nullable — CCR has none.
  outlet        text,
  uploaded_at   timestamptz             not null,
  by_entity     entity_ref              not null,
  by_user_id    user_ref                references users(user_id),
  supersedes    file_ref,
  superseded_by file_ref,
  sheets        text[]                  not null,
  money_columns text[]                  not null,
  columns       file_profiles_j_columns not null,
  -- B7 pointers — which p1 extraction produced this profile. Named for the table each
  -- one references, so the column says where it points without a lookup. Nullable: a
  -- profile can exist for a file whose p1 output predates Bucket 7.
  --
  -- The columns are declared here, with `file_profiles`, because that is where they
  -- belong. Their FOREIGN KEYS are added by an `alter` in Bucket 7 and cannot live here:
  -- the referenced tables are defined later in this file, and a forward reference is not
  -- something Postgres will take.
  p1_1_fidelity_id p1_1_fidelity_ref,
  p1_2_schema_id   p1_2_schema_ref,
  p1_3_result_id   p1_3_result_ref,
  p1_4_clean_id    p1_4_clean_ref,
  primary key (case_id, file_id),
  constraint file_profiles_by_entity_actor
    check ((by_entity = 'human') = (by_user_id is not null))
);


-- A transaction is ONE SOURCE ROW (`database.md` B2): one data row of one sheet, every
-- cell of it in `columns`. It replaces the one-record-per-cell shape (`value`,
-- `source_cell`, `dims`, `measure`), which held one number with no date or name beside it —
-- and matching needs all three from the same row. Which column is the amount, the date or
-- the name is not stored here; the relationship's params map it (`recon-crux.md` Phase 0).
-- `file_id`, not the filename, so a re-sent workbook cannot silently take over the rows.
create table case_all_transactions (
  case_id        text                             not null references case_metadata(case_id) on delete cascade,
  transaction_id transaction_ref                  not null,
  file_id        file_ref                         not null,
  sheet          text                             not null,
  source_row     integer                          not null,
  columns        case_all_transactions_j_columns  not null,
  cell_addrs     case_all_transactions_j_cell_addrs not null default '{}'::jsonb,
  note           text,
  edit_log       case_all_transactions_j_edit_log not null,
  created_at     timestamptz                      not null,
  updated_at     timestamptz                      not null,
  primary key (case_id, transaction_id),
  foreign key (case_id, file_id) references file_profiles(case_id, file_id),
  unique (case_id, file_id, sheet, source_row),
  constraint case_all_transactions_source_row check (source_row >= 1)
);

-- The unmatched query reads a relationship's files; this keeps its cost to those files.
create index case_all_transactions_by_file on case_all_transactions (case_id, file_id);


-- Which files are reconciled against which, with the params the user approved. Written at
-- approval, by code, from the `recon_plan` proposal; the definition never changes after.
-- The verdict is computed, never stored (`reAct.md` § 9.7).
create table file_relationship (
  case_id           text                       not null references case_metadata(case_id) on delete cascade,
  id                relationship_ref           not null,
  relationship_type relationship_type          not null,
  lhs               file_relationship_j_side   not null,
  rhs               file_relationship_j_side   not null,
  params            file_relationship_j_params not null,
  created_at        timestamptz                not null,
  by_entity         entity_ref                 not null,
  by_user_id        user_ref                   references users(user_id),
  primary key (case_id, id),
  constraint file_relationship_by_entity_actor
    check ((by_entity = 'human') = (by_user_id is not null))
);


-- `file_relationship.runs[]` as a table — one ROW per run, never a jsonb array, because an
-- append-only log in an array is load-whole -> mutate -> write back, and appending run 2
-- rewrites run 1. Here an append is one INSERT, and `run` is the seq.
create table file_relationship_runs (
  case_id              text                                     not null,
  file_relationship_id relationship_ref                         not null,
  run                  integer                                  not null,
  created_at           timestamptz                              not null,
  session_id           session_ref                              not null,
  by_entity            entity_ref                               not null,   -- human: session_metadata.user_id
  -- 0 until Phase 3 starts, which is how agent-recon's THINK sees "start-batches next"
  batches              integer                                  not null default 0,
  -- null while the run is going; written once, by code, when it ends
  gate                 file_relationship_runs_j_gate,
  -- set only when a budget cap was hit
  partial_call_log     file_relationship_runs_j_partial_call_log,
  -- sha256 of the approved relationship parameters when this run opened;
  -- nullable for historical runs created before parameter hashing existed
  params_hash          text,
  primary key (case_id, file_relationship_id, run),
  foreign key (case_id, file_relationship_id) references file_relationship(case_id, id) on delete cascade,
  constraint file_relationship_runs_run     check (run >= 1),
  constraint file_relationship_runs_batches check (batches >= 0),
  -- `checks == []` means `not_gated` and nothing else (`database.md`).
  constraint file_relationship_runs_not_gated check (
    gate is null
    or ((gate ->> 'exit') = 'not_gated') = (jsonb_array_length(gate -> 'checks') = 0))
);


-- Per transaction per run: where it stands in Phase 3 (`reAct.md` R-117). `strike` is the
-- offer the row is on — 0 before its first batch, 3 at most — and `retired` is set after an
-- unmatched strike-3 offer. `dup_group` is its Phase 1 with-duplicates-group, `sum_group`
-- its grouped row from `sum-grouped-by`.
create table file_relationship_run_rows (
  case_id              text             not null,
  file_relationship_id relationship_ref not null,
  run                  integer          not null,
  transaction_id       transaction_ref  not null,
  strike               integer          not null default 0,
  retired              boolean          not null default false,
  dup_group            dup_group_ref,
  sum_group            sum_group_ref,
  primary key (case_id, file_relationship_id, run, transaction_id),
  foreign key (case_id, file_relationship_id, run)
    references file_relationship_runs(case_id, file_relationship_id, run) on delete cascade,
  foreign key (case_id, transaction_id)
    references case_all_transactions(case_id, transaction_id),
  constraint file_relationship_run_rows_strike  check (strike between 0 and 3),
  constraint file_relationship_run_rows_retired check (not retired or strike = 3)
);


-- The pre-prepared a+b=c combinations for one run, written once before the first batch.
create table file_relationship_run_combinations (
  case_id              text              not null,
  file_relationship_id relationship_ref  not null,
  run                  integer           not null,
  combination_id       integer           not null,
  lhs                  transaction_ref[] not null,
  rhs                  transaction_ref[] not null,
  total                numeric(18,4)     not null,
  primary key (case_id, file_relationship_id, run, combination_id),
  foreign key (case_id, file_relationship_id, run)
    references file_relationship_runs(case_id, file_relationship_id, run) on delete cascade,
  constraint file_relationship_run_combinations_sides
    check (cardinality(lhs) >= 1 and cardinality(rhs) >= 1)
);


-- One row per MATCH (`recon-crux.md` § 6). The one Bucket 2 table edited in place: undo
-- sets `status`, accept sets `review`, reject deletes the row. A row with no partner has
-- no entry — unmatched is `file_relationship_unmatched` below.
create table recon_data (
  case_id              text                         not null,
  id                   recon_ref                    not null,
  file_relationship_id relationship_ref             not null,
  status               recon_status                 not null,
  reason               recon_reason                 not null,
  arithmetic_done      recon_data_j_arithmetic_done not null,
  evidence             recon_evidence[]             not null default '{}',
  confidence           recon_confidence,
  runner_up            recon_data_j_runner_up,
  review               recon_review,
  -- the run that made it; null for a match a person made outside a run
  run                  integer,
  created_at           timestamptz                  not null,
  by_entity            entity_ref                   not null,
  -- set only when a person made the match
  by_user_id           user_ref                     references users(user_id),
  -- set only when a person accepted an agent-recon match. A separate column because the
  -- match stays agent-recon's: `by_user_id` beside `by_entity = agent-recon-001` would
  -- break the actor check every other table keeps.
  reviewed_by_user_id  user_ref                     references users(user_id),
  primary key (case_id, id),
  unique (case_id, id, file_relationship_id),
  foreign key (case_id, file_relationship_id) references file_relationship(case_id, id) on delete cascade,
  foreign key (case_id, file_relationship_id, run)
    references file_relationship_runs(case_id, file_relationship_id, run),
  constraint recon_data_by_entity_actor
    check ((by_entity = 'human') = (by_user_id is not null)),
  -- review belongs to agent-recon matches, and only to them
  constraint recon_data_review_owner
    check ((review is not null) = (by_entity like 'agent-recon%')),
  constraint recon_data_reviewed_by
    check (coalesce(review = 'accepted', false) = (reviewed_by_user_id is not null)),
  -- an agent-recon match names its runner-up and its confidence (recon-crux § 5)
  constraint recon_data_agent_claims
    check (by_entity not like 'agent-recon%' or (runner_up is not null and confidence is not null))
);


-- A match's members. `live` mirrors `recon_data.status = 'live'` and is set false in the
-- same transaction as an undo; the partial unique index then makes "a transaction is in
-- at most one live match per relationship" a database fact, not only a gate check, while
-- undone matches keep their members as history. A reject deletes the match; its members
-- go with it.
create table recon_data_members (
  case_id              text             not null,
  recon_id             recon_ref        not null,
  file_relationship_id relationship_ref not null,
  transaction_id       transaction_ref  not null,
  side                 recon_side       not null,
  live                 boolean          not null,
  primary key (case_id, recon_id, transaction_id),
  foreign key (case_id, recon_id, file_relationship_id)
    references recon_data(case_id, id, file_relationship_id) on delete cascade,
  foreign key (case_id, transaction_id)
    references case_all_transactions(case_id, transaction_id)
);

create unique index recon_data_members_one_live
  on recon_data_members (case_id, file_relationship_id, transaction_id) where live;


-- Append-only. One row per match a person rejected; `make-match` refuses any pair on it.
create table rejected_pairs (
  case_id              text              not null,
  file_relationship_id relationship_ref  not null,
  seq                  bigint            generated always as identity,
  lhs                  transaction_ref[] not null,
  rhs                  transaction_ref[] not null,
  created_at           timestamptz       not null,
  by_entity            entity_ref        not null,
  by_user_id           user_ref          not null references users(user_id),
  primary key (case_id, file_relationship_id, seq),
  foreign key (case_id, file_relationship_id) references file_relationship(case_id, id) on delete cascade,
  constraint rejected_pairs_human check (by_entity = 'human')
);


-- Every transaction in a relationship's files and sheets, with its side.
create view file_relationship_rows as
select fr.case_id, fr.id as file_relationship_id, s.side, t.transaction_id
  from file_relationship fr
  cross join lateral (
    select 'lhs'::recon_side as side, e from jsonb_array_elements(fr.lhs) e
    union all
    select 'rhs'::recon_side, e from jsonb_array_elements(fr.rhs) e) s
  join case_all_transactions t
    on t.case_id = fr.case_id
   and t.file_id = s.e ->> 'file_id'
   and t.sheet in (select jsonb_array_elements_text(s.e -> 'sheets'));


-- Unmatched is a query, never stored: the relationship's rows minus its live members.
create view file_relationship_unmatched as
select r.*
  from file_relationship_rows r
 where not exists (
   select 1 from recon_data_members m
    where m.case_id = r.case_id
      and m.file_relationship_id = r.file_relationship_id
      and m.transaction_id = r.transaction_id
      and m.live);


create table append_note_accrued (
  case_id            text                              not null references case_metadata(case_id) on delete cascade,
  append_note_id     append_note_ref                   not null,
  created_at         timestamptz                       not null,
  by_entity          entity_ref                        not null,   -- human: session_metadata.user_id
  session_id         session_ref                       not null,
  appended_to        append_note_accrued_j_appended_to not null,
  type               append_note_type                  not null,
  message            text                              not null,
  empirical_evidence text[]                            not null,
  status             append_note_status                not null,
  primary key (case_id, append_note_id)
);

create table recon_plan (
  case_id              text                   not null references case_metadata(case_id) on delete cascade,
  id                   recon_plan_ref         not null,
  -- The relationship this plan governs. Null until approved, and null for
  -- `missing_document` or a refused proposal (`waived`): no relationship is written for them.
  file_relationship_id relationship_ref,
  -- The relationship as proposed. Set while `proposed`, cleared at approval, kept on a
  -- refusal as the record of what was turned down. So the definition is in one place at
  -- any moment: here while proposed, `file_relationship` after.
  proposal             recon_plan_j_proposal,
  about                text                   not null,
  phase                recon_phase            not null,
  -- NOT carried over: the on-disk `source` / `counterpart` fields (`SS.CASH(T)`). They
  -- store the mnemonic key `file_id` exists to eliminate. See divergence #3.
  rationale            text,
  exception            recon_plan_j_exception,
  created_at           timestamptz            not null,
  by_entity            entity_ref             not null,
  by_user_id           user_ref               references users(user_id),
  primary key (case_id, id),
  foreign key (case_id, file_relationship_id) references file_relationship(case_id, id),
  unique (case_id, file_relationship_id),
  constraint recon_plan_proposed check (
    phase <> 'proposed' or (proposal is not null and file_relationship_id is null)),
  constraint recon_plan_one_definition check (
    proposal is null or file_relationship_id is null),
  -- `exception` is defined as what a `tied_with_open_exception` carries, so the two
  -- cannot disagree.
  constraint recon_plan_exception_phase check (
    exception is null or phase = 'tied_with_open_exception'),
  constraint recon_plan_by_entity_actor
    check ((by_entity = 'human') = (by_user_id is not null))
);


create table case_state_working_notes (
  case_id      text                               not null references case_metadata(case_id) on delete cascade,
  id           working_note_ref                   not null,
  created_at   timestamptz                        not null,
  by_entity    entity_ref                         not null,   -- human: session_metadata.user_id
  session_id   session_ref                        not null,
  pointed_id   j_reference_list,
  note_type    working_note_type                  not null,
  note_content case_state_working_notes_j_content not null,
  primary key (case_id, id)
);


create table questions (
  case_id    text             not null references case_metadata(case_id) on delete cascade,
  id         question_ref     not null,
  created_at timestamptz      not null,
  by_entity  entity_ref       not null,   -- human: session_metadata.user_id
  session_id session_ref      not null,
  question   text             not null,
  kind       question_kind    not null,
  status     question_status  not null,
  asked_at   timestamptz,                 -- 🚩 R-132 (2026-09-17): says "null while queued but not
                                         -- yet surfaced"; no producer ever sets it except the
                                         -- intent-classifier. Order questions by created_at
  blocks     j_reference_list not null,
  -- R-128/R-135: the raise this question was assembled from; null when the orch asked on its
  -- own account. Rows minted by one `ask_user` call share one value, and that shared value IS
  -- the set — no separate set id, because the raise is the only honest name for the group.
  -- Two consumers: the lightning round counts the set, and the hand-back waits on it.
  raised_by  j_reference_list,
  -- the plan, on a `plan_approval` question and no other kind
  proposal   questions_j_proposal,
  answer     questions_j_answer,
  primary key (case_id, id),
  constraint questions_proposal_kind check ((kind = 'plan_approval') = (proposal is not null)),
  -- The status enum and the answer payload are one fact stored twice; this is what
  -- stops them drifting apart.
  constraint questions_answer_status check ((status = 'answered') = (answer is not null))
);


-- `file_relationship_report` (`database.md` B2): one row per relationship, where it stands.
-- `latest_verdict` is not here: it depends on retired rows and the latest run's gate, and
-- code computes it (`reAct.md` § 9.7).
create view file_relationship_report as
select
  fr.case_id,
  jsonb_agg(
    jsonb_build_object(
      'id',                fr.id,
      'relationship_type', fr.relationship_type,
      'about',             rp.about,
      'lhs',               (select jsonb_agg(e -> 'file_id') from jsonb_array_elements(fr.lhs) e),
      'rhs',               (select jsonb_agg(e -> 'file_id') from jsonb_array_elements(fr.rhs) e),
      'phase',             rp.phase,
      'runs',              (select count(*) from file_relationship_runs r
                             where r.case_id = fr.case_id and r.file_relationship_id = fr.id),
      'matched',           (select count(*) from recon_data m
                             where m.case_id = fr.case_id and m.file_relationship_id = fr.id
                               and m.status = 'live'),
      'unmatched',         jsonb_build_object(
                             'lhs', (select count(*) from file_relationship_unmatched u
                                      where u.case_id = fr.case_id
                                        and u.file_relationship_id = fr.id and u.side = 'lhs'),
                             'rhs', (select count(*) from file_relationship_unmatched u
                                      where u.case_id = fr.case_id
                                        and u.file_relationship_id = fr.id and u.side = 'rhs')),
      'pending_review',    (select count(*) from recon_data m
                             where m.case_id = fr.case_id and m.file_relationship_id = fr.id
                               and m.status = 'live' and m.review = 'pending')
    )
    order by fr.id
  ) as relationships
from file_relationship fr
left join recon_plan rp on rp.case_id = fr.case_id and rp.file_relationship_id = fr.id
group by fr.case_id;

-- WHOSE conversation this is. A session has one human on the other end of it, so the
-- user belongs on the session — once — and every table hanging off a session resolves
-- through here rather than carrying its own copy (see the note under `turns`).
--
-- Nullable, and not as slack: `orch/run.ensure_session` creates a session for a harness
-- run with nobody at the keyboard. A `not null` here would make that path invent a user.
create table session_metadata (
  case_id    text          not null references case_metadata(case_id) on delete cascade,
  session_id session_ref   not null,
  created_at timestamptz   not null,
  title      text          not null,
  phase      session_phase not null,   -- 'deleted' is a phase; we never hard-delete
  user_id    user_ref      references users(user_id),
  primary key (case_id, session_id)
);


create table turns (
  case_id          text        not null,
  session_id       session_ref not null,
  turn_id          turn_ref    not null,
  created_at       timestamptz not null,
  type             turn_type   not null,
  by_entity        entity_ref  not null,
  -- NO `by_user_id`. This table is keyed by `session_id`, and the session already names
  -- the human (`session_metadata.user_id`) — a column here would be that same fact
  -- copied onto every row, with nothing keeping the two in step. Same reason on the
  -- seven other tables that carry a `session_id`; the tables that DON'T (`recon_plan`,
  -- `file_relationship`, `software_defects`, …) keep `by_user_id`, because there is no
  -- session to resolve through and "who made this change" still has to be answerable.
  -- CLAIM MARKER. Holds the claiming THREAD id rather than a bool, which is what makes
  -- picking up a turn a compare-and-set instead of two workers both reading `false`.
  handled_by       turn_ref,
  handled_at       timestamptz,
  -- type = 'user'
  text             text,
  answers_question question_ref,
  -- type = 'assistant' — a Reference, never the prose
  reply_id         reply_ref,
  -- type = 'event'
  event            turn_event,
  payload          jsonb,
  primary key (case_id, session_id, turn_id),
  foreign key (case_id, session_id)
    references session_metadata(case_id, session_id) on delete cascade,
  -- The discriminator, enforced. Without this the three variants are just eleven
  -- nullable columns and any combination validates.
  constraint turns_shape check (
    case type
      when 'user'      then text is not null  and reply_id is null and event is null
      when 'assistant' then reply_id is not null and text is null  and event is null
      when 'event'     then event is not null and text is null     and reply_id is null
    end),
  constraint turns_handled check ((handled_by is null) = (handled_at is null))
);


-- Presence, not a flag column: `store.request_stop`/`is_stop_requested`/`clear_stop_request`
-- (the Stop-button plumbing, 2026-09-18) treat one row as "a stop is pending" and its absence
-- as "no stop is pending" — an INSERT ... ON CONFLICT DO NOTHING can't race a DELETE the way a
-- read-then-write on a boolean column could. Scoped to `(case_id, session_id)`, not the turn or
-- thread: `worker.py` drains one turn per session at a time, so that is the whole unit that can
-- ever be "in flight" to stop, and it is also the unit the chat pane's Stop button acts on.
create table session_stop_requests (
  case_id      text          not null,
  session_id   session_ref   not null,
  requested_at timestamptz   not null,
  primary key (case_id, session_id),
  foreign key (case_id, session_id)
    references session_metadata(case_id, session_id) on delete cascade
);


-- SINGLETON per session: a read-time projection over `turns`, regenerated whole and
-- always re-derived from the raw log (never from the previous compaction — recursive
-- summaries cascade). Not a view: the buckets are LLM-authored prose, which SQL
-- cannot derive.
create table chat_compaction (
  case_id          text             not null,
  session_id       session_ref      not null,
  compaction_id    compaction_ref   not null,
  created_at       timestamptz      not null,
  covers_turns     turn_ref[]       not null,   -- [first, last] — turns after this stay verbatim
  decisions        text[]           not null,
  open_questions   j_reference_list not null,
  user_constraints text[]           not null,
  facts            text[]           not null,
  next_step        text,
  primary key (case_id, session_id),
  foreign key (case_id, session_id)
    references session_metadata(case_id, session_id) on delete cascade,
  constraint chat_compaction_covers check (cardinality(covers_turns) = 2)
);


create table recon_agent_submitTo_orch (
  case_id    text                             not null,
  session_id session_ref                      not null,
  task_id    task_ref                         not null,
  created_at timestamptz                      not null,
  by_entity  entity_ref                       not null,   -- human: session_metadata.user_id
  gate       recon_agent_submitTo_orch_j_gate not null,
  produced   j_reference_list                 not null,
  primary key (case_id, session_id, task_id),
  -- No prose column and no `_assembler_details` counterpart: the orch can PULL, so it
  -- resolves `produced[]` itself.
  foreign key (case_id, session_id)
    references session_metadata(case_id, session_id) on delete cascade
);

-- The MINIMUM contract. No ref_type resolves into this table, so reference closure can
-- never reach it — `not null` on the required keys is what enforces the shape instead.
create table llm_calls (
  case_id    text        not null,
  session_id session_ref not null,
  seq        bigint      generated always as identity,
  created_at timestamptz not null,
  by_entity  entity_ref  not null,   -- human: session_metadata.user_id
  -- CORRELATION KEY: `runs/` holds the assembled context upstream of the call and this
  -- holds the call. Without a shared key the two cannot be lined up, which is the whole
  -- debugging job.
  thread     turn_ref    not null,
  round      integer,
  phase      text,
  -- Phase 3 batches only: which batch of which run (`reAct.md` R-117), so a batch can be
  -- replayed as a dry run. All three or none.
  relationship_id relationship_ref,
  run        integer,
  batch      integer,
  model      text        not null,
  request    jsonb       not null,
  response   jsonb       not null,
  usage      jsonb       not null,
  latency_ms integer     not null,
  primary key (case_id, session_id, seq),
  foreign key (case_id, session_id)
    references session_metadata(case_id, session_id) on delete cascade,
  constraint llm_calls_batch check (
    (relationship_id is null) = (run is null) and (run is null) = (batch is null))
);


-- The harness's own control-flow trace — one row per OBSERVE/THINK/COMMIT/GATE/
-- CRITIC/DISPATCH/EMIT event, entity-tagged, so a thread can be replayed step by
-- step rather than only through the free-text narration `orch_activity` (B4)
-- renders live and then overwrites. `llm_calls` sits beside it and answers a
-- different question: `llm_calls` is "what did the model see and say back, verbatim,
-- for THIS ONE call"; `orch_trace` is "what did the HARNESS do with that call's
-- result, in order, and what did the pure-code steps (gate, dispatch) decide" — the
-- gate and dispatch rows here have no `llm_calls` row at all, since neither is a
-- model call. `thread` is the same correlation key both tables use, so the two are
-- joinable when you need the raw request/response behind one `read`/`action` row.
--
-- `id`, not `seq`: this table is what a case's own audit history is read back
-- through (`make audit`), not only what a debugging session joins against, so it
-- gets the same referenceable-row shape every other durable artifact has, rather
-- than assuming the reader is joining on `(case_id, session_id, seq)` by hand.
-- Still a REAL identity column, same mechanism as `llm_calls.seq` — the database
-- allocates it, `PgStore.append` never sets it, and `JsonStore.append` mirrors the
-- allocation the same way it already does for `seq`.
create table orch_trace (
  case_id    text        not null,
  session_id session_ref not null,
  id         bigint      generated always as identity,
  created_at timestamptz not null,
  -- Same correlation key as `llm_calls.thread` above — the two logs line up on it.
  thread     turn_ref    not null,
  -- NULL only for a row that precedes round 1 having a number at all (there is
  -- none — OBSERVE always carries a round), kept nullable rather than defaulted to
  -- 0 so "no round" is never confused with "round zero".
  round      integer,
  phase      trace_phase not null,
  by_entity  entity_ref  not null,   -- same column name every other table uses
  -- The tool name for read/action rows ("get_file_profile", "assign_task"); a
  -- short fixed label for the phases with no tool ("gate.compute", "critic.verdict",
  -- "closeout.emit"). Never null: every phase names what it did.
  event      text        not null,
  -- What went INTO this step and what came OUT of it — the read tool's args and
  -- its payload, the gate's plan/budget snapshot and its verdict+manifest, the
  -- critic's payload and its CriticVerdict. Both nullable: OBSERVE's "input" is
  -- nothing (it is the round's first event), and a few phases produce no
  -- meaningful output of their own (an action tool that only errored, say).
  input      jsonb,
  output     jsonb,
  -- Free-form per-phase extras that do not earn their own column: cache_hit on a
  -- read, latency_ms and token usage on a model-backed phase, an error string.
  meta       jsonb,
  primary key (case_id, session_id, id),
  foreign key (case_id, session_id)
    references session_metadata(case_id, session_id) on delete cascade
);


create table software_improvements (
  case_id           text             not null,
  session_id        session_ref      not null,
  improvement_id    improvement_ref  not null,
  created_at        timestamptz      not null,
  by_entity         entity_ref       not null,   -- human: session_metadata.user_id
  other_involved_id j_reference_list not null,
  message           text             not null,
  primary key (case_id, session_id, improvement_id),
  foreign key (case_id, session_id)
    references session_metadata(case_id, session_id) on delete cascade
);

create table software_defects (
  case_id            text             not null references case_metadata(case_id) on delete cascade,
  id                 defect_ref       not null,
  created_at         timestamptz      not null,
  by_entity          entity_ref       not null,   -- who PROJECTED it; provenance is derived_from
  by_user_id         user_ref         references users(user_id),
  defect_class       text             not null,   -- profiler's vocabulary; see Types note
  appears_at         j_reference_list not null,
  message            text             not null,
  empirical_evidence text[]           not null,
  -- One origin, so the projection stays total: a defect is always projected from an
  -- append-note, never hand-written.
  derived_from       j_reference_list not null,
  primary key (case_id, id),
  -- No `status` column, deliberately: a defect is output, not state — it blocks nothing,
  -- and a projection is regenerated rather than statused.
  constraint software_defects_by_entity_actor
    check ((by_entity = 'human') = (by_user_id is not null))
);


create table orch_submitTo_user (
  case_id      text             not null references case_metadata(case_id) on delete cascade,
  reply_id     reply_ref        not null,
  created_at   timestamptz      not null,
  -- Not in `database.md`'s example, but its "no separate audit event log" decision rests
  -- on every record carrying `created_at` + `by_entity`. Always 'orchestrator' per
  -- `layout.py`'s writable_by. See divergence #10.
  by_entity    entity_ref       not null,
  -- Always null while `by_entity` is always 'orchestrator'. Carried anyway so the pairing
  -- is uniform — an audit view that unions these tables selects the same two columns.
  by_user_id   user_ref         references users(user_id),
  -- The turn this answers. NOT a foreign key: `turns` is keyed by session and this table
  -- is case-scoped, so there is no session column to join on.
  answers_turn turn_ref         not null,
  -- The FOLD of `orch_submitTo_user_streamingchunks` — same source/projection shape as A2 → A1.
  -- Stored rather than computed because the fold happens once, at close-out.
  reply        text             not null,   -- LLM-authored prose, already critic-passed
  -- `references` is a RESERVED word in SQL and must stay quoted at every use site.
  "references" j_reference_list not null,
  primary key (case_id, reply_id),
  -- No `critic_checked` flag: the assembler only runs after the critic passes.
  constraint orch_submitTo_user_by_entity_actor
    check ((by_entity = 'human') = (by_user_id is not null))
);


-- `reAct.md` R-41/R-48: CLOSE-OUT streams the reply and each fragment is APPENDED as it
-- arrives, so the frontend can render progressively. The append-only source; `reply` is
-- its fold.
--
-- A table, not a jsonb array, for the same reason as `file_relationship_runs` — and here the
-- cost is starkest: reAct.md measures ~200 chunks in ten seconds for ONE reply. As an
-- array that is 200 rewrites of a growing column; as rows it is 200 single-row inserts.
create table orch_submitTo_user_streamingchunks (
  case_id  text      not null,
  reply_id reply_ref not null,
  seq      integer   not null,
  text     text      not null,
  primary key (case_id, reply_id, seq),
  foreign key (case_id, reply_id)
    references orch_submitTo_user(case_id, reply_id) on delete cascade,
  constraint orch_streamingchunks_seq check (seq >= 1)
);


create table orch_submitTo_user_assembler_details (
  case_id   text                          not null,
  reply_id  reply_ref                     not null,
  assembled assembler_details_j_assembled not null,
  primary key (case_id, reply_id),
  foreign key (case_id, reply_id)
    references orch_submitTo_user(case_id, reply_id) on delete cascade
);

-- `by_entity` + `by_user_id` travel together in every branch: reading one without the
-- other turns every human action in the trail into an anonymous `human`, which is the
-- question an audit trail exists to answer.
--
-- The branch reads the column where the table has one, and joins the session where it
-- does not — the session-scoped tables dropped `by_user_id` in favour of
-- `session_metadata.user_id`, so the value is still there, one join away. LEFT join,
-- because Buckets 2–3 stamp `session_id` as provenance rather than a foreign key: a row
-- naming a session that is not there must read as "no user recorded", never vanish from
-- the trail.
create view audit_trail as
  select case_id, created_at, by_entity, by_user_id,
         'recon-plan'::ref_type as ref_type, id as ref_id
    from recon_plan
  union all
  select wn.case_id, wn.created_at, wn.by_entity, s.user_id, 'working-note', wn.id
    from case_state_working_notes wn
    left join session_metadata s
      on s.case_id = wn.case_id and s.session_id = wn.session_id
  union all
  select q.case_id, q.created_at, q.by_entity, s.user_id, 'question', q.id
    from questions q
    left join session_metadata s
      on s.case_id = q.case_id and s.session_id = q.session_id
  union all
  select an.case_id, an.created_at, an.by_entity, s.user_id, 'append-note', an.append_note_id
    from append_note_accrued an
    left join session_metadata s
      on s.case_id = an.case_id and s.session_id = an.session_id
  union all
  select case_id, created_at, by_entity, by_user_id, 'file-relationship', id
    from file_relationship
  union all
  select case_id, created_at, by_entity, by_user_id, 'recon', id
    from recon_data
  union all
  select case_id, created_at, by_entity, by_user_id, 'defect', id
    from software_defects
  union all
  select si.case_id, si.created_at, si.by_entity, s.user_id, 'software-improvement',
         si.improvement_id
    from software_improvements si
    left join session_metadata s
      on s.case_id = si.case_id and s.session_id = si.session_id
  union all
  select case_id, created_at, by_entity, by_user_id, 'reply', reply_id
    from orch_submitTo_user;

-- Returns a row for every reference in a reply with no matching assembled block.
-- Expected result: zero rows. Run in CI beside the closure test.
create view assembler_closure_violations as
  select u.case_id, u.reply_id, r ->> 'ref_type' as ref_type, r ->> 'ref_id' as ref_id
    from orch_submitTo_user u
    cross join lateral jsonb_array_elements(u."references") as r
    left join orch_submitTo_user_assembler_details d
      on d.case_id = u.case_id and d.reply_id = u.reply_id
   where not exists (
     select 1
       from jsonb_array_elements(coalesce(d.assembled, '[]'::jsonb)) as a
      where a -> 'ref' ->> 'ref_type' = r ->> 'ref_type'
        and a -> 'ref' ->> 'ref_id'   = r ->> 'ref_id');

-- One table per phase, not one table partitioned by a `phase` enum, because
-- `file_profiles` points AT each individually and a pointer into a four-way partitioned
-- table cannot be a foreign key. It also keeps the common read cheap: the 24 kB
-- `4_clean` never detoasts alongside the 327 kB `1_fidelity`.
--
-- `file_id` is safe to carry here even though p1 runs before anything profiles the
-- workbook: it is `file-{i:03d}` minted from manifest ORDER (`project.py`
-- `_project_file_profiles`), so it is knowable at extraction time. There is deliberately
-- no FK from here to `file_profiles` — that row does not exist yet when p1 writes.
create table p1_1_fidelity (
  case_id    text          not null references case_metadata(case_id) on delete cascade,
  id         p1_1_fidelity_ref  not null,
  file_id    file_ref      not null,
  created_at timestamptz   not null,
  by_entity  entity_ref    not null,
  by_user_id user_ref      references users(user_id),
  backend    text          not null,
  payload    jsonb         not null,   -- 1_fidelity.json, verbatim
  primary key (case_id, id),
  -- One fidelity row per file. This is the 1:1 from the B7 side.
  constraint p1_1_fidelity_one_per_file unique (case_id, file_id),
  -- The target of `file_profiles`' composite FK. Redundant as a uniqueness claim
  -- (implied by the primary key) and required by Postgres, which will only reference
  -- a column list that carries its own unique constraint.
  constraint p1_1_fidelity_fileid_id unique (case_id, file_id, id),
  constraint p1_1_fidelity_backend check (backend in ('ai','openai')),
  -- An envelope check, not a schema. Validating a 327 kB cell store against a full JSON
  -- Schema on every insert costs real time and catches nothing that happens; a truncated
  -- or wrong-phase write is what happens.
  constraint p1_1_fidelity_envelope check (
    payload ?& array['file','path','backend','phase']
    and payload ->> 'phase' = '1_fidelity'),
  constraint p1_1_fidelity_by_entity_actor
    check ((by_entity = 'human') = (by_user_id is not null))
);

create table p1_2_schema (
  case_id    text        not null references case_metadata(case_id) on delete cascade,
  id         p1_2_schema_ref  not null,
  file_id    file_ref    not null,
  created_at timestamptz not null,
  by_entity  entity_ref  not null,
  by_user_id user_ref    references users(user_id),
  backend    text        not null,
  payload    jsonb       not null,   -- 2_schema.json, verbatim
  primary key (case_id, id),
  constraint p1_2_schema_one_per_file unique (case_id, file_id),
  constraint p1_2_schema_fileid_id    unique (case_id, file_id, id),
  constraint p1_2_schema_backend check (backend in ('ai','openai')),
  constraint p1_2_schema_envelope check (
    payload ?& array['file','path','backend','phase']
    and payload ->> 'phase' = '2_schema'),
  constraint p1_2_schema_by_entity_actor
    check ((by_entity = 'human') = (by_user_id is not null))
);

create table p1_3_result (
  case_id    text        not null references case_metadata(case_id) on delete cascade,
  id         p1_3_result_ref  not null,
  file_id    file_ref    not null,
  created_at timestamptz not null,
  by_entity  entity_ref  not null,
  by_user_id user_ref    references users(user_id),
  backend    text        not null,
  payload    jsonb       not null,   -- 3_result.json, verbatim
  primary key (case_id, id),
  constraint p1_3_result_one_per_file unique (case_id, file_id),
  constraint p1_3_result_fileid_id    unique (case_id, file_id, id),
  constraint p1_3_result_backend check (backend in ('ai','openai')),
  constraint p1_3_result_envelope check (
    payload ?& array['file','path','backend','phase']
    and payload ->> 'phase' = '3_result'),
  constraint p1_3_result_by_entity_actor
    check ((by_entity = 'human') = (by_user_id is not null))
);

create table p1_4_clean (
  case_id    text        not null references case_metadata(case_id) on delete cascade,
  id         p1_4_clean_ref   not null,
  file_id    file_ref    not null,
  created_at timestamptz not null,
  by_entity  entity_ref  not null,
  by_user_id user_ref    references users(user_id),
  backend    text        not null,
  payload    jsonb       not null,   -- 4_clean.json, verbatim
  primary key (case_id, id),
  constraint p1_4_clean_one_per_file unique (case_id, file_id),
  constraint p1_4_clean_fileid_id    unique (case_id, file_id, id),
  constraint p1_4_clean_backend check (backend in ('ai','openai')),
  constraint p1_4_clean_envelope check (
    payload ?& array['file','path','backend','phase']
    and payload ->> 'phase' = '4_clean'),
  constraint p1_4_clean_by_entity_actor
    check ((by_entity = 'human') = (by_user_id is not null))
);

-- p2a2 — one table per stage, mirroring p1. Two differences from the p1 tables above,
-- both consequences of what p2a2 IS:
--
--   * CASE-SCOPED, not file-scoped. p2a2 assembles every workbook into one result, so
--     there is exactly one row per case per stage and `case_id` IS the key. No surrogate
--     id and no pointer table: with one row per case there is nothing to disambiguate,
--     which is precisely why p1 needed `fid-NNN` (N files) and this does not.
--   * NO `backend` column. p2a2 is deterministic and calls no LLM.
--
-- Where the payload carries its own `case_id`, a check pins it to the column — the same
-- job the `phase` check does on the p1 tables: a payload written into the wrong row is
-- caught rather than silently believed.
create table p2a2_0_case (
  case_id    text        not null primary key
                         references case_metadata(case_id) on delete cascade,
  id         p2a2_0_case_ref         not null,
  created_at timestamptz not null,
  by_entity  entity_ref  not null,
  by_user_id user_ref    references users(user_id),
  payload    jsonb       not null,   -- 0_case.json, verbatim
  constraint p2a2_0_case_envelope check (
    payload ?& array['case_id','files','period','mode']
    and payload ->> 'case_id' = case_id),
  -- The target of `case_metadata`'s composite FK. Trivially unique (case_id is
  -- already the primary key) and required anyway: Postgres will only reference a
  -- column list that carries its own unique constraint.
  constraint p2a2_0_case_caseid_id unique (case_id, id),
  constraint p2a2_0_case_by_entity_actor
    check ((by_entity = 'human') = (by_user_id is not null))
);

-- The three record snapshots. Same 4993 rows, progressively enriched: assemble, then
-- dims, then values. `{"records": [...]}` and nothing else — no `case_id` inside, which
-- is why these three carry no payload-vs-column check.
create table p2a2_1_records (
  case_id    text        not null primary key
                         references case_metadata(case_id) on delete cascade,
  id         p2a2_1_records_ref      not null,
  created_at timestamptz not null,
  by_entity  entity_ref  not null,
  by_user_id user_ref    references users(user_id),
  payload    jsonb       not null,   -- 1_records.json, verbatim
  constraint p2a2_1_records_envelope check (jsonb_typeof(payload -> 'records') = 'array'),
  -- The target of `case_metadata`'s composite FK. Trivially unique (case_id is
  -- already the primary key) and required anyway: Postgres will only reference a
  -- column list that carries its own unique constraint.
  constraint p2a2_1_records_caseid_id unique (case_id, id),
  constraint p2a2_1_records_by_entity_actor
    check ((by_entity = 'human') = (by_user_id is not null))
);

create table p2a2_2_records_dims (
  case_id    text        not null primary key
                         references case_metadata(case_id) on delete cascade,
  id         p2a2_2_records_dims_ref not null,
  created_at timestamptz not null,
  by_entity  entity_ref  not null,
  by_user_id user_ref    references users(user_id),
  payload    jsonb       not null,   -- 2_records_dims.json, verbatim
  constraint p2a2_2_records_dims_envelope check (jsonb_typeof(payload -> 'records') = 'array'),
  -- The target of `case_metadata`'s composite FK. Trivially unique (case_id is
  -- already the primary key) and required anyway: Postgres will only reference a
  -- column list that carries its own unique constraint.
  constraint p2a2_2_records_dims_caseid_id unique (case_id, id),
  constraint p2a2_2_records_dims_by_entity_actor
    check ((by_entity = 'human') = (by_user_id is not null))
);

create table p2a2_3_records_values (
  case_id    text        not null primary key
                         references case_metadata(case_id) on delete cascade,
  id         p2a2_3_records_values_ref not null,
  created_at timestamptz not null,
  by_entity  entity_ref  not null,
  by_user_id user_ref    references users(user_id),
  payload    jsonb       not null,   -- 3_records_values.json, verbatim
  constraint p2a2_3_records_values_envelope check (jsonb_typeof(payload -> 'records') = 'array'),
  -- The target of `case_metadata`'s composite FK. Trivially unique (case_id is
  -- already the primary key) and required anyway: Postgres will only reference a
  -- column list that carries its own unique constraint.
  constraint p2a2_3_records_values_caseid_id unique (case_id, id),
  constraint p2a2_3_records_values_by_entity_actor
    check ((by_entity = 'human') = (by_user_id is not null))
);

-- Formula edges and folded shape, at both the intermediate and final stage. The `3_`/`5_`
-- and `4_`/`5_` pairs were compared and differ; keeping only the final would lose the
-- intermediate result the final was derived from.
create table p2a2_3_formula_edges (
  case_id    text        not null primary key
                         references case_metadata(case_id) on delete cascade,
  id         p2a2_3_formula_edges_ref not null,
  created_at timestamptz not null,
  by_entity  entity_ref  not null,
  by_user_id user_ref    references users(user_id),
  payload    jsonb       not null,   -- 3_formula_edges.json, verbatim
  constraint p2a2_3_formula_edges_envelope check (
    payload ?& array['case_id','edges','stats'] and payload ->> 'case_id' = case_id),
  -- The target of `case_metadata`'s composite FK. Trivially unique (case_id is
  -- already the primary key) and required anyway: Postgres will only reference a
  -- column list that carries its own unique constraint.
  constraint p2a2_3_formula_edges_caseid_id unique (case_id, id),
  constraint p2a2_3_formula_edges_by_entity_actor
    check ((by_entity = 'human') = (by_user_id is not null))
);

create table p2a2_4_folded_shape (
  case_id    text        not null primary key
                         references case_metadata(case_id) on delete cascade,
  id         p2a2_4_folded_shape_ref not null,
  created_at timestamptz not null,
  by_entity  entity_ref  not null,
  by_user_id user_ref    references users(user_id),
  payload    jsonb       not null,   -- 4_folded_shape.json, verbatim
  constraint p2a2_4_folded_shape_envelope check (
    payload ?& array['case_id','patterns','stats'] and payload ->> 'case_id' = case_id),
  -- The target of `case_metadata`'s composite FK. Trivially unique (case_id is
  -- already the primary key) and required anyway: Postgres will only reference a
  -- column list that carries its own unique constraint.
  constraint p2a2_4_folded_shape_caseid_id unique (case_id, id),
  constraint p2a2_4_folded_shape_by_entity_actor
    check ((by_entity = 'human') = (by_user_id is not null))
);

create table p2a2_5_folded_shape (
  case_id    text        not null primary key
                         references case_metadata(case_id) on delete cascade,
  id         p2a2_5_folded_shape_ref not null,
  created_at timestamptz not null,
  by_entity  entity_ref  not null,
  by_user_id user_ref    references users(user_id),
  payload    jsonb       not null,   -- 5_folded_shape.json, verbatim
  constraint p2a2_5_folded_shape_envelope check (
    payload ?& array['case_id','patterns','stats'] and payload ->> 'case_id' = case_id),
  -- The target of `case_metadata`'s composite FK. Trivially unique (case_id is
  -- already the primary key) and required anyway: Postgres will only reference a
  -- column list that carries its own unique constraint.
  constraint p2a2_5_folded_shape_caseid_id unique (case_id, id),
  constraint p2a2_5_folded_shape_by_entity_actor
    check ((by_entity = 'human') = (by_user_id is not null))
);

create table p2a2_5_formula_edges (
  case_id    text        not null primary key
                         references case_metadata(case_id) on delete cascade,
  id         p2a2_5_formula_edges_ref not null,
  created_at timestamptz not null,
  by_entity  entity_ref  not null,
  by_user_id user_ref    references users(user_id),
  payload    jsonb       not null,   -- 5_formula_edges.json, verbatim
  constraint p2a2_5_formula_edges_envelope check (
    payload ?& array['case_id','edges','stats'] and payload ->> 'case_id' = case_id),
  -- The target of `case_metadata`'s composite FK. Trivially unique (case_id is
  -- already the primary key) and required anyway: Postgres will only reference a
  -- column list that carries its own unique constraint.
  constraint p2a2_5_formula_edges_caseid_id unique (case_id, id),
  constraint p2a2_5_formula_edges_by_entity_actor
    check ((by_entity = 'human') = (by_user_id is not null))
);

create table p2a2_5_case_shape (
  case_id    text        not null primary key
                         references case_metadata(case_id) on delete cascade,
  id         p2a2_5_case_shape_ref   not null,
  created_at timestamptz not null,
  by_entity  entity_ref  not null,
  by_user_id user_ref    references users(user_id),
  payload    jsonb       not null,   -- 5_case_shape.json, verbatim
  constraint p2a2_5_case_shape_envelope check (
    payload ?& array['case_id','files'] and payload ->> 'case_id' = case_id),
  -- The target of `case_metadata`'s composite FK. Trivially unique (case_id is
  -- already the primary key) and required anyway: Postgres will only reference a
  -- column list that carries its own unique constraint.
  constraint p2a2_5_case_shape_caseid_id unique (case_id, id),
  constraint p2a2_5_case_shape_by_entity_actor
    check ((by_entity = 'human') = (by_user_id is not null))
);

alter table file_profiles
  -- Three columns on both sides. `file_id` appearing in the FK is the whole point:
  -- it forces the pointer and the pointee to name the same file.
  add constraint file_profiles_p1_1_fidelity_fk
    foreign key (case_id, file_id, p1_1_fidelity_id)
      references p1_1_fidelity(case_id, file_id, id),
  add constraint file_profiles_p1_2_schema_fk
    foreign key (case_id, file_id, p1_2_schema_id)
      references p1_2_schema(case_id, file_id, id),
  add constraint file_profiles_p1_3_result_fk
    foreign key (case_id, file_id, p1_3_result_id)
      references p1_3_result(case_id, file_id, id),
  add constraint file_profiles_p1_4_clean_fk
    foreign key (case_id, file_id, p1_4_clean_id)
      references p1_4_clean(case_id, file_id, id);

alter table case_metadata
  add constraint case_metadata_p2a2_0_case_fk
    foreign key (case_id, p2a2_0_case_id)
      references p2a2_0_case(case_id, id),
  add constraint case_metadata_p2a2_1_records_fk
    foreign key (case_id, p2a2_1_records_id)
      references p2a2_1_records(case_id, id),
  add constraint case_metadata_p2a2_2_records_dims_fk
    foreign key (case_id, p2a2_2_records_dims_id)
      references p2a2_2_records_dims(case_id, id),
  add constraint case_metadata_p2a2_3_records_values_fk
    foreign key (case_id, p2a2_3_records_values_id)
      references p2a2_3_records_values(case_id, id),
  add constraint case_metadata_p2a2_3_formula_edges_fk
    foreign key (case_id, p2a2_3_formula_edges_id)
      references p2a2_3_formula_edges(case_id, id),
  add constraint case_metadata_p2a2_4_folded_shape_fk
    foreign key (case_id, p2a2_4_folded_shape_id)
      references p2a2_4_folded_shape(case_id, id),
  add constraint case_metadata_p2a2_5_folded_shape_fk
    foreign key (case_id, p2a2_5_folded_shape_id)
      references p2a2_5_folded_shape(case_id, id),
  add constraint case_metadata_p2a2_5_formula_edges_fk
    foreign key (case_id, p2a2_5_formula_edges_id)
      references p2a2_5_formula_edges(case_id, id),
  add constraint case_metadata_p2a2_5_case_shape_fk
    foreign key (case_id, p2a2_5_case_shape_id)
      references p2a2_5_case_shape(case_id, id);

create table case_workbooks (
  case_id      text        not null references case_metadata(case_id) on delete cascade,
  file_id      file_ref    not null,
  filename     text        not null,
  content_hash text        not null,   -- sha256, the same one file_profiles carries
  byte_size    integer     not null,
  uploaded_at  timestamptz not null,
  content      bytea       not null,   -- the workbook itself
  primary key (case_id, file_id),
  constraint case_workbooks_size check (byte_size > 0)
);

-- A1 — current-state projection, rewritten each round. Rebuildable by folding A2.
-- Never injected into the model's context: the model mutates it through typed COMMIT
-- calls and sees only a rendered plan; code reads the structure.
create table orch_state (
  case_id            text                       not null,
  session_id         session_ref                not null,
  thread             turn_ref                   not null,   -- == answers_turn
  created_at         timestamptz                not null,
  updated_at         timestamptz                not null,
  resumed_by         j_reference_list           not null,
  goal               orch_state_j_goal          not null,
  orch_plan          orch_state_j_orch_plan     not null,
  tasks              orch_state_j_tasks         not null,
  orch_working_notes orch_state_j_working_notes not null,
  convergence        orch_state_j_convergence   not null,
  budget             orch_state_j_budget        not null,
  fetched            orch_state_j_fetched       not null,
  synthesis          orch_state_j_synthesis,               -- populated only at CLOSE-OUT
  primary key (case_id, session_id, thread),
  foreign key (case_id, session_id)
    references session_metadata(case_id, session_id) on delete cascade,
  foreign key (case_id, session_id, thread)
    references turns(case_id, session_id, turn_id)
);


-- A2 — append-only source of truth, one row per round. `A1 = fold(A2)` (`M-15`).
create table orch_state_accrued (
  case_id          text                               not null,
  session_id       session_ref                        not null,
  thread           turn_ref                           not null,
  round            integer                            not null,
  created_at       timestamptz                        not null,
  -- The orch-gate's verdict for this round. A gate result lives on the record of what it
  -- judged, and the orch-gate judges a round — so `orch_gate` is NOT its own table.
  verdict          orch_verdict                       not null,
  manifest         orch_state_accrued_j_manifest      not null,
  gaps_snapshot    orch_state_accrued_j_gaps_snapshot not null,
  tasks_dispatched task_ref[]                         not null,
  notes_added      integer                            not null,
  -- Stall detection (`M-14`): gap ids + statuses + dispatched task ids. Deliberately
  -- excludes timestamps and counters — include those and it never matches, so it
  -- never fires.
  state_hash       text                               not null,
  primary key (case_id, session_id, thread, round),
  foreign key (case_id, session_id)
    references session_metadata(case_id, session_id) on delete cascade,
  constraint orch_state_accrued_round check (round >= 1)
);

-- The LIVE activity feed — ONE row per thread, holding the WHOLE feed so far as
-- one jsonb array, overwritten on every tool call (`activity.py`'s `ActivityFeed`,
-- called from `loop.py`'s THINK/COMMIT loop). Not an accrued log: there is one
-- document per thread, not one row per entry, so the client's read is a single
-- row lookup rather than an aggregate over N rows — the same singleton shape
-- as `orch_state`, just rewritten far more often (every call, not once a round
-- commits) and scoped to the same THREAD.
create table orch_activity (
  case_id    text                   not null,
  session_id session_ref            not null,
  thread     turn_ref               not null,
  created_at timestamptz            not null,
  updated_at timestamptz            not null,
  feed       orch_activity_j_feed   not null,
  primary key (case_id, session_id, thread),
  foreign key (case_id, session_id)
    references session_metadata(case_id, session_id) on delete cascade,
  foreign key (case_id, session_id, thread)
    references turns(case_id, session_id, turn_id)
);

-- All three sources are session-stamped, so all three take `by_user_id` from the
-- session — same LEFT join, same reason, as `audit_trail` above.
create view orch_findings_log as
with entries as (
  -- a finished run: its gate is written once, when it ends
  select r.case_id,
         r.created_at,
         r.by_entity,
         s.user_id                     as by_user_id,
         'file_relationship.runs'      as source,
         'file-relationship'::ref_type as ref_type,
         r.file_relationship_id::text  as ref_id,
         jsonb_build_object('run', r.run, 'exit', r.gate ->> 'exit',
                            'batches', r.batches) as headline
    from file_relationship_runs r
    left join session_metadata s
      on s.case_id = r.case_id and s.session_id = r.session_id
   where r.gate is not null
  union all
  select wn.case_id, wn.created_at, wn.by_entity, s.user_id, 'case_state_working_notes',
         'working-note', wn.id::text,
         jsonb_build_object('note_type',    wn.note_type::text,
                            'residual_gap', wn.note_content -> -1 -> 'residual_gap')
    from case_state_working_notes wn
    left join session_metadata s
      on s.case_id = wn.case_id and s.session_id = wn.session_id
  union all
  select an.case_id, an.created_at, an.by_entity, s.user_id, 'append_note_accrued',
         'append-note', an.append_note_id::text,
         jsonb_build_object('type', an.type::text, 'message', an.message)
    from append_note_accrued an
    left join session_metadata s
      on s.case_id = an.case_id and s.session_id = an.session_id
),
seqd as (
  select *, row_number() over (partition by case_id order by created_at, ref_id) as seq
    from entries
)
select case_id, seq, created_at, by_entity, by_user_id, source, ref_type, ref_id, headline,
       lag(seq) over (partition by case_id, ref_type, ref_id order by seq) as restates
  from seqd;

create view case_overview as
select
  cm.case_id,
  jsonb_build_object(
    'recons', jsonb_build_object(
      'total',    (select count(*) from recon_plan rp where rp.case_id = cm.case_id),
      'by_phase', coalesce((select jsonb_object_agg(phase, n) from (
                    select rp.phase::text as phase, count(*) as n
                      from recon_plan rp where rp.case_id = cm.case_id
                     group by rp.phase) x), '{}'::jsonb)),
    'files', jsonb_build_object(
      'total',            (select count(*) from file_profiles fp where fp.case_id = cm.case_id),
      'superseded',       (select count(*) from file_profiles fp
                            where fp.case_id = cm.case_id and fp.superseded_by is not null),
      'with_append_note', (select count(distinct e ->> 'ref_id')
                             from append_note_accrued a
                             cross join lateral jsonb_array_elements(a.appended_to) e
                            where a.case_id = cm.case_id and e ->> 'ref_type' = 'file')),
    'questions', jsonb_build_object(
      'open',     (select count(*) from questions q
                    where q.case_id = cm.case_id and q.status = 'open'),
      'answered', (select count(*) from questions q
                    where q.case_id = cm.case_id and q.status = 'answered')),
    'append_notes', jsonb_build_object(
      'total',       (select count(*) from append_note_accrued a where a.case_id = cm.case_id),
      'corrections', (select count(*) from append_note_accrued a
                       where a.case_id = cm.case_id and a.type = 'correction')),
    'software_defects', jsonb_build_object(
      'total', (select count(*) from software_defects d where d.case_id = cm.case_id)),
    'transactions', jsonb_build_object(
      'rows',             (select count(*) from case_all_transactions t
                            where t.case_id = cm.case_id),
      'with_append_note', (select count(distinct e ->> 'ref_id')
                             from append_note_accrued a
                             cross join lateral jsonb_array_elements(a.appended_to) e
                            where a.case_id = cm.case_id and e ->> 'ref_type' = 'transaction')),
    'prior_replies', (select count(*) from orch_submitTo_user r where r.case_id = cm.case_id)
  ) as overview
from case_metadata cm;
