-- 2026-09-18 — the Stop button: cooperative cancellation for an in-flight turn.
--
-- `session_stop_requests` is a presence table, not a flag column: one row means "a stop is
-- pending for this session", no row means it isn't. Scoped to `(case_id, session_id)` because
-- `worker.py` drains one turn per session at a time, so that pair is the whole unit that can
-- ever be "in flight" — the orch round loop, agent-recon's task loop, and the recon batch loops
-- all check it at their next safe boundary and unwind with a `stopped` verdict instead of
-- continuing (`run.py`'s `check_stop`, `StopRequested`).
--
-- NOT auto-applied. `provision_organization.py` globs `migrations/organization/*.sql` only,
-- and `001_init.sql` already carries this table — a NEW organization gets it there. This is the
-- catch-up for a database provisioned before the change:
--
--     python3 backend/store/migrations/adhoc/apply.py --organization organization-dev \
--       --file backend/store/migrations/adhoc/2026-09-18_session_stop_requests.sql

begin;

create table if not exists session_stop_requests (
  case_id      text          not null,
  session_id   session_ref   not null,
  requested_at timestamptz   not null,
  primary key (case_id, session_id),
  foreign key (case_id, session_id)
    references session_metadata(case_id, session_id) on delete cascade
);

commit;
