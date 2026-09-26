-- 2026-08-11 — the case period becomes OPTIONAL: `case_metadata.period_start` /
-- `period_end` drop `not null`, and a new `case_metadata_period_pair` check keeps them
-- both-or-neither.
--
-- Why: the period was collected at case creation because the column demanded it, not
-- because the opener knew it. `case_prep.dims` consults the bounds ONLY to break date
-- ambiguities it cannot break alone (`1/2/2026` d/m/Y vs m/d/Y, `Feb-25` day-25 vs
-- Feb-2025); without them it takes the documented default and flags the record. So the
-- requirement was buying a guess. `/case/new` no longer asks.
--
-- Both-or-neither rather than two independent nullables: half a range bounds nothing, and
-- `extract_dims` reads `start` and `end` together or not at all.
--
-- NOT auto-applied. `provision_organization.py` globs `migrations/organization/*.sql`
-- only, and `001_init.sql` was regenerated from `backend/store/schema/organization.sql` to already have this
-- shape — so a NEW organization gets it from 001 and must not run this too. This is the
-- catch-up for a database provisioned before the change:
--
--     python3 backend/store/migrations/adhoc/apply.py --organization organization-dev \
--       --file backend/store/migrations/adhoc/2026-08-11_case_period_optional.sql
--
-- Idempotent. `drop not null` on an already-nullable column is a no-op in Postgres, and
-- the check is dropped before it is added.

begin;

alter table case_metadata
  alter column period_start drop not null,
  alter column period_end   drop not null;

-- Added by name so a re-run replaces rather than duplicates. Existing rows all carry a
-- full period (the column was `not null` until now), so this validates immediately.
alter table case_metadata
  drop constraint if exists case_metadata_period_pair;

alter table case_metadata
  add constraint case_metadata_period_pair
  check ((period_start is null) = (period_end is null));

commit;
