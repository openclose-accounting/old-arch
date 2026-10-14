# Product and data flow

This repository contains a document-import and reconciliation workbench. It reads spreadsheet and PDF source files, stores source evidence and extracted records, allows some records to be reviewed, and helps compare related records. It does **not** create journal entries, post to a general ledger, produce financial statements, or file tax returns.

This guide is the main source for the product’s current behavior and architecture. The code is authoritative when it differs from this guide. [Lessons and case observations](../notes/LESSONS.md) are kept in one file. Runtime-required legal text and the database schema source remain separate because the application and migration generator consume those exact files.

## What the app does

```mermaid
flowchart LR
  classDef client fill:#2d3748,stroke:#1a202c,color:#fff,stroke-width:2px
  classDef serve fill:#dbeafe,stroke:#2563eb,color:#1e3a5f,stroke-width:2px
  classDef orch fill:#e0e7ff,stroke:#4f46e5,color:#312e81,stroke-width:2px
  classDef sec fill:#f3e8ff,stroke:#9333ea,color:#581c87,stroke-width:2px
  classDef data fill:#ffedd5,stroke:#ea580c,color:#7c2d12,stroke-width:2px
  classDef ext fill:#fef3c7,stroke:#d97706,color:#92400e,stroke-width:2px
  classDef decision fill:#fef9c3,stroke:#ca8a04,color:#713f12,stroke-width:2px

  USER(["Operator<br/><i>local browser</i>"]):::client
  NEXT["Next.js server<br/><i>server components + actions</i>"]:::serve
  API["FastAPI client API<br/><i>internal token + case scope</i>"]:::serve
  DB[("Tenant PostgreSQL<br/><i>originals + jobs + evidence + review</i>")]:::data
  WORKER["Workflow worker<br/><i>claims durable jobs</i>"]:::orch
  STACK["Stackifier adapter<br/><i>PDF processing + evidence mapping</i>"]:::orch
  ENGINE{"PDF engine<br/><i>deterministic or Reducto</i>"}:::decision
  LOCAL["Deterministic extractor<br/><i>local processing</i>"]:::orch
  REDUCTO{{"Reducto<br/><i>external PDF provider</i>"}}:::ext
  REVIEW["Document review<br/><i>source pages + human decisions</i>"]:::client
  AGENT["Orchestrator agent<br/><i>model call + mediated tool loop</i>"]:::orch
  TOOLS["Case-scoped tools<br/><i>profiles + prepared rows</i>"]:::sec
  FILTER["Agent view filter<br/><i>numeric authority marked code-only</i>"]:::sec
  OPENAI{{"OpenAI-compatible model<br/><i>external when configured</i>"}}:::ext

  USER --> NEXT --> API
  API -->|"1 · store source + queue job"| DB
  DB -->|"2 · claim job + read source"| WORKER
  WORKER --> STACK --> ENGINE
  ENGINE -->|"deterministic"| LOCAL
  ENGINE -->|"Reducto"| REDUCTO
  LOCAL --> STACK
  REDUCTO --> STACK
  STACK -->|"3 · persist evidence + rows"| DB
  DB --> REVIEW --> NEXT
  WORKER --> AGENT
  AGENT --> TOOLS --> DB
  DB -->|"selected records"| TOOLS
  TOOLS --> FILTER --> OPENAI
  OPENAI --> AGENT
```

The browser talks to Next.js; Next.js adds the server-only internal token and case context before calling FastAPI ([API client](../../frontend/lib/api/client.ts#L23-L38), [backend guard](../../backend/services/client-api/clientapi/deps.py#L171-L203)). The upload route stores the original and queues work ([file route](../../backend/services/client-api/clientapi/routers/files.py#L206-L245)). The worker claims each durable job; the selected PDF engine is stored with that job ([worker](../../backend/harness/orch/worker.py#L162-L205)). A single PDF is one job, even when it has many pages. The reconciliation agent uses mediated, case-scoped tools rather than connecting to PostgreSQL directly.

The spreadsheet importer reads actual cell values and formulas. A model helps identify tables, headers, and row structure; ordinary code maps the selected cells into extracted records. Large sheets use a bounded sample to keep the model request within a size limit. The model does not directly edit the uploaded workbook or write database rows.

The upload route stores PDF bytes in `case_documents`, creates `file_profiles`, and enqueues one `pdf_import` job with its profile and selected engine. A successful upload response means the source and job were stored; it does not mean extraction finished. The worker claims the job and passes the complete PDF to Stackifier. For a multipage PDF, OpenClose creates one job for that file and does not split it into page-sized provider requests.

Deterministic extraction stays local. When Reducto is selected, Stackifier uploads one temporary copy, runs Parse, then runs Extract against the Parse job. The provider receives the complete PDF; it may process pages internally. OpenClose stores returned fields, page citations, canonical rows, and review state in PostgreSQL. PDF working copies and Stackifier's scratch SQLite store live in a temporary directory and are removed when processing exits. See the [PDF importer](../../backend/document_import/service.py#L219-L347) and [OpenClose adapter](../../backend/document_import/stackifier_adapter.py#L329-L375).

The selected engine is determined when the upload job is created: `OPEN_CLOSE_PDF_EXTRACTION_ENGINE` overrides the default; otherwise a configured `REDUCTO_API_KEY` selects Reducto and no key selects deterministic extraction. Changing the environment later does not rewrite an already queued job's engine.

### Import status

`file_profiles.processing_status` describes what the file pane shows. `workflow_jobs.status` is the durable worker lifecycle; the two are related but not interchangeable.

| Layer | State | Meaning |
|---|---|---|
| File profile | `uploaded` | Source bytes are stored; import has not started |
| Workflow job | `queued` | A worker can claim this job |
| Workflow job | `claimed` / `running` | A worker owns and is processing it |
| File profile | `processing` | The importer has started |
| Workflow job | `retryable_failure` | An attempt failed and may retry after its backoff |
| File profile | `failed` / `canceled` | The file is not ready; the original remains stored |
| File profile | `imported` | Evidence and canonical rows were persisted |

The API starts an embedded worker by default. `CLIENT_API_EMBEDDED_WORKER=0` disables it. The safe UI runner sets that switch to `0`, blanks the OpenAI key, and blocks non-loopback backend sockets; uploads in that runner can remain `queued` until a permitted worker processes them.

PDF cancellation is available while a job is queued or processing. Canceling a queued job prevents the worker from claiming it. During Reducto work, the worker checks the durable job state before and after upload, Parse, and Extract; a canceled import skips later provider calls and does not persist its result. A provider request already in flight cannot be revoked and may still be billed. The original PDF remains stored, and the file status becomes `canceled`.

Case preparation and amount calculations are performed by code. The reconciliation assistant can propose and explain comparisons, but reconciliation state and arithmetic are persisted and checked by the application. Review actions are available for imported PDFs; spreadsheet rows do not currently use the same field-by-field document review screen.

## User workflow

1. Create a case and upload files.
2. Choose the file type when the upload flow asks for one, such as a bank statement or invoice.
3. Wait for extraction and case preparation to finish.
4. Review imported PDF fields and their page evidence; correct or accept them where the review screen allows it.
5. Open a reconciliation relationship between relevant sources and review the proposed comparisons, differences, and unresolved questions.
6. Export a report when the supported sign-off flow is complete.

The app accepts `.xlsx`, `.xls`, `.csv`, and `.pdf` uploads, subject to the route’s 50 MB limit. PDF upload profiles are limited to bank statements and invoices. CSV is materialized as a temporary workbook for spreadsheet extraction. An accepted extension does not guarantee every layout will extract correctly.

There is no required fixed spreadsheet column-name template. The spreadsheet extractor maps a sheet’s own structure. A clean, tabular file with identifiable headers and one transaction per row is still easier to extract and verify. The current importer does not enforce the semantic fields required for a particular bank or payment provider.

For a useful ecommerce payout-to-bank comparison, preserve at least:

- **Payout/settlement record:** provider, merchant/account, settlement or payout reference, gross sales, refunds, fees, chargebacks/adjustments, net payout, currency, sales period, payout date, and source row/page.
- **Bank transaction:** bank account, transaction date, signed amount, currency, bank description, bank reference, and source row/page.

Gross sales should not be compared directly to a net bank deposit without representing the deductions. A settlement can explain one deposit, several settlements can combine into one deposit, one settlement can arrive in multiple deposits, or a deposit can remain unmatched. The current system stores and compares extracted source rows; it does not guarantee these provider-specific fields are extracted or infer missing values.

## Current boundaries

| Capability | Current behavior |
|---|---|
| File intake | Spreadsheet, CSV, and selected PDF profiles |
| Spreadsheet extraction | Model maps workbook structure; code reads and projects source values |
| PDF extraction | Configured engine through the Stackifier adapter; external modes upload a processing copy |
| Durable source storage | Uploaded bytes and imported evidence records are stored in the tenant database |
| Human review | PDF field review/correction and reconciliation review; no equivalent spreadsheet field-review screen |
| Reconciliation | Compare records through explicit source relationships; inspect matches, differences, and unresolved items |
| Bookkeeping ledger | Not implemented: no journal-entry creation or general-ledger posting |
| Accounting output | No financial statements or accounting-period close are produced |
| Tax | No tax return preparation or filing |

“Bookkeeping” usually means maintaining the books, including classifying transactions and recording balanced journal entries in a ledger. This app currently supports source capture and reconciliation work that could feed bookkeeping. It is not itself a complete bookkeeping ledger or accounting system.

## How source records should be shaped

The middle layer should preserve the original source and add typed records with field-level evidence. It should not force every document into one flat transaction table, and it must not guess a missing amount, date, currency, or account.

Use separate profiles that share common provenance fields:

| Profile | Useful fields in addition to source evidence |
|---|---|
| Bank transaction | Bank account, transaction date, signed amount, currency, description, bank reference, running balance when present |
| Ecommerce settlement | Provider, merchant account, payout reference, sales period, payout date, currency, gross sales, refunds, fees, chargebacks/adjustments, reserves, net payout |
| Invoice | Supplier/customer, invoice number, invoice date, due date, currency, subtotal, tax, total, line items, payment status when present |
| Workpaper or sales summary | Business date/period, outlet, tender/channel, counts, gross/net measures, formulas, totals, adjustment labels, original sheet/cell coordinates |

All profiles should retain the source file ID, page/sheet/row/cell location, extracted value, original text or cell content, and extraction/review status where available. A reviewer correction should retain the original extracted value, corrected value, reviewer, time, and evidence link.

In the current code, the shared import layer stores evidence documents, evidence items, and prepared rows. It does not yet enforce the profile-specific field sets above as a complete accounting record format. PDF field corrections have a review-event history; spreadsheet extraction artifacts and source coordinates are persisted, but there is no matching spreadsheet correction workflow.

## Reconciliation in plain English

Reconciliation compares records from different sources and explains why they agree or differ. One settlement can correspond to one bank deposit; several settlements can add up to one deposit; one settlement can arrive as multiple deposits; and some rows may have no counterpart yet. Timing differences, fees, refunds, chargebacks, currency conversion, bank references, and counterparty names can help explain a difference, but they are evidence to review rather than permission to invent a match.

The agent is optional assistance for proposing or explaining comparisons. It is not required for importing files, storing extracted rows, or deterministic checks. The app can support repeatable reconciliation screens by using source profiles, explicit relationship choices, typed amounts, and reviewable evidence; the chat should be used for exceptions that need context, not as the only way to operate the workflow.

## Agent data access and provider boundaries

The reconciliation agent does not open original PDFs or connect to PostgreSQL. It receives case-scoped tool implementations backed by the Store. `query_files` exposes processed file profiles; transaction tools read prepared rows from `case_all_transactions` ([read tools](../../backend/harness/orch/tools_read.py#L129-L145), [transaction tools](../../backend/harness/orch/tools_read.py#L249-L265)). The agent cannot select arbitrary tables or paths.

Before the model sees the initial dispatch or a tool result, `agent_views` replaces direct numeric values with markers that say the value exists but its authority remains code-owned ([filter](../../backend/harness/agents/agent_views.py#L68-L104), [model loop](../../backend/harness/agents/agent_recon.py#L292-L360)). Dates, identifiers, labels, descriptions, and other text may remain visible. This is numeric-authority filtering, **not general PII redaction**.

Reducto and the OpenAI-compatible model are separate external boundaries. Reducto receives the complete PDF when the saved job engine is `reducto`. The model receives the orchestration prompt and filtered tool context only when a model call runs. Local database mode alone does not disable either provider; the active runner and environment determine whether calls can occur.

## Work proposed in documents versus work in code

Only the behavior described above and confirmed by the current implementation should be treated as shipped. Older specs and plans proposed broader standard fields, invoice line-item review, spreadsheet correction, currency decision gates, and more detailed reconciliation screens. These are not implemented just because a mockup or plan described them. Check the linked code and current routes before treating a screen or field as available.

## Where data lives

The tenant database is the durable source of truth for an uploaded file’s stored bytes, imported evidence, review history, prepared rows, and reconciliation records. Temporary CSV workbooks, PDF working copies, and the extraction service’s temporary SQLite database are processing artifacts, not durable source records.

Important records include:

| Record | Purpose |
|---|---|
| `case_workbooks` | Original spreadsheet or CSV file contents and file details |
| `case_documents` | Original PDF contents and file details |
| `file_profiles` | File identity, selected file type, processing status, and links to saved extraction results |
| Spreadsheet extraction tables (`p1_1_fidelity` through `p1_4_clean`) | Saved cell snapshot, model-produced layout, applied mapping, and cleaned rows. The table names are old internal names. |
| `evidence_documents`, `evidence_items` | Imported documents and extracted fields, with the source page, sheet, row, or cell when available |
| `canonical_rows` | Prepared rows used by later case workflows; `canonical_rows` is only the internal database table name |
| `document_review_events` | Append-only PDF review decisions and corrections |
| `workflow_jobs` | Durable import, review, and sign-off jobs with claim/retry state |
| `file_relationship`, `recon_data`, `recon_plan` | Reconciliation relationships, results, and plans |
| `signoff_reports` | Code-derived report, gate results, and reviewer signature |

The SQL migration source lives at [`organization.sql`](../../backend/store/schema/organization.sql); generated tenant migrations live under [`organization migrations`](../../backend/store/migrations/organization/). Do not edit generated migration files as a substitute for the schema source.

## Code map

| Area | Responsibility |
|---|---|
| [Upload route](../../backend/services/client-api/clientapi/routers/files.py) | Checks uploads, creates file profiles, and stores original bytes |
| [Spreadsheet extraction](../../backend/services/p1-sheet-extractor/sheet_extractor/pipeline.py) | Runs spreadsheet extraction |
| [Workbook reader](../../backend/services/p1-sheet-extractor/sheet_extractor/part1_fidelity.py) | Reads workbook cells, formulas, and layout |
| [Model input builder](../../backend/services/p1-sheet-extractor/sheet_extractor/part2_snapshot.py) | Builds model input and reads its table-structure response |
| [Spreadsheet mapper](../../backend/services/p1-sheet-extractor/sheet_extractor/part3_execute.py) | Applies the returned structure to source cells |
| [Document import](../../backend/document_import/service.py) | Imports normalized spreadsheet/PDF evidence and prepares rows |
| [PDF extraction adapter](../../backend/document_import/stackifier_adapter.py) | Calls the PDF extraction provider and adapts its result |
| [PDF review API](../../backend/services/client-api/clientapi/routers/documents.py) | Accepts PDF review and correction actions |
| [Database pipeline](../../backend/pipeline/db_runner.py) | Runs stored workbook extraction and case preparation |
| [Workflow worker](../../backend/harness/orch/worker.py) | Claims and drains durable import and orchestration jobs |
| [Reconciliation job](../../backend/harness/orch/reconciliation_job.py) | Runs the reconciliation workflow |
| [Agent read tools](../../backend/harness/orch/tools_read.py) | Exposes case-scoped prepared records and profiles to the agent |
| [Agent view filter](../../backend/harness/agents/agent_views.py) | Redacts numeric authority before model-visible payloads |
| [Engine configuration](../../backend/contracts/config.py) | Selects deterministic or configured external PDF processing |
| [Database record layout](../../backend/store/layout.py) | Defines the application’s database record/table layout |

Some package, table, and JSON artifact names retain old abbreviations because code imports them or stored data and migrations depend on them. These are internal names, not user workflow steps. The product workflow is described in plain English above.

## Development

Use the project’s Python and frontend setup described in [`Makefile`](../../Makefile), [`backend/`](../../backend/), and [`frontend/`](../../frontend/). Do not place secrets in documentation or fixtures. The API expects its configured extraction and model providers for their respective paths; a local app starting successfully does not prove every provider integration is configured.

### Local app without sign-in

Set these values for **both** the backend and Next.js frontend, then restart both servers:

```text
OPEN_CLOSE_LOCAL_MODE=1
OPEN_CLOSE_SINGLE_DATABASE=1
OPEN_CLOSE_DEV_ORGANIZATION_ID=organization-dev
```

The backend's `CONTROL_PLANE_DATABASE_URL` points at a PostgreSQL database on
`localhost`, `127.0.0.1` or `::1`. A remote `host` or `hostaddr` is rejected.
The frontend's `CLIENT_API_BASE` points at the loopback API. Both servers bind
to loopback, not a public interface. Their server-only `CLIENT_API_SECRET`
still has to match; it is not a login credential and is never sent to the browser.

Local mode opens cases directly without Clerk keys or sign-in. One durable
`local-operator` identity attributes local writes. The header identifies the
installation as **Local mode**. Hosted profile, membership, invitation and
organization-management controls are disabled. The local workspace does not
require a hosted terms-acceptance flow and does not record automatic acceptance.

`OPEN_CLOSE_LOCAL_MODE=0` or an unset variable retains Clerk authentication.
`OPEN_CLOSE_SINGLE_DATABASE=1` alone does not disable sign-in. Templates for
both modes are in the root [`.env.example`](../../.env.example) and frontend
[`.env.local.example`](../../frontend/.env.local.example).

This switch changes authentication and database routing, not extraction or model
configuration. It does not promise no AI or offline operation. Configured external
providers still require separate authorization and verification. Local storage
uses the existing PostgreSQL adapter, not SQLite.

### Worker and provider settings

| Setting | Purpose |
|---|---|
| `CLIENT_API_EMBEDDED_WORKER` | API-owned job worker; enabled unless set to `0` |
| `OPEN_CLOSE_PDF_EXTRACTION_ENGINE` | Explicit PDF engine override: `deterministic`, `reducto`, `vlm`, `fireworks`, or `auto` |
| `REDUCTO_API_KEY` | Reducto credential; if no engine override is set, a configured key selects Reducto |
| `OPENAI_API_KEY` | Credential for spreadsheet-layout and orchestration model calls |
| `OPENAI_MODEL` | Model name used by orchestration calls; see `backend/contracts/config.py` for its default |
| `STACKIFIER_ROOT` | Optional path to a Stackifier checkout; otherwise the sibling checkout is used |

The engine selector is implemented in [`contracts/config.py`](../../backend/contracts/config.py#L51-L65). The upload route stores the selected engine in the durable job; changing the environment does not change a job already queued. Cancel and re-upload to select a different engine. The [safe UI runner](../../tools/verify_local_ui.py#L18-L33) sets `CLIENT_API_EMBEDDED_WORKER=0`, blanks `OPENAI_API_KEY`, and rejects backend connections to non-loopback addresses. It is intended for local UI checks, not provider-processing tests.

## Required supporting files

- [Lessons and case observations](../notes/LESSONS.md): dated observations, caveats, and product lessons. No verified customer interview quotes were found.
- [QA evidence](../notes/QA_EVIDENCE.md): dated test and runtime evidence, not a live status page.
- [Tax source design notes](../reference/tax-source/README.md): preserved product and architecture context; not verified descriptions of current behavior.
- [Terms of Use](../legal/terms-of-use-v1.md): runtime-served legal text; the API reads and hashes this file.
- [Privacy Notice](../legal/privacy-notice-v1.md) and [production checklist](../legal/PRODUCTION_CHECKLIST.md): legal and release records.
- [Repository instructions](../../CLAUDE.md), [frontend agent instructions](../../frontend/AGENTS.md), and [frontend instructions](../../frontend/CLAUDE.md): operator guidance, not product descriptions.
- [`tests/fixtures/`](../../tests/fixtures/): test inputs and evidence, not documentation.

The root `archive/` folder contains older code and saved runs; the current app does not import that folder. Separate `archive/` folders inside individual case-data folders hold older results that the compatibility code still reads.
