# Tax source-to-target audit

Scope: `tax/main` at `bb935db` to the current dirty `tax-agentic-overhaul` worktree at `b284c31`. Source-only history has one commit, `bb935db`, after common ancestor `9cf5bc0`. This checklist accounts for all 30 paths changed by that commit and the source's four pre-existing dirty paths. It is a code/contract audit, not a deployment certification.

## Source-only commit

Target paths below are relative to `tax-agentic-overhaul`; source paths have the same names unless stated otherwise.

| Source path | Disposition | Target evidence / reason |
| --- | --- | --- |
| `Makefile` | Already present | `audit` target calls the current orchestration CLI. |
| `backend/harness/agents/agent_recon.py` | Ported | Stop checks before/after calls and before tool dispatch; target numeric redaction remains. |
| `backend/harness/agents/llm_client.py` | Ported | Quota/transient distinction; SDK retries disabled; turn-scoped stop signal retained. |
| `backend/harness/agents/recon_adapter.py` | Already present | Batch tools receive the existing session; no redundant store/session parameters added to agent loops. |
| `backend/harness/agents/tests/test_agent_recon.py` | Adapted | Tests use the target's durable request rather than the source's concluded-turn signal. |
| `backend/harness/agents/tests/test_llm_client.py` | Adapted | Stop, backoff, configuration and real-SDK mock-transport proofs. |
| `backend/harness/orch/closeout.py` | Ported | Check stop after critic approval and at the shared reply-write boundary, including fallback. |
| `backend/harness/orch/gate.py` | Already present | Stop is control flow, not a computed financial verdict. Source addition here is explanatory commentary, not a new gate. |
| `backend/harness/orch/loop.py` | Ported | Check stop before/after think calls and between tools. |
| `backend/harness/orch/run.py` | Adapted | Stop targets running work and retires queued messages. Reply lookup is session-scoped because sessions reuse turn IDs. Target lease-based recovery replaces source conclude-on-reply machinery. |
| `backend/harness/orch/tests/test_entry.py` | Adapted | Durable stop, queued-turn retirement, duplicate suppression and no further model work. |
| `backend/harness/orch/trace.py` | Deliberately not copied | Raw input/output trace would regress data minimization. Target uses typed, bounded summary fields and omits exception messages. |
| `backend/harness/orch/worker.py` | Adapted | Recovery binds the request turn, observes Stop and clears its binding. Existing answered-thread detection and expired-lease recovery remain. |
| `backend/services/client-api/clientapi/routers/chat.py` | Already present | Authenticated Stop route calls the current cancellation owner; response is tested through the real route. |
| `backend/services/client-api/tests/test_routers.py` | Adapted | Actor forwarding, 401/404, and HTTP-to-file-store stop/reply tests. |
| `backend/store/json_store.py` | Ported | Uses declared `id`/`round` cursors; preserves supplied rounds and existing `seq` logs. |
| `backend/store/layout.py` | Already present | Registry declares `orch_trace`, `session_stop_requests` and cursor fields. |
| `backend/store/migrations/adhoc/2026-09-18_session_stop_requests.sql` | Deliberately not copied | Consolidated target migration `006_orchestration_stop_trace.sql` owns this table. |
| `backend/store/migrations/adhoc/2026-09-19_orch_trace.sql` | Deliberately not copied | The same target migration owns the trace table and index; duplicate ad-hoc schema owners are unnecessary. |
| `backend/store/migrations/organization/001_init.sql` | Adapted | Target additive migrations preserve its newer evidence/jobs/review schema. No database migration was executed. |
| `backend/store/tests/test_store.py` | Adapted | Registry/cursor behavior is tested against the target registry, not the source's obsolete artifact count. |
| `backend/value_recon/batches.py` | Ported | Stop checks before batch work, after model calls and before tool dispatch. |
| `frontend/app/case/[id]/actions.ts` | Already present | `stopSessionAction` uses the target API contract. Browser execution not verified. |
| `frontend/components/workspace/chat-pane.tsx` | Already present | Stop button and refresh flow exist. Browser execution not verified. |
| `frontend/lib/api/chat.ts` | Already present | `stopSession` posts to the session Stop route. |
| `notes/PRD.md` | Preserved as reference | Exact copy at `docs/reference/tax-source/notes/PRD.md`; starter-draft label retained. |
| `notes/add-orch/database-sql.md` | Deliberately not copied | Target canonical SQL is `backend/store/schema/organization.sql`, with additive stop/trace migrations. |
| `notes/add-orch/database.md` | Deliberately not copied | Source architecture note is not promoted over the current target schema and `docs/backend/overview.md`. |
| `notes/add-orch/reAct.md` | Preserved as reference | Exact copy with design-only status and linked archive dependency. |
| `notes/harness-audit-sep18.md` | Deliberately excluded | Dated source audit, not a runtime feature or current target verification. |

## Source dirty paths

| Source path | Disposition | Evidence / reason |
| --- | --- | --- |
| `CLAUDE.md` | Excluded from port | Source-local instructions; target conventions remain authoritative. |
| `backend/services/client-api/tests/test_routers.py` | Already represented | Target tests already supply case `entity_type`/`country` and exclude the removed organization-country contract. |
| `backend/value_recon/gate.py` | Already present | Target catches `NotFound` for absent transaction evidence at its end-of-run gate. |
| `pytest.ini` | Already represented | Target has backend discovery, importlib mode and backend/client-api paths. Source archive exclusions do not require copying source fixtures. |

## Common-ancestor removals

The target intentionally archives the disk pipeline runner, old orchestration pipeline tools, disk case-preparation CLI and legacy reconciliation service. Their current replacements are the database pipeline, value-reconciliation modules and durable jobs. The removed spreadsheet `env.py` is replaced by the shared config loader. Older specifications are not restored wholesale. These are architecture substitutions, not missing bank/ledger/tax functionality.

No Future Ledger code is included. The separately preserved `recon-crux.md` and its `batcherMatcherOrder.md` link dependency remain reference material.

## Unmet release boundaries

- PostgreSQL persistence, SQL constraints and JSON-schema validation are **locally verified**. The first `postgres:16` run used the existing suite's validation bypass; the latest run uses a separate `supabase/postgres:17.6.1.136` container with actual `pg_jsonschema` 0.3.3 and no bypass. Its valid/invalid object probes returned true/false. The hard-coded container-reset routing fixture remains excluded. The original stock-image container is stopped, not deleted; existing application containers are untouched.
- Paid-provider acceptance is **NOT RUN**. No current authorization for real OpenAI/Reducto calls or credential access. SDK transport tests use synthetic responses without network I/O.
- Actual Next.js-to-API Stop is **verified in the operator-requested local mode**. `OPEN_CLOSE_LOCAL_MODE=1` explicitly disables hosted sign-in for a single operator on a loopback database. With Clerk keys unset and no signed-in session, the real browser Stop button wrote one reply through the Next.js server action and API into PostgreSQL. The browser then showed the stop reply and returned to the Send state. Hosted signed-in browser behavior is not certified by this local-mode proof.
- Concurrent multi-process Stop races are not certified by the single-worker file-backed tests. Source-level review and unit success do not certify live process/database behavior.

The overall objective remains **incomplete** until its required real integration boundaries are verified safely.

Latest PostgreSQL-backed command, with `PGSTORE_TEST_DSN` scoped to the synthetic loopback container and `OPEN_CLOSE_SINGLE_DATABASE=0`:

```powershell
./.venv/Scripts/python.exe -m pytest backend -m "not acceptance" --ignore=backend/store/tests/test_routing.py -q --tb=short --durations=5
```

Stock-image result: **751 passed, 29 skipped**, exit 0, 132.16s. Latest real-schema result: **751 passed, 29 skipped**, exit 0, 89.44s, with `-x` instead of `--durations=5`. The 29 skips are superseded read-model tests. The routing module is excluded rather than represented as passing. Tenant SQL migration/constraint, parity, read-model, pipeline and reconciliation tests ran against PostgreSQL. The latest run has real JSON-schema validation. It required correcting malformed test fixtures; no production schema rule was loosened. A prior database-enabled run exposed a generator fixture's `return` instead of `yield` branch; `test_database_fixture.py` proved the failure, and `backend/store/tests/conftest.py` now correctly yields the explicitly supplied test database without running container-reset commands.

`test_stop_http_route_persists_and_cleans_up_on_postgres` drives the real HTTP route, durable stop request, turn trigger and read projection against `PgStore`; one assistant reply persists, repeated Stop does not duplicate it, and the stopped turn never calls a provider. This continuation adds that test and the fixture regression test. It performs writes only in the disposable synthetic local database. No shared/remote database mutation, paid call, commit or push occurred.

The local-only browser verification runner is `tools/verify_local_ui.py`. It preserves the real API routes and authentication checks, points tenant routing only at the disposable loopback database, disables automatic model work and blocks backend non-loopback connections. The frontend required binding to `localhost` to avoid Clerk's same-origin rewrite self-proxy error; no production middleware was changed. Browser sign-in remains for the operator to perform. Do not enter passwords in test scripts or claim the UI flow passed before it is exercised.

## Explicit local mode addition

The operator subsequently requested no sign-in for the local application. Both
servers use `OPEN_CLOSE_LOCAL_MODE=1` together with `OPEN_CLOSE_SINGLE_DATABASE=1`.
Default/unset local mode retains Clerk. Local backend configuration rejects remote
PostgreSQL `host` and `hostaddr`; frontend configuration rejects a remote API.
The internal server token remains required. One durable `local-operator` row
attributes local writes, while local settings explicitly disable hosted account
and organization management. No terms acceptance is fabricated. The switch does
not disable model/extraction providers or imply an offline privacy guarantee.

This addition changes the frontend mode/session boundary, proxy/provider shell,
core page/action callers, local settings states, backend mode validation and
actor handling. API startup now prepares orchestration imports even with the
background worker disabled; the actual browser exposed that missing startup
dependency. Configuration examples and `docs/backend/overview.md` document the
switch. Original secret files are untouched.

Latest full database-backed result: **764 passed, 29 skipped**, exit 0, 68.96s.
Frontend configuration tests: **3 passed**. TypeScript and whitespace checks pass.
Actual browser verification created a synthetic case without sign-in, opened the
workspace, clicked Stop, and opened local profile/members/organization pages.
Database checks confirmed one newly created case, one local operator, one stop
reply and zero provider calls. The earlier sign-in blocker and earlier statement
that middleware remained unchanged are superseded by this explicit local-mode
request. Paid-provider and named-container routing gates remain unverified.

## Verification and change ownership

Final safe backend command:

```powershell
./.venv/Scripts/python.exe -m pytest backend -m "not acceptance" --ignore=backend/store/tests/test_routing.py --ignore=backend/pipeline/tests/test_db_runner.py -q
```

Latest observed result: **656 passed, 108 skipped**, exit 0, 30.23s. The 108 skips include unavailable disposable-PostgreSQL tests and superseded read-model tests. The two ignored modules contain named-container reset fixtures and are not counted as passing.

Standalone commands `backend/services/p1-sheet-extractor/tests/test_pipeline.py` and `backend/services/p2a2-case-prep/tests/test_pipeline.py`, run with the target virtualenv Python, returned **39/39** and **22/22**. These are separate entry-point checks, not extra tests added to the pytest total. `git diff --check` passed. The path-accounting check matched **30/30** source-only commit paths and **4/4** dirty source paths. All four copied note hashes matched; five note/index files had zero broken relative links.

Frontend `node node_modules/typescript/bin/tsc --noEmit --incremental false` returned exit 0 without diagnostics. This is type checking, not browser verification. The durable Stop restart test uses two separate Python interpreters with network connections blocked; both observe the same single persisted assistant reply. Session-overlap tests prove that a completed `turn-001` in one session cannot suppress Stop for `turn-001` in another.

This continuation changes provider retry configuration; orchestration/agent/batch stop boundaries; queue cancellation; job identity and recovery; trace shaping; their tests; and the PDF-engine description in the overview. Its code files are `backend/harness/agents/{llm_client,agent_recon}.py`, `backend/harness/orch/{run,worker,loop,reconciliation_job,trace}.py`, and `backend/value_recon/batches.py`. Corresponding test changes are in the agents, orchestration and value-reconciliation test directories. The local audit files are not release artifacts.

Pre-existing target edits to contracts config, pipeline CLI, API landing/dependencies, case-preparation records and routing are not rewritten by this continuation. File-profile backfill, log-cursor fixes, route tests and copied source notes were already present from earlier work in this session. The source remains at `bb935db` with its original four dirty paths; the target remains at `b284c31`. No commit, push, external database mutation, credential-file inspection or paid provider call was performed.
