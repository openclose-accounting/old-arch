-- 2026-08-11 — `user_id` moves onto `session_metadata`; the eight tables that carry a
-- `session_id` drop their own `by_user_id`. Every other table keeps it: with no session
-- to resolve through, the column is the only record of which user made the change.
--
-- NOT auto-applied. `provision_organization.py` globs `migrations/organization/*.sql`
-- only, and `001_init.sql` was regenerated from `backend/store/schema/organization.sql` to already have this
-- shape — so a NEW organization gets it from 001 and must not run this too. This is the
-- catch-up for a database provisioned before the change:
--
--     python3 backend/store/migrations/adhoc/apply.py --organization organization-dev \
--       --file backend/store/migrations/adhoc/2026-08-11_session_user_id.sql
--
-- Idempotent, and the two views go first because both read `by_user_id` off the columns
-- being dropped.

begin;

drop view if exists audit_trail;
drop view if exists orch_findings_log;

-- 1 — the new home. Nullable: a harness-created session has nobody at the keyboard.
alter table session_metadata
  add column if not exists user_id user_ref references users(user_id);

-- 2 — the per-row copies, and the constraints that tied them to `by_entity`.

alter table turns
  drop constraint if exists turns_by_entity_actor,
  drop column if exists by_user_id;

alter table recon_agent_submitTo_orch
  drop constraint if exists recon_agent_submitTo_orch_by_entity_actor,
  drop column if exists by_user_id;

alter table llm_calls
  drop constraint if exists llm_calls_by_entity_actor,
  drop column if exists by_user_id;

alter table software_improvements
  drop constraint if exists software_improvements_by_entity_actor,
  drop column if exists by_user_id;

alter table questions
  drop constraint if exists questions_by_entity_actor,
  drop column if exists by_user_id;

alter table case_state_working_notes
  drop constraint if exists case_state_working_notes_by_entity_actor,
  drop column if exists by_user_id;

alter table append_note_accrued
  drop constraint if exists append_note_accrued_by_entity_actor,
  drop column if exists by_user_id;

alter table recon_data_results
  drop constraint if exists recon_data_results_by_entity_actor,
  drop column if exists by_user_id;


-- 3 — the views, verbatim from the regenerated 001_init.sql.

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

commit;
