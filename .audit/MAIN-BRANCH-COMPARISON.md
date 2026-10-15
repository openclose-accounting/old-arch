# `main` and `codex/tax-agentic-overhaul` comparison

**Captured:** 2026-10-14
**Base:** `origin/main` at `bb935db649d92e0b60196d75497f18430e12db3c`
**Branch:** `codex/tax-agentic-overhaul` at `ddad910`

This report inventories the Git tree difference and the existing working-tree delta. It does not reproduce source contents, local paths, credentials, client filenames, or financial data.

## Branch relationship

| Check | Result |
|---|---|
| Branch-only commits | 5 |
| `main`-only commits | 0 |
| Current branch vs `origin/codex/tax-agentic-overhaul` | Rebased locally; 6 ahead / 3 behind. Remote was not updated. |
| Direct tree diff (`origin/main` to branch HEAD) | 341 paths; 17,448 insertions and 35,973 deletions |
| Working tree | Four local tracked edits remain uncommitted: frontend API fix, dependency updates, and this report refresh. No untracked files. |

The branch was rebased onto `origin/main`; no push was performed. The remote feature branch retains its pre-rebase history.

### Branch-only commits

1. `a9eb435` — add OpenClose evidence, workflow jobs, and PDF import.
2. `de8f991` — expand orchestration, evidence, and legal flows.
3. `37a752c` — first cleanup.
4. `75fbfc6` — complete the OpenClose local overhaul, replayed after the main rebase.
5. `ddad910` — CI checks and cancellable PDF imports.

### Main-side change reconciled

- `bb935db` — orchestration trace and Stop handling.
- Stop now concludes open turns immediately, emits one stopped reply, and prevents later model work. Matching reconciliation jobs are canceled without reverting main's turn-completion contract.

## What the branch adds or changes

- **Document evidence:** typed evidence contracts, PDF import through the Stackifier adapter, spreadsheet-to-evidence projection, source locations, review/correction, and sign-off output.
- **Durable work:** queued PDF/spreadsheet/export/review jobs, leases, retries, cancellation, and API-owned worker lifecycle.
- **Reconciliation:** orchestration job recovery, trace/Stop handling, status and closeout behavior, and supporting tests.
- **Application access:** organization/API boundaries, local single-database development mode, legal pages/acceptance, and document review UI.
- **Storage:** organization schema/migrations and Postgres/JSON store support for evidence and workflow state.
- **Cleanup:** extensive removal or relocation of older design notes, specs, and legacy implementation paths; these deletions account for much of the net line reduction.
- **Synthetic QA:** generated PDF/spreadsheet fixtures and tests for document import and review.

## Existing local changes, separate from the committed branch comparison

The remaining local change removes a duplicate `stopSession` export in `frontend/lib/api/chat.ts`, found by the post-rebase TypeScript check.

## Docstring and comment pass

- Audited changed active Python production modules and the touched frontend API/state helpers. Added concise contracts to evidence types, import/provider boundaries, durable-job transitions, API routes, Store interfaces, and CLI entry points.
- Replaced session-history narration with current behavior in the orchestration gate, intent/state, API dependency, case/file routes, and frontend file API comments.
- An AST pass covered 102 changed active Python production files. It initially flagged 103 candidates; after the pass, the remaining 18 are private nested helpers or concrete Store methods whose interface contract is documented on `Store`. Trivial `to_dict`/`as_dict` serializers were left self-documenting. Unchanged archived code is outside this pass.
- Added one shared frontend file-state mapping so both file panes distinguish queued, processing, failed, canceled, and ready states. A queued or failed PDF no longer gets the “imported” message.
- The SDK transport retry test imports the installed `httpx2` package, with an `httpx` fallback.
- Expanded the existing canonical `docs/backend/overview.md` with runtime architecture, storage, queue lifecycle, agent access, provider boundaries, and environment controls; no duplicate architecture file was added.

## Verification notes

- Historical `docs/notes/QA_EVIDENCE.md` records a 2026-09-20 run; it is not current branch certification.
- Post-rebase backend CI command: 695 passed, 121 skipped in 104.94 seconds; acceptance and environment-dependent tests are excluded or skipped.
- Post-rebase frontend tests: 7 passed; ESLint and TypeScript passed after removing the duplicate export. Production build passed on Next.js 16.4.0.
- `npm ci` completed after non-breaking `npm audit fix` updates. `npm audit --omit=dev` reports 0 vulnerabilities. The full audit retains 9 high findings in development-tool dependencies; removing them requires a breaking `shadcn@1.0.0` change, which was not applied.
- A synthetic 20-page deterministic import produced 20 rows and an accepted result.
- The app accepted one generated 20-page PDF locally (HTTP 201). Its case-scoped Reducto job first received an authentication rejection; after the operator updated the local credential, one retry succeeded. Postgres records the job as `succeeded`, the document as `needs_review`, 20 canonical rows, and 127 evidence items. The generated document contains synthetic data only. No key value is stored here.
- The previously queued user PDF remains untouched; the active safe API runner disables its embedded worker.
- Post-rebase browser E2E passed against real Postgres 16 in a disposable container, using the safe runner (embedded worker disabled, provider key blanked, non-loopback egress blocked). Evidence in `screenshots/`.

## Scope limits

- This is a Git tree comparison, not a full semantic review of every changed line.
- No document contents, `.env` values, original private files, or private filenames were copied here.
- The local branch history was rewritten by rebase; the remote branch was not changed.

## PDF cancellation E2E (post-rebase)

Environment: `postgres:16` container on loopback 55441, all ten `migrations/organization`
files applied, `tools/verify_local_ui.py` on 8021, Next.js dev server on 3211 in local mode.
`pg_jsonschema` was stubbed with the same always-true function
`backend/store/tests/conftest.py` uses, because the stock image ships without that
extension. `CLIENT_API_EMBEDDED_WORKER=0` and a blank `OPENAI_API_KEY` mean no provider
call ran during this check.

| Step | Observed result |
+|---|---|
+| `POST /cases` | 201, `case-001` |
+| `POST /cases/case-001/files` (synthetic 2-page PDF) | 201, `doc-001` / `file-001` |
+| UI before cancel | Badge `queued`, group header `1 - 1 queued`, message "cancel now to prevent the worker from starting" |
| `POST /cases/case-001/files/file-001/extract/cancel` | 200, via server action `cancelCaseFileExtraction` |
| UI after cancel | Badge `canceled`, group header `1`, cancel control replaced by delete |
| `workflow_jobs` row | `status=canceled`, `phase=canceled`, `attempt_count=0`, `lease_owner=null` |
| `file_profiles.processing_status` | `canceled` |
| `case_all_transactions` | 0 rows - a canceled import persists nothing |
| Browser console errors | 0 |
| Viewports checked | 1440x900 desktop and 390x844 mobile |

`attempt_count=0` is the load-bearing row: the worker never claimed the job, so
processing cannot start. This proves the queued-cancel contract only. It does not
prove revocation of an in-flight provider request, which is why the UI states that
an in-flight request may still finish.

Screenshots: `screenshots/qa-01-pdf-queued-with-cancel.png`,
`qa-02-pdf-canceled.png`, `qa-03-mobile-canceled.png`,
`qa-04-file-pane-canceled.png`.
