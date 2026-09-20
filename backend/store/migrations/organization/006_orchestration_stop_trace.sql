-- OpenClose orchestration controls and trace.
-- Additive only: the existing turn lease remains the ownership mechanism.

create table if not exists session_stop_requests (
  case_id       text not null references case_metadata(case_id) on delete cascade,
  session_id    session_ref not null,
  turn_id       turn_ref not null,
  requested_at  timestamptz not null,
  requested_by  text not null,
  cleared_at    timestamptz,
  primary key (case_id, session_id),
  foreign key (case_id, session_id)
    references session_metadata(case_id, session_id) on delete cascade
);

create table if not exists orch_trace (
  case_id    text not null references case_metadata(case_id) on delete cascade,
  session_id session_ref not null,
  id         bigint generated always as identity,
  created_at timestamptz not null,
  thread     turn_ref not null,
  round      integer,
  phase      text not null check (phase in
             ('observe','think','read','action','gate','dispatch','critic','emit','control')),
  by_entity  entity_ref not null,
  event      text not null,
  input      jsonb not null default '{}'::jsonb,
  output     jsonb not null default '{}'::jsonb,
  meta       jsonb not null default '{}'::jsonb,
  primary key (case_id, session_id, id),
  foreign key (case_id, session_id)
    references session_metadata(case_id, session_id) on delete cascade
);

create index if not exists orch_trace_thread_idx
  on orch_trace (case_id, session_id, thread, id);
