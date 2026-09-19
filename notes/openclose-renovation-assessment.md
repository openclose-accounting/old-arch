# OpenClose renovation assessment

## Keep

- P1's fidelity-preserving workbook read and deterministic value copy.
- P2A2's case-level structural artifacts.
- `rows.py` as the live transaction-row owner.
- The approved-relationship boundary.
- Deterministic matching and code-derived gates.
- Bounded residual matching and explicit human review.
- The existing Store/read-model split and audit artifacts.
- The current chat surface as the way users see progress, questions, and
  review work.

## Reduce or contain

- The tax registry should remain a compatibility vocabulary, not become a
  larger tax-calculation subsystem.
- The harness should route intent and skills, not know spreadsheet, PDF, or
  reconciliation rules.
- Stackifier should be an import skill/adapter, not a second application or
  second reconciliation engine.
- Agent tools should expose scoped rows, candidate signals, opaque comparison
  references, and review history; they should not expose unrestricted SQL or
  authoritative arithmetic.
- Legacy pipelines should be classified and isolated before deletion.

## Known janky or constrained areas

- The original extraction path can schedule work from more than one place.
- The original worker model is process-local and needs durable job state beyond
  the new turn lease.
- The legacy spreadsheet `columns` projection still uses historical Python number
  types. The canonical row projection reads source numeric text into `Decimal`.
  The legacy projection is not financial authority.
- `case_all_transactions` replacement is a whole-case read-modify-write shape;
  concurrency and large-case performance need a measured redesign.
- Date-less Phase 3 relationships are contained as `not_applicable`, not fully
  solved.
- Real-Postgres store, job, pipeline, worker, and frontend build proof now exists.
  A production tenant deployment and external model provider run remain unproven.

## Quality rule

Prefer a smaller number of durable boundaries over a larger number of agent
roles. A capability belongs in a primitive when it protects an invariant, in a
fat skill when it completes a vertical workflow, and in the thin harness only
when it is genuinely user/session orchestration.
