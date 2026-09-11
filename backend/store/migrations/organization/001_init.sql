-- GENERATED from notes/table2.md by backend/store/migrations/generate_from_table2.py — do not edit by hand.
-- Edit table2.md and regenerate; it is the source of truth.

create type entity_kind as enum (
  'intent-classifier','chat','orchestrator','agent-recon','subA-recon',
  'subA-crosstie','critic','human','system','profiler');

create type case_mode as enum ('accounting','tax');

create type recon_type as enum ('primary-recon','cross-recon');

create type recon_verdict as enum (
  'MATCHED','GENUINE_VARIANCE','MATCHED_WITH_EXPLANATIONS',
  'LABEL_MISMATCH_RESOLVED','STRUCTURAL_MISPARSE_RESOLVED',
  'TAXONOMY_GAP','PARKED','BUDGET_EXHAUSTED','INVALID_OUTCOME');

create type recon_phase as enum (
  'proposed','confirmed','tied','tied_with_open_exception',
  'waived','missing_document','open_exception');

create type gate_exit as enum (
  'accepted','forced_invalid_outcome','parked',
  'forced_budget_exhausted','turn_cap_budget_exhausted','not_gated');

create type check_result as enum ('pass','fail','skipped','not_applicable');

create type working_note_type as enum ('hypothesis','user_question');

-- `plan_approval` is not a third flavour of question: it is a question whose ANSWER
-- gates work. agent-recon proposes the recons it intends to fire and stops; the user
-- approves it or amends it in words, and only then does anything dispatch. It needs its
-- own kind because the UI renders it differently (an approve control and an amend box,
-- not a prose prompt) and because the dispatch gate keys off it.
create type question_kind as enum ('fact','decision','plan_approval');

create type question_status as enum ('open','answered','withdrawn');

create type append_note_type as enum (
  'question_queued','user_input','correction','general_note');

create type append_note_status as enum ('current','superseded-or-inaccurate');

create type session_phase as enum ('active-last-24-hr','inactive','deleted');

create type arithmetic_op as enum ('sum');

create type ref_type as enum (
  'recon','recon-plan','transaction','transaction-group','working-note',
  'append-note','defect','file','column','cell','objective','gap','task',
  'question','turn','reply','software-improvement','case');

create type tag_type as enum ('date','tender','measure');

create type turn_type as enum ('user','assistant','event');

-- `recon_accept` / `recon_reject` are NEW — `database.md` fixes this enum at two values.
-- They are the signal that promotes a `session_*` staging row into its case table; see
-- the Staging section. `plan_accept` is not reusable for it: that one accepts a plan
-- BEFORE the work (`reAct.md` § 10.3), this one accepts findings after.
create type turn_event as enum (
  'plan_accept','user_answer','recon_accept','recon_reject');

-- Where a staged row stands. `proposed` is the only state the recon agent can write;
-- the other two are set by promotion, which is code triggered by the accept/reject turn.
create type staging_status as enum ('proposed','accepted','rejected');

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
create domain recon_ref           as text check (value ~ '^recon-x?[0-9]{2,3}$');
create domain recon_plan_ref      as text check (value ~ '^plan-[0-9]{2}$');
create domain transaction_ref     as text check (value ~ '^[0-9a-f]{8}$');
create domain transaction_grp_ref as text check (value ~ '^tg-[0-9]{3}$');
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
      "ref_type": { "enum": ["recon","recon-plan","transaction","transaction-group",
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


-- The transaction's coordinates. `outlet` is nullable — CCR is not outlet-scoped.
-- All three dimension values are NULLABLE, and only `outlet` was written that way at
-- first. Running the pipeline against real Neon (where `pg_jsonschema` actually
-- validates, unlike a stubbed local test) rejected the write: of the 4993 records p2a2
-- produces for chua-a-2026-02, `period` and `grain` are null on 187 (3.7%) and `outlet`
-- on 3197 (64.0%). The keys stay `required` — the SHAPE is fixed, three keys always
-- present — but a value may legitimately be absent. Same correction as `source_cell`
-- and `dim_segment_index` on the table itself.
create domain case_all_transactions_j_dims as jsonb check (jsonb_matches_schema($json${
  "type": "object",
  "additionalProperties": false,
  "required": ["period","grain","outlet"],
  "properties": {
    "period": { "type": ["string","null"] },
    "grain":  { "type": ["string","null"] },
    "outlet": { "type": ["string","null"] }
  }
}$json$, value));


-- `rows` is an OBJECT on disk (`{start: 9, end: 36}`), not the `"9-36"` string in
-- database.md's example, and every real side also carries `date_column`. The doc's shape
-- rejects all seven recon definitions in the corpus. The object form is also the better
-- one — no range string to parse. See divergence #12.
-- The EXECUTABLE spec for one recon — what a dispatcher needs in order to run
-- it, on the row rather than in a module constant.
--
-- It lived in `recon_runtime.TIE_CATALOG`, a hand-mapped Python dict of one
-- case's seven ties, and that made the catalogue both the plan and the only
-- executable description of it: nothing could reconcile a recon the catalogue
-- did not already name, and every case got the same seven. Moving it here is
-- what lets a recon be created by anything — a planner, an agent, a person —
-- and still be executable, because the row carries its own instructions.
--
-- `kind` is validated and the rest is not, deliberately. The kinds' parameters
-- are genuinely different shapes (a two-sided tie, a per-tender pairing map, a
-- lag rule with day offsets, a list of cell targets, a set of member recons),
-- and pinning each one here would put a schema migration in the path of every
-- new kind of check the system learns. The dispatcher validates what it needs
-- and fails loudly with the recon id when a spec cannot be executed; a domain
-- that rejects the row instead would lose the plan as well as the run.
create domain recon_data_j_spec as jsonb check (jsonb_matches_schema($json${
  "type": "object",
  "required": ["kind"],
  "properties": {
    "kind": { "enum": ["ai_simple","ai_composite_paired","per_tender","lag",
                       "internal_consistency","cross_recon"] }
  }
}$json$, value));


create domain recon_data_j_side as jsonb check (jsonb_matches_schema($json${
  "oneOf": [
    { "type": "object",
      "additionalProperties": false,
      "required": ["file","sheet","columns","rows"],
      "properties": {
        "file":        { "type": "string" },
        "sheet":       { "type": "string" },
        "columns":     { "type": "array", "items": { "type": "string" } },
        "date_column": { "type": ["string","null"] },
        "rows":        { "type": "object",
                         "additionalProperties": false,
                         "required": ["start","end"],
                         "properties": { "start": { "type": "integer", "minimum": 1 },
                                         "end":   { "type": "integer", "minimum": 1 } } } } },
    { "type": "object",
      "additionalProperties": false,
      "required": ["recon_ids","measure","days"],
      "properties": {
        "recon_ids": { "type": "array", "items": { "type": "string" } },
        "measure":   { "type": "string" },
        "days":      { "type": "array", "items": { "type": "string", "format": "date" } } } }
  ]
}$json$, value));


-- ---- results of a recon: residuals, net, gate, budget ------------------------
-- These are the per-column shapes of what used to be one `results` jsonb array. The
-- array is gone: see `recon_data_results` for why an append-only log must not be a
-- wrapper array.

create domain recon_results_j_residuals as jsonb check (jsonb_matches_schema($json${
  "type": "array",
  "items": {
    "type": "object",
    "additionalProperties": false,
    "required": ["day","diff"],
    "properties": { "day":  { "type": "string", "format": "date" },
                    "diff": { "type": "number" } }
  }
}$json$, value));


create domain recon_results_j_net as jsonb check (jsonb_matches_schema($json${
  "type": "object",
  "additionalProperties": { "type": "number" }
}$json$, value));


create domain recon_results_j_partial_call_log as jsonb check (jsonb_matches_schema($json${
  "type": "object",
  "additionalProperties": false,
  "required": ["turn","tool_calls"],
  "properties": { "turn":       { "type": "integer" },
                  "tool_calls": { "type": "integer" } }
}$json$, value));


-- The suba-recon-gate. Written by CODE only — a gate is never an LLM.
-- The gate record as `recon_runtime._gate_detail` actually builds it. The domain was
-- written from the prose and allowed only `exit`/`exit_code`/`note`/`checks`, with each
-- check limited to `check`/`result`/`note`/`errors`; `_gate_detail` also emits
-- `gate_function` at the top and `description` / `verdict_checked` / `required_fields`
-- on a check. With `additionalProperties: false` on both levels, a gate record from a
-- SUCCESSFUL reconciliation was rejected — so a recon could match 28/28 days and still
-- fail to persist its result.
--
-- Widened rather than trimmed because these fields are the gate's audit trail: which
-- function gated it, which verdict was checked, and which fields that verdict required.
-- Dropping them to satisfy the schema would delete the reason a result is trustworthy.
create domain recon_results_j_gate as jsonb check (jsonb_matches_schema($json${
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

create domain transaction_group_j_ref as jsonb check (jsonb_matches_schema($json${
  "type": "object",
  "additionalProperties": false,
  "required": ["transaction_ids","headers"],
  "properties": {
    "transaction_ids": { "type": "array", "items": { "type": "string" } },
    "headers":         { "type": "array", "items": {
                           "type": "object",
                           "additionalProperties": false,
                           "required": ["file","sheet","column","column_header"],
                           "properties": { "file":          { "type": "string" },
                                           "sheet":         { "type": "string" },
                                           "column":        { "type": "string" },
                                           "column_header": { "type": ["string","null"] } } } }
  }
}$json$, value));


create domain append_note_accrued_j_appended_to as jsonb check (jsonb_matches_schema($json${
  "type": "array",
  "minItems": 1,
  "items": {
    "type": "object",
    "additionalProperties": false,
    "required": ["ref_type","ref_id"],
    "properties": { "ref_type": { "enum": ["recon","recon-plan","transaction",
                                           "transaction-group","working-note","append-note",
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


-- Append-only object list: a hypothesis/question is never "done", so entries keep
-- accruing. The two note_types have different entry shapes, discriminated by which
-- keys are present — `oneOf` rather than a nullable superset.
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
          "residual_gap":   { "type": ["string","null"] } } }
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
-- The structured payload of a `plan_approval` question: the recons agent-recon intends
-- to fire, in the order it intends to fire them, each with its reason. Prose alone would
-- not do — the UI has to render the plan as a list the user can act on, and the approval
-- has to name the plan it approved rather than a paraphrase of it.
create domain questions_j_proposal as jsonb check (jsonb_matches_schema($json${
  "type": "object",
  "additionalProperties": false,
  "required": ["summary","steps"],
  "properties": {
    "summary": { "type": "string" },
    "steps": {
      "type": "array",
      "items": {
        "type": "object",
        "additionalProperties": false,
        "required": ["recon_id","why"],
        "properties": {
          "recon_id": { "type": "string" },
          "about":    { "type": ["string","null"] },
          "why":      { "type": "string" }
        }
      }
    }
  }
}$json$, value));


create domain questions_j_answer as jsonb check (jsonb_matches_schema($json${
  "type": "object",
  "additionalProperties": false,
  "required": ["text","answered_at","by_entity"],
  "properties": {
    "text":        { "type": "string" },
    "answered_at": { "type": "string", "format": "date-time" },
    "by_entity":   { "type": "string" },
    "by_user_id":  { "type": ["string","null"], "pattern": "^usr-[0-9]{3}$" },
    "turn_id":     { "type": "string", "pattern": "^turn-[0-9]{3}$" }
  }
}$json$, value));


-- ---- Bucket 4 ----------------------------------------------------------------

-- The agent-recon-gate. Shallower than the suba gate (no exit enum): this one only
-- reports pass/fail over checks, because a task either came back whole or did not.
-- `blocked` and `blocked_on` are here because `reAct.md` §11.1 designs a third
-- state and the record has to be able to hold it: agent-recon proposes a plan and
-- stops, and until the user answers, the task neither passed nor failed. Squashing
-- that to `skipped` would tell an auditor the check was passed over, when what
-- actually happened is that it is waiting on a human — a distinction an audit
-- product does not get to lose.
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


-- `Task.gate_errors` — why the agent-recon-gate failed this task. It is a
-- field on the dataclass and `OrchState.as_dict` uses `asdict()`, so it has
-- ALWAYS been serialised; the domain simply never saw it, because no task
-- had ever existed on a Postgres case. `recon_data` was empty everywhere
-- until the planner could create one, so `assign_task` could never be
-- called and `tasks` was always `[]`.
--
-- Out here, not beside the property: everything inside the dollar-quoted
-- schema is JSON, where `--` is a syntax error — and one that fails
-- provisioning of every new organization (`test_migrations.py` guards it now).
create domain orch_state_j_tasks as jsonb check (jsonb_matches_schema($json${
  "type": "array",
  "items": {
    "type": "object",
    "additionalProperties": false,
    "required": ["id","gap_id","round","entity","recon_ids","dispatch","status"],
    "properties": {
      "id":        { "type": "string", "pattern": "^task-[0-9]{3}$" },
      "gap_id":    { "type": "string", "pattern": "^gap-[0-9]{2}$" },
      "round":     { "type": "integer", "minimum": 1 },
      "entity":    { "type": "string" },
      "recon_ids": { "type": "array", "items": {
                       "type": "object",
                       "additionalProperties": false,
                       "required": ["ref_type","ref_id"],
                       "properties": { "ref_type": { "const": "recon" },
                                       "ref_id":   { "type": "string" } } } },
      "dispatch":  { "type": "string" },
      "status":    { "enum": ["queued","dispatched","returned","failed"] },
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
                     "recon_data.results":       { "type": "object",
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
-- already read, for dedup. Only `ref_type` and `ref_id` are REQUIRED: the entry is
-- compared by equality to decide whether it is already recorded, so a `resolved_at` on
-- it would make every re-read a new entry and defeat the dedup the ledger exists for.
-- The richer fields stay described so a future caching writer validates against the same
-- vocabulary, but nothing produces them today.
create domain orch_state_j_fetched as jsonb check (jsonb_matches_schema($json${
  "type": "array",
  "items": {
    "type": "object",
    "additionalProperties": false,
    "required": ["ref_type","ref_id"],
    "properties": {
      "ref_type":    { "type": "string" },
      "ref_id":      { "type": "string" },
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
                           "hypothesis","user_question","defect"] },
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


-- database.md describes only the annotation fields (`measure`, `number_format`, `note`,
-- `edit_log`). The real record carries 19, uniform across all 4993 rows — including
-- `value` and `source_cell`, without which the table cannot answer a single question.
-- Modelled on the real record. See divergence #18.
create table case_all_transactions (
  case_id            text                             not null references case_metadata(case_id) on delete cascade,
  transaction_id     transaction_ref                  not null,
  -- Provenance. NOTE: the real record stores `source_file_name`, the raw filename — the
  -- same mnemonic-instead-of-`file_id` hole flagged for `recon_plan.source`. Kept as-is
  -- here so the schema matches reality; migrating it to `file_ref` is the fix.
  source_file_name   text                             not null,
  source_tab         text                             not null,
  source_infile_path text                             not null,
  -- NULLABLE, and not as slack. Both were `not null` until the pipeline was run
  -- against this schema for real: of the 4993 records p2a2 produces for
  -- chua-a-2026-02, **2121 (42.5%) have a null `source_cell`** and **187 (3.7%) a null
  -- `dim_segment_index`**. Neither is missing data — a subtotal or derived row maps to
  -- no single cell, and a record outside any dim segment has no index. A `not null`
  -- here does not enforce an invariant, it just refuses 42% of a real case.
  --
  -- This is the same class as the `recon_data.side_a`/`side_b` entry under "Still
  -- open": a constraint written from the spec rather than from the data.
  source_cell        text,
  dims               case_all_transactions_j_dims     not null,
  dim_segment_index  integer,
  dim_flags          text[]                           not null,
  value              numeric(18,4),
  value_formatted    text,
  number_format      text,
  -- Null on all 4993 rows today: `file_profiles.columns[]` is what assigns it, and that
  -- is not built (`dashboard.md` P-01). This is the column `transaction_group` is blocked
  -- behind — a group is transactions grouped BY measure.
  measure            measure_path,
  pattern_id         text,
  flag_type          text,
  flag_description   text,
  note               text,
  edit_log           case_all_transactions_j_edit_log not null,
  created_at         timestamptz                      not null,
  updated_at         timestamptz                      not null,
  primary key (case_id, transaction_id)
);


-- `recon_data_definition` in layout.py. The DEFINITION only — immutable once written.
create table recon_data (
  case_id    text              not null references case_metadata(case_id) on delete cascade,
  id         recon_ref         not null,
  recon_type recon_type        not null,
  about      text,                          -- null on disk for recon-x01 (see divergences)
  side_a     recon_data_j_side not null,
  side_b     recon_data_j_side not null,
  -- NULLABLE: a recon can be proposed before anything knows how to execute it,
  -- and that state has to be expressible. A dispatch against a spec-less row
  -- fails with "no executable spec", which is a visible gap; a `not null` here
  -- would instead make the gap unrecordable.
  spec       recon_data_j_spec,
  created_at timestamptz       not null,
  by_entity  entity_ref        not null,
  by_user_id user_ref          references users(user_id),
  primary key (case_id, id),
  constraint recon_data_by_entity_actor
    check ((by_entity = 'human') = (by_user_id is not null))
);


-- `recon_data_results` in layout.py — a distinct artifact, and a LOG. One ROW per
-- measurement, never a jsonb array on `recon_data`.
--
-- This is not a style preference. `database.md`'s opening principle rejects wrapper
-- arrays precisely because they are "load-whole-file -> mutate in memory -> write back,
-- which is reAct.md § 10.2's read-modify-write race" — and a jsonb array column is that
-- exact shape: appending attempt 2 rewrites attempt 1. It also notes "the port's
-- read(since:) takes a seq, which a wrapper array cannot produce". A table gives both:
-- an append is one INSERT touching one record, and `attempt` IS the seq.
--
-- `attempt` exists so a re-dispatch appends a second row rather than overwriting.
create table recon_data_results (
  case_id          text          not null,
  recon_id         recon_ref     not null,
  attempt          integer       not null,
  created_at       timestamptz   not null,
  session_id       session_ref   not null,
  by_entity        entity_ref    not null,   -- the human is session_metadata.user_id
  verdict          recon_verdict not null,
  -- primary-recon result
  matched          text,
  lhs_sum          numeric(18,4),
  rhs_sum          numeric(18,4),
  residuals        recon_results_j_residuals,
  cell_refs        jsonb,                       -- bulky, optional; stays behind get_recon()
  day_grid         jsonb,                       -- bulky, optional
  -- cross-recon result
  net              recon_results_j_net,
  nets_to_zero     boolean,
  -- set only when the worker hit a budget cap
  partial_call_log recon_results_j_partial_call_log,
  -- the suba-recon-gate's verdict on THIS measurement, inline on the record it judged
  gate             recon_results_j_gate not null,
  primary key (case_id, recon_id, attempt),
  foreign key (case_id, recon_id) references recon_data(case_id, id) on delete cascade,
  constraint recon_results_attempt check (attempt >= 1),
  -- `database.md` states this invariant and says to assert it in CI. It is cheaper and
  -- stricter here: `checks == []` then means `not_gated` and nothing else, so a migrated
  -- historical round must carry its `migrated`/`not_applicable` sentinel rather than a
  -- bare [] — which is the whole point of the sentinel.
  constraint recon_results_not_gated check (
    ((gate ->> 'exit') = 'not_gated') = (jsonb_array_length(gate -> 'checks') = 0))
);


create view recon_data_report as
select
  rd.case_id,
  jsonb_agg(
    jsonb_build_object(
      'id',             rd.id,
      'about',          rd.about,
      'recon_type',     rd.recon_type,
      'attempts',       (select count(*) from recon_data_results r
                          where r.case_id = rd.case_id and r.recon_id = rd.id),
      'latest_verdict', latest.verdict,
      'matched',        latest.matched,
      'residual_days',  coalesce(latest.residual_days, '[]'::jsonb),
      -- The signed {day, diff} objects, not just the days. Netting a residual
      -- across families needs the AMOUNT: two families off by +1736.00 and
      -- -1736.00 on one day is a swap, and the same two days off by amounts
      -- that do not net is not. With days alone the directory cannot tell
      -- those apart, so every cross-family question forced a `get_recon` per
      -- recon to re-assemble what this view already had in hand.
      'residuals',      coalesce(latest.residuals, '[]'::jsonb)
    )
    order by rd.id
  ) as recons
from recon_data rd
-- LEFT JOIN: a recon with no results yet still belongs in the directory.
left join lateral (
  select r.verdict, r.matched, r.residuals,
         (select jsonb_agg(d.value -> 'day')
            from jsonb_array_elements(coalesce(r.residuals, '[]'::jsonb)) d) as residual_days
    from recon_data_results r
   where r.case_id = rd.case_id and r.recon_id = rd.id
   order by r.attempt desc
   limit 1
) latest on true
group by rd.case_id;


create table transaction_group (
  case_id         text                    not null references case_metadata(case_id) on delete cascade,
  id              transaction_grp_ref     not null,
  measure         measure_path            not null,
  ref             transaction_group_j_ref not null,
  arithmetic_done text[]                  not null,
  value           numeric(18,2)           not null,
  label           text                    not null,
  created_at      timestamptz             not null,
  by_entity       entity_ref              not null,
  by_user_id      user_ref                references users(user_id),
  primary key (case_id, id),
  constraint transaction_group_by_entity_actor
    check ((by_entity = 'human') = (by_user_id is not null))
);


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
  case_id     text                   not null references case_metadata(case_id) on delete cascade,
  id          recon_plan_ref         not null,
  -- Nullable: a `proposed` plan can exist before any recon does. plan-08 on disk is
  -- exactly this — a planned line item (CV50) with no counterpart and no recon yet.
  recon_id    recon_ref,
  about       text                   not null,
  phase       recon_phase            not null,
  -- NOT carried over: the on-disk `source` / `counterpart` fields (`SS.CASH(T)`).
  -- They store the mnemonic key that `file_id` exists to eliminate, and they restate
  -- what `recon_data.side_a` / `side_b` already say canonically. Legacy — they sit
  -- beside `_legacy_id` on disk. See divergence #3.
  rationale   text,
  exception   recon_plan_j_exception,
  created_at  timestamptz            not null,
  by_entity   entity_ref             not null,
  by_user_id  user_ref               references users(user_id),
  primary key (case_id, id),
  foreign key (case_id, recon_id) references recon_data(case_id, id),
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
  asked_at   timestamptz,                 -- null while queued but not yet surfaced
  blocks     j_reference_list not null,
  -- NULL on every kind but `plan_approval`, and required on that one — a plan the user
  -- is asked to approve must say what it is approving.
  proposal   questions_j_proposal,
  answer     questions_j_answer,
  primary key (case_id, id),
  constraint questions_proposal_kind check ((kind = 'plan_approval') = (proposal is not null)),
  -- The status enum and the answer payload are one fact stored twice; this is what
  -- stops them drifting apart.
  constraint questions_answer_status check ((status = 'answered') = (answer is not null))
);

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
  -- `transaction_group`, `software_defects`, …) keep `by_user_id`, because there is no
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
  model      text        not null,
  request    jsonb       not null,
  response   jsonb       not null,
  usage      jsonb       not null,
  latency_ms integer     not null,
  primary key (case_id, session_id, seq),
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
-- A table, not a jsonb array, for the same reason as `recon_data_results` — and here the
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
  select case_id, created_at, by_entity, by_user_id, 'transaction-group', id
    from transaction_group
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
  select r.case_id,
         r.created_at,
         r.by_entity,
         s.user_id            as by_user_id,
         'recon_data.results' as source,
         'recon'::ref_type    as ref_type,
         r.recon_id::text     as ref_id,
         jsonb_build_object('verdict', r.verdict::text, 'matched', r.matched,
                            'lhs_sum', r.lhs_sum, 'rhs_sum', r.rhs_sum) as headline
    from recon_data_results r
    left join session_metadata s
      on s.case_id = r.case_id and s.session_id = r.session_id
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
