# Frontend — the route set

**Status:** proposal. `/onboarding` is built; everything else here is not.

Supersedes `docs/frontend/specs.md`, which specs a four-tab case page against
disk-backed pipeline output. Both premises are gone: the tabs collapse to one
page, and the data moves to the per-organization Postgres described in
`notes/table2.md`.

**Scope discipline:**

- **This doc** — which routes exist, and what components each one holds. High
  level: a component's *job* and *where its data comes from*, not its props.
- `notes/table2.md` — the tables and views. **Every data source named here lives
  there**; this doc never restates a shape.
- `notes/routing.md` — tenancy. Which database a request lands in is settled
  before any component renders.
- `notes/assembler.md` — how a `Reference` becomes a record. The chat pane and
  every detail overlay are consumers of that, not re-implementations of it.
- `docs/frontend/specs.md` — **archive.** Kept for the file-pane and
  three-pane contract it worked out, which this doc carries forward.

> **Legend.** ✅ = decided · 🚩 = open, each carries an ID (`F-nn`) — index at the end.

---

## Principles

Three, and they decide most of what follows.

**One page per case.** ✅ No tabs. A case is one workspace — file on the left,
work in the middle, conversation on the right — and everything else is an
overlay or a URL parameter on that page. The old Overview / Categorization /
Reconciliation / Bugs split described four pipeline stages to a user who does
not think in pipeline stages.

**Sub-surfaces are URL parameters, not routes.** ✅ `?file=`, `?txn=`, `?recon=`,
`?chat=`, `?findings=`. This is the convention `lib/url.ts` already implements
(`hrefSettingParam`), and it is what makes every pane state shareable and
back-button-correct without a route per drill-down.

**References, not payloads.** ✅ `assembler.md`'s governing principle applies to
the frontend unchanged: a chat reply carries `{ref_type, ref_id}`, and the UI
resolves it to a card. A component that renders a reference must fetch the
record, never read a copy embedded in the message.

---

## Routes

| Route | What it is | Status |
| ----- | ---------- | ------ |
| `/` | dashboard — every case in the organization | rebuild (disk → DB) |
| `/case/[id]` | the workspace — file · work · chat | rebuild |
| `/case/new` | create a case: name it, pick a mode, optionally upload workbooks | **new** |
| `/settings` | organization profile, members, workspace health | **new** |
| `/onboarding` | first run — you, your organization, welcome | ✅ built |
| `/sign-in/[[...sign-in]]` · `/sign-up/[[...sign-up]]` | Clerk | **new** |
| `/api/webhooks/clerk` | route handler, not a page — keeps `users` in sync | **new** |

Seven entries, of which two are pages a user navigates between (`/` and
`/case/[id]`), three are one-time or occasional (`/case/new`, `/settings`,
`/onboarding`), and two are plumbing.

**What is deliberately absent:** any route under `/case/[id]/*`. Files,
transactions, patterns, ties, and findings were all separate routes and are all
parameters now.

---

## `/` — dashboard

The organization's cases. The first thing a signed-in user sees, and — for a
freshly onboarded organization — an empty one.

| Component | Job | Data |
| --------- | --- | ---- |
| `CaseGrid` | one card per case, the whole page body | `case_metadata` |
| `CaseCard` | case id, period (omitted when unset), mode, and the counts that say whether it needs attention | `case_overview` view |
| `NewCaseButton` | to `/case/new` | — |
| `EmptyState` | what a brand-new organization sees. **Load-bearing**: onboarding ends here, and without a route out of it the product dead-ends | — |

`CaseCard`'s counts come from `case_overview` rather than a bespoke summary
endpoint. That view exists to be exactly this — "every non-zero count is a
pointer to something worth fetching; a zero says don't bother" — so the card
surfaces open questions, recons by phase, and defect count, and nothing that
isn't a count.

🚩 **`F-01`** — `GET /cases` currently returns directory names off disk
(`clientapi/resolve.py: list_cases`). It must become a query against
`case_metadata`, scoped by the organization resolved from the Clerk session.
Until it does, this route shows another organization's local test cases.

---

## `/case/[id]` — the workspace

The whole product. Three panes, fixed layout, no tabs.

```
┌──────────────────── CaseHeader ─────────────────────┐
├──────────────┬────────────────────┬─────────────────┤
│  FilePane    │     Workspace      │    ChatPane     │
│  (left)      │     (centre)       │    (right)      │
│              │                    │                 │
│  the source  │  what the system   │  what you and   │
│  workbook    │  has concluded     │  it said        │
└──────────────┴────────────────────┴─────────────────┘
```

The reason this layout survives the rewrite: it puts evidence, conclusion, and
conversation in view at once, so a claim in the chat can be checked against the
cell it came from without navigating. That property is what is being kept — not
the fact that reconciliation happened to be the first thing rendered in it.

### Header

| Component | Job | Data |
| --------- | --- | ---- |
| `CaseHeader` | case id, period (omitted when unset), mode; the counts strip | `case_metadata`, `case_overview` |
| `CaseSwitcher` | move between cases without going back to `/` | `case_metadata` |
| `SessionSwitcher` | a case has **many** sessions; this picks which conversation is open | `session_metadata` |

`SessionSwitcher` is new and easy to miss: `session_metadata` is a real table
with a `phase` (`active-last-24-hr` / `inactive` / `deleted`), and Bucket 4 is
scoped to one session. Without a switcher the UI silently pins to one and the
rest are unreachable.

### Left — `FilePane`

| Component | Job | Data |
| --------- | --- | ---- |
| `FileSwitcher` | one chip per file; sets `?file=` | `file_profiles` |
| `FileDemoGrid` | the file as a read-only spreadsheet — value, formatted value, source cell | `case_all_transactions` |
| `CellHighlight` | highlight the cells a selected recon or reference points at | the selection in `?recon=` / `?txn=` |

`FileDemoGrid` is the one component carried over from `specs.md` intact. Its
shape was verified against real extraction output and it already renders
`value` / `value_formatted` / `source_cell` per cell — which is what makes
`CellHighlight` possible at all.

🚩 **`F-04`** — `CellHighlight` is blocked. `dashboard.md` `P-01` records that
nothing mints `file_id`, so `column_ref` and `cell_ref` cannot be resolved, and
a reference to a cell has nothing to point at. The pane works without it; the
highlight is what waits.

### Centre — `Workspace`

Where the system's conclusions live. **Not recon-specific**, though
reconciliation is the only kind of work that exists today.

| Component | Job | Data |
| --------- | --- | ---- |
| `PlanStrip` | the plan and its phase, across the case | `recon_plan` |
| `ReconCard` | one reconciliation: what it compares, the verdict, the residual days | `recon_data`, `recon_data_results`, `recon_data_report` view |
| `QuestionCard` | an open question the agent needs answered before it can proceed; answering routes through chat | `questions` where `status = 'open'` |
| `FindingsFeed` | the chronological "what has been concluded" feed | `orch_findings_log` view |
| `NoteList` | corrections and user input appended to a record | `append_note_accrued` |

`FindingsFeed` reads `orch_findings_log` rather than assembling its own history.
That view already unions recon results, working notes, and append notes into one
ordered feed with a `restates` pointer — a later reading of the same reference.
Rebuilding that client-side would be a second implementation of "what changed",
and the view's own note is explicit that a contradiction between rounds *is*
information, not something to collapse.

`QuestionCard` has no answer form. Answering is a chat turn with
`answers_question` set, because that is how the schema models it — a `turns` row,
not a mutation on `questions`. The card links into the composer.

### Right — `ChatPane`

| Component | Job | Data |
| --------- | --- | ---- |
| `TurnList` | the conversation, oldest to newest | `turns` |
| `ReplyBubble` | an assistant turn's prose | `orch_submitTo_user.reply` |
| `StreamingReply` | the reply as it arrives, rendered progressively | `orch_submitTo_user_streamingchunks` |
| `ReferenceChips` | the reply's `references[]` as clickable chips → the matching overlay | `orch_submitTo_user."references"` |
| `MentionComposer` | write a turn; `@` a record to attach a reference | writes `turns` (`type = 'user'`) |
| `CompactionBanner` | marks where the verbatim tail begins | `chat_compaction` |

`StreamingReply` and `ReplyBubble` are the same content at two lifecycles —
the chunks table is the append-only source and `reply` is its stored fold. The
pane renders chunks while a reply is open and the folded `reply` once it closes;
it must not concatenate chunks for a closed reply, since the fold is what the
critic passed.

🚩 **`F-03`** — the transport is unchosen. `routing.md` `T-05` rules out
`LISTEN`/`NOTIFY` on Neon (scale-to-zero kills listeners, pooled connections
can't do session features), so progressive rendering is polling or SSE over the
chunks table. ~200 chunks in ten seconds for one reply is the number to design
against.

### Overlays

Same tier as each other, all URL-driven, at most one open.

| Overlay | Opened by | Data |
| ------- | --------- | ---- |
| `TransactionSheet` | `?txn=` — a transaction chip anywhere | `case_all_transactions`, `transaction_group` |
| `ReconSheet` | `?recon=` — a `ReconCard` or a reference chip | `recon_data`, `recon_data_results` |
| `AuditSheet` | `?audit=` — "how do you know that" on any record | `audit_trail` view |

`AuditSheet` is new and cheap: `audit_trail` is already a view unioning every
`created_at` + `by_entity` in the schema, precisely so that "who did what when"
needs no separate log. Exposing it is a table render.

---

## `/case/new` — create a case

**The gap that matters most.** The database ships empty, no backfill is planned,
and nothing else in the product creates a case. Onboarding currently ends on a
dashboard with nothing on it.

| Component | Job | Data |
| --------- | --- | ---- |
| `UploadDropzone` | the workbooks — **optional**, a case may be opened empty and filled later | writes `file_profiles` |
| `CaseDetailsForm` | case name, mode (`accounting` \| `tax`) — **no period**: the columns are nullable and the opener rarely knows it at intake; `case_prep.dims` only uses the bounds to break date ambiguity | writes `case_metadata` |
| `FileOutletTable` | per-file outlet assignment — nullable, CCR has none | `file_profiles.outlet` |
| `ExtractionProgress` | p1 running over each uploaded file | `file_profiles` presence per file |

🚩 **`F-02`** — this route is blocked on the backend refactor, not on design.
p1 extraction is a CLI script today; it has to become a function the API can
call before `ExtractionProgress` has anything to report. That is step 1 of the
backend work already agreed.

---

## `/settings`

| Component | Job | Data |
| --------- | --- | ---- |
| `OrganizationForm` | the name | control plane `organizations.name` |
| `OrganizationProfileForm` | entity type, country, client notes | `organization_metadata` |
| `MemberList` | who is in this organization | `users` + Clerk |
| `WorkspaceHealth` | schema version, provisioning status — read-only | control plane `organization_databases` |

Note the split: the organization's **name** lives in the control plane, and its
**profile** lives in the tenant database. `organization_metadata` has no name
column, by design — one is routing metadata, the other is case metadata, and
they are written through different paths. Two forms, not one, so the boundary
stays visible.

`MemberList` is read-only until invites exist. `users` is a projection of Clerk
and nothing here writes it.

---

## `/sign-in` · `/sign-up`

Clerk's catch-all components, nothing else. They exist because `proxy.ts` must
start protecting routes once onboarding is live, and a protected route needs a
destination to bounce to. Today `clerkMiddleware()` gates nothing and the header
buttons open modals.

---

## `/api/webhooks/clerk`

A route handler, not a page. Clerk owns identity; `users` is a projection of it
(`table2.md` B1), and `PgStore.ingest_raw` is the seam that projection arrives
through.

| Event | Effect |
| ----- | ------ |
| `user.created` · `user.updated` | upsert `users` |
| `organizationMembership.created` | mint the `usr-NNN` id, insert `users` |
| `user.deleted` | tombstone — never a hard delete |

Without this, a name changed in Clerk never reaches the tenant database and a
second member invited to an organization has no row to be attributed to.

---

## Deleted

Removed outright, not archived — these are components, and the pipeline output
they render is going away with them.

| Path | Why |
| ---- | --- |
| `app/case/[id]/files/` · `files/[file]/` | `FilePane` + `?file=` |
| `app/case/[id]/txn/[txnId]/` | `TransactionSheet` + `?txn=` |
| `components/shell/tab-nav.tsx` | no tabs |
| `components/bugs/*` | defects are findings in the feed, not a board |
| `components/p4/recon-summary.tsx` | last of the old p4 summary; `CaseHeader` replaces it |
| `components/overview/actions-panel.tsx` | existed only to reach the deleted files route |

**Archived, not migrated** — moved under `archive/frontend/` with their
structure intact:

| Path | Why |
| ---- | --- |
| `components/p3/*` | categorization was never built under the new architecture. The registry work it referenced stays; this UI does not follow it. |
| `components/journey/*` | depends on `components/p3`, and the journey panel's job is now split between `TransactionSheet` and `AuditSheet` |
| `docs/frontend/specs.md` | superseded by this doc |

**Kept, load-bearing:** `components/files/file-demo-grid.tsx` (what `FilePane`
renders), `components/shell/case-switcher.tsx`, `components/shell/detail-sheet.tsx`
(the overlay shell every sheet above reuses), and `lib/url.ts`.

---

## Backend contract — built in step D

`lib/api/*` is the specification of these endpoints; the backend now implements
it against the tenant database. A mismatch is a backend bug, not a frontend one,
because both sides' shapes come from `table2.md`.

**How it is wired.** Two ports, split by consumer rather than by storage:

    X-Clerk-Organization-Id -> deps.tenant -> Router -> PgStore      (writes)
                                                     -> PgReadModel  (reads)

`port.Store` stays exactly as the harness needs it — artifact in, artifact out.
It structurally cannot serve this frontend: `case_metadata` is a CASE-scoped
singleton with no `id_column`, so "list the organization's cases" has no
expression in it; `questions?status=open` is `list_ids` + N reads; and
`case_all_transactions` carries `explode_key`, so a read returns all 4993 rows
in one envelope. Growing `Store` a `where` clause would make the protocol a query
language, which is what stops it being swappable — so `store/read_model.py` is a
second port, Postgres-only and deliberately without a `JsonStore` twin.

`deps.tenant` is the single place an organization is resolved, and it fails
closed: no header 401 · unknown organization 404 · not ready 409 · schema behind
503. `deps.actor` resolves `X-Clerk-User-Id` into `users.user_id` for writes,
because every human-authored table carries
`check ((by_entity = 'human') = (by_user_id is not null))`.

**Implemented and covered:**

| Endpoint | Reads / writes |
| -------- | -------------- |
| `GET /cases` · `GET /cases/{id}` | `case_metadata` + the `case_overview` view |
| `GET /cases/{id}/sessions` · `POST` | `session_metadata` |
| `GET /cases/{id}/files` | `file_profiles`; `prepped` derived from `p1_3_result_id` |
| `GET /cases/{id}/files/{file_id}/demo` | `p1_3_result.payload` — **not** `case_all_transactions`, which has no sheet/table/cell structure |
| `GET /cases/{id}/workspace` | `recon_plan` + the `recon_data_report` view |
| `GET /cases/{id}/recons/{id}` | `recon_data` + latest `recon_data_results` |
| `GET /cases/{id}/questions` | `questions`, filtered by status |
| `GET /cases/{id}/findings` | the `orch_findings_log` view, `since` as a seq cursor |
| `GET /cases/{id}/notes` | `append_note_accrued`, `@>` containment on `appended_to` |
| `GET /cases/{id}/transactions/{id}` | `case_all_transactions` + its notes |
| `GET /cases/{id}/audit` | the `audit_trail` view |
| `GET /…/sessions/{sid}/chat` | `turns` + `orch_submitTo_user` + `chat_compaction` |
| `GET /…/sessions/{sid}/chat/streaming` | `orch_submitTo_user_streamingchunks` |
| `POST /…/sessions/{sid}/turns` | writes `turns` (`type='user'`), attributed via `deps.actor` |
| `GET /settings` · `PATCH /settings/organization` | control plane + `organization_metadata` + `users` |
| `POST /onboarding/organizations` · `GET /onboarding/status` | the wizard (unchanged) |
| `POST /webhooks/clerk` | `users` via `PgStore.ingest_raw` (Bucket 1). Organization comes from the BODY, not a header — the caller is Clerk, and the Next handler verifies the Svix signature |

**Not implemented:**

| Endpoint | Why |
| -------- | --- |
| `POST /cases` | 501. `F-02` (p1 is a CLI script, not a callable stage), plus `case_metadata.measures` / `tolerance_policies` / `tie_types` have no producer outside `store/project.py`'s disk projection |

**Retired in D4.** `patterns`, `measures`, `status-split`, `case-summary`,
`freshness`, `refresh`, `recon-legacy/*` and `bugs` are gone, along with the ten
modules behind them (`joins`, `registry`, `status_split`, `findings`,
`findings_p3`, `findings_p4`, `recon`, `bugs`, `journey`, `files`) and their
tests. All of it is in `archive/backend/client-api-disk/`, not deleted. Nothing
referenced them: not the frontend, not the harness, not the Makefile — only their
own tests.

NOTE on the suite: archiving those tests also removed the 17 long-standing
client-api failures (`4993 != 4961` and friends). They were not fixed — the code
under test was retired, and the fixture drift they describe is still real for
anything that reads that tree.

**client-api now touches no files at all.** `/cases/{id}/recon/*` and
`recon_bridge.py` are archived too, so every route in the service resolves an
organization and talks to Postgres. The only filesystem call left in the package
is `deps.ensure_store_importable`, which puts `backend/` on `sys.path` — it
locates SOURCE, not data, and runs once per process rather than per request.
`onboarding.py`'s private copy of that bootstrap is gone with it, which also
fixed the two-roots bug it still carried (it walked to the CASES root and
appended `/backend`).

`recon_session.py` has moved out, to `backend/harness/agents/legacy_session.py`
— its only importers were in the harness, so it was a harness module sitting in
the API package and making the harness depend on the API.

**The live harness path no longer touches the filesystem either.** `_cellstore`
builds its workbooks from `case_workbooks` through `pipeline.db_runner`, and
`ensure_file_profiled` hashes those same bytes, so a recon reads what the SYSTEM
holds rather than whatever is in the checkout. Verified against Neon: the runtime
reads real cells (`SS!R9 = 116.6`, eight non-zero tender totals) with no file
open. The orch's `RunDir` transcripts are off unless `--debug-dir` is passed.

Three fixes fell out of that, each a real defect rather than churn:

* **`JsonStore` corrupted binary payloads.** `ingest_raw` used
  `json.dumps(..., default=str)`, so a workbook was stored as its Python *repr*
  and read back as a string that was not the file. Now base64, self-describing
  via a `_b64` key. Round-trip is byte-exact against all four workbooks.
* **`JsonStore.list_ids` returned empty strings** for any artifact whose path has
  no extension — `name[:-len("")]` is `name[:0]`. `case_workbooks`
  (`b1-raw/input/{id}`) reported four files as four empty ids.
* **`project.py` never put the workbooks in the store.** It `shutil.copyfile`d
  them to `b1-raw/input/<filename>` only when the store had a filesystem root —
  so a database projection produced a case with no workbooks at all, and a file
  projection produced copies keyed by a name no `Store` call looks up.

**Root `cases/` is retired.** The tree moved to `archive/cases/` (ignored, not
tracked — it is output, not source). Removing the directory was not enough on its
own: `make test` rebuilt it every run, because `agents/tests/test_orchestrator.py`
invoked the legacy v1 orchestrator, whose module-level `CASE_ROOT = ROOT /
"cases" / CASE_ID` has no override. Both are now
`archive/backend/agents-legacy-v1/`.

That also explains the 10 `agents` failures, which were never product bugs: the
test asserted `cases/<id>/recon/`, while the orchestrator wrote
`cases/<id>/p3/session-0/`. The v1→v2 layout rename desynced them, and the test
had been failing ever since while still mutating the working tree. `make test`
now exits 0 for the first time — by removing a stale test, not by fixing 10 bugs.

**Nothing writes to disk on the live path any more.** Three separate things had to
go, and only the first was visible as "stale documentation":

1. `agents/session_loop.py` (inbox.jsonl/turns.jsonl + a flock), with
   `agent_chat.py`/`agent_intent.py`, which only it imported, and
   `reset_session.py` + `make reset-recon`, which only cleared the v1 output.
2. **`llm_client._log_call` appended to `cases/<id>/sessions/session-<n>/`
   unconditionally** — on every LLM call, in Postgres mode, regardless of Store.
   The `AUDIT_SINK` → Bucket 5 path was additive on top of it, so a real turn
   would have resurrected `cases/` even after it was archived. The suite never
   caught this because no test makes a live call. The sink is now the only
   destination, which makes wiring it load-bearing rather than additive.
3. The **root `run.py` / `run-config.txt` / `client_audit.py`** disk pipeline CLI
   (`archive/root-disk-cli/`), which drove p1/p2a2 through
   `Workspace(cases_root=ROOT/"cases")`. `client_audit.py` was already broken — it
   imports `clientapi.findings`, archived in step D.

Its database replacement is `python -m pipeline` (`backend/pipeline/__main__.py`)
and `make pipeline`. `db_runner` had been database-in/database-out since the port
but had **no entry point and zero callers**, so there was no way to produce derived
rows from a terminal. p2a2 is manifest-keyed and `case_metadata` has no `files`
column by design, so the CLI reconstructs the manifest from `p2a2_0_case`, else
from `case_workbooks` — verified against the dev organization for both seeded cases.

**`recon_runtime.py`: 998 → 213 lines.** Only `FILE_NAMES`, `TIE_CATALOG`,
`_cellstore()` and `_gate_detail()` were reachable, all via `recon_adapter`.
`handle()`, `_ToolContext` (520 lines), `session_digest()`, `_bootstrap()` and the
jsonl writers were reached through exactly one caller — `session_loop.drain_session`
— so they died with it. Full original at
`archive/backend/agents-legacy-v1/recon_runtime_full.py`. This also retired
`agents/legacy_session.py` (its own docstring said to retire it with `session_loop`
and `orchestrator`, both now archived) and `p3-reconciliation/`'s
`session_store.py`, `findings_log.py`, `memory_store.py` and `timeline.py`.

**Unreachable but deliberately NOT archived.** `suba_tie.py`/`suba_crosstie.py`
hold `cross_tie_resolve`, which `suba_tie_ai.py`'s docstring explicitly says stays
on the deterministic path — "real follow-up work, not silently dropped". Dead by
reachability is not the same as dead by intent. `agent_recon.py` is in the same
position: nothing imports it since `_ToolContext` (which injected its tools) went,
but it is design.md §7.1 and its successor is not built. `contracts/hypothesis.py`
is re-exported by `contracts/__init__.py`, so it is a published schema surface, not
dead code, even though its one consumer (`memory_store`) is archived.

**Tests.** `client-api/tests/test_routers.py` proves the wiring with every query
stubbed (23 cases, no database); `store/tests/test_read_model.py` proves the SQL
against a populated Postgres (20 cases). Neither is sufficient alone — a stubbed
router test passes against SQL naming a column that does not exist.

## Flag index — open items only

| ID | Where | Open question |
| -- | ----- | ------------- |
| `F-02` | `/case/new` | ~~blocked on p1 becoming a callable function~~ — **resolved**: `pipeline.db_runner.run_case` is a callable stage, with `python -m pipeline` over it. Now blocked only on `F-07` below |
| `F-07` | `POST /cases` | **needs a schema change, owned by the migration session.** `case_metadata` needs (a) a `name` column — human-authored label, free to change; and (b) nothing else, because `case_id` is now minted by the API. Also still unproducible outside `store/project.py` / `seed_dev.build_case_metadata`: `measures`, `tolerance_policies`, `tie_types`, `registry_version`, `catalogue_version` |
| `F-03` | `ChatPane` | streaming transport — polling or SSE, given `T-05` rules out `LISTEN`/`NOTIFY` |
| `F-04` | `FilePane` | `CellHighlight` blocked by `dashboard.md` `P-01` — nothing mints `file_id`, so cell references don't resolve |
| `F-05` | `Workspace` | the centre pane is specified around reconciliation because that is the only work that exists. What a second kind of work does to this layout is untested |
| `F-06` | `FilePane` | **column ORDER is lost.** `p1_3_result.payload` is `jsonb`, which normalises object keys on write, so the grid's left-to-right order is arbitrary where the on-disk `3_result.json` preserved the spreadsheet's. Not recoverable at read time — needs an ordered `file_profiles.columns[]` (same `P-01`). Pinned by `test_file_demo_column_order_is_lost_to_jsonb` |

## Handoff: ids are minted, not typed (for the migration session)

The API half is done and green. `POST /cases` now takes a `name` and no `case_id`
(`extra="forbid"`, so sending one is a 422 rather than a silently dropped field),
`ReadModel.next_case_number()` mints `case-NNN` following the `case` ref_type, and
the frontend form asks for "Case name". Two things are needed in the schema, which
this session did not touch because `notes/table2.md` and
`migrations/organization/001_init.sql` were open elsewhere:

1. **`case_metadata.name`** — `text not null`. The label. `case_id` stays the
   identifier every `Reference`, turn, question and finding points at, so a rename
   must not be able to touch it. That separation is the whole point of the change.
2. **Nothing for `case_id` itself.** Allocation is app-side under the same pattern
   as `usr-NNN` and `session-N` (`coalesce(max(...))+1`), not a Postgres sequence —
   `llm_calls.seq` is deliberately the only true identity column in the schema.

One detail worth carrying into any migration that renumbers: `next_case_number()`
filters `where case_id ~ '^case-[0-9]+$'`. Without it, `substring('chua-a-2026-02'
from 6)` is `'-2026-02'` and `::int` raises — the allocator would fail on exactly
the databases that have real cases. The two legacy slugs stay valid and are skipped
rather than renumbered.

~~**Unrelated but blocking, same session:** `migrations/adhoc/2026-08-11_session_user_id.sql`
drops `by_user_id` from `turns`, but `routers/chat.py:88` still writes it.~~
**RESOLVED.** The migration is applied to `organization-dev` and the writer fix landed
with it: `chat.py` no longer sends the field, `cases.create_session` stamps
`session_metadata.user_id` from `ActorDep`, and `read_model.get_chat` joins the session
back on so the wire shape the frontend consumes is unchanged. `harness/orch/run.py`
forwards its `by_user_id` argument to `ensure_session` instead of onto the turn.
