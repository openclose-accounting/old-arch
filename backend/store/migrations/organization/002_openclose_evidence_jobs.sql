-- OpenClose renovation: canonical evidence, durable workflow jobs, and signoff.
-- Safe additive migration. Historical table names and migration identifiers remain
-- unchanged. New organizations receive this shape from the complete ordered
-- organization-migration sequence during provisioning.

create table if not exists case_documents (
  case_id      text not null references case_metadata(case_id) on delete cascade,
  document_id  text not null,
  filename     text not null,
  source_type  text not null check (source_type in ('pdf', 'spreadsheet')),
  content_hash text not null,
  byte_size    integer not null check (byte_size > 0),
  uploaded_at  timestamptz not null,
  content      bytea not null,
  primary key (case_id, document_id)
);

create table if not exists evidence_documents (
  case_id            text not null references case_metadata(case_id) on delete cascade,
  document_id        text not null,
  source_type        text not null check (source_type in ('pdf', 'spreadsheet')),
  filename           text not null,
  content_hash       text not null,
  immutable_source   text not null,
  processing_run_id  text not null,
  status             text not null,
  metadata           jsonb not null default '{}'::jsonb,
  created_at         timestamptz not null,
  updated_at         timestamptz not null,
  by_entity          entity_ref not null,
  primary key (case_id, document_id)
);

create table if not exists evidence_items (
  case_id      text not null references case_metadata(case_id) on delete cascade,
  evidence_id  text not null,
  document_id  text not null,
  payload      jsonb not null,
  created_at   timestamptz not null,
  updated_at   timestamptz not null,
  by_entity    entity_ref not null,
  primary key (case_id, evidence_id)
);

create table if not exists canonical_rows (
  case_id      text not null references case_metadata(case_id) on delete cascade,
  row_id       text not null,
  document_id  text not null,
  payload      jsonb not null,
  created_at   timestamptz not null,
  updated_at   timestamptz not null,
  by_entity    entity_ref not null,
  primary key (case_id, row_id)
);

create table if not exists workflow_jobs (
  case_id          text not null references case_metadata(case_id) on delete cascade,
  job_id           text not null,
  kind             text not null,
  status           text not null check (status in ('queued', 'claimed', 'running', 'waiting_for_user', 'succeeded', 'retryable_failure', 'terminal_failure', 'canceled')),
  phase            text not null,
  attempt_count    integer not null default 0 check (attempt_count >= 0),
  lease_owner      text,
  lease_expires_at text,
  next_retry_at    text,
  error_code       text,
  result_reference text,
  idempotency_key  text not null,
  parameters       jsonb not null default '{}'::jsonb,
  created_at       timestamptz not null,
  updated_at       timestamptz not null,
  by_entity        entity_ref not null,
  primary key (case_id, job_id),
  unique (case_id, idempotency_key)
);

create table if not exists signoff_reports (
  case_id    text not null references case_metadata(case_id) on delete cascade,
  report_id  text not null,
  status     text not null check (status in ('ready', 'needs_review', 'blocked', 'signed')),
  payload    jsonb not null,
  created_at timestamptz not null,
  updated_at timestamptz not null,
  by_entity  entity_ref not null,
  primary key (case_id, report_id)
);
