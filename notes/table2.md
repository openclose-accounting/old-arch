# table2.sql

## Types

```sql
create extension if not exists pg_jsonschema;
```

### Enums

```sql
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

create type question_kind as enum ('fact','decision');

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

create type turn_event as enum ('plan_accept','user_answer');

create type objective_status as enum ('open','met','blocked');

create type gap_status as enum (
  'queued','assigned','resolved','blocked_on_user','abandoned');

create type task_status as enum ('queued','dispatched','returned','failed');

create type orch_note_type as enum ('observation','decision','replan');

create type orch_verdict as enum (
  'goal_met','goal_met_with_exceptions','converged','budget_hit');

create type assembled_kind as enum (
  'reconciliation','file_explanation','transaction','calculation',
  'hypothesis','user_question','defect');

-- NOTE: `defect_class` is deliberately NOT an enum. `database.md` calls it one, but also
-- says it is the profiler's vocabulary, extended as the profiler gains classes. An enum
-- puts an `alter type` migration in the path of every new class the profiler learns —
-- the database gating a vocabulary it does not own. It is `text` on `defects` instead.
```

### Id domains

```sql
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
```

### Json domains

| Domain | Table.column |
| ------ | ------------ |
| `j_reference_list` | *(shared)* — every plain `{ref_type, ref_id}` list: `case_state_working_notes.pointed_id` · `questions.blocks` · `chat_compaction.open_questions` · `recon_agent_submitTo_orch.produced` · `orch_state.resumed_by` · `defects.appears_at` · `defects.derived_from` · `orch_submitTo_user.references` · `software_improvements.other_involved_id` |
| `case_metadata_j_measures` | `case_metadata.measures` |
| `case_metadata_j_tolerance_policies` | `case_metadata.tolerance_policies` |
| `case_metadata_j_tie_types` | `case_metadata.tie_types` |
| `file_profiles_j_columns` | `file_profiles.columns` |
| `case_all_transactions_j_edit_log` | `case_all_transactions.edit_log` |
| `recon_data_j_side` | `recon_data.side_a` · `recon_data.side_b` |
| `recon_data_j_results` | `recon_data.results` |
| `transaction_group_j_ref` | `transaction_group.ref` |
| `append_note_accrued_j_appended_to` | `append_note_accrued.appended_to` |
| `recon_plan_j_exception` | `recon_plan.exception` |
| `case_state_working_notes_j_content` | `case_state_working_notes.note_content` |
| `questions_j_answer` | `questions.answer` |
| `recon_agent_submitTo_orch_j_gate` | `recon_agent_submitTo_orch.gate` |
| `orch_state_j_goal` | `orch_state.goal` |
| `orch_state_j_orch_plan` | `orch_state.orch_plan` |
| `orch_state_j_tasks` | `orch_state.tasks` |
| `orch_state_j_working_notes` | `orch_state.orch_working_notes` |
| `orch_state_j_convergence` | `orch_state.convergence` |
| `orch_state_j_budget` | `orch_state.budget` |
| `orch_state_j_fetched` | `orch_state.fetched` |
| `orch_state_j_synthesis` | `orch_state.synthesis` |
| `orch_state_accrued_j_manifest` | `orch_state_accrued.manifest` |
| `orch_state_accrued_j_gaps_snapshot` | `orch_state_accrued.gaps_snapshot` |
| `assembler_details_j_assembled` | `orch_submitTo_user_assembler_details.assembled` |

```sql
-- The Reference (`database.md § Data Struct`) as a reusable shape. Every plain
-- `{ref_type, ref_id}` list uses this rather than restating the enum nine times;
-- the ref_type list here is the one place it lives.
-- NOTE: `tag_type` values (date/tender/measure) are NOT included — tags are typed
-- values, not records, and are exempt from the closure test.
create domain j_reference_list as jsonb check (json_matches_schema($json${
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
create domain case_metadata_j_measures as jsonb check (json_matches_schema($json${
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


create domain case_metadata_j_tolerance_policies as jsonb check (json_matches_schema($json${
  "type": "object",
  "additionalProperties": { "type": "object" }
}$json$, value));


create domain case_metadata_j_tie_types as jsonb check (json_matches_schema($json${
  "type": "array",
  "items": {
    "type": "object",
    "additionalProperties": false,
    "required": ["tie_type","lhs_measure_prefixes","rhs_measures",
                 "default_align_on","default_tolerance"],
    "properties": {
      "tie_type":             { "type": "string" },
      "lhs_measure_prefixes": { "type": "array", "items": { "type": "string" } },
      "rhs_measures":         { "type": "array", "items": { "type": "string" } },
      "default_align_on":     { "type": "array", "items": { "type": "string" } },
      "default_tolerance":    { "type": "string" }
    }
  }
}$json$, value));


create domain file_profiles_j_columns as jsonb check (json_matches_schema($json${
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


create domain case_all_transactions_j_edit_log as jsonb check (json_matches_schema($json${
  "type": "array"
}$json$, value));


-- `rows` is an OBJECT on disk (`{start: 9, end: 36}`), not the `"9-36"` string in
-- database.md's example, and every real side also carries `date_column`. The doc's shape
-- rejects all seven recon definitions in the corpus. The object form is also the better
-- one — no range string to parse. See divergence #12.
create domain recon_data_j_side as jsonb check (json_matches_schema($json${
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


create domain recon_data_j_results as jsonb check (json_matches_schema($json${
  "type": "array",
  "items": {
    "type": "object",
    "additionalProperties": false,
    "required": ["created_at","session_id","by_entity","verdict","gate"],
    "properties": {
      "created_at": { "type": "string", "format": "date-time" },
      "session_id": { "type": "string", "pattern": "^session-[0-9]+$" },
      "by_entity":  { "type": "string" },
      "attempt":    { "type": "integer", "minimum": 1 },
      "verdict":    { "enum": ["MATCHED","GENUINE_VARIANCE","MATCHED_WITH_EXPLANATIONS",
                               "LABEL_MISMATCH_RESOLVED","STRUCTURAL_MISPARSE_RESOLVED",
                               "TAXONOMY_GAP","PARKED","BUDGET_EXHAUSTED","INVALID_OUTCOME"] },

      "matched":   { "type": "string" },
      "lhs_sum":   { "type": "number" },
      "rhs_sum":   { "type": "number" },
      "residuals": { "type": "array", "items": {
                       "type": "object",
                       "additionalProperties": false,
                       "required": ["day","diff"],
                       "properties": { "day":  { "type": "string", "format": "date" },
                                       "diff": { "type": "number" } } } },
      "cell_refs": { "type": ["object","array","null"] },
      "day_grid":  { "type": ["object","array","null"] },

      "net":          { "type": "object", "additionalProperties": { "type": "number" } },
      "nets_to_zero": { "type": "boolean" },

      "partial_call_log": { "type": "object",
                            "additionalProperties": false,
                            "required": ["turn","tool_calls"],
                            "properties": { "turn":       { "type": "integer" },
                                            "tool_calls": { "type": "integer" } } },

      "gate": {
        "type": "object",
        "additionalProperties": false,
        "required": ["exit","checks"],
        "properties": {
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
                             "check":  { "type": "string" },
                             "result": { "enum": ["pass","fail","skipped","not_applicable"] },
                             "note":   { "type": "string" },
                             "errors": { "type": "array", "items": { "type": "string" } } } } }
        }
      }
    }
  }
}$json$, value));


create domain transaction_group_j_ref as jsonb check (json_matches_schema($json${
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


create domain append_note_accrued_j_appended_to as jsonb check (json_matches_schema($json${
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

create domain recon_plan_j_exception as jsonb check (json_matches_schema($json${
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
create domain case_state_working_notes_j_content as jsonb check (json_matches_schema($json${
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


create domain questions_j_answer as jsonb check (json_matches_schema($json${
  "type": "object",
  "additionalProperties": false,
  "required": ["text","answered_at","by_entity"],
  "properties": {
    "text":        { "type": "string" },
    "answered_at": { "type": "string", "format": "date-time" },
    "by_entity":   { "type": "string" }
  }
}$json$, value));


-- ---- Bucket 4 ----------------------------------------------------------------

-- The agent-recon-gate. Shallower than the suba gate (no exit enum): this one only
-- reports pass/fail over checks, because a task either came back whole or did not.
create domain recon_agent_submitTo_orch_j_gate as jsonb check (json_matches_schema($json${
  "type": "object",
  "additionalProperties": false,
  "required": ["passed","checks"],
  "properties": {
    "passed": { "type": "boolean" },
    "checks": { "type": "array", "items": {
                  "type": "object",
                  "additionalProperties": false,
                  "required": ["check","result"],
                  "properties": {
                    "check":  { "type": "string" },
                    "result": { "enum": ["pass","fail","skipped","not_applicable"] },
                    "note":   { "type": "string" },
                    "errors": { "type": "array", "items": { "type": "string" } } } } }
  }
}$json$, value));


create domain orch_state_j_goal as jsonb check (json_matches_schema($json${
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


create domain orch_state_j_orch_plan as jsonb check (json_matches_schema($json${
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


create domain orch_state_j_tasks as jsonb check (json_matches_schema($json${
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
      "status":    { "enum": ["queued","dispatched","returned","failed"] }
    }
  }
}$json$, value));


create domain orch_state_j_working_notes as jsonb check (json_matches_schema($json${
  "type": "array",
  "items": {
    "type": "object",
    "additionalProperties": false,
    "required": ["round","created_at","by_entity","type","pointed_id","content"],
    "properties": {
      "round":      { "type": "integer", "minimum": 1 },
      "created_at": { "type": "string", "format": "date-time" },
      "by_entity":  { "type": "string" },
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


create domain orch_state_j_convergence as jsonb check (json_matches_schema($json${
  "type": "object",
  "additionalProperties": false,
  "required": ["rounds_without_new_records","last_seen"],
  "properties": {
    "rounds_without_new_records": { "type": "integer", "minimum": 0 },
    "last_seen": { "type": "object",
                   "additionalProperties": false,
                   "properties": {
                     "recon_result_at": { "type": ["string","null"], "format": "date-time" },
                     "working_note_id": { "type": ["string","null"] } } }
  }
}$json$, value));


create domain orch_state_j_budget as jsonb check (json_matches_schema($json${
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
create domain orch_state_j_fetched as jsonb check (json_matches_schema($json${
  "type": "array",
  "items": {
    "type": "object",
    "additionalProperties": false,
    "required": ["ref_type","ref_id","for_gap","resolved_at","value_hash"],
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


create domain orch_state_j_synthesis as jsonb check (json_matches_schema($json${
  "type": "object",
  "additionalProperties": false,
  "required": ["draft_reply","claims"],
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


-- The orch-gate's manifest (`M-10`). Ids only — the question text lives in
-- `questions`, the gap description in `orch_state.orch_plan[]`.
create domain orch_state_accrued_j_manifest as jsonb check (json_matches_schema($json${
  "type": "object",
  "additionalProperties": false,
  "required": ["require_user_action","remaining_require_user_action","flags"],
  "properties": {
    "require_user_action": { "type": "array", "items": {
                               "type": "object",
                               "additionalProperties": false,
                               "required": ["gap_id","question_id"],
                               "properties": {
                                 "gap_id":      { "type": "string", "pattern": "^gap-[0-9]{2}$" },
                                 "question_id": { "type": "string", "pattern": "^q-[0-9]{2}$" } } } },
    "remaining_require_user_action": { "type": "array", "items": {
                               "type": "object",
                               "additionalProperties": false,
                               "required": ["gap_id"],
                               "properties": {
                                 "gap_id": { "type": "string", "pattern": "^gap-[0-9]{2}$" } } } },
    "flags":               { "type": "array", "items": {
                               "type": "object",
                               "additionalProperties": false,
                               "required": ["ref_type","ref_id"],
                               "properties": { "ref_type": { "type": "string" },
                                               "ref_id":   { "type": "string" } } } }
  }
}$json$, value));


create domain orch_state_accrued_j_gaps_snapshot as jsonb check (json_matches_schema($json${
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
create domain assembler_details_j_assembled as jsonb check (json_matches_schema($json${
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
```

## Bucket 1 — case data: raw

**No tables.** The four workbooks are files the system never writes, and `file_profiles` (B2)
is already their index.

`case_manifest.json` is not modelled either: every field it carries is already projected into
B2 — `mode` / `registry_version` / `period` into `case_metadata`, `entity_type` / `country` /
`client_notes` into `client_metadata`, and `files[]` into `file_profiles` (which improves on it,
carrying the minted `file_id` rather than a bare filename). Storing it again would be a second
copy of facts B2 already owns, and `database.md`'s own source-vs-projection rule says the
projection is what gets queried. It stays what it is: an **ingest input on disk**, not a row.

Two fields had no home in B2 and were folded into `case_metadata` as part of this —
see the note there.

## Bucket 2 — tables and views

```sql
-- Client-scoped, so it is keyed by client_id and shared across that client's cases.
-- Identity METADATA ONLY — `hints` / `confirmed_ties` are deliberately absent; that
-- knowledge lives in `case_state_working_notes` and `recon_data` / `recon_plan`.
-- Declared before `case_metadata` because the latter references it.
create table client_metadata (
  client_id    text        primary key,
  entity_type  text        not null,
  country      text        not null,
  client_notes text[]      not null,
  created_at   timestamptz not null,
  by_entity    entity_ref  not null
);


create table case_metadata (
  case_id            text                               primary key,
  -- Folded in when `case_manifest` was dropped as redundant. This is the ONLY field the
  -- manifest held that B2 had no home for, and without it nothing connects a case to its
  -- client — `client_metadata` would be unreachable from any case.
  client_id          text                               not null references client_metadata(client_id),
  mode               case_mode                          not null,
  registry_version   text                               not null,
  measures           case_metadata_j_measures           not null,
  catalogue_version  text                               not null,
  tolerance_policies case_metadata_j_tolerance_policies not null,
  tie_types          case_metadata_j_tie_types          not null,
  -- On the real file (and on the manifest), absent from database.md's example. No other
  -- artifact carries the case period, and deriving it by parsing `case_id` is fragile.
  period_start       date                               not null,
  period_end         date                               not null,
  created_at         timestamptz                        not null,
  by_entity          entity_ref                         not null,
  constraint case_metadata_period check (period_end >= period_start)
  -- NOT carried over: the manifest's `user_notes` (no consumer anywhere — the same call
  -- database.md makes for `number_format`), and the real file's `files[]`, which restates
  -- `file_profiles`. The file list is a query, not a stored column.
);


create table user_metadata (
  case_id    text        primary key references case_metadata(case_id) on delete cascade,
  user_id    text        not null,
  updated_at timestamptz not null
);




create table file_profiles (
  case_id       text                    not null references case_metadata(case_id) on delete cascade,
  file_id       file_ref                not null,
  key           text                    not null,
  filename      text                    not null,
  content_hash  text                    not null,
  uploaded_at   timestamptz             not null,
  by_entity     entity_ref              not null,
  supersedes    file_ref,
  superseded_by file_ref,
  sheets        text[]                  not null,
  money_columns text[]                  not null,
  columns       file_profiles_j_columns not null,
  primary key (case_id, file_id)
);


create table case_all_transactions (
  case_id        text            not null references case_metadata(case_id) on delete cascade,
  transaction_id transaction_ref not null,
  measure        measure_path,
  number_format  text,
  note           text,
  edit_log       case_all_transactions_j_edit_log,
  primary key (case_id, transaction_id)
);


create table recon_data (
  case_id    text                 not null references case_metadata(case_id) on delete cascade,
  id         recon_ref            not null,
  recon_type recon_type           not null,
  about      text,                             -- null on disk for recon-x01 (see divergences)
  side_a     recon_data_j_side    not null,
  side_b     recon_data_j_side    not null,
  results    recon_data_j_results not null,
  primary key (case_id, id)
);


create view recon_data_report as
select
  rd.case_id,
  jsonb_agg(
    jsonb_build_object(
      'id',             rd.id,
      'about',          rd.about,
      'recon_type',     rd.recon_type,
      'attempts',       jsonb_array_length(rd.results),
      'latest_verdict', latest.verdict,
      'matched',        latest.matched,
      'residual_days',  coalesce(latest.residual_days, '[]'::jsonb)
    )
  ) as recons
from recon_data rd
cross join lateral (
  select
    r ->> 'verdict' as verdict,
    r ->> 'matched' as matched,
    (select jsonb_agg(d.value -> 'day') from jsonb_array_elements(r -> 'residuals') d) as residual_days
  from jsonb_array_elements(rd.results) with ordinality as t(r, ord)
  order by ord desc
  limit 1
) latest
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
  primary key (case_id, id)
);


create table append_note_accrued (
  case_id            text                              not null references case_metadata(case_id) on delete cascade,
  append_note_id     append_note_ref                   not null,
  created_at         timestamptz                       not null,
  by_entity          entity_ref                        not null,
  session_id         session_ref                       not null,
  appended_to        append_note_accrued_j_appended_to not null,
  type               append_note_type                  not null,
  message            text                              not null,
  empirical_evidence text[]                            not null,
  status             append_note_status                not null,
  primary key (case_id, append_note_id)
);
```

## Bucket 3 — case state

Mutable/evolving state. Everything here is case-scoped and outlives any one session, so
`session_id` is a **provenance stamp, not a foreign key** — same treatment as
`append_note_accrued` in Bucket 2. A question raised in `session-11` can block a recon
answered in `session-14`, so the row must survive its session.

```sql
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
  primary key (case_id, id),
  foreign key (case_id, recon_id) references recon_data(case_id, id),
  -- `exception` is defined as what a `tied_with_open_exception` carries, so the two
  -- cannot disagree.
  constraint recon_plan_exception_phase check (
    exception is null or phase = 'tied_with_open_exception')
);


create table case_state_working_notes (
  case_id      text                               not null references case_metadata(case_id) on delete cascade,
  id           working_note_ref                   not null,
  created_at   timestamptz                        not null,
  by_entity    entity_ref                         not null,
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
  by_entity  entity_ref       not null,
  session_id session_ref      not null,
  question   text             not null,
  kind       question_kind    not null,
  status     question_status  not null,
  asked_at   timestamptz,                 -- null while queued but not yet surfaced
  blocks     j_reference_list not null,
  answer     questions_j_answer,
  primary key (case_id, id),
  -- The status enum and the answer payload are one fact stored twice; this is what
  -- stops them drifting apart.
  constraint questions_answer_status check ((status = 'answered') = (answer is not null))
);
```

## Bucket 4 — session memory

Scoped to one conversation, so `session_metadata` is the parent every other table in this
bucket hangs off — here `session_id` **is** a foreign key (containment), unlike Buckets 2–3
where it is only provenance.

The orch's two artifacts are keyed one level deeper still. `backend/store/layout.py` puts them
at `b4-session/{session}/orch/threads/{thread}/`, and `orch-memory.md` `M-03` scopes them to a
**query thread** — so the key is `(case_id, session_id, thread)`, not one row per session. The
thread id *is* `answers_turn`, which is why there is no separate `answers_turn` column.

```sql
create table session_metadata (
  case_id    text          not null references case_metadata(case_id) on delete cascade,
  session_id session_ref   not null,
  created_at timestamptz   not null,
  title      text          not null,
  phase      session_phase not null,   -- 'deleted' is a phase; we never hard-delete
  primary key (case_id, session_id)
);


create table turns (
  case_id          text        not null,
  session_id       session_ref not null,
  turn_id          turn_ref    not null,
  created_at       timestamptz not null,
  type             turn_type   not null,
  by_entity        entity_ref  not null,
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
  by_entity  entity_ref                       not null,
  gate       recon_agent_submitTo_orch_j_gate not null,
  produced   j_reference_list                 not null,
  primary key (case_id, session_id, task_id),
  foreign key (case_id, session_id)
    references session_metadata(case_id, session_id) on delete cascade
  -- No prose column and no `_assembler_details` counterpart: the orch can PULL, so it
  -- resolves `produced[]` itself.
);


-- A1 — current-state projection, rewritten each round. Rebuildable by folding A2.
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
```

## Bucket 5 — audit trail

Session-scoped (`b5-audit/{session}/`). Both are append-only logs any entity may write.

```sql
-- The MINIMUM contract. No ref_type resolves into this table, so reference closure can
-- never reach it — `not null` on the required keys is what enforces the shape instead.
create table llm_calls (
  case_id    text        not null,
  session_id session_ref not null,
  seq        bigint      generated always as identity,
  created_at timestamptz not null,
  by_entity  entity_ref  not null,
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
  by_entity         entity_ref       not null,
  other_involved_id j_reference_list not null,
  message           text             not null,
  primary key (case_id, session_id, improvement_id),
  foreign key (case_id, session_id)
    references session_metadata(case_id, session_id) on delete cascade
);
```

## Bucket 6 — deliverables

Case-scoped, not session-scoped (`b6-deliverables/`) — a deliverable outlives the conversation
that produced it. Each is a projection regenerated from the other buckets, so nothing here is
hand-edited.

```sql
create table defects (
  case_id            text             not null references case_metadata(case_id) on delete cascade,
  id                 defect_ref       not null,
  created_at         timestamptz      not null,
  by_entity          entity_ref       not null,   -- who PROJECTED it; provenance is derived_from
  defect_class       text             not null,   -- profiler's vocabulary; see Types note
  appears_at         j_reference_list not null,
  message            text             not null,
  empirical_evidence text[]           not null,
  -- One origin, so the projection stays total: a defect is always projected from an
  -- append-note, never hand-written.
  derived_from       j_reference_list not null,
  primary key (case_id, id)
  -- No `status` column, deliberately: a defect is output, not state — it blocks nothing,
  -- and a projection is regenerated rather than statused.
);


create table orch_submitTo_user (
  case_id      text             not null references case_metadata(case_id) on delete cascade,
  reply_id     reply_ref        not null,
  created_at   timestamptz      not null,
  -- Not in `database.md`'s example, but its "no separate audit event log" decision rests
  -- on every record carrying `created_at` + `by_entity`. Always 'orchestrator' per
  -- `layout.py`'s writable_by. See divergence #10.
  by_entity    entity_ref       not null,
  -- The turn this answers. NOT a foreign key: `turns` is keyed by session and this table
  -- is case-scoped, so there is no session column to join on.
  answers_turn turn_ref         not null,
  reply        text             not null,   -- LLM-authored prose, already critic-passed
  -- `references` is a RESERVED word in SQL and must stay quoted at every use site.
  "references" j_reference_list not null,
  primary key (case_id, reply_id)
  -- No `critic_checked` flag: the assembler only runs after the critic passes.
);


create table orch_submitTo_user_assembler_details (
  case_id   text                          not null,
  reply_id  reply_ref                     not null,
  assembled assembler_details_j_assembled not null,
  primary key (case_id, reply_id),
  foreign key (case_id, reply_id)
    references orch_submitTo_user(case_id, reply_id) on delete cascade
);
```

### The audit trail is a view, not a table

`database.md` decides there is **no separate audit event log**: every record already carries
`created_at` + `by_entity` and is append-only, so a chronological "who did what when" is a
derived view over those timestamps. This is that view — the decision made mechanical, and the
reason `audit.jsonl` / `audit_findings` were deleted rather than rebuilt.

It is placed here, after Bucket 6, because it reads `defects` and `orch_submitTo_user`; a view
cannot be created before the tables it selects from.

```sql
create view audit_trail as
  select case_id, created_at, by_entity, 'recon-plan'::ref_type as ref_type, id as ref_id
    from recon_plan
  union all
  select case_id, created_at, by_entity, 'working-note', id
    from case_state_working_notes
  union all
  select case_id, created_at, by_entity, 'question', id
    from questions
  union all
  select case_id, created_at, by_entity, 'append-note', append_note_id
    from append_note_accrued
  union all
  select case_id, created_at, by_entity, 'transaction-group', id
    from transaction_group
  union all
  select case_id, created_at, by_entity, 'defect', id
    from defects
  union all
  select case_id, created_at, by_entity, 'software-improvement', improvement_id
    from software_improvements
  union all
  select case_id, created_at, by_entity, 'reply', reply_id
    from orch_submitTo_user;
```

### The closure test, as a query

`assembler.md` `R-53` and the `kind` test from `database.md` both assert the same shape of
thing: no reference dangles. The second one is directly checkable here — every `ref_type` that
can appear in a reply's `references[]` must have an assembler `kind`.

```sql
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
```

---

## Divergences found while writing this schema

Writing a validator is what surfaces these — same as the `tie_types` 🚩 already recorded in
`database.md`. Each row is a place where the doc, the code and the disk do not agree. **None is
resolved here**; the schema takes the position noted and the fix belongs upstream.

| # | Artifact | The disagreement | Position taken here |
| - | -------- | ---------------- | ------------------- |
| 1 | `recon_data_report` | `database.md`'s example has `side_a`/`side_b`/`phase`/`updated_at` + `measure_coverage`; the real file has `attempts`/`matched`/`residual_days` + `created_at`/`by_entity` and none of the former | Modelled on the real file, as a **view** — every field is derivable from `recon_data.results` |
| 2 | `recon_data.about` | `recon-x01` on disk has `about: null`, but the doc's prose calls it a human string describing the recon | Nullable. A `not null` here rejects real data on day one |
| 3 | `recon_plan.source` / `counterpart` | On disk (`SS.CASH(T)`), absent from `database.md` | **Dropped.** They store the mnemonic key `file_id` exists to eliminate, and restate what `side_a`/`side_b` already say canonically. Legacy — they sit beside `_legacy_id` |
| 4 | `recon_plan.recon_id` | `plan-08` has `recon_id: null` — a planned line with no recon yet | Nullable FK. A `proposed` plan legitimately precedes its recon |
| 5 | `questions.blocks` | **Doc vs doc.** `database.md` explicitly *removed* the `gap` ref ("the pointer would dangle"); `orch-memory.md` `M-15` explicitly *relies* on it ("`questions.json` … points at gaps (`blocks[]`)"). Real `q-01` blocks on `gap-01` | `gap` allowed. `M-15`'s fold is the mechanism that answers `database.md`'s objection, and the disk agrees — so `database.md`'s removal note is the stale side |
| 6 | `questions` field names | Disk uses `text` / `answer: {}`; the doc specifies `question` / `answer: null` | Followed the doc. Cosmetic migration debt, not a shape conflict |
| 7 | `orch_state_accrued.notes_added` | `orch-memory.md` shows `"notes_added": [ 2 ]` — an array wrapping a single int | Typed as `integer`. Reading that as a real list implies a per-note structure nothing else references |
| 8 | `software_improvements` id | `database.md` says `improvement_id`; `layout.py` registers `id_field="id"` | Followed the doc (`improvement_id`), matching the `imp-` prefix row in the Reference table |
| 9 | `orch_state` / `orch_state_accrued` keying | `database.md` describes them per-session; `layout.py` stores them at `…/orch/threads/{thread}/` and `M-03` scopes them to a query **thread** | Keyed `(case_id, session_id, thread)`. Per-session, one thread's state would overwrite another's |
| 10 | `orch_submitTo_user.by_entity` | The artifact's spec carries neither `created_at` nor `by_entity`, but the "no separate audit event log" decision rests on *every* record carrying both | Added `by_entity` (always `orchestrator`). Either this, or that decision needs softening |
| 11 | `case_metadata.measures` | 2 of 30 measures (`stats.trans_count`, `stats.guest_count`, both `kind: count`) have `normal_side: null`. `database.md` states measures were checked and **do** match | Schema widened to allow `null`. The data is right — a count has no debit/credit side — so the doc's claim is what is wrong |
| 12 | `recon_data.side_a` / `side_b` | Disk has `rows` as `{start, end}` and an extra `date_column`; the doc's schema says `"rows": "9-36"` with `additionalProperties: false`. **The doc's shape rejects all 7 real recon definitions** | Modelled on the real file. The object form is also better — no range string to parse |
| 13 | `defect_class` | `database.md` calls it an enum, but also says it is the profiler's vocabulary, extended as the profiler gains classes | Typed `text`. An enum puts an `alter type` migration in the path of every class the profiler learns |
| 14 | `entity_ref` (pre-existing) | `check (value ~ 'a' \|\| 'b')` parses as `(value ~ 'a') \|\| 'b'` → text, because `~` and `\|\|` share a precedence level | Parenthesised. Verified: without it the domain fails and **every table using it fails to create** |
| 15 | `client_metadata` | Present in `database.md` B2, `layout.py` and on disk; **absent from this doc** | Added, keyed by `client_id` (client-scoped, shared across that client's cases) |
| 16 | `case_manifest` (B1) | `layout.py` registers it as a bucket-1 singleton, but every field it holds is already projected into B2 — and the real `case_metadata.json` on disk already carries `period` and `files` | **Not modelled.** Only `client_id` had no home in B2, so it moved to `case_metadata`; `period_start`/`period_end` came with it. `user_notes` dropped (no consumer) and `files[]` dropped (restates `file_profiles`) |
| 17 | `case_metadata` shape | The real file carries `period`, `files`, `created_at`, `by_entity`; `database.md`'s example has none of them | Added `period_start`/`period_end`/`created_at`/`by_entity`. `files[]` deliberately not added — it duplicates `file_profiles` and is a query, not a column |

### Still open

- **`file_profiles.columns`** — the column→measure map is `not null` here but **absent from every
real profile on disk**; the real files also use `file_name`, not `filename`, and carry an extra
`outlet`. This is `dashboard.md` `P-01` ("start here") not yet built rather than a schema error,
so the target shape is kept — but nothing validates until it exists.
- **`recon_data.side_a` / `side_b` are `not null`**, yet **3 of the 7 recons on disk have both
`null`** — `recon-006`, `recon-007` and `recon-x01`. Not one stale legacy row, then: for x01 the
cross-recon side shape (`{recon_ids, measure, days}`) is simply never populated. Making the
columns nullable would weaken a real invariant (a recon compares two sides), so the constraint
stands and those three are treated as incomplete — but at 3/7 this needs a decision, not a note.
- **`user_metadata` vs `client_metadata`** — this doc's `user_metadata(case_id, user_id)` matches
no artifact in `database.md`, `layout.py` or on disk. If it means *which system user owns this
case* it is a genuine third thing and should stay; if it was meant to be `client_metadata`, it is
now duplicated. Left alone pending that call.
