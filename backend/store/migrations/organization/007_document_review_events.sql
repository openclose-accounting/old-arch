-- OpenClose document review history.
-- The source PDF and extracted evidence remain immutable. This table records
-- human decisions and corrections applied to the current canonical projection.

create table if not exists document_review_events (
  case_id          text not null references case_metadata(case_id) on delete cascade,
  event_id         text not null,
  document_id      text not null,
  row_id           text not null,
  action           text not null check (action in ('accept', 'reject', 'correct', 'defer')),
  reviewer_id      user_ref not null references users(user_id),
  reason           text not null,
  source_version   integer not null check (source_version >= 0),
  idempotency_key  text not null,
  field_name       text,
  evidence_id      text,
  before_value     jsonb,
  after_value      jsonb,
  created_at       timestamptz not null,
  by_entity        entity_ref not null default 'human',
  by_user_id       user_ref not null references users(user_id),
  primary key (case_id, event_id),
  unique (case_id, idempotency_key),
  constraint document_review_events_human_actor
    check (by_entity = 'human' and by_user_id = reviewer_id)
);

create index if not exists document_review_events_row_idx
  on document_review_events (case_id, document_id, row_id, created_at);
