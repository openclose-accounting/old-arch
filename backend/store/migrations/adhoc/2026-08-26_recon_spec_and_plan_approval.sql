-- 2026-08-26 — two changes that go together: the tie catalogue is removed, and
-- agent-recon's plan becomes something the user approves.
--
-- 1. `recon_data.spec` — the executable spec moves ONTO the recon row.
--
--    It lived in `recon_runtime.TIE_CATALOG`, a hand-mapped Python dict of one
--    case's seven ties, which made the catalogue both the plan and the only
--    executable description of it: nothing could reconcile a recon the catalogue
--    did not already name, and every case got the same seven. On the row, a recon
--    created by anything — a planner, an agent, a person — is executable, because
--    the row carries its own instructions.
--
--    NULLABLE: a recon can be proposed before anything knows how to execute it,
--    and that state has to be expressible. A dispatch against a spec-less row
--    fails with "no executable spec", which is a visible gap; `not null` would
--    make the gap unrecordable. Existing rows are backfilled by re-running
--    `pipeline.db_runner.run_p3_for_case`, not here — the specs are per-case data
--    and this file has no access to them.
--
-- 2. `case_metadata` DROPS `catalogue_version` / `tolerance_policies` /
--    `tie_types`, and `backend/contracts/tie_catalogue/` is gone with them.
--
--    That was the OTHER tie catalogue: six abstract tie types over measure
--    prefixes, snapshotted onto every case and read by nothing. Removed rather
--    than wired up — reconciliation is not a finite list of named tie types to
--    enumerate, and a vocabulary that can only grow is not the shape of the
--    answer. The intent is a principle the agent reasons from, added later.
--
-- 3. `questions.proposal` + the `plan_approval` question kind.
--
--    agent-recon proposes the recons it intends to fire and stops; `subA_recon`
--    is code-gated on an approved plan. The proposal needs a structured home
--    because the UI renders it as a list the user acts on, and the approval has
--    to name the plan it approved rather than a paraphrase of it.
--
-- NOT auto-applied. `provision_organization.py` globs `migrations/organization/*.sql`
-- only, and `001_init.sql` already carries all of this — a NEW organization gets it
-- from 001 and must not run this too. This is the catch-up for a database
-- provisioned before the change:
--
--     python3 backend/store/migrations/adhoc/apply.py --organization organization-dev \
--       --file backend/store/migrations/adhoc/2026-08-26_recon_spec_and_plan_approval.sql

begin;

-- 1 ---------------------------------------------------------------- recon spec

-- `kind` is validated and the rest is not, deliberately. The kinds' parameters are
-- genuinely different shapes (a two-sided tie, a per-tender pairing map, a lag rule
-- with day offsets, a list of cell targets, a set of member recons), and pinning each
-- one here would put a schema migration in the path of every new kind of check the
-- system learns. The dispatcher validates what it needs and fails loudly with the
-- recon id; a domain that rejected the row instead would lose the plan as well as the
-- run.
create domain recon_data_j_spec as jsonb check (jsonb_matches_schema($json${
  "type": "object",
  "required": ["kind"],
  "properties": {
    "kind": { "enum": ["ai_simple","ai_composite_paired","per_tender","lag",
                       "internal_consistency","cross_recon"] }
  }
}$json$, value));

alter table recon_data add column spec recon_data_j_spec;


-- 2 ------------------------------------------------------- the other catalogue

alter table case_metadata
  drop column catalogue_version,
  drop column tolerance_policies,
  drop column tie_types;

drop domain if exists case_metadata_j_tolerance_policies;
drop domain if exists case_metadata_j_tie_types;


-- 3 ------------------------------------------------------------ plan approval

alter type question_kind add value if not exists 'plan_approval';

create domain questions_j_proposal as jsonb check (jsonb_matches_schema($json${
  "type": "object",
  "additionalProperties": false,
  "required": ["summary","steps"],
  "properties": {
    "summary": { "type": "string" },
    "steps": {
      "type": "array",
      "items": {
        "type": "object",
        "additionalProperties": false,
        "required": ["recon_id","why"],
        "properties": {
          "recon_id": { "type": "string" },
          "about":    { "type": ["string","null"] },
          "why":      { "type": "string" }
        }
      }
    }
  }
}$json$, value));

alter table questions add column proposal questions_j_proposal;

commit;

-- The constraint is a SEPARATE transaction: `alter type ... add value` cannot be used
-- by a statement in the same transaction that added it, and this check names the new
-- enum member.
alter table questions
  add constraint questions_proposal_kind
  check ((kind = 'plan_approval') = (proposal is not null));
