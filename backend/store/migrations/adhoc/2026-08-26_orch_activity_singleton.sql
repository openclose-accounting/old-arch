-- 2026-08-26 — replaces `2026-08-25_orch_activity.sql`'s shape before anything real
-- ever depended on it: `orch_activity` moves from one row per tool call (a log,
-- `orch_activity_category` as its own enum) to ONE row per thread holding the whole
-- feed as a single jsonb array (`orch_activity_j_feed`), matching `orch_state`'s own
-- singleton-per-thread shape. Safe to drop-and-recreate — the prior migration was
-- applied minutes before this one, against no real activity data (the writing worker
-- was never restarted onto the code that used it).
--
-- NOT auto-applied — see `2026-08-25_orch_activity.sql`'s header for why. Catch-up:
--
--     python3 backend/store/migrations/adhoc/apply.py --organization <org> \
--       --file backend/store/migrations/adhoc/2026-08-26_orch_activity_singleton.sql
--
-- Idempotent — safe to run twice, and safe to run even if the 08-25 migration was
-- never applied to this database at all (a new organization gets this shape from
-- `001_init.sql` directly and never needs this file).

begin;

drop table if exists orch_activity;
drop type if exists orch_activity_category;

do $$ begin
  create domain orch_activity_j_feed as jsonb check (jsonb_matches_schema($json${
    "type": "array",
    "items": {
      "type": "object",
      "additionalProperties": false,
      "required": ["round","category","tool","description"],
      "properties": {
        "round":       { "type": "integer", "minimum": 1 },
        "category":    { "enum": ["retrieve","plan","dispatch","ask","reply","think"] },
        "tool":        { "type": ["string","null"] },
        "description": { "type": "string" }
      }
    }
  }$json$, value));
exception when duplicate_object then null;
end $$;

create table if not exists orch_activity (
  case_id    text                   not null,
  session_id session_ref            not null,
  thread     turn_ref               not null,
  created_at timestamptz            not null,
  updated_at timestamptz            not null,
  feed       orch_activity_j_feed   not null,
  primary key (case_id, session_id, thread),
  foreign key (case_id, session_id)
    references session_metadata(case_id, session_id) on delete cascade,
  foreign key (case_id, session_id, thread)
    references turns(case_id, session_id, turn_id)
);

commit;
