-- 2026-09-17 — the question relay (`reAct.md` § 10.5, `R-125`–`R-136`).
--
-- Agent-recon can raise a question it cannot answer; the orch authors the questions and asks
-- them one at a time; the answered set goes back raw. Three schema changes:
--
--   1. `working_note_type` gains `question_request` — the raise itself (`R-126`).
--   2. `case_state_working_notes_j_content` gains a fourth variant for that note's shape.
--   3. `questions.raised_by` — which raise a question was assembled from, and therefore what
--      identifies an assembled SET: rows minted by one `ask_user` call share one value
--      (`R-128`, `R-135`). Null when the orch asked on its own account.
--
-- NOT auto-applied. `provision_organization.py` globs `migrations/organization/*.sql` only,
-- and `001_init.sql` already carries all of this — a NEW organization gets it there. This is
-- the catch-up for a database provisioned before the change:
--
--     python3 backend/store/migrations/adhoc/apply.py --organization organization-dev \
--       --file backend/store/migrations/adhoc/2026-09-17_question_relay.sql

begin;

alter type working_note_type add value if not exists 'question_request';

-- Postgres cannot ALTER a domain's CHECK in place; recreate it, the same trick
-- `2026-09-11_fold_ambiguous_flags.sql` used for this very domain. `orch_findings_log` reads
-- `note_content` directly, so it has to come down and back up around the swap — the definition
-- restored below is copied verbatim from that migration (itself taken from `pg_get_viewdef` on
-- the live database), so nothing about the view actually changes.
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

-- Nullable with no default: an existing question was not assembled from a raise, and NULL is
-- exactly that statement. `[]` would claim it was assembled from an empty set of raises.
alter table questions
  add column if not exists raised_by j_reference_list;

commit;
