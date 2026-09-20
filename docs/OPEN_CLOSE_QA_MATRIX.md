# OpenClose QA Matrix

Status date: 2026-09-20

This is an evidence record for the overhaul worktree. `PASS` means the path was
executed and observed. `BLOCKED` means the required external boundary was not
available. A unit test or mock is not treated as proof of a live boundary.

## Runtime smoke matrix

| ID | Scenario | Result | Evidence |
|---|---|---|---|
| R-01 | Frontend landing page | PASS | `http://localhost:3000/` returned HTTP 200 and rendered OpenClose in the real browser. |
| R-02 | API documentation | PASS | `http://127.0.0.1:8000/docs` returned HTTP 200. |
| R-03 | Protected route while signed out | PASS | `/select-organization` redirected to `/sign-in` with the original redirect URL. |
| R-04 | Clerk sign-in/sign-up form rendering | PASS | Real browser showed both forms and development-mode Clerk UI. |
| R-05 | Successful Clerk account and OTP flow | PASS | The development Clerk flow issued a verification email, the operator entered the OTP, and the authenticated browser loaded the OpenClose landing page and case workspace. |
| R-06 | Invalid auth/browser validation | PASS | Invalid email, short password, and invalid sign-in paths were rejected by the browser/Clerk flow. |
| R-07 | API missing/forged internal authorization | PASS | Missing and incorrect internal tokens returned 401. |
| R-08 | Unknown case/session and malformed upload | PASS | Unknown resources returned 404; unsupported, empty, and mixed-invalid uploads failed safely. |
| R-09 | Clerk webhook signature validation | PASS | Invalid signature returned 400; incomplete forwarded webhook returned 422. |
| R-10 | Deterministic chat status response | PASS | Live synthetic case/session returned a code-owned status reply for “what’s done and what’s left?” without an LLM round. |
| R-11 | Narrow viewport auth states | PASS | Real browser at 375x812 rendered sign-in and sign-up; synthetic invalid email and weak password were rejected; the default viewport was restored afterward. |
| R-12 | Browser console during auth smoke | PASS with expected warning | No browser errors were observed. Clerk emitted only its expected development-key usage warning. |
| R-13 | Public Terms of Use page | PASS | Real browser rendered the versioned OpenClose terms and linked Privacy Notice without authentication. |
| R-14 | Public Privacy Notice page | PASS with launch caveat | Real browser rendered the notice; the page correctly states that the legal identity, retention, vendor, transfer, and Bahasa Malaysia details still require completion before production. |

## Import and reconciliation matrix

| ID | Scenario | Result | Evidence |
|---|---|---|---|
| I-01 | XLSX import and P1 extraction | PASS | Existing workbook fixtures and backend pipeline tests passed. |
| I-02 | CSV materialization, malformed and empty CSV | PASS | `backend/pipeline/tests/test_csv_materialization.py`; included in backend suite. |
| I-03 | PDF import through Stackifier adapter | PASS | PDF service and Stackifier process tests passed; live PDF import produced evidence and canonical rows. |
| I-04 | Mixed PDF + XLSX + CSV upload | PASS | Live multipart test created two spreadsheet jobs and one PDF job; all reached `succeeded`. |
| I-05 | PDF/spreadsheet canonical boundary | PASS | Both paths persisted evidence documents/items and reached canonical/reconciliation rows. |
| I-06 | Exact-money canonical contract | PASS | `Money`/`CanonicalRow` reject float authority; PDF canonical values preserve decimal text such as `100.10`. |
| I-07 | Relationship proposal and human approval | PASS | Unit/integration coverage and live sign-off path verified proposal/review boundaries. |
| I-08 | Deterministic matching and code gate | PASS | Reconciliation rules, gate, review, and sign-off suites passed. |
| I-09 | Residual matching and duplicate ambiguity | PASS with mock provider | Bounded agent tests cover tool mediation, duplicate refusal, strikes, retries, and gate ownership. |
| I-10 | Durable sign-off/export | PASS | Live PDF-only path reached `ready` and produced a durable sign-off result. |
| I-11 | Repeatable adversarial XLSX/PDF fixtures | PASS | `tests/fixtures/generate_qa_fixtures.py` generated a ragged, hidden-row/formula/injection XLSX and a two-page settlement PDF; both reached `imported` with `prepped=true` through the live API. |
| I-12 | Imported-document deletion | PASS | Live imported PDF deletion returned 204 and reduced both `/files` and `/documents` to zero; a queued/canceled PDF deletion also returned 204 with no orphan document; a second live case with a durable sign-off returned 409, preserving the report. The old 500 FK failure is covered by the Postgres regression test and fixed by deleting projections before the source profile. |

## Reliability and security matrix

| ID | Scenario | Result | Evidence |
|---|---|---|---|
| Q-01 | Job lease, retry, idempotency | PASS | Workflow-job tests passed; duplicate requests do not create a second completed job. |
| Q-02 | Real worker/process restart | PASS | A claimed export job with an expired lease was recovered by a separate worker process and reached `succeeded`. |
| Q-03 | Concurrent Postgres workers | PASS | Docker Engine 29.6.2 was healthy after restart. The real Postgres-backed store, routing, reconciliation, and pipeline suite ran against disposable containers; 128 tests passed, including the concurrent worker and lease/idempotency paths. |
| Q-04 | Agent raw-row/SQL boundary | PASS | Agent view tests reject unrestricted access; tools are scoped and mediated. |
| Q-05 | Model-owned arithmetic/verdict | PASS | Arithmetic, persistence, gates, verdicts, and sign-off are code-derived in tested paths. |
| Q-06 | Prompt injection in source data | PASS | `tests/fixtures/input/qa-normal-transactions.csv` contains injection text; source text is treated as data. |
| Q-07 | Cross-tenant routing | PASS | The real control-plane routing suite ran against disposable Postgres databases and passed. Organizations resolve to their own database, suspended/pending/schema-behind organizations fail closed, and credentials are resolved by reference without leaking passwords. |
| Q-08 | Partial provider/tool failure | PASS with mock provider | Provider timeout, malformed tool output, and resumable failure paths are covered by focused tests. |
| Q-09 | Concurrent LLM audit routing | PASS | Threaded regression test proves concurrent runs retain separate context-local audit sinks; the previous process-global sink race is removed. |
| Q-10 | Real OpenAI provider and tool protocol | PASS | Two bounded synthetic requests succeeded using the configured canonical endpoint/model: one completion and one function-tool call; no customer data or response content was logged. |
| Q-11 | Read-only development database schema | PASS with caveat | The configured Neon development database was reachable read-only and all required OpenClose tables were present. It intentionally contains the synthetic QA cases used by this session (`case-001` through `case-004`), including open review questions; these are test data, not production data. Explicit single-database mode intentionally has no control-plane organization rows. Additive tenant migrations are not represented in `schema_migrations`, and single-database mode bypasses schema-version routing, so multi-tenant migration fan-out remains separately unproven. |
| Q-12 | Live legal-terms acceptance schema | PARTIAL — migration applied; authenticated flow pending | Public `/legal/terms` returned 200. The operator applied `backend/store/migrations/organization/005_legal_terms_acceptance.sql` to `organization-dev`, and a read-only live-DB check now confirms both `legal_terms_acceptances` and `workflow_jobs` exist. The authenticated Clerk terms-status/acceptance path still requires a signed-in dev user. |
| Q-13 | Missing-migration readiness signal | NOT IMPLEMENTED | `/settings` reports routing metadata but does not validate required relations in explicit single-database mode. A missing legal table therefore appears only when the terms gate is called; the current mitigation is the documented migration command and the QA matrix finding. |

## Performance baseline

Measured `pipeline.rows.build_rows` in memory with deterministic synthetic
rows. This is a projection baseline, not a claim about Postgres or model
latency.

| Rows | Time | Throughput |
|---:|---:|---:|
| 100 | 0.67 ms | 150,083 rows/sec |
| 1,000 | 5.91 ms | 169,145 rows/sec |
| 5,000 | 30.14 ms | 165,894 rows/sec |
| 10,000 | 66.13 ms | 151,222 rows/sec |

The measured projection is approximately linear. The database suite now proves
Postgres correctness and concurrency behavior, but whole-case rewrite latency
and high-volume concurrent-import performance remain unmeasured.

## Local runtime note

The Docker container named `stackifier-ledger-stackifier-ledger-1` belongs to
the separate `stackifier-ledger` checkout, not this worktree or the
`stackifier-the-wrapper` reference checkout. It publishes `localhost:8000`.
OpenClose's local FastAPI process listens on `127.0.0.1:8000`, and the Next.js
server intentionally uses that loopback address to avoid the collision. Use
`http://localhost:3000` for the OpenClose browser app; do not use
`http://localhost:8000` as the OpenClose API URL.

## Fixture inventory

- Spreadsheet fixtures: `tests/fixtures/input/*.xlsx`
- Prompt-injection and settlement CSV: `tests/fixtures/input/qa-normal-transactions.csv`
- Generated adversarial fixtures: `tests/fixtures/input/qa-ragged-settlement.xlsx` and `tests/fixtures/input/qa-bank-statement.pdf`
- Fixture generator: `tests/fixtures/generate_qa_fixtures.py`
- Historical reconciliation fixtures: `tests/fixtures/cases/chua-a-2026-02/` and `tests/fixtures/cases/mike-a-2024/`
- Deterministic PDF fixtures are generated in `backend/document_import/tests/` with PyMuPDF and are isolated per test run.

## Commands and results

```text
$env:PYTHONPATH='backend;backend/services/client-api'; py -3 -m pytest backend -q -rs
                                      695 passed, 29 skipped in 110.33s
$env:PYTHONPATH='backend;backend/services/client-api'; py -3 -m pytest backend/store/tests/test_routing.py backend/store/tests/test_pg_store.py backend/store/tests/test_read_model_current.py backend/store/tests/test_recon_repo.py backend/value_recon/tests/test_phase0.py backend/pipeline/tests/test_db_runner.py -q -rs
                                      135 passed in 122.02s
$env:PYTHONPATH='backend;backend/services/client-api'; py -3 -m pytest backend/document_import/tests backend/pipeline/tests/test_csv_materialization.py backend/contracts/tests/test_evidence_contract.py -q
                                      15 passed
py -3 tests/fixtures/generate_qa_fixtures.py
                                      generated qa-ragged-settlement.xlsx and qa-bank-statement.pdf
frontend: npm run build              passed
frontend: npx tsc --noEmit           passed
frontend: npm run lint               passed, 1 existing warning
real provider smoke                  passed, one completion and one tool call
Stackifier reference pytest          108 passed
OCR pure tests                       14 passed
```

The 29 remaining skips are explicitly superseded legacy read-model tests. They
are intentionally superseded by
`test_read_model_current.py` and should be removed only after the replacement
coverage is proven against Postgres.

The first focused import command without `PYTHONPATH=backend` failed during
collection with `ModuleNotFoundError: contracts`; rerunning with the repository's
expected backend import path passed all 15 tests. This is test-runner setup debt,
not an application failure, but the command should be documented or wrapped so a
new contributor does not get a false red result.

The first full-suite attempt also exposed a test-infrastructure defect: the
control-plane routing module called `docker info` without a timeout during import,
so Docker Desktop being installed but unavailable could freeze collection. The
probe is now bounded at five seconds. After Docker was restarted, the routing
suite ran against disposable Postgres and no longer skipped.

The live imported-PDF deletion probe exposed an application defect: deleting the
profile before `case_all_transactions` violated its foreign key and returned HTTP
500. `PgStore.delete_file` now removes transaction/evidence/document projections
in one transaction, refuses files referenced by reconciliation or sign-off state
with a 409 conflict, and preserves workflow-job rows as audit history. A live
retry returned 204 and left no file or raw document.

## Release interpretation

OpenClose is usable for authenticated local runtime smoke testing and the tested
spreadsheet/PDF/reconciliation paths. Real disposable-Postgres and concurrency
proof now passes. It is not yet a complete production release sign-off because
production legal-identity details and the missing-migration readiness signal
remain open. The development database contains synthetic QA records and should
not be treated as production data.
