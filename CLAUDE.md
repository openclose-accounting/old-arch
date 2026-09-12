# Conventions

## Naming: full names, mirror the database

Never abbreviate or truncate an identifier that names a specific table/artifact — spell out
the full name, the same way `notes/add-orch/database-sql.md` names its json-schema domains
`{table_full_name}_j_{column_name}` (e.g. `case_state_working_notes_j_content`,
`recon_agent_submitTo_orch_j_gate`).

This applies to function/method names, task-tool names, and dict keys that are *about* one
specific table or artifact — a getter/setter for `case_state_working_notes` is
`get_case_state_working_notes`/`add_case_state_working_note`, not `get_working_notes`/
`add_working_note`.

**Exception — don't rename what's already established.** A pre-existing, widely-used name
(an LLM-facing tool name already documented in `reAct.md`, already referenced across many
files) stays as-is even if it doesn't fully match this pattern — retrofitting it would touch
far more than the naming, including in some cases a live database enum. This rule governs
*new* names going forward, not a mandate to rename everything already shipped. When in doubt
about whether something counts as "already established," ask before doing a wide rename.
