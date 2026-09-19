# OpenClose renovation status

This note records implementation status in the isolated overhaul worktree. It is
deliberately not a claim that the original `tax` checkout has been changed.

## Implemented

- Spreadsheet rows retain the legacy `columns` projection and now also persist an
  exact `canonical_columns` projection. Reconciliation reads the exact projection
  when it exists; the legacy projection remains for compatibility/display.
- PDF uploads are immutable `case_documents`, then durable `pdf_import` jobs, then
  Stackifier extraction, OpenClose `EvidenceDocument`/`EvidenceItem`/`CanonicalRow`
  records, and finally the existing `case_all_transactions` reconciliation boundary.
- PDF file profiles are first-class processed sources. They do not receive fake P1
  pointers; recon tools recognize `source_type=pdf` plus canonical processing state.
- PDF immutable `document_id` values are kept separate from the existing
  `file-NNN` reconciliation IDs required by the historical schema.
- Workflow jobs exist for spreadsheet extraction, PDF import, reconciliation,
  review, and sign-off/export. Job identity is deterministic and idempotent.
- Spreadsheet extraction is owned by `document_import.service`, so the HTTP
  route and the background worker invoke one operation instead of the worker
  importing a route module.
- JSON and Postgres stores implement job creation, leasing, stale-lease recovery,
  bounded retries, retry timestamps, terminal failures, cancellation, and result
  references.
- Review-job recovery can find or recreate its event turn after a worker restart;
  the event branch remains code-owned and does not call a model.
- Sign-off reports persist totals, unresolved evidence-backed items, gate results,
  evidence document ids, review history, and an export descriptor.
- Agent model views redact raw numeric authority and use scoped/opaque references;
  arithmetic, persistence, validation, gates, and verdicts remain code-owned.

## Compatibility decisions

- Historical table names and migration `001_init.sql` remain unchanged.
- Additive migrations `002`, `003`, and `004` introduce evidence/jobs, exact row
  projection, and PDF file-profile state.
- The old `arithmetic_done` JSON shape remains compatible for existing results. Its
  values are a legacy output projection; new calculations are performed from
  Decimal values at the canonical/reconciliation boundary. Replacing that public
  shape requires an explicit migration/product decision.
- The old manual `/extract` endpoint remains available. It uses the same durable
  extraction job and is not a second scheduler.

## Known remaining risks

- Some legacy reconciliation result fields still serialize arithmetic as floats for
  output compatibility. They remain a display and historical-result projection.
  New canonical money and gate calculations do not use them as authority.
- PDF status and evidence are visible through the API and existing file pane. A
  dedicated PDF review canvas is not yet present.
- Whole-case transaction replacement remains a performance risk for concurrent,
  high-volume imports. The durable job path prevents duplicate work, but it does
  not make concurrent case writes incremental.
- Existing deployments need migrations `002`, `003`, and `004` applied before they
  can use the new document, job, and canonical projection tables.
- The one-provider runtime uses the code-owned OpenAI endpoint/model and shared
  timeout/retry/backoff settings; alternative provider environment variables are
  not active configuration.

## Performance observation

An ad-hoc local JSON-store measurement rewrote 1,000 transaction rows five times
at 15.12–16.33 ms per rewrite (15.72 ms average) on this workstation. This is a
baseline, not a production claim: Postgres latency, workbook extraction, model
calls, and concurrent tenants were not measured here. The result supports keeping
the durable job path serialized while treating incremental transaction projection
as a future measured optimization rather than speculative infrastructure.

## Classification

- **ACTIVE:** P1, P2A2, `db_runner`, `rows.py`, `value_recon`, store/read model,
  current orchestrator, current agent-recon, review routes, canonical adapters.
- **TEST-ONLY:** fixtures and direct legacy runner tests that do not own runtime
  scheduling.
- **LEGACY:** compatibility `columns` and float-shaped `arithmetic_done`
  projections, plus the old manual extraction surface retained as a single
  compatibility endpoint.
- **ARCHIVED:** modules already under `archive/` and superseded disk-era flows.
- **UNKNOWN:** any code path not reached by the current tests or tenant deployment
  configuration.

## Verification record

Focused and full green results in this worktree include canonical contracts/jobs,
document import, sign-off, P1, row projection, agent views, agent-recon,
orchestration, value-recon, migration/schema tests, real-Postgres store tests,
and the production frontend build. The post-cleanup backend suite reports `658
passed, 29 skipped`; the skips are environment-dependent infrastructure tests,
not failures. The current read-model contract is covered by
`test_read_model_current.py`.
