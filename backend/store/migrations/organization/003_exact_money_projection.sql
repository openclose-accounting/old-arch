-- Additive compatibility migration for existing tenant databases.
alter table case_all_transactions
  add column if not exists canonical_columns case_all_transactions_j_columns
  not null default '{}'::jsonb;
