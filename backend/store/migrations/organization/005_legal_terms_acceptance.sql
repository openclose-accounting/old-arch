-- Versioned legal acceptance evidence.
--
-- The tenant database is the right home: acceptance is for a particular
-- organization and a particular member acting for it. The document itself is
-- immutable application code; this table records which exact version/hash was
-- accepted and when. It deliberately does not store a client-supplied time.

create table if not exists legal_terms_acceptances (
  acceptance_id    bigint generated always as identity primary key,
  user_id          user_ref not null references users(user_id) on delete restrict,
  terms_version    text not null,
  terms_sha256     text not null,
  accepted_at      timestamptz not null default now(),
  acceptance_method text not null default 'explicit_checkbox',

  constraint legal_terms_acceptances_version_not_blank
    check (length(btrim(terms_version)) > 0),
  constraint legal_terms_acceptances_hash_shape
    check (terms_sha256 ~ '^[0-9a-f]{64}$'),
  constraint legal_terms_acceptances_method_valid
    check (acceptance_method in ('explicit_checkbox')),
  constraint legal_terms_acceptances_unique_document
    unique (user_id, terms_version, terms_sha256)
);

create index if not exists idx_legal_terms_acceptances_current
  on legal_terms_acceptances (user_id, terms_version, terms_sha256, accepted_at desc);
