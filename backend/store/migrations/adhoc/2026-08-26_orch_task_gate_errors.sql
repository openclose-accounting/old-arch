-- 2026-08-26 — `orch_state.tasks[].gate_errors` is storable.
--
-- `Task` has carried `gate_errors` since it was written, and `OrchState.as_dict`
-- serialises tasks with `asdict()`, which includes every field. So the key was
-- always in the payload — but `orch_state_j_tasks` declares
-- `additionalProperties: false` and never listed it, which makes any state with a
-- task in it a CheckViolation.
--
-- It went unnoticed because no task had ever existed on a Postgres case. Until the
-- planner, `recon_data` was empty on every database-backed case, so `assign_task`
-- could not be called (it required at least one recon_id), so `tasks` was always
-- `[]` and the item schema was never evaluated. The first real orch turn on
-- case-003 hit it at the end of round one.
--
-- NOT auto-applied — `001_init.sql` carries it for new organizations. Catch-up:
--
--     python3 backend/store/migrations/adhoc/apply.py --organization organization-dev \
--       --file backend/store/migrations/adhoc/2026-08-26_orch_task_gate_errors.sql

begin;

alter table orch_state alter column tasks type jsonb;

drop domain if exists orch_state_j_tasks;

create domain orch_state_j_tasks as jsonb check (jsonb_matches_schema($json${
  "type": "array",
  "items": {
    "type": "object",
    "additionalProperties": false,
    "required": ["id","gap_id","round","entity","recon_ids","dispatch","status"],
    "properties": {
      "id":        { "type": "string", "pattern": "^task-[0-9]{3}$" },
      "gap_id":    { "type": "string", "pattern": "^gap-[0-9]{2}$" },
      "round":     { "type": "integer", "minimum": 1 },
      "entity":    { "type": "string" },
      "recon_ids": { "type": "array", "items": {
                       "type": "object",
                       "additionalProperties": false,
                       "required": ["ref_type","ref_id"],
                       "properties": { "ref_type": { "const": "recon" },
                                       "ref_id":   { "type": "string" } } } },
      "dispatch":  { "type": "string" },
      "status":    { "enum": ["queued","dispatched","returned","failed"] },
      "gate_errors": { "type": "array", "items": { "type": "string" } }
    }
  }
}$json$, value));

alter table orch_state alter column tasks type orch_state_j_tasks;

commit;
