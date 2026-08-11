-- 2026-08-11 — `orch_state_j_convergence`, `orch_state_j_fetched` and
-- `orch_state_j_synthesis` accept what the orchestrator actually writes.
--
-- Both domains were written from the spec's prose and never exercised against a real
-- round; both rejected the first `S.save` of every conversation, which is the other
-- half of why chat accepted turns and never replied (see
-- `2026-08-11_gate_manifest_shape.sql` for the first).
--
--   convergence.last_seen — the domain expected `recon_result_at` / `working_note_id`,
--   two timestamps. `findings.cursor_position` produces a PER-SOURCE cursor:
--   `recon_data.results` and `case_state_working_notes` as maps of `ref_id ->
--   source_seq`, `append_note_accrued` as a bare sequence number, and
--   `questions_answered` as a list of ids. Per record, not per clock, because a
--   timestamp cursor silently drops everything written inside the same tick.
--
--   fetched[] — the domain required `for_gap`, `resolved_at` and `value_hash` on every
--   entry. `tools_read._note_fetch` writes `{ref_type, ref_id}` and dedups by dict
--   equality, so a timestamp on each entry would make every re-read a new row and
--   defeat the ledger's only purpose. The extra fields stay DESCRIBED — a later caching
--   writer should use these names — but they are no longer required.
--
--   synthesis — `{}` is a real state: a thread that has not drafted a reply yet, which
--   is EVERY thread on its first save. A flat `required: [draft_reply, claims]` made
--   the orchestrator unable to persist state until it had already finished. Now
--   `anyOf` empty-or-complete, so "not yet" is legal and a half-written synthesis
--   still is not.
--
-- In each case the code is the artifact that runs and the prose is the one that
-- guessed. Narrowing the code to fit would have changed working behaviour to satisfy a
-- constraint nothing had ever validated.
--
-- NOT auto-applied. `provision_organization.py` globs `migrations/organization/*.sql`
-- only, and `001_init.sql` already carries both widened domains — a NEW organization
-- gets them from 001 and must not run this too. This is the catch-up for a database
-- provisioned before the change:
--
--     python3 backend/store/migrations/adhoc/apply.py --organization organization-demo \
--       --file backend/store/migrations/adhoc/2026-08-11_orch_state_domains.sql
--
-- Idempotent: each constraint is dropped by name before it is re-added. No existing row
-- needs revalidating — nothing could ever have been written through the old constraints.

begin;

alter domain orch_state_j_convergence
  drop constraint if exists orch_state_j_convergence_check;

alter domain orch_state_j_convergence
  add constraint orch_state_j_convergence_check
  check (jsonb_matches_schema($json${
  "type": "object",
  "additionalProperties": false,
  "required": ["rounds_without_new_records","last_seen"],
  "properties": {
    "rounds_without_new_records": { "type": "integer", "minimum": 0 },
    "last_seen": { "type": "object",
                   "additionalProperties": false,
                   "properties": {
                     "recon_data.results":       { "type": "object",
                                                   "additionalProperties": { "type": "integer" } },
                     "case_state_working_notes": { "type": "object",
                                                   "additionalProperties": { "type": "integer" } },
                     "append_note_accrued":      { "type": "integer", "minimum": 0 },
                     "questions_answered":       { "type": "array",
                                                   "items": { "type": "string" } } } }
  }
}$json$, value));

alter domain orch_state_j_fetched
  drop constraint if exists orch_state_j_fetched_check;

alter domain orch_state_j_fetched
  add constraint orch_state_j_fetched_check
  check (jsonb_matches_schema($json${
  "type": "array",
  "items": {
    "type": "object",
    "additionalProperties": false,
    "required": ["ref_type","ref_id"],
    "properties": {
      "ref_type":    { "type": "string" },
      "ref_id":      { "type": "string" },
      "for_gap":     { "type": ["string","null"], "pattern": "^gap-[0-9]{2}$" },
      "resolved_at": { "type": "string", "format": "date-time" },
      "value_hash":  { "type": "string" },
      "value":       { "type": ["object","array","string","number","boolean","null"] }
    }
  }
}$json$, value));

alter domain orch_state_j_synthesis
  drop constraint if exists orch_state_j_synthesis_check;

alter domain orch_state_j_synthesis
  add constraint orch_state_j_synthesis_check
  check (jsonb_matches_schema($json${
  "type": "object",
  "additionalProperties": false,
  "anyOf": [
    { "maxProperties": 0 },
    { "required": ["draft_reply","claims"] }
  ],
  "properties": {
    "draft_reply": { "type": "string" },
    "claims":      { "type": "array", "items": {
                       "type": "object",
                       "additionalProperties": false,
                       "required": ["text","evidence"],
                       "properties": {
                         "text":     { "type": "string" },
                         "evidence": { "type": "array", "items": {
                                         "type": "object",
                                         "additionalProperties": false,
                                         "required": ["ref_type","ref_id"],
                                         "properties": { "ref_type": { "type": "string" },
                                                         "ref_id":   { "type": "string" } } } } } } }
  }
}$json$, value));

commit;
