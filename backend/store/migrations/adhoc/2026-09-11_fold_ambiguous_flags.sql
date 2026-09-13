-- 2026-09-11 — fold `ambiguous_flags` into `case_state_working_notes`
-- (`notes/add-orch/flag-consolidation-plan.md`).
--
-- `ambiguous_flags` carried no cross-table references anywhere in the codebase — nothing
-- pointed at a flag by id, unlike `questions`' `q-NN` — and resolving one was a hard
-- `DELETE`, so a resolved flag left no trace. It is retired here in favor of a `flag`
-- variant on `case_state_working_notes`, which already is a case-scoped reasoning log
-- with a durable id; resolving a flag now sets `resolution` in place (row kept), the
-- one exception to that log's append-only convention (mirrors `recon_data` being the
-- one Bucket 2 exception, for the same audit-history reason).
--
-- NOT auto-applied. `provision_organization.py` globs `migrations/organization/*.sql`
-- only, and `001_init.sql` already carries this — a NEW organization gets it there.
-- This is the catch-up for a database provisioned before the change:
--
--     python3 backend/store/migrations/adhoc/apply.py --organization organization-my-organization \
--       --file backend/store/migrations/adhoc/2026-09-11_fold_ambiguous_flags.sql

begin;

alter type working_note_type add value 'flag';

-- Postgres cannot ALTER a domain's CHECK in place; recreate it, same trick
-- `2026-08-26_recon_gate_blocked_state.sql` used for `recon_agent_submitTo_orch_j_gate`.
-- `orch_findings_log` reads `note_content` directly, so it has to come down and back up
-- around the swap — its definition below is copied verbatim from `pg_get_viewdef` on the
-- live database, not retyped from `database-sql.md`, so nothing about it actually changes.
drop view if exists orch_findings_log;

alter table case_state_working_notes
  alter column note_content type jsonb;

drop domain if exists case_state_working_notes_j_content;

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
          "resolution":      { "type": ["string","null"] } } }
    ]
  }
}$json$, value));

alter table case_state_working_notes
  alter column note_content type case_state_working_notes_j_content;

create view orch_findings_log as
 WITH entries AS (
         SELECT r.case_id,
            r.created_at,
            r.by_entity,
            s.user_id AS by_user_id,
            'file_relationship.runs'::text AS source,
            'file-relationship'::ref_type AS ref_type,
            r.file_relationship_id::text AS ref_id,
            jsonb_build_object('run', r.run, 'exit', r.gate::jsonb ->> 'exit'::text, 'batches', r.batches) AS headline
           FROM file_relationship_runs r
             LEFT JOIN session_metadata s ON s.case_id = r.case_id AND s.session_id::text = r.session_id::text
          WHERE r.gate IS NOT NULL
        UNION ALL
         SELECT wn.case_id,
            wn.created_at,
            wn.by_entity,
            s.user_id,
            'case_state_working_notes'::text,
            'working-note'::ref_type,
            wn.id::text AS id,
            jsonb_build_object('note_type', wn.note_type::text, 'residual_gap', (wn.note_content::jsonb -> '-1'::integer) -> 'residual_gap'::text) AS jsonb_build_object
           FROM case_state_working_notes wn
             LEFT JOIN session_metadata s ON s.case_id = wn.case_id AND s.session_id::text = wn.session_id::text
        UNION ALL
         SELECT an.case_id,
            an.created_at,
            an.by_entity,
            s.user_id,
            'append_note_accrued'::text,
            'append-note'::ref_type,
            an.append_note_id::text AS append_note_id,
            jsonb_build_object('type', an.type::text, 'message', an.message) AS jsonb_build_object
           FROM append_note_accrued an
             LEFT JOIN session_metadata s ON s.case_id = an.case_id AND s.session_id::text = an.session_id::text
        ), seqd AS (
         SELECT entries.case_id,
            entries.created_at,
            entries.by_entity,
            entries.by_user_id,
            entries.source,
            entries.ref_type,
            entries.ref_id,
            entries.headline,
            row_number() OVER (PARTITION BY entries.case_id ORDER BY entries.created_at, entries.ref_id) AS seq
           FROM entries
        )
 SELECT case_id,
    seq,
    created_at,
    by_entity,
    by_user_id,
    source,
    ref_type,
    ref_id,
    headline,
    lag(seq) OVER (PARTITION BY case_id, ref_type, ref_id ORDER BY seq) AS restates
   FROM seqd;

drop table if exists ambiguous_flags;

commit;
