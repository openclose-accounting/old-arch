-- 2026-09-18 — `file_relationship_runs.params_hash` (`notes/PRD.md` `REL-2`, `GAT-3`, `V-14`).
--
-- The end-of-run gate's "params unchanged since the run opened" check had nothing to compare
-- against, so it compared the params with themselves and could never fail. `run_rules` now
-- stores `sha256(params)` on the run when it opens it; the gate recomputes and compares.
--
-- Nullable on purpose: runs opened before this column existed have no stored hash, and the
-- gate says so in its note rather than inventing one.
--
-- NOT auto-applied. `001_init.sql` already carries the column for a new organization; this is
-- the catch-up for a database provisioned before the change:
--
--     python3 backend/store/migrations/adhoc/apply.py --organization organization-dev \
--       --file backend/store/migrations/adhoc/2026-09-18_run_params_hash.sql

begin;

alter table file_relationship_runs add column if not exists params_hash text;

commit;
