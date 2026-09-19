-- 2026-09-19 — the harness's own control-flow trace: `trace_phase` plus `orch_trace`.
-- Additive only (a new type, a new table); nothing existing is touched.
--
-- NOT auto-applied. `provision_organization.py` globs `migrations/organization/*.sql`
-- only, and `001_init.sql` already carries this shape — so a NEW organization gets it
-- for free. This is the catch-up for a database provisioned before the change:
--
--     python3 backend/store/migrations/adhoc/apply.py --organization <org> \
--       --file backend/store/migrations/adhoc/2026-09-19_orch_trace.sql
--
-- Idempotent — safe to run twice against the same database.

begin;

do $$ begin
  create type trace_phase as enum
    ('observe','think','read','action','gate','dispatch','critic','emit');
exception when duplicate_object then null;
end $$;

create table if not exists orch_trace (
  case_id    text        not null,
  session_id session_ref not null,
  id         bigint      generated always as identity,
  created_at timestamptz not null,
  thread     turn_ref    not null,
  round      integer,
  phase      trace_phase not null,
  by_entity  entity_ref  not null,
  event      text        not null,
  input      jsonb,
  output     jsonb,
  meta       jsonb,
  primary key (case_id, session_id, id),
  foreign key (case_id, session_id)
    references session_metadata(case_id, session_id) on delete cascade
);

commit;
