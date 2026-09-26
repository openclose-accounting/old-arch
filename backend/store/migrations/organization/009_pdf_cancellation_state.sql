-- Keep a canceled import distinguishable from an active import or a failed one.
-- The source remains available for a later retry; this is only the durable
-- read-model state used by the file navigator.

alter table file_profiles
  drop constraint if exists file_profiles_processing_status_check;

alter table file_profiles
  add constraint file_profiles_processing_status_check
  check (processing_status in ('uploaded', 'processing', 'imported', 'failed', 'canceled'));
