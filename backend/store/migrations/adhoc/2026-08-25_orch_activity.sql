-- 2026-08-25 — the live activity feed: `orch_activity_category` plus `orch_activity`.
-- Additive only (a new type, a new table); nothing existing is touched.
--
-- NOT auto-applied. `provision_organization.py` globs `migrations/organization/*.sql`
-- only, and `001_init.sql` already carries this shape — so a NEW organization gets it
-- for free. This is the catch-up for a database provisioned before the change:
--
--     python3 backend/store/migrations/adhoc/apply.py --organization <org> \
--       --file backend/store/migrations/adhoc/2026-08-25_orch_activity.sql
--
-- Idempotent — safe to run twice against the same database.

begin;

do $$ begin
  create type orch_activity_category as enum
    ('retrieve','plan','dispatch','ask','reply','think');
exception when duplicate_object then null;
end $$;

create table if not exists orch_activity (
  case_id     text                    not null,
  session_id  session_ref             not null,
  thread      turn_ref                not null,
  seq         bigint                  generated always as identity,
  created_at  timestamptz             not null,
  round       integer                 not null,
  category    orch_activity_category  not null,
  tool        text,
  description text                    not null,
  primary key (case_id, session_id, thread, seq),
  foreign key (case_id, session_id)
    references session_metadata(case_id, session_id) on delete cascade,
  constraint orch_activity_round check (round >= 1)
);

commit;
