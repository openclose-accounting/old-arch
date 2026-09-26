# Product and data flow

This repository contains a document-import and reconciliation workbench. It reads spreadsheet and PDF source files, stores source evidence and extracted records, allows some records to be reviewed, and helps compare related records. It does **not** create journal entries, post to a general ledger, produce financial statements, or file tax returns.

This guide is the main source for the product’s current behavior and architecture. The code is authoritative when it differs from this guide. [Lessons and case observations](../notes/LESSONS.md) are kept in one file. Runtime-required legal text and the database schema source remain separate because the application and migration generator consume those exact files.

## What the app does

```text
Source files
  ├─ spreadsheets and CSV ─> read workbook structure and cell values
  └─ PDFs ─────────────────> extract candidate fields and page evidence
                                  │
                                  v
                       stored source and extracted records
                                  │
                    review or correct supported PDF fields
                                  │
                                  v
                     prepare rows and reconcile related data
                                  │
                                  v
                     review results and export a report
```

The spreadsheet importer reads actual cell values and formulas. A model helps identify tables, headers, and row structure; ordinary code maps the selected cells into extracted records. Large sheets use a bounded sample to keep the model request within a size limit. The model does not directly edit the uploaded workbook or write database rows.

The PDF importer sends a temporary copy of an uploaded PDF to the configured document-extraction service. It converts returned fields and source locations into stored evidence records. A person can review or correct fields through the PDF review API. Temporary processing files are removed after import; the original upload and extracted records are stored in the application database.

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
| PDF extraction | External extraction service returns candidate fields and page evidence |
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
| `file_relationship`, `recon_data`, `recon_plan` | Reconciliation relationships, results, and plans |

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
| [Reconciliation job](../../backend/harness/orch/reconciliation_job.py) | Runs the reconciliation workflow |
| [Database record layout](../../backend/store/layout.py) | Defines the application’s database record/table layout |

Some package, table, and JSON artifact names retain old abbreviations because code imports them or stored data and migrations depend on them. These are internal names, not user workflow steps. The product workflow is described in plain English above.

## Development

Use the project’s Python and frontend setup described in [`Makefile`](../../Makefile), [`backend/`](../../backend/), and [`frontend/`](../../frontend/). Do not place secrets in documentation or fixtures. The API expects its configured extraction and model providers for their respective paths; a local app starting successfully does not prove every provider integration is configured.

## Required supporting files

- [Lessons and case observations](../notes/LESSONS.md): dated observations, caveats, and product lessons. No verified customer interview quotes were found.
- [QA evidence](../notes/QA_EVIDENCE.md): dated test and runtime evidence, not a live status page.
- [Terms of Use](../legal/terms-of-use-v1.md): runtime-served legal text; the API reads and hashes this file.
- [Privacy Notice](../legal/privacy-notice-v1.md) and [production checklist](../legal/PRODUCTION_CHECKLIST.md): legal and release records.
- [Repository instructions](../../CLAUDE.md), [frontend agent instructions](../../frontend/AGENTS.md), and [frontend instructions](../../frontend/CLAUDE.md): operator guidance, not product descriptions.
- [`tests/fixtures/`](../../tests/fixtures/): test inputs and evidence, not documentation.

The root `archive/` folder contains older code and saved runs; the current app does not import that folder. Separate `archive/` folders inside individual case-data folders hold older results that the compatibility code still reads.
