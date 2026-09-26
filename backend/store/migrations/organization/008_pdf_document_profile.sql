-- OpenClose PDF intake classification.
-- Existing PDF profiles remain valid with a null value; new uploads record
-- the explicit Stackifier extraction profile used by their durable job.

alter table file_profiles
  add column if not exists document_profile text;

alter table file_profiles
  drop constraint if exists file_profiles_document_profile_check;

alter table file_profiles
  add constraint file_profiles_document_profile_check
  check (document_profile is null or document_profile in ('bank_statement', 'invoice'));
