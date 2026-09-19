# OpenClose path classification

This is a conservative classification for the renovation worktree. A path is
not removed merely because it is old; removal requires import, runtime, test,
and migration proof.

## ACTIVE

- `backend/services/p1-sheet-extractor/` — workbook fidelity, schema proposal,
  deterministic execution, and cleaning.
- `backend/services/p2a2-case-prep/` — case-level structural preparation.
- `backend/pipeline/db_runner.py` — database-backed extraction orchestration.
- `backend/pipeline/rows.py` — current owner of live transaction-row creation.
- `backend/value_recon/` — relationship approval, deterministic matching,
  residual batches, and code gates.
- `backend/harness/orch/` — chat turn routing, worker pickup, orchestration,
  questions, and review events.
- `backend/harness/agents/agent_recon.py` — current relationship/reconciliation
  agent entry point.
- `backend/store/` — artifact registry, JSON/Postgres stores, and read model.
- `backend/services/client-api/` — tenant-scoped API boundary.
- `frontend/` — case workspace, upload, chat, and review UI.
- `backend/contracts/evidence.py` — new shared canonical evidence/workflow
  primitives.
- `backend/document_import/` — new spreadsheet projection and Stackifier
  adapter boundary.

## TEST-ONLY OR PROOF SUPPORT

- `backend/services/p1-sheet-extractor/tests/` — targeted P1 proof fixtures.
- `backend/services/p2a2-case-prep/tests/` — targeted P2A2 proof fixtures.
- `backend/document_import/tests/` — canonical contract and live deterministic
  Stackifier adapter proof.
- `backend/harness/agents/tests/test_agent_views.py` — agent/accountant view
  boundary proof.
- `backend/harness/orch/tests/test_turn_lease.py` — dependency-light lease proof.

## LEGACY OR COMPATIBILITY-BOUND

- `backend/pipeline/stages.py` — pure P1/P2A2 calls used by `db_runner.py`.
- `archive/backend/orch-tools-pipeline/` — preserved source and tests for the
  removed, un-wired pipeline tool surface.
- `archive/backend/agents-legacy-v1/` — retained compatibility code; not part
  of the new agent boundary.
- `backend/contracts/registry/tax-1.0.json` — historical tax-shaped registry
  identifier retained for persisted case compatibility.
- `case_mode = 'tax'` and related persisted values — compatibility identifiers,
  not user-facing branding.

## ARCHIVED

- `archive/` — historical implementations and design captures.
- `archive/backend/p3-reconciliation-legacy/` — former P3 profiler/verifier
  surface and its dedicated tests; no active callers remain.
- `archive/backend/orch-tools-pipeline/` — former optional disk-pipeline tool
  and tests; no active callers remain.
- `archive/backend/pipeline-disk-runner/` — former directory-backed orchestration
  wrapper; its only live dependencies were extracted to `pipeline/stages.py`.
- `docs/` sections explicitly marked archived or superseded.
- historical per-case artifact directories referenced by compatibility readers.

## UNKNOWN / NEEDS PROOF BEFORE CHANGE

- Any code reachable only through old CLI entry points but not covered by the
  current import graph.
- Any migration or read-model path that still needs the historical tax registry
  name.
- Whether production deployments still invoke the legacy runner directly.

## Cleanup rule

Cleanup decisions use import-graph and command-entrypoint evidence. The
archived pipeline tool had no non-test callers; its dedicated tests move with
it so the historical behavior remains recoverable without keeping the dead
surface in the active harness.
