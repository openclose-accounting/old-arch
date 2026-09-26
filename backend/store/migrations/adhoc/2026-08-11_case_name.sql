-- 2026-08-11 — `case_metadata.name`: the label a human gave the case, in its own column.
--
-- Why: `POST /cases` accepts a `name` and mints `case_id` itself, and until now there was
-- nowhere to put the name — one of the two gaps the route's 501 named. The split matters
-- because `case_id` is what every Reference, turn and finding points at, so renaming a
-- client must not be able to rewrite identifiers history depends on.
--
-- `not null` with no default, in two steps, because the existing rows predate the column:
-- backfill from `case_id` (the two authored cases are hand-typed slugs that WERE serving
-- as the label — `chua-a-2026-02`, `mike-a-2024`), then tighten. A default would have made
-- the column silently optional for every future insert, which is the thing this is for.
--
-- NOT auto-applied. `provision_organization.py` globs `migrations/organization/*.sql`
-- only, and `001_init.sql` was regenerated from `backend/store/schema/organization.sql` to already carry this
-- column — a NEW organization gets it from 001 and must not run this too. This is the
-- catch-up for a database provisioned before the change:
--
--     python3 backend/store/migrations/adhoc/apply.py --organization organization-dev \
--       --file backend/store/migrations/adhoc/2026-08-11_case_name.sql
--
-- Idempotent: `add column if not exists`, and the backfill only touches nulls.

begin;

alter table case_metadata
  add column if not exists name text;

-- Only ever fills rows that predate the column. A row written after it is `not null`
-- already, so a re-run is a no-op rather than a rewrite of someone's chosen label.
update case_metadata
   set name = case_id
 where name is null;

alter table case_metadata
  alter column name set not null;

commit;
