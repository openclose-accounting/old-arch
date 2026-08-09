-- ============================================================================
-- Control-plane schema  ·  Neon project "Accai"  ·  migration 001
--
-- SCOPE: which accounting users exist, and where each user's OWN Postgres
-- project lives. No case data ever lands here — that belongs in the per-user
-- projects, which hold the database.md buckets 1-6.
--
-- AUTH: Clerk owns users and sessions. This schema stores only the LINK
-- (clerk_organization_id) — never user records, passwords, or sessions.
--
-- NO RLS HERE, deliberately: only the backend connects to this database, and
-- it is trusted. RLS belongs in the per-user projects where user data lives.
-- ============================================================================


-- ----------------------------------------------------------------------------
-- users — the tenant. One row per accounting user (your paying customer).
-- NB: a user's own end-clients are NOT here; they are `client_id` inside that
--     user's project (database.md B2 `client_metadata`). Different axis.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS users (
  user_id                TEXT        PRIMARY KEY,
  name                   TEXT        NOT NULL,

  -- the join to Clerk. Nullable so a user can be provisioned before its Clerk
  -- org exists. Swapping auth providers later = repointing this one column.
  clerk_organization_id  TEXT        UNIQUE,

  status                 TEXT        NOT NULL DEFAULT 'active',
  created_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at             TIMESTAMPTZ NOT NULL DEFAULT now(),

  -- never hard-delete (database.md's own rule for session.phase); mark instead
  CONSTRAINT users_status_valid
    CHECK (status IN ('active', 'suspended', 'deleted'))
);


-- ----------------------------------------------------------------------------
-- user_databases — where a user's data actually lives. One Neon project each.
--
-- CREDENTIALS ARE NOT STORED HERE. `credential_ref` is the NAME of the secret
-- (an env var key / secret-manager id); the password itself lives in the
-- platform secret store. A dump of this table must never be enough to connect.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS user_databases (
  user_id          TEXT        PRIMARY KEY REFERENCES users(user_id) ON DELETE RESTRICT,

  neon_project_id  TEXT        NOT NULL UNIQUE,
  neon_org_id      TEXT        NOT NULL,
  region_id        TEXT        NOT NULL,
  branch_id        TEXT,

  -- non-secret connection parts, so the backend can assemble a DSN with the
  -- password pulled separately from the secret store
  host             TEXT,
  database_name    TEXT        NOT NULL DEFAULT 'neondb',
  role_name        TEXT        NOT NULL DEFAULT 'neondb_owner',
  credential_ref   TEXT        NOT NULL,

  -- which migration this user's project is on. THE point of this column:
  -- per-user isolation means every schema change fans out across N projects,
  -- and one failure leaves version skew. Skew you cannot see is skew you
  -- debug at 2am; this makes "who is behind?" a single query.
  schema_version   TEXT,

  status           TEXT        NOT NULL DEFAULT 'pending',
  provisioned_at   TIMESTAMPTZ,
  created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT user_db_status_valid
    CHECK (status IN ('pending', 'ready', 'migrating', 'failed', 'suspended'))
);


-- ----------------------------------------------------------------------------
-- provisioning_events — append-only log of onboarding / migration activity.
-- Same event-sourcing habit as database.md's append-only buckets: the log is
-- the truth, the `status` columns above are the projection.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS provisioning_events (
  seq         BIGSERIAL   PRIMARY KEY,
  user_id     TEXT        REFERENCES users(user_id),
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  event       TEXT        NOT NULL,
  detail      JSONB       NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX IF NOT EXISTS idx_provisioning_events_user
  ON provisioning_events (user_id, seq);


-- ----------------------------------------------------------------------------
-- keep updated_at honest without relying on every call site to remember
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION touch_updated_at() RETURNS trigger AS $$
BEGIN
  NEW.updated_at := now();
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_users_touch ON users;
CREATE TRIGGER trg_users_touch BEFORE UPDATE ON users
  FOR EACH ROW EXECUTE FUNCTION touch_updated_at();

DROP TRIGGER IF EXISTS trg_user_databases_touch ON user_databases;
CREATE TRIGGER trg_user_databases_touch BEFORE UPDATE ON user_databases
  FOR EACH ROW EXECUTE FUNCTION touch_updated_at();


-- ----------------------------------------------------------------------------
-- migration bookkeeping for THIS database (the control plane's own version)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS schema_migrations (
  version     TEXT        PRIMARY KEY,
  applied_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

INSERT INTO schema_migrations (version) VALUES ('001_init')
  ON CONFLICT (version) DO NOTHING;
