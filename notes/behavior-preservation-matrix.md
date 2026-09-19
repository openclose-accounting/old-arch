# Behavior-preservation matrix

| Capability | Current owner | Renovation rule | Proof status |
|---|---|---|---|
| Workbook upload | `client-api/routers/files.py` | Preserve accepted spreadsheet formats and raw retention | Baseline blocked by missing `psycopg_pool` |
| P1 extraction | `services/p1-sheet-extractor` | Preserve fidelity, schema, deterministic execution, and artifacts | 37 targeted tests passed in the overhaul worktree |
| P2A2 preparation | `pipeline/db_runner.py` | Preserve structural artifacts; do not reassign transaction-row ownership | 22 targeted tests passed in the overhaul worktree |
| Canonical spreadsheet rows | `pipeline/rows.py` | Preserve source row/cell provenance; add shared contract without replacing current shape | Adapter contract and spreadsheet bridge passed |
| Relationship approval | `value_recon/phase0.py` | No unapproved relationship may run | Existing behavior retained |
| Deterministic matching | `value_recon/rules.py` | Preserve code-owned arithmetic and candidate validation | Existing behavior retained |
| Residual matching | `value_recon/batches.py` | Preserve bounded, resumable model assistance; redact numeric authority from model-visible payloads | Internal arithmetic unchanged; model view now categorical |
| Chat orchestration | `harness/orch` | Preserve user-visible progress, questions, and review events | Pre-model turn lease added; full workflow proof pending |
| Human review | `harness/orch/run.py` and frontend | Preserve explicit approval/rejection and audit history | Existing behavior retained |
| PDF/document import | New `document_import/stackifier_adapter.py` | Feed Stackifier-reviewed evidence into the shared boundary | Live deterministic PDF proof passed: 8 evidence items, 1 canonical row |
| Tax registry | `backend/contracts/registry` | Preserve historical identifiers; do not expand registry complexity | No rename performed |
