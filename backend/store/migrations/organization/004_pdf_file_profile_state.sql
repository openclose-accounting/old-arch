-- OpenClose PDF source metadata on the existing file profile projection.
-- Additive and compatibility-safe: spreadsheet profiles keep their historical
-- P1 pointer behavior; PDF profiles use canonical evidence state instead of
-- fabricated P1 artifact references.

alter table file_profiles
  add column if not exists source_type text not null default 'spreadsheet',
  add column if not exists processing_status text not null default 'uploaded',
  add column if not exists canonical_document_id text;

alter table file_profiles
  drop constraint if exists file_profiles_source_type_check;

alter table file_profiles
  add constraint file_profiles_source_type_check
  check (source_type in ('spreadsheet', 'pdf'));

alter table file_profiles
  drop constraint if exists file_profiles_processing_status_check;

alter table file_profiles
  add constraint file_profiles_processing_status_check
  check (processing_status in ('uploaded', 'processing', 'imported', 'failed'));
