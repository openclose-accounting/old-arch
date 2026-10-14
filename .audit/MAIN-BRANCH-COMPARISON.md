# `main` and `codex/tax-agentic-overhaul` comparison

**Captured:** 2026-10-14  
**Base:** `origin/main` at `bb935db649d92e0b60196d75497f18430e12db3c`  
**Branch:** `codex/tax-agentic-overhaul` at `b284c3164de6a225606c15447337ec180fbeed62`  
**Common ancestor:** `9cf5bc0282ba279c6bb8747cf00dd373725e23d7`

This report inventories the Git tree difference and the existing working-tree delta. It does not reproduce source contents, local paths, credentials, client filenames, or financial data.

## Branch relationship

| Check | Result |
|---|---|
| Branch-only commits | 3 |
| `main`-only commits | 1 |
| Current branch vs `origin/codex/tax-agentic-overhaul` | Equal; 0 ahead / 0 behind |
| Direct tree diff (`origin/main` to branch HEAD) | 320 paths: 69 added, 72 deleted, 167 modified, 12 renamed; 11,606 insertions and 43,173 deletions |
| Existing local worktree delta after this task's audit/fix | 95 tracked files modified; 17 untracked files; none staged |

Remote branch refs were fetched. The dirty working tree was not merged or rebased.

### Branch-only commits

1. `e6f532a` — add OpenClose evidence, workflow jobs, and PDF import.
2. `0eeb8a5` — expand orchestration, evidence, and legal flows.
3. `b284c31` — cleanup and migration integration.

### `main`-only commit

- `bb935db` — orchestration trace and Stop handling.
- The branch has its own trace/Stop changes, but the histories differ. This report does not merge or assert semantic equivalence; compare the implementation before landing.

## What the branch adds or changes

- **Document evidence:** typed evidence contracts, PDF import through the Stackifier adapter, spreadsheet-to-evidence projection, source locations, review/correction, and sign-off output.
- **Durable work:** queued PDF/spreadsheet/export/review jobs, leases, retries, cancellation, and API-owned worker lifecycle.
- **Reconciliation:** orchestration job recovery, trace/Stop handling, status and closeout behavior, and supporting tests.
- **Application access:** organization/API boundaries, local single-database development mode, legal pages/acceptance, and document review UI.
- **Storage:** organization schema/migrations and Postgres/JSON store support for evidence and workflow state.
- **Cleanup:** extensive removal or relocation of older design notes, specs, and legacy implementation paths; these deletions account for much of the net line reduction.
- **Synthetic QA:** generated PDF/spreadsheet fixtures and tests for document import and review.

## Main-side change to reconcile

The `main`-only trace/Stop commit changes orchestration behavior, its API/store paths, migrations, tests, and documentation. The branch contains related files with different content. Do not assume the branch is current with `main` solely because both have trace/Stop code.

## Existing local changes, separate from the committed branch comparison

The working tree contains changes across orchestration, API/local mode, stores, value reconciliation, frontend authentication/settings, docs, tests, `.audit/`, and local verification tooling. Much of this work predated this task; the documentation/status corrections and retry-test import fix are the new edits. No commit, merge, rebase, or stage operation was performed.

## Docstring and comment pass

- Audited changed active Python production modules and the touched frontend API/state helpers. Added concise contracts to evidence types, import/provider boundaries, durable-job transitions, API routes, Store interfaces, and CLI entry points.
- Replaced session-history narration with current behavior in the orchestration gate, intent/state, API dependency, case/file routes, and frontend file API comments.
- An AST pass covered 102 changed active Python production files. It initially flagged 103 candidates; after the pass, the remaining 18 are private nested helpers or concrete Store methods whose interface contract is documented on `Store`. Trivial `to_dict`/`as_dict` serializers were left self-documenting. Unchanged archived code is outside this pass.
- Added one shared frontend file-state mapping so both file panes distinguish queued, processing, failed, canceled, and ready states. A queued or failed PDF no longer gets the “imported” message.
- Replaced a missing `httpx2` import in the retry test with the installed `httpx` SDK.
- Expanded the existing canonical `docs/backend/overview.md` with runtime architecture, storage, queue lifecycle, agent access, provider boundaries, and environment controls; no duplicate architecture file was added.

## Verification notes

- Historical `docs/notes/QA_EVIDENCE.md` records a 2026-09-20 run; it is not current branch certification.
- Full backend suite (excluding `backend/store/tests/test_routing.py`, which resets a hard-coded test container): 764 passed, 29 skipped in 343.50 seconds.
- Frontend TypeScript check and ESLint passed. `node --conditions=react-server --test tests/*.test.mjs`: 7 passed, including queued, processing, failed, canceled, ready, and local-mode states.
- A synthetic 20-page deterministic import produced 20 rows and an accepted result.
- The app accepted one generated 20-page PDF locally (HTTP 201). Its case-scoped Reducto job first received an authentication rejection; after the operator updated the local credential, one retry succeeded. Postgres records the job as `succeeded`, the document as `needs_review`, 20 canonical rows, and 127 evidence items. The generated document contains synthetic data only. No key value is stored here.
- The previously queued user PDF remains untouched and queued because the active safe API runner disables its embedded worker.

## Scope limits

- This is a Git tree comparison, not a full semantic review of every changed line.
- No document contents, `.env` values, original private files, or private filenames were copied here.
- Branch and remote history remain unchanged by this report.
