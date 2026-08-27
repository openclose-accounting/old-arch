-- 2026-08-26 — the agent-recon gate can report BLOCKED, and the column can hold it.
--
-- `recon_agent_submitto_orch_j_gate` allowed `{passed, checks}` and a `result` of
-- pass/fail/skipped/not_applicable. Two things were wrong with that, and both were
-- invisible until agent-recon ran against Postgres for the first time — which it
-- never had, because `recon_data` was empty on every Postgres case until the
-- planner existed, so no task ever reached the submission write.
--
-- 1. `agent_recon_gate` returns `errors` and `blocked_on` alongside `passed` and
--    `checks`, and `Submission.as_row` passed its result through verbatim. Against
--    `additionalProperties: false` that is a CheckViolation on EVERY submission
--    carrying a gate. `as_row` now projects onto the stored shape and folds the
--    top-level errors into the failing check, so nothing is lost — but `blocked_on`
--    is kept, hence this migration.
--
-- 2. `blocked` was not a permitted `result`. `reAct.md` §11.1 designs it as the one
--    state that is neither pass nor fail: agent-recon proposes its plan and stops,
--    and until the user answers, nothing was dispatched and nothing failed. The
--    nearest permitted value was `skipped`, which says the check was passed over
--    rather than that it is waiting on a human. In an audit product that is not a
--    rounding error, so the domain widens rather than the meaning narrowing.
--
-- NOT auto-applied. `provision_organization.py` globs `migrations/organization/*.sql`
-- only, and `001_init.sql` already carries this — a NEW organization gets it there.
-- This is the catch-up for a database provisioned before the change:
--
--     python3 backend/store/migrations/adhoc/apply.py --organization organization-dev \
--       --file backend/store/migrations/adhoc/2026-08-26_recon_gate_blocked_state.sql

begin;

alter table recon_agent_submitTo_orch
  alter column gate type jsonb;

drop domain if exists recon_agent_submitTo_orch_j_gate;

create domain recon_agent_submitTo_orch_j_gate as jsonb check (jsonb_matches_schema($json${
  "type": "object",
  "additionalProperties": false,
  "required": ["passed","checks"],
  "properties": {
    "passed": { "type": "boolean" },
    "blocked_on": { "type": "object",
                    "additionalProperties": false,
                    "required": ["ref_type","ref_id"],
                    "properties": { "ref_type": { "type": "string" },
                                    "ref_id":   { "type": "string" } } },
    "checks": { "type": "array", "items": {
                  "type": "object",
                  "additionalProperties": false,
                  "required": ["check","result"],
                  "properties": {
                    "check":  { "type": "string" },
                    "result": { "enum": ["pass","fail","skipped","not_applicable","blocked"] },
                    "note":   { "type": "string" },
                    "errors": { "type": "array", "items": { "type": "string" } } } } }
  }
}$json$, value));

alter table recon_agent_submitTo_orch
  alter column gate type recon_agent_submitTo_orch_j_gate;

commit;
