-- 2026-08-11 — `questions_j_answer` records WHICH TURN answered a question.
--
-- One change only: admit `turn_id`. `run.trigger` records the turn that supplied an
-- answer — the sole link between a `questions` row and the conversation that resolved
-- it — and `additionalProperties: false` was rejecting it. The same write also omitted
-- `answered_at` and `by_entity`, both required, so the `answer` intent could never have
-- succeeded against Postgres at all; those two are now supplied by the caller.
--
-- What this deliberately does NOT do is permit `{}`. An unanswered question carries
-- NULL: the column is nullable and `questions_answer_status` reads
-- `(status = 'answered') = (answer is not null)`, so an empty object would satisfy
-- "is not null" while holding no answer — the exact drift that constraint prevents.
-- `tools_action.ask_user` writes None, which is the fix on that side; an earlier
-- attempt to widen this domain instead was wrong and is not in this file.
--
-- NOT auto-applied. `provision_organization.py` globs `migrations/organization/*.sql`
-- only, and `001_init.sql` already carries this domain — a NEW organization gets it
-- from 001 and must not run this too. This is the catch-up for a database provisioned
-- before the change:
--
--     python3 backend/store/migrations/adhoc/apply.py --organization organization-demo \
--       --file backend/store/migrations/adhoc/2026-08-11_questions_answer_shape.sql
--
-- Idempotent: the constraint is dropped by name before it is re-added. Widening only
-- (one optional property), so every existing row still validates.

begin;

alter domain questions_j_answer
  drop constraint if exists questions_j_answer_check;

alter domain questions_j_answer
  add constraint questions_j_answer_check
  check (jsonb_matches_schema($json${
  "type": "object",
  "additionalProperties": false,
  "required": ["text","answered_at","by_entity"],
  "properties": {
    "text":        { "type": "string" },
    "answered_at": { "type": "string", "format": "date-time" },
    "by_entity":   { "type": "string" },
    "by_user_id":  { "type": ["string","null"], "pattern": "^usr-[0-9]{3}$" },
    "turn_id":     { "type": "string", "pattern": "^turn-[0-9]{3}$" }
  }
}$json$, value));

commit;
