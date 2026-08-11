-- 2026-08-11 — `recon_results_j_gate` accepts the gate record `_gate_detail` builds.
--
-- Why: a reconciliation that MATCHED could not store its result. `recon_runtime.
-- _gate_detail` emits `gate_function` at the top level and `description` /
-- `verdict_checked` / `required_fields` on each check; the domain listed none of them
-- and set `additionalProperties: false` on both levels. So the gate object produced by
-- a SUCCESSFUL run was rejected outright — recon-001 tied 28/28 days at 8637.45 and the
-- row still failed to insert.
--
-- Widened rather than trimming the producer: these fields are the audit trail. Which
-- function gated the outcome, which verdict was checked, and which fields that verdict
-- required are the reason a result can be trusted later; dropping them to satisfy the
-- schema would keep the row and throw away its justification.
--
-- Paired with a code fix in `recon_adapter`: the no-gate fallback was
-- `{"exit": "accepted", "checks": []}`, which violates `recon_results_not_gated`
-- (`(exit = 'not_gated') = (checks is empty)`) by construction. It is now `not_gated`,
-- which is both valid and true — nothing gated an outcome that carries no gate.
--
-- NOT auto-applied. `provision_organization.py` globs `migrations/organization/*.sql`
-- only, and `001_init.sql` already carries the widened domain — a NEW organization gets
-- it from 001 and must not run this too. Catch-up for a database provisioned earlier:
--
--     python3 backend/store/migrations/adhoc/apply.py --organization organization-demo \
--       --file backend/store/migrations/adhoc/2026-08-11_recon_gate_shape.sql
--
-- Idempotent, and widening only: every existing row still validates.

begin;

alter domain recon_results_j_gate
  drop constraint if exists recon_results_j_gate_check;

alter domain recon_results_j_gate
  add constraint recon_results_j_gate_check
  check (jsonb_matches_schema($json${
  "type": "object",
  "additionalProperties": false,
  "required": ["exit","checks"],
  "properties": {
    "gate_function": { "type": "string" },
    "exit":      { "enum": ["accepted","forced_invalid_outcome","parked",
                            "forced_budget_exhausted","turn_cap_budget_exhausted",
                            "not_gated"] },
    "exit_code": { "type": ["integer","null"], "minimum": 1, "maximum": 5 },
    "note":      { "type": "string" },
    "checks":    { "type": "array", "items": {
                     "type": "object",
                     "additionalProperties": false,
                     "required": ["check","result"],
                     "properties": {
                       "check":           { "type": "string" },
                       "result":          { "enum": ["pass","fail","skipped","not_applicable"] },
                       "description":     { "type": "string" },
                       "verdict_checked": { "type": "string" },
                       "required_fields": { "type": "array", "items": { "type": "string" } },
                       "note":            { "type": "string" },
                       "errors":          { "type": "array", "items": { "type": "string" } } } } }
  }
}$json$, value));

commit;
