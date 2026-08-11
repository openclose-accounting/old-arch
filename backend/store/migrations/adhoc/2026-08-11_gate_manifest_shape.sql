-- 2026-08-11 — `orch_state_accrued_j_manifest` accepts the manifest `gate.py` builds.
--
-- Why, principally: `Manifest.as_dict()` emits FOUR keys — the three the domain
-- required plus `evidence`, the resolved references a gap cited — and the top-level
-- `additionalProperties: false` rejected the fourth outright. An all-empty manifest
-- from a conversation with no gaps yet was therefore unwritable, which is why chat
-- accepted turns and never replied: the CheckViolation landed on the first round of
-- every conversation, before any content existed to be wrong.
--
-- And secondly: the domain was written from the spec's prose and required `gap_id` /
-- `question_id`; `gate.Manifest.as_dict()` emits `gap` / `question`, plus a `why` on
-- each remaining entry and a `text` on each flag. Every branch has
-- `additionalProperties: false`, so the two shapes were mutually exclusive and the
-- orchestrator could not write its own round state — a CheckViolation on the FIRST
-- round of every conversation, which is why chat accepted turns and never replied.
--
-- The code wins here rather than the prose: `gate.render()` reads `why` and `question`
-- back out to explain a verdict, so narrowing the code to fit the domain would delete
-- the reason a gate result is legible. Still ids-plus-reason, not a copy of the plan.
--
-- NOT auto-applied. `provision_organization.py` globs `migrations/organization/*.sql`
-- only, and `001_init.sql` already carries the widened domain — a NEW organization gets
-- it from 001 and must not run this too. This is the catch-up for a database
-- provisioned before the change:
--
--     python3 backend/store/migrations/adhoc/apply.py --organization organization-demo \
--       --file backend/store/migrations/adhoc/2026-08-11_gate_manifest_shape.sql
--
-- Idempotent: the constraint is dropped by name before it is re-added.
--
-- Existing rows: there are none to revalidate. Nothing could ever have been written
-- through the old constraint by the current gate — that is the bug this fixes — so
-- `not valid` would buy nothing and the check is added validating.

begin;

-- A domain's check is altered by dropping and re-adding it; `alter domain ... drop
-- constraint` needs the constraint's name, which for an inline `check` is the one
-- Postgres generated. Named explicitly on the way back in so a future migration does
-- not have to guess it again.
alter domain orch_state_accrued_j_manifest
  drop constraint if exists orch_state_accrued_j_manifest_check;

alter domain orch_state_accrued_j_manifest
  add constraint orch_state_accrued_j_manifest_check
  check (jsonb_matches_schema($json${
  "type": "object",
  "additionalProperties": false,
  "required": ["require_user_action","remaining_require_user_action","flags"],
  "properties": {
    "evidence":            { "type": "array", "items": {
                               "type": "object",
                               "additionalProperties": false,
                               "required": ["ref_type","ref_id"],
                               "properties": { "ref_type": { "type": "string" },
                                               "ref_id":   { "type": ["string","null"] } } } },
    "require_user_action": { "type": "array", "items": {
                               "type": "object",
                               "additionalProperties": false,
                               "required": ["gap"],
                               "properties": {
                                 "gap":         { "type": "string", "pattern": "^gap-[0-9]{2}$" },
                                 "description": { "type": ["string","null"] },
                                 "question":    { "type": ["string","null"] } } } },
    "remaining_require_user_action": { "type": "array", "items": {
                               "type": "object",
                               "additionalProperties": false,
                               "required": ["gap","why"],
                               "properties": {
                                 "gap": { "type": "string", "pattern": "^gap-[0-9]{2}$" },
                                 "why": { "type": "string" } } } },
    "flags":               { "type": "array", "items": {
                               "type": "object",
                               "additionalProperties": false,
                               "required": ["ref_type","ref_id"],
                               "properties": { "ref_type": { "type": "string" },
                                               "ref_id":   { "type": ["string","null"] },
                                               "text":     { "type": ["string","null"] } } } }
  }
}$json$, value));

commit;
