-- Catches an existing database up to `001_init.sql`'s new `cell_addrs` column
-- on `case_all_transactions` — see that file for what it's for.
begin;

create domain case_all_transactions_j_cell_addrs as jsonb check (jsonb_matches_schema($json${
  "type": "object",
  "additionalProperties": { "type": "string" }
}$json$, value));

alter table case_all_transactions
  add column cell_addrs case_all_transactions_j_cell_addrs not null default '{}'::jsonb;

commit;
