# Conventions

## Naming: full names, mirror the database

Never abbreviate or truncate an identifier that names a specific table/artifact — spell out
the full name, the same way `backend/store/schema/organization.sql` names its json-schema domains
`{table_full_name}_j_{column_name}` (e.g. `case_state_working_notes_j_content`,
`recon_agent_submitTo_orch_j_gate`).

This applies to function/method names, task-tool names, and dict keys that are *about* one
specific table or artifact — a getter/setter for `case_state_working_notes` is
`get_case_state_working_notes`/`add_case_state_working_note`, not `get_working_notes`/
`add_working_note`.

**Check compatibility before renaming.** A name used by stored records, external clients, or
many parts of the code may be a compatibility contract. Before changing one, trace every
reader and writer, including database values and API requests. This rule does not prevent
clearer names for new code or safe internal renames.
