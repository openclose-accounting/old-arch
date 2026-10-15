-- 2026-08-23 — `entity_type` / `country` / `client_notes` move from `organization_metadata`
-- to `case_metadata`, and `organization_metadata` is dropped.
--
-- Why: `organization_metadata` was a singleton — one row per tenant database — which can
-- only ever describe one client. Two real manifests already contradicted that: `chua-a` is
-- `sdn_bhd`/Malaysia, `mike-a` is `individual`/United States, one project, two clients
-- (`seed_dev.py`'s `ORG_MISMATCH` was this sitting unaddressed). `backend/store/schema/organization.sql`'s own
-- "One identity table, not two" section named this exact failure mode as the condition for
-- reversing the merge. It happened, so the columns move to `case_metadata` — one row per
-- case, which is one row per client — and the now-empty `organization_metadata` (nothing
-- left in it but a singleton marker and timestamps once these three are gone) is dropped
-- outright rather than kept as a hollow table.
--
-- NULLABLE on `case_metadata`, not `not null`: unlike `name` (2026-08-11, same directory),
-- there is no single backfill value that is correct for every existing row — a case's
-- entity_type/country is a fact about that specific client, not derivable from `case_id`.
-- Existing cases get `null` (accept "not yet known", the same treatment `period_start`/
-- `period_end` already get) rather than a guessed placeholder. `client_notes` gets `'{}'`,
-- since an empty note list is a genuine value, not a guess.
--
-- NOT auto-applied. `provision_organization.py` globs `migrations/organization/*.sql` only,
-- and `001_init.sql` was regenerated from `backend/store/schema/organization.sql` to already have this shape — a
-- NEW organization never sees `organization_metadata` and never needs this file. This is the
-- catch-up for a database provisioned before the change:
--
--     python3 backend/store/migrations/adhoc/apply.py --organization organization-dev \
--       --file backend/store/migrations/adhoc/2026-08-23_case_client_identity.sql
--
-- Idempotent: `add column if not exists`, `drop table if exists`.

begin;

alter table case_metadata
  add column if not exists entity_type text,
  add column if not exists country text,
  add column if not exists client_notes text[] not null default '{}';

drop table if exists organization_metadata;

commit;
